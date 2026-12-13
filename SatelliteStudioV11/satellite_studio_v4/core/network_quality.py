"""Read-only checks of the effective MintPy observation graph, per pixel.

Use the engine's observation count as a cross-check.  Missing stack evidence
must not be confused with either a proven gap or a physical zero displacement.
"""
from pathlib import Path

import h5py
import numpy as np

from . import raster


def summary(record, lang='ko'):
    if not record:
        return ''
    if record.get('unavailable'):
        return {'ko':'역산 수 파일 없음 · 날짜 연결 미확인',
                'ja':'逆解析の観測数なし · 日付の接続未確認',
                'en':'No inversion counts · date connectivity unknown'}.get(lang, 'No inversion counts')
    msg = {
        'ko':'미역산 {missing:,}칸·날짜망 분리 {disconnected:,}칸 제외 · 연결 미확인 {unknown:,}칸',
        'ja':'未計算 {missing:,}・日付網分断 {disconnected:,} セルを除外 · 接続未確認 {unknown:,} セル',
        'en':'Excluded {missing:,} uninverted and {disconnected:,} disconnected cells · {unknown:,} unverified',
    }
    return msg.get(lang,msg['ko']).format(**record)


def connected_patterns(good, edges, n_dates):
    """Connectedness for unique edge masks. Union-find uses bounded batches."""
    if not good.shape[1]:
        return np.empty(0, bool)
    patterns, inverse = np.unique(np.packbits(good.T, axis=1), axis=0, return_inverse=True)
    result = np.empty(len(patterns), bool)
    batch = max(1, min(8192, 1_000_000 // max(n_dates, len(edges))))
    for start in range(0, len(patterns), batch):
        use = np.unpackbits(patterns[start:start+batch],axis=1,count=len(edges)).astype(bool)
        parent = np.broadcast_to(np.arange(n_dates,dtype=np.int32), (len(use),n_dates)).copy()
        components = np.full(len(use), n_dates, dtype=np.int32)
        for k, (a,b) in enumerate(edges):
            rows = np.flatnonzero(use[:,k] & (components > 1))
            if not len(rows):
                continue
            left = parent[rows,a]
            right = parent[rows,b]
            while True:
                x,y = parent[rows,left],parent[rows,right]
                if np.array_equal(x,left) and np.array_equal(y,right):
                    break
                left,right=x,y
            root = np.minimum(left,right)
            parent[rows,np.maximum(left,right)] = root
            parent[rows,a] = parent[rows,b] = root
            components[rows] -= left != right
        result[start:start+len(use)] = components == 1
    return result[inverse.ravel()]


def _same_grid(info, other, key, shape):
    return (other.shapes[key][-2:] == shape and other.transform == info.transform
            and other.crs == info.crs and all(
                str(info.attrs[k]) == str(other.attrs[k]) for k in ('REF_Y','REF_X')
                if k in info.attrs and k in other.attrs))


def _connections(info, filename, counts, candidates, excluded, checked, point=None):
    attrs = info.attrs
    obs = str(attrs.get('mintpy.networkInversion.obsDatasetName','unwrapPhase'))
    quality = str(attrs.get('mintpy.networkInversion.maskDataset','no'))
    if quality.lower() in ('0','false','no','none',''):
        quality = ''
    if quality not in ('','coherence','connectComponent') or not obs.startswith('unwrapPhase'):
        return
    stack = raster.inspect(str(filename))
    if obs not in stack.shapes or not _same_grid(info,stack,obs,counts.shape):
        return
    if not all(k in attrs for k in ('REF_Y','REF_X')):
        return
    ry,rx = int(attrs['REF_Y']),int(attrs['REF_X'])
    h,w = counts.shape
    if not (0<=ry<h and 0<=rx<w):
        return
    with h5py.File(filename,'r') as f:
        if not {'date','dropIfgram'}.issubset(f) or (quality and quality not in f):
            return
        phase=f[obs]
        keep=np.asarray(f['dropIfgram'][:],bool)
        if phase.ndim!=3 or keep.shape!=(len(phase),) or f['date'].shape!=(len(phase),2):
            return
        if quality and f[quality].shape!=phase.shape:
            return
        pairs=f['date'][:][keep].astype('U')
        dates,ids=np.unique(pairs,return_inverse=True)
        if len(dates)<2 or (info.dates and not np.array_equal(dates,info.dates)):
            return
        edges=ids.reshape(-1,2)
        ref=phase[:,ry,rx][keep,None,None]
        if not np.isfinite(ref).all():
            return
        # A spatial reference is zero by definition, not a disconnected series.
        checked[ry,rx] = candidates[ry,rx]
        threshold=float(attrs.get('mintpy.networkInversion.maskThreshold',0.4)) if quality=='coherence' else 0.
        # Keep memory bounded even when many original pairs have been dropped.
        step=max(1, 4_000_000//max(1,w*len(phase)))
        rows = range(0,h,step)
        if point is not None:
            rows = (point[0],)
            step = 1
        for r in rows:
            sl=slice(r,min(h,r+step))
            test=candidates[sl] & ~checked[sl]
            if not test.any():
                continue
            # MintPy 1.6.4 skips original zero and also zero AFTER referencing.
            # Do not change the engine or overwrite any original observation.
            raw=phase[:,sl,:][keep]
            valid=np.isfinite(raw) & (raw!=0) & (raw!=ref)
            if quality:
                q=f[quality][:,sl,:][keep]
                q[np.isnan(q)]=0
                valid &= (q!=0) if quality=='connectComponent' else (q>=threshold)
            test &= valid.sum(axis=0)==counts[sl]
            if not test.any():
                continue
            excluded[sl][test]=~connected_patterns(valid[:,test],edges,len(dates))
            checked[sl][test]=True


def inversion_support(info, *, _point=None):
    """Return the analysis mask and auditable counts, or no mask for external data."""
    if str(info.attrs.get('V3_COMPONENT','los')).lower() not in ('los','line_of_sight'):
        return None, {}
    key = next((k for k in ('timeseries','velocity') if k in info.shapes),None)
    if not key:
        return None, {}
    folder=Path(info.path).parent
    filename=folder/'numInvIfgram.h5'
    if not filename.is_file():
        return None, {'unavailable':True}
    other=raster.inspect(str(filename))
    dataset=next((k for k in ('mask','numInvIfgram') if k in other.shapes),None)
    if dataset is None or len(other.shapes[dataset])!=2 or not _same_grid(info,other,dataset,info.shapes[key][-2:]):
        raise ValueError('numInvIfgram.h5: 결과와 마스크의 격자·좌표가 일치하지 않습니다.')
    with h5py.File(filename,'r') as f:
        counts=f[dataset][:]
    missing=~np.isfinite(counts) | (counts<=0)
    candidates=~missing
    if _point is not None:
        # A single transfer to the field-data comparison panel needs one row.
        # Restrict the candidate set so other cells are never marked checked.
        usable = candidates[_point]
        candidates = np.zeros_like(candidates)
        candidates[_point] = usable
    excluded=np.zeros_like(missing)
    checked=np.zeros_like(missing)
    stack=folder/'inputs'/'ifgramStack.h5'
    if stack.is_file():
        _connections(info,stack,counts,candidates,excluded,checked,_point)
    if info.dates and key=='timeseries':
        # A connected graph on N dates needs at least N-1 edges even if the
        # original interferograms have been archived elsewhere.
        excluded |= candidates & (counts < len(info.dates)-1)
    report=dict(missing=int(missing.sum()),disconnected=int(excluded.sum()),
                unknown=int((candidates & ~checked & ~excluded).sum()))
    return candidates & ~excluded, report


def point_supported(info, row, col):
    """Check a transfer from the raw viewer without changing the displayed values."""
    if info.view_mask is not None and not info.view_mask[row,col]:
        return False
    if info.network_quality:
        return True
    mask, _ = inversion_support(info, _point=(row,col))
    return mask is None or bool(mask[row,col])
