"""Read-only, bounded-metadata index of locally saved analysis projects.

No project mutation, result cube loading, or source-data crawling happens here.
The Cloud page is a local library, not a remote storage service.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from pathlib import Path
import json
import math
import os
import re
from io import BytesIO
from zipfile import ZipFile, BadZipFile


def default_project_root() -> Path:
    override = os.environ.get('SATELLITE_STUDIO_PROJECT_ROOT', '').strip()
    return Path(override).expanduser().resolve() if override else Path.home() / 'Documents' / 'SatelliteStudioV4' / 'Projects'


@dataclass
class LibraryEntry:
    project_path: Path
    project_name: str
    result_path: Path | None = None
    run_name: str = ''
    module: str = 'InSAR'
    track: str = '미확인'
    status: str = '해석 대기'
    updated: str = ''
    start_date: str = ''
    end_date: str = ''
    date_count: int = 0
    width: int = 0
    height: int = 0
    unit: str = ''
    crs: str = ''
    footprint: tuple = ()  # Actual output raster perimeter in longitude/latitude.
    files: tuple = ()
    note: str = ''
    size_bytes: int = 0
    ready: bool = False
    attrs: dict = field(default_factory=dict, repr=False)
    processing_state: str = ''
    exit_code: int | None = None
    scientific_status: str = ''
    run_note: str = ''
    quality_warning: str = ''
    output_validation: str = ''
    diagnostic_mask: Path | None = None
    kind: str = ''  # Spatial snapshot kind; empty for native InSAR results.
    spatial_record_id: str = ''
    is_project: bool = False
    result_entries: tuple[LibraryEntry, ...] = field(default_factory=tuple, repr=False)

    @property
    def processing_label(self):
        if self.exit_code not in (None, 0) or self.processing_state in ('failed', 'process_failed'):
            return '처리 실패 · 기록'
        return {'process_completed': '처리 완료 · 기록', 'completed': '처리 완료 · 기록',
                'running': '처리 중 · 기록', 'cancelled': '처리 취소 · 기록'}.get(
                    self.processing_state, '처리 상태 미확인')

    @property
    def scientific_label(self):
        # These are saved assessments, not conclusions inferred from file existence.
        return {'airport_quality_failed': '공항 품질 부족 · 기록',
                'internal_reference_relative_los_diagnostic': '상대 LOS 진단 · 기록'}.get(
                    self.scientific_status, '품질 기록 검토 필요' if self.scientific_status else '과학적 품질 미판정')

    @property
    def period(self):
        return f'{self.start_date} → {self.end_date}' if self.start_date else '관측 기간 미확인'

    @property
    def search_text(self):
        own = ' '.join((self.project_name, self.run_name, self.module, self.track,
                         self.status, self.period, self.processing_label, self.scientific_label,
                         self.run_note, self.quality_warning, str(self.result_path or ''))).casefold()
        return ' '.join((own, *(entry.search_text for entry in self.result_entries)))


def _text(value):
    if isinstance(value, bytes):
        return value.decode('utf-8', errors='replace')
    return str(value)


def _date(value):
    value = _text(value)
    return f'{value[:4]}-{value[4:6]}-{value[6:8]}' if re.fullmatch(r'\d{8}', value) else value[:10]


def _inside(path, root):
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except (OSError, ValueError):
        return False


def _reference(root, value):
    if isinstance(value, dict):
        if value.get('scope') == 'external':
            return None  # The fixed-root library does not crawl external inputs.
        value = value.get('path', '')
    if not isinstance(value, str) or not value:
        return None
    path = Path(value)
    path = path if path.is_absolute() else root / path
    return path.resolve() if _inside(path, root) else None


def _crs(attrs):
    raw = attrs.get('CRS') or attrs.get('EPSG')
    if raw:
        return 'EPSG:' + raw if raw.isdigit() else raw
    zone = attrs.get('UTM_ZONE', '')
    match = re.fullmatch(r'(\d{1,2})([NS])', zone.upper())
    if match and 1 <= int(match[1]) <= 60:
        return f'EPSG:{(32600 if match[2] == "N" else 32700) + int(match[1])}'
    if attrs.get('X_UNIT', '').lower().startswith('deg') and attrs.get('Y_UNIT', '').lower().startswith('deg'):
        return 'EPSG:4326'
    return ''


def raster_footprint(attrs, width, height):
    """Densify native cell edges before projection; never use LAT_REF as degrees blindly."""
    crs = _crs(attrs)
    if not crs or width <= 0 or height <= 0:
        return (), crs
    try:
        from pyproj import Transformer
        x, y, dx, dy = (float(attrs[k]) for k in ('X_FIRST', 'Y_FIRST', 'X_STEP', 'Y_STEP'))
        if not all(math.isfinite(v) for v in (x, y, dx, dy)) or dx == 0 or dy == 0:
            return (), crs
        tr = Transformer.from_crs(crs, 4326, always_xy=True)
        corners = ((0, 0), (width, 0), (width, height), (0, height), (0, 0))
        points = []
        for a, b in zip(corners, corners[1:]):
            for i in range(17):
                t = i / 16
                col, row = a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1])
                lon, lat = tr.transform(x + col * dx, y + row * dy)
                if not (math.isfinite(lon) and math.isfinite(lat) and -180 <= lon <= 180 and -85.051129 <= lat <= 85.051129):
                    return (), crs
                points.append((lon, lat))
        return tuple(points), crs
    except (ValueError, KeyError, TypeError, ImportError):
        return (), crs


def inspect_result(entry):
    """Read attributes, shape, and first/last date only (never the displacement cube)."""
    # File changes must not retain dimensions or a footprint from the prior selection.
    entry.ready = False
    entry.date_count = entry.width = entry.height = entry.size_bytes = 0
    entry.start_date = entry.end_date = entry.unit = entry.crs = ''
    entry.footprint = ()
    entry.attrs = {}
    path = entry.result_path
    if path is None or not path.is_file():
        entry.status = '결과 파일 없음'
        entry.note = '선택한 결과 파일이 없습니다.'
        return _apply_run_context(entry)
    if path.suffix.lower() == '.npz':
        return inspect_spatial_result(entry)
    try:
        entry.size_bytes = path.stat().st_size
        import h5py
        with h5py.File(path, 'r') as handle:
            attrs = {str(k): _text(v) for k, v in handle.attrs.items()}
            key = 'timeseries' if 'timeseries' in handle else 'velocity' if 'velocity' in handle else None
            if key is None or not isinstance(handle[key], h5py.Dataset):
                raise ValueError('지원하는 timeseries/velocity 데이터셋이 없습니다.')
            dataset = handle[key]
            if dataset.ndim not in (2, 3) or dataset.dtype.kind not in 'fiu' or min(dataset.shape) < 1:
                raise ValueError('결과 배열의 크기 또는 자료형이 올바르지 않습니다.')
            entry.height, entry.width = dataset.shape[-2:]
            if 'date' in handle and isinstance(handle['date'], h5py.Dataset) and handle['date'].ndim == 1 and handle['date'].shape[0]:
                dates = handle['date']
                entry.date_count = dates.shape[0]
                entry.start_date, entry.end_date = _date(dates[0]), _date(dates[-1])
                if dataset.ndim == 3 and entry.date_count != dataset.shape[0]:
                    raise ValueError('날짜 수와 시계열 길이가 다릅니다.')
            else:
                entry.start_date, entry.end_date = _date(attrs.get('START_DATE', '')), _date(attrs.get('END_DATE', ''))
            entry.attrs = attrs
            entry.unit = attrs.get('UNIT', '')
            direction = attrs.get('ORBIT_DIRECTION', '').upper()
            if direction.startswith('ASC'): entry.track = 'ASC'
            elif direction.startswith('DESC'): entry.track = 'DESC'
            if attrs.get('V3_COMPONENT'):
                entry.track = 'ASC + DESC'
                entry.module = '통합 변위 · ' + attrs['V3_COMPONENT']
            entry.footprint, entry.crs = raster_footprint(attrs, entry.width, entry.height)
            entry.ready = True
            entry.status = '파일 구조 확인'
            entry.note = '파일의 구조·날짜·좌표 메타데이터를 확인했습니다. 처리 완료와 과학적 품질은 별도로 표시합니다.'
            if not entry.footprint:
                entry.note += ' · 좌표 정보 부족으로 범위를 추정하지 않음'
    except (OSError, ValueError, TypeError, KeyError, ImportError) as exc:
        entry.ready = False
        entry.status = '확인 필요'
        entry.note = str(exc)
    return _apply_run_context(entry)


_SPATIAL_KINDS = {'regions': 'Regions', 'skater': 'SKATER', 'plates': 'Plate placement',
                  'moran': 'Moran / spatial statistics'}
_MAX_NPZ_METADATA = 2 * 1024 * 1024


def _npz_metadata(path):
    """Read only the bounded metadata member, never an analysis-array member."""
    import numpy as np
    with ZipFile(path) as archive:
        member = archive.getinfo('metadata.npy')
        if member.file_size > _MAX_NPZ_METADATA:
            raise ValueError('Spatial metadata exceeds the 2 MiB library limit.')
        data = archive.read(member)
    metadata = np.load(BytesIO(data), allow_pickle=False)
    if metadata.shape != () or metadata.dtype.kind not in ('U', 'S'):
        raise ValueError('Invalid spatial metadata array.')
    document = json.loads(_text(metadata.item()))
    if not isinstance(document, dict): raise ValueError('Invalid spatial metadata document.')
    return document


def _npz_array_shape(path, reference):
    """Inspect the .npy header inside a ZIP member without reading its values."""
    import numpy as np
    key = reference.get('__array__') if isinstance(reference, dict) else None
    if not isinstance(key, str) or not re.fullmatch(r'a\d+', key):
        raise ValueError('Invalid spatial array reference.')
    with ZipFile(path) as archive, archive.open(key + '.npy') as stream:
        version = np.lib.format.read_magic(stream)
        if version == (1, 0): shape, _, dtype = np.lib.format.read_array_header_1_0(stream, max_header_size=4096)
        elif version == (2, 0): shape, _, dtype = np.lib.format.read_array_header_2_0(stream, max_header_size=4096)
        else: raise ValueError('Unsupported spatial array header version.')
    if dtype.hasobject or dtype.kind not in 'fibu' or len(shape) not in (2, 3) or min(shape) < 1:
        raise ValueError('Invalid spatial array dimensions or dtype.')
    return shape


def _spatial_geometry(entry, payload, grid_cache):
    """Return geometry and dates from metadata plus array headers only."""
    path = entry.result_path
    grid_ref = payload.get('grid')
    if isinstance(grid_ref, dict) and '__grid__' in grid_ref:
        key = grid_ref['__grid__']
        if not isinstance(key, str) or not re.fullmatch('[0-9a-f]{64}', key):
            raise ValueError('Invalid spatial grid reference.')
        grid_path = path.parent / 'grids' / (key + '.npz')
        if grid_path.is_symlink() or not _inside(grid_path, entry.project_path.parent):
            raise ValueError('Spatial grid is outside this project.')
        cache_key = str(grid_path)
        if cache_key not in grid_cache:
            spec = _npz_metadata(grid_path)
            shape = _npz_array_shape(grid_path, spec.get('values'))
            if len(shape) != 3: raise ValueError('Spatial source cube must have date, row, column axes.')
            if _npz_array_shape(grid_path, spec.get('valid_mask')) != shape[-2:]:
                raise ValueError('Spatial source mask dimensions differ.')
            grid_cache[cache_key] = spec, shape
        spec, shape = grid_cache[cache_key]
        dates = spec.get('dates', [])
        if not isinstance(dates, list) or len(dates) != shape[0]: raise ValueError('Spatial source dates differ from cube shape.')
        source = spec.get('source', {})
        component = source.get('component', '') if isinstance(source, dict) else ''
        direction = source.get('orbit_direction', source.get('ORBIT_DIRECTION', '')) if isinstance(source, dict) else ''
        entry.track = 'ASC + DESC' if component in ('up', 'east') else 'ASC' if str(direction).upper().startswith('ASC') else 'DESC' if str(direction).upper().startswith('DESC') else str(component or '미확인')
        return shape[-2:], spec.get('transform'), spec.get('crs', ''), spec.get('unit', ''), dates
    if entry.kind == 'moran':
        layer = payload.get('layer', {})
        if not isinstance(layer, dict): raise ValueError('Moran layer metadata is missing.')
        spec = layer.get('grid', {})
        if not isinstance(spec, dict): raise ValueError('Moran grid metadata is missing.')
        shape = _npz_array_shape(path, layer.get('values'))
        if len(shape) != 2 or tuple(spec.get('shape', ())) != shape:
            raise ValueError('Moran grid dimensions differ.')
        if _npz_array_shape(path, layer.get('valid')) != shape:
            raise ValueError('Moran valid-mask dimensions differ.')
        transform = spec.get('transform')
        if isinstance(transform, (list, tuple)) and len(transform) == 4:
            x, y, dx, dy = transform; transform = (dx, 0, x, 0, dy, y)
        report = layer.get('report') or {}
        if not isinstance(report, dict): raise ValueError('Moran report metadata is invalid.')
        dates = [report['date']] if report.get('date') else report.get('temporal_support', {}).get('dates', [])
        return shape, transform, spec.get('crs', ''), layer.get('unit', ''), dates
    raise ValueError('Saved spatial result has no source-grid metadata.')


def inspect_spatial_result(entry, document=None, grid_cache=None):
    """Validate a saved spatial header and show its native-grid footprint."""
    entry.ready = False; entry.footprint = (); entry.attrs = {}
    entry.date_count = entry.width = entry.height = entry.size_bytes = 0
    entry.start_date = entry.end_date = entry.unit = entry.crs = ''
    try:
        path = entry.result_path
        if path is None or path.is_symlink() or path.parent.is_symlink() or not _inside(path, entry.project_path.parent) or path.parent.resolve() != (entry.project_path.parent / 'spatial_v4').resolve():
            raise ValueError('Spatial result must be inside this project’s spatial_v4 folder.')
        document = document if document is not None else _npz_metadata(path)
        header, payload = document['header'], document['payload']
        if not isinstance(header, dict) or not isinstance(payload, dict): raise ValueError('Invalid saved spatial metadata document.')
        if header.get('schema') != 'SatelliteStudioV4.spatial/1' or header.get('id') != path.stem or header.get('kind') not in _SPATIAL_KINDS:
            raise ValueError('Invalid saved spatial result header.')
        entry.kind = header['kind']; entry.spatial_record_id = header['id']
        entry.module = _SPATIAL_KINDS[entry.kind]; entry.run_name = str(header.get('title', path.stem))
        entry.updated = str(header.get('updated') or header.get('created', ''))
        entry.size_bytes = path.stat().st_size; entry.files = (str(path),)
        shape, transform, crs, unit, dates = _spatial_geometry(entry, payload, grid_cache if grid_cache is not None else {})
        entry.height, entry.width = shape; entry.unit = str(unit); entry.crs = str(crs or '')
        entry.date_count = len(dates)
        if dates: entry.start_date, entry.end_date = _date(dates[0]), _date(dates[-1])
        if transform and crs:
            from affine import Affine
            from .earth_link import footprint_from_raster
            try:
                points = footprint_from_raster(Affine(*transform), crs, entry.width, entry.height)
                if all(abs(lat) <= 85.051129 for _, lat in points): entry.footprint = points
            except (ValueError, TypeError): pass
        entry.processing_state = 'completed'; entry.ready = True; entry.status = '파일 구조 확인'
        entry.note = '저장된 공간분석 메타데이터 확인 · 결과보기에서 이 기록을 선택하고 이어서 작업할 수 있습니다. 배열 내용·과학적 정확성을 새로 검증한 것은 아닙니다.'
        if not entry.footprint: entry.note += ' · 좌표 정보 부족으로 범위를 추정하지 않음'
        entry.attrs = {'SPATIAL_KIND': entry.kind, 'SPATIAL_RECORD_ID': entry.spatial_record_id}
    except (OSError, ValueError, TypeError, KeyError, ImportError, BadZipFile) as exc:
        entry.ready = False; entry.status = '확인 필요'; entry.note = str(exc)
    return entry


def _spatial_entries(project_path, project_name):
    root = project_path.parent / 'spatial_v4'
    if not root.is_dir() or root.is_symlink(): return []
    entries = []; grid_cache = {}
    for path in root.glob('*.npz'):
        if path.name.startswith('draft_') or path.is_symlink(): continue
        entry = LibraryEntry(project_path, project_name, path, path.stem, module='Spatial analysis', files=(str(path),))
        try:
            document = _npz_metadata(path)
            if document.get('header', {}).get('kind') == 'draft': continue
            if document.get('header', {}).get('kind') not in _SPATIAL_KINDS: continue
            inspect_spatial_result(entry, document, grid_cache)
        except (OSError, ValueError, TypeError, KeyError, BadZipFile) as exc:
            entry.status = '확인 필요'; entry.note = str(exc)
        entries.append(entry)
    return entries


def _apply_run_context(entry):
    """Preserve the project's verbatim assessment when switching output files."""
    lines = [entry.note]
    if entry.processing_state in ('failed', 'process_failed', 'cancelled', 'running') or entry.exit_code not in (None, 0):
        if entry.ready:
            entry.status = '부분 결과 · 실행 상태 확인'
        lines.append('이 실행은 정상 완료 기록이 아닙니다.')
    if entry.run_note:
        lines.append('실행 설명: ' + entry.run_note)
    if entry.quality_warning and entry.quality_warning != entry.run_note:
        lines.append('품질 주의 기록: ' + entry.quality_warning)
    if entry.scientific_status:
        lines.append('과학적 상태 원문: ' + entry.scientific_status)
    if entry.output_validation:
        lines.append('출력 검수 기록: ' + entry.output_validation)
    entry.note = '\n'.join(lines)
    return entry


