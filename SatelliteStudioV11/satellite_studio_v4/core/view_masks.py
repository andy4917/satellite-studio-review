"""Explicit, read-only display masks from companions in the same MintPy run."""
from dataclasses import replace
from pathlib import Path
import numpy as np
from . import raster
from . import network_quality


def settings(folder):
    values = {}
    for name in ('smallbaselineApp.cfg', 'nisar.cfg', 'studio.cfg'):
        path = Path(folder)/name
        if path.is_file():
            for line in path.read_text(encoding='utf-8-sig').splitlines():
                line = line.split('#', 1)[0].strip()
                if '=' in line:
                    key, value = line.split('=', 1)
                    values[key.strip()] = value.strip()
    return values


def temporal_label(folder):
    value = settings(folder).get('mintpy.networkInversion.minTempCoh', 'auto')
    # Do not infer the binary mask contents from a template that may be edited.
    suffix = f'설정 {value}' if value not in ('auto', '') else '저장된 기준'
    return f'시간 마스크 · maskTempCoh ({suffix})'


def available(path):
    path = Path(path)
    if path.suffix.lower() not in ('.h5', '.he5', '.hdf5'):
        return []
    if not (path.stem.startswith('timeseries') or path.stem == 'velocity'):
        return []
    modes = []
    if (path.parent/'maskTempCoh.h5').is_file():
        modes.append(('temporal', temporal_label(path.parent)))
    if (path.parent/'avgSpatialCoh.h5').is_file():
        modes.append(('spatial', '평균 공간 코히런스 표시 마스크 (추가)'))
        if modes[0][0] == 'temporal':
            modes.append(('combined', '시간 + 평균 공간 표시 마스크 (추가)'))
    return modes


def _companion(info, filename, preferred):
    path = Path(info.path).parent/filename
    other = raster.inspect(str(path))
    ds = preferred if preferred in other.datasets else other.datasets[0]
    shape = next(iter(info.shapes.values()))[-2:]
    if (other.shapes[ds] != shape or other.transform != info.transform
            or other.crs != info.crs):
        raise ValueError(f'{filename}: 결과와 마스크의 격자·좌표가 일치하지 않습니다.')
    import h5py
    with h5py.File(path, 'r') as f:
        return np.asarray(f[ds][:])


def attach(info, mode, spatial_threshold=0.0):
    if mode not in ('temporal', 'spatial', 'combined'):
        raise ValueError('알 수 없는 표시 마스크입니다.')
    if not np.isfinite(spatial_threshold) or not 0 <= spatial_threshold <= 1:
        raise ValueError('표시 공간 코히런스 기준은 0~1이어야 합니다.')
    shape = next(iter(info.shapes.values()))[-2:]
    if any(s[-2:] != shape for s in info.shapes.values()):
        raise ValueError('서로 다른 격자의 데이터셋에 같은 마스크를 적용할 수 없습니다.')
    mask = np.ones(shape, dtype=bool)
    labels = []
    if mode in ('temporal', 'combined'):
        a = _companion(info, 'maskTempCoh.h5', 'mask')
        mask &= np.isfinite(a) & (a != 0)
        labels.append(temporal_label(Path(info.path).parent))
    if mode in ('spatial', 'combined'):
        a = _companion(info, 'avgSpatialCoh.h5', 'coherence')
        mask &= np.isfinite(a) & (a >= spatial_threshold)
        labels.append(f'평균 공간 코히런스 표시 마스크 ≥ {spatial_threshold:g} (추가)')
    mask.setflags(write=False)
    return for_analysis(replace(info, view_mask=mask, mask_label=' · '.join(labels),
                                mask_mode=mode, mask_threshold=float(spatial_threshold), network_quality={}))


def for_analysis(info):
    """Always intersect reliability checks for new analyses. Raw viewing stays available."""
    if info.network_quality:
        return info
    mask, report = network_quality.inversion_support(info)
    if not report:
        return info
    if mask is None:
        mask=info.view_mask
    else:
        if info.view_mask is not None:
            mask &= info.view_mask
        mask.setflags(write=False)
    return replace(info,view_mask=mask, network_quality=report,
                   mask_label=info.mask_label+' · '+network_quality.summary(report))


def export_mask_snapshot(info, folder=None):
    """Persist only the selected mask for an explicit transfer to spatial analysis."""
    if info.view_mask is None:return None
    import os, hashlib, json, uuid, h5py
    if folder is None:
        folder=Path(os.environ.get('LOCALAPPDATA',Path.home()/'AppData/Local'))/'SatelliteStudioV11'/'view-masks'
    folder=Path(folder);folder.mkdir(parents=True,exist_ok=True)
    attrs={k:v for k,v in info.attrs.items() if k in ('X_FIRST','Y_FIRST','X_STEP','Y_STEP','X_UNIT','Y_UNIT','EPSG','UTM_ZONE','LENGTH','WIDTH')}
    attrs.update(FILE_TYPE='mask',UNIT='1',SOURCE=str(info.path),QUALITY_MASK=info.mask_label)
    digest=hashlib.sha256(info.view_mask.tobytes()+json.dumps(attrs,sort_keys=True,default=str).encode()).hexdigest()[:24]
    target=folder/f'view_mask_{digest}.h5';temporary=folder/f'.{digest}.{uuid.uuid4().hex}.tmp'
    try:
        with h5py.File(temporary,'w') as f:
            f.create_dataset('mask',data=info.view_mask,compression='gzip');f.attrs.update(attrs)
        os.replace(temporary,target)
    finally:temporary.unlink(missing_ok=True)
    return target
