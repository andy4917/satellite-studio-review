"""Project-local, atomic spatial snapshots. No pickle and no source-file writes."""
from __future__ import annotations
from datetime import datetime, timezone
from collections import OrderedDict
from threading import RLock
import hashlib
import json
import os
from pathlib import Path
import re
import uuid
import numpy as np
from satellite_studio_v4.analysis.plates import PlateGrid

SCHEMA = 'SatelliteStudioV4.spatial/1'


def _atomic_npz(path, arrays):
    path.parent.mkdir(parents=True, exist_ok=True)
    # Grid filenames already contain a 64-character checksum. Appending that
    # name to a second UUID can exceed Windows MAX_PATH even when the final
    # output path fits. A unique sibling keeps atomic replacement on the same
    # filesystem without lengthening the final filename.
    temp = path.with_name('.ssv4-' + uuid.uuid4().hex + '.tmp')
    try:
        with temp.open('xb') as f:
            np.savez_compressed(f, **arrays)
            f.flush(); os.fsync(f.fileno())
        os.replace(temp, path)
    finally:
        if temp.exists(): temp.unlink()


class SpatialStore:
    def __init__(self, project_root):
        self.root = Path(project_root).resolve() / 'spatial_v4'
        # Only small headers are retained, never result arrays. Each lookup
        # checks the file identity and timestamps, including atomic replacement.
        self._headers = OrderedDict()
        self._header_lock = RLock()

    def _pack(self, value, arrays):
        from scipy.sparse import issparse
        if issparse(value):
            csr=value.tocsr()
            return {'__csr__':self._pack(dict(data=csr.data,indices=csr.indices,indptr=csr.indptr,shape=csr.shape),arrays)}
        if isinstance(value, PlateGrid):
            key = value.fingerprint()
            path = self.root / 'grids' / (key + '.npz')
            if not path.exists():
                content = {}; tree = self._pack(dict(values=value.values, valid_mask=value.valid_mask,
                    transform=value.transform, crs=value.crs, dates=value.dates, unit=value.unit,
                    sector_ids=value.sector_ids, source=value.source, distance_crs=value.distance_crs), content)
                content['metadata'] = np.asarray(json.dumps(tree, ensure_ascii=False, allow_nan=False))
                _atomic_npz(path, content)
            return {'__grid__': key}
        if isinstance(value, np.ndarray):
            if value.dtype.hasobject: raise ValueError('Object arrays cannot be saved.')
            key = 'a' + str(len(arrays)); arrays[key] = value
            return {'__array__': key}
        if isinstance(value, np.generic): return self._pack(value.item(), arrays)
        if isinstance(value, float) and not np.isfinite(value): return {'__float__': str(value)}
        if isinstance(value, dict): return {str(k): self._pack(v, arrays) for k, v in value.items()}
        if isinstance(value, (list, tuple, set)): return [self._pack(v, arrays) for v in value]
        if isinstance(value, Path): return str(value)
        if value is None or isinstance(value, (str, int, float, bool)): return value
        raise TypeError('Unsupported snapshot value: ' + type(value).__name__)

    def _unpack(self, tree, arrays):
        if isinstance(tree, list): return [self._unpack(v, arrays) for v in tree]
        if not isinstance(tree, dict): return tree
        if set(tree) == {'__array__'}:
            return np.asarray(arrays[tree['__array__']]).copy()
        if set(tree) == {'__float__'}: return float(tree['__float__'])
        if set(tree)=={'__csr__'}:
            from scipy.sparse import csr_matrix
            v=self._unpack(tree['__csr__'],arrays)
            result=csr_matrix((v['data'],v['indices'],v['indptr']),shape=tuple(v['shape']))
            result.check_format(full_check=True);return result
        if set(tree) == {'__grid__'}:
            key = tree['__grid__']
            if not re.fullmatch('[0-9a-f]{64}', key): raise ValueError('Invalid spatial grid reference.')
            with np.load(self.root / 'grids' / (key + '.npz'), allow_pickle=False) as data:
                values = self._unpack(json.loads(str(data['metadata'])), data)
            grid = PlateGrid(**values)
            if grid.fingerprint() != key: raise ValueError('Saved spatial grid checksum differs.')
            return grid
        return {k: self._unpack(v, arrays) for k, v in tree.items()}

    def save(self, kind, title, payload, record_id=None):
        record_id = record_id or uuid.uuid4().hex
        if not re.fullmatch('[a-z0-9_-]{1,64}', record_id): raise ValueError('Invalid spatial record ID.')
        now = datetime.now(timezone.utc).isoformat()
        path = self.root / (record_id + '.npz')
        previous = self.header(record_id) if path.exists() else {}
        header = dict(schema=SCHEMA, id=record_id, kind=kind, title=str(title),
                      created=previous.get('created', now), updated=now)
        arrays = {}; tree = self._pack(payload, arrays)
        arrays['metadata'] = np.asarray(json.dumps(dict(header=header, payload=tree), ensure_ascii=False, allow_nan=False))
        _atomic_npz(path, arrays)
        return header

    def _path(self, record_id):
        if not re.fullmatch('[a-z0-9_-]{1,64}', record_id): raise ValueError('Invalid spatial record ID.')
        return self.root / (record_id + '.npz')

    def header(self, record_id):
        return self._header(self._path(record_id))

    @staticmethod
    def _signature(stat):
        return stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns, stat.st_ino

    def _header(self, path):
        signature = self._signature(path.stat())
        record_id = path.stem
        with self._header_lock:
            cached = self._headers.get(record_id)
            if cached is not None and cached[0] == signature:
                self._headers.move_to_end(record_id)
                return dict(cached[1])
        with np.load(path, allow_pickle=False) as data:
            header = json.loads(str(data['metadata']))['header']
        if header.get('schema') != SCHEMA or header.get('id') != record_id:
            raise ValueError('Spatial record metadata differs.')
        if self._signature(path.stat()) == signature:
            with self._header_lock:
                self._headers[record_id] = signature, dict(header)
                self._headers.move_to_end(record_id)
                while len(self._headers) > 512: self._headers.popitem(last=False)
        return dict(header)

    def records(self):
        results = []
        try:
            with os.scandir(self.root) as entries:
                for entry in entries:
                    if not entry.name.endswith('.npz') or not entry.is_file(): continue
                    path = Path(entry.path)
                    try:
                        self._path(path.stem)  # Keep the existing record-ID validation.
                        # Windows DirEntry.stat omits file IDs (st_ino=0), so
                        # use a real stat for replacement-safe cache identity.
                        header = self._header(path)
                        if header['kind'] != 'draft': results.append(header)
                    except (OSError, ValueError, KeyError): continue
        except FileNotFoundError:
            pass
        return sorted(results, key=lambda row: row['created'], reverse=True)

    def load(self, record_id):
        with np.load(self._path(record_id), allow_pickle=False) as data:
            document = json.loads(str(data['metadata']))
            if document['header']['schema'] != SCHEMA or document['header']['id'] != record_id:
                raise ValueError('Spatial record metadata differs.')
            return document['header'], self._unpack(document['payload'], data)

    def rename(self, record_id, title):
        header, payload = self.load(record_id)
        return self.save(header['kind'], title, payload, record_id)

    def delete(self, record_id):
        """Delete only this project's requested snapshot; retain shared grids."""
        path = self._path(record_id)
        root = self.root.resolve(strict=True)
        resolved = path.resolve(strict=True)
        # A redirected result directory or snapshot must never make this action
        # remove a file in a source-data folder or another project.
        if root != self.root or resolved != path or resolved.parent != root or not path.is_file():
            raise ValueError('Saved result is outside the project result folder.')
        header = self._header(path)
        path.unlink()
        with self._header_lock:
            self._headers.pop(record_id, None)
        return dict(header, removed_files=[str(path)], retained_files=[], unregistered_only=False)