def _saved_text(value):
    return value.strip() if isinstance(value, str) else ''


_PREFERRED = ('timeseries_demErr.h5', 'timeseries_tropHgt_demErr.h5',
              'timeseries_ERA5_demErr.h5', 'timeseries.h5', 'timeseries_up.h5',
              'timeseries_east.h5', 'velocity.h5')


def _result_name(name):
    return name == 'velocity.h5' or (name.startswith('timeseries') and name.endswith('.h5') and 'residual' not in name.lower())


def _project_entries(project_path, data=None):
    root = project_path.parent.resolve()
    try:
        if data is None: data = json.loads(project_path.read_text(encoding='utf-8-sig'))
        if not isinstance(data, dict): raise ValueError('프로젝트 메타데이터 형식 오류')
    except (OSError, ValueError) as exc:
        return [LibraryEntry(project_path, root.name, status='프로젝트 확인 필요', note=str(exc))]
    name = str(data.get('name') or root.name)
    module = str(data.get('module') or 'insar').upper()
    by_folder = {}
    run_data = {}
    runs = data.get('runs') if isinstance(data.get('runs'), list) else []
    results = data.get('results') if isinstance(data.get('results'), list) else []
    primary_paths = set()
    workspace = data.get('workspace_state') if isinstance(data.get('workspace_state'), dict) else {}
    workspace_primary = _reference(root, workspace.get('result_file'))
    if workspace_primary and _result_name(workspace_primary.name): primary_paths.add(workspace_primary)
    v3 = data.get('v3') if isinstance(data.get('v3'), dict) else {}
    tracks = v3.get('tracks') if isinstance(v3.get('tracks'), dict) else {}
    for track in tracks.values():
        links = track.get('linked_files', {}) if isinstance(track, dict) else {}
        path = _reference(root, links.get('series')) if isinstance(links, dict) else None
        if path and _result_name(path.name): primary_paths.add(path)
    for primary in primary_paths:
        by_folder.setdefault(primary.parent, set()).add(primary)
    for run in runs:
        if not isinstance(run, dict): continue
        folder = _reference(root, run.get('working_directory'))
        if folder:
            run_data[folder] = run
            by_folder.setdefault(folder, set())
    for item in results:
        if not isinstance(item, dict): continue
        path = _reference(root, item.get('location'))
        if path and _result_name(path.name):
            by_folder.setdefault(path.parent, set()).add(path)
    # Look only in output roots, never in downloads / inputs_source / original SAR data.
    for relative in ('analysis', 'multi_geometry', 'results'):
        base = root / relative
        if not base.is_dir() or base.is_symlink(): continue
        for directory, children, files in os.walk(base, followlinks=False):
            current = Path(directory)
            children[:] = [n for n in children if n not in ('inputs_source', 'inputs', 'cache', '.satellite-studio')
                           and not (current / n).is_symlink()]
            for filename in files:
                if _result_name(filename):
                    by_folder.setdefault(current.resolve(), set()).add(current / filename)
    entries = []
    for folder, paths in by_folder.items():
        if not _inside(folder, root): continue
        for filename in _PREFERRED:
            candidate = folder / filename
            if candidate.is_file(): paths.add(candidate)
        if not paths:
            continue
        # An explicit last-viewed file outranks a track's linked default in
        # the same run (for example velocity versus its timeseries source).
        ordered = sorted(paths, key=lambda p: (-2 if p == workspace_primary else -1 if p in primary_paths else _PREFERRED.index(p.name) if p.name in _PREFERRED else 2, p.name))
        run = run_data.get(folder, {})
        parts = {p.upper() for p in folder.parts}
        track = 'ASC' if 'ASC' in parts else 'DESC' if 'DESC' in parts else '미확인'
        mask = _reference(root, run.get('diagnostic_mask'))
        entry = LibraryEntry(project_path, name, ordered[0], _saved_text(run.get('name')) or folder.name, module, track,
                             updated=str(run.get('finished') or run.get('started') or data.get('updated', '')),
                             files=tuple(str(p) for p in ordered),
                             processing_state=_saved_text(run.get('state')),
                             exit_code=run.get('exit_code') if type(run.get('exit_code')) is int else None,
                             scientific_status=_saved_text(run.get('scientific_status')),
                             run_note=_saved_text(run.get('note')),
                             quality_warning=_saved_text(run.get('quality_warning')),
                             output_validation=_saved_text(run.get('output_validation')),
                             diagnostic_mask=mask if mask and mask.is_file() else None)
        inspect_result(entry)
        entries.append(entry)
    entries.extend(_spatial_entries(project_path, name))
    if not entries:
        state = str(runs[-1].get('state', '')) if runs and isinstance(runs[-1], dict) else ''
        entries.append(LibraryEntry(project_path, name, module=module,
                                   status='결과 생성 전' if state else '해석 대기',
                                   updated=str(data.get('updated', '')),
                                   note='해석이 완료되고 결과 파일이 저장되면 자동으로 표시됩니다.'))
    return entries


def _project_entry(project_path):
    """One project row with all result choices retained as child metadata."""
    try:
        data = json.loads(project_path.read_text(encoding='utf-8-sig'))
        if not isinstance(data, dict): raise ValueError('프로젝트 메타데이터 형식 오류')
    except (OSError, ValueError) as exc:
        return LibraryEntry(project_path, project_path.parent.name, status='프로젝트 확인 필요',
                            note=str(exc), is_project=True)
    entries = _project_entries(project_path, data)
    results = sorted((entry for entry in entries if entry.result_path is not None),
                     key=lambda entry: (entry.updated, entry.run_name, str(entry.result_path)), reverse=True)
    if not results:
        return replace(entries[0], is_project=True)
    root = project_path.parent
    preferred = []
    record_id = data.get('v4_last_spatial_record')
    if isinstance(record_id, str) and re.fullmatch('[a-z0-9_-]{1,64}', record_id):
        preferred.append(root / 'spatial_v4' / (record_id + '.npz'))
    # Older manifests may lack the pointer while still having the normal
    # recovery checkpoint that project startup restores.
    preferred.append(root / 'spatial_v4' / 'workspace.npz')
    workspace = data.get('workspace_state')
    if isinstance(workspace, dict):
        path = _reference(root, workspace.get('result_file'))
        if path is not None: preferred.append(path)
    representative = next((entry for path in preferred for entry in results
                           if entry.ready and entry.result_path == path), None)
    if representative is None:
        representative = next((entry for entry in results if entry.ready and not entry.kind), None)
    if representative is None:
        representative = next((entry for entry in results if entry.ready), results[0])
    # The selected preview comes first, followed by every other saved result.
    # These are choices inside the project, never additional Cloud rows.
    ordered = [representative, *(entry for entry in results if entry is not representative)]
    files = tuple(dict.fromkeys(filename for entry in ordered for filename in entry.files))
    return replace(representative, is_project=True, result_entries=tuple(ordered), files=files,
                   run_name='', kind='', spatial_record_id='',
                   updated=str(data.get('updated') or max((entry.updated for entry in results), default='')),
                   attrs=dict(representative.attrs))


def scan_library(root=None):
    """Return exactly one row per project, with metadata-only result choices."""
    root = Path(root) if root is not None else default_project_root()
    if not root.is_dir(): return []
    manifests = [root / 'project.json'] if (root / 'project.json').is_file() else []
    # New projects are immediate children of the fixed root. Nested result folders
    # are handled inside each project rather than scanning enormous source trees.
    for child in root.iterdir():
        if child.name.startswith('.importing-'): continue
        if child.is_dir() and not child.is_symlink() and (child / 'project.json').is_file():
            manifests.append(child / 'project.json')
    entries = []
    for manifest in manifests:
        entries.append(_project_entry(manifest.resolve()))
    # Autosaving changes timestamps, not the position of a project in Cloud.
    return sorted(entries, key=lambda entry: (entry.project_name.casefold(), str(entry.project_path).casefold()))
