"""Bounded raster reads and original-resolution pixel sampling; no MintPy imports."""
from __future__ import annotations
from dataclasses import dataclass,field
from pathlib import Path
import math
import os
import uuid
import h5py
import numpy as np
import rasterio
from rasterio.transform import Affine
from rasterio.enums import Resampling
from rasterio.windows import Window


def plain(value):
    if isinstance(value, bytes):
        return value.decode('utf-8', 'replace')
    if isinstance(value, np.ndarray):
        return value.tolist()
    if isinstance(value, np.generic):
        return value.item()
    return value


@dataclass
class RasterInfo:
    path: str
    datasets: list[str]
    shapes: dict[str, tuple]
    attrs: dict
    transform: Affine | None
    crs: str | None
    dates: list[str]
    dataset_units: dict = field(default_factory=dict)
    view_mask: np.ndarray | None = field(default=None, repr=False, compare=False)
    mask_label: str = '원본 · 별도 표시 마스크 미적용'
    mask_mode: str = ''
    mask_threshold: float = .3
    network_quality: dict = field(default_factory=dict, repr=False, compare=False)


def inspect(path: str) -> RasterInfo:
    if Path(path).suffix.lower() in ('.tif', '.tiff'):
        with rasterio.open(path) as ds:
            names = [f'Band {i}' for i in range(1, ds.count+1)]
            return RasterInfo(path, names, {n: (ds.height, ds.width) for n in names},
                              {'UNIT': ds.units[0] or 'unknown', 'NoData': ds.nodata,
                               'dtype': ds.dtypes[0]}, ds.transform, str(ds.crs) if ds.crs else None, [])
    with h5py.File(path, 'r') as f:
        shapes = {};units={}
        def collect(name, obj):
            if isinstance(obj, h5py.Dataset) and obj.ndim in (2, 3) and obj.dtype.kind in 'biuf':
                shapes[name] = obj.shape
                units[name]=plain(obj.attrs.get('UNIT',obj.attrs.get('units','')))
        f.visititems(collect)
        if not shapes:
            raise ValueError('No numeric 2D or 3D dataset is available to display.')
        attrs = {k: plain(v) for k, v in f.attrs.items()}
        transform = None
        crs = None
        if all(k in attrs for k in ('X_FIRST', 'Y_FIRST', 'X_STEP', 'Y_STEP')):
            transform = Affine(float(attrs['X_STEP']), 0, float(attrs['X_FIRST']),
                               0, float(attrs['Y_STEP']), float(attrs['Y_FIRST']))
            if attrs.get('EPSG'):
                crs = f"EPSG:{attrs['EPSG']}"
            elif 'deg' in str(attrs.get('X_UNIT', '')).lower():
                crs = 'EPSG:4326'
            elif attrs.get('UTM_ZONE'):
                zone = str(attrs['UTM_ZONE']).strip()
                crs = f"EPSG:{(32600 if zone[-1].upper() == 'N' else 32700) + int(zone[:-1])}"
        dates = [str(plain(v)) for v in f['date'][:]] if 'date' in f and f['date'].ndim == 1 else []
        if 'date' in f and f['date'].ndim==2 and f['date'].shape[1]==2:
            dates=[' – '.join(str(plain(d)) for d in pair) for pair in f['date'][:]]
        known={'velocity':'m/year','velocityStd':'m/year','timeseries':'m','height':'m','dem':'m','demErr':'m',
            'incidenceAngle':'degree','azimuthAngle':'degree','latitude':'degree','longitude':'degree',
            'slantRangeDistance':'m','bperp':'m','unwrapPhase':'radian','wrapPhase':'radian',
            'coherence':'1','temporalCoherence':'1','mask':'1','shadowMask':'1','waterMask':'1',
            'connectComponent':'1','numInvIfgram':'1','azimuthOffset':'pixel','rangeOffset':'pixel'}
        filetype=str(attrs.get('FILE_TYPE',''))
        for name in shapes:
            leaf=name.rsplit('/',1)[-1]
            # MintPy masks can inherit the source phase UNIT (e.g. radian).
            # Dimensionless products follow their dataset contract instead.
            inherited=attrs.get('UNIT') if (leaf==filetype and leaf in ('timeseries','velocity','soilMoisture')) or (filetype=='velocity' and leaf=='velocityStd') else None
            units[name]=units[name] or inherited or known.get(leaf,'unknown')
        order = sorted(shapes, key=lambda n: (n not in ('velocity', 'timeseries', 'height'), n))
        return RasterInfo(path, order, shapes, attrs, transform, crs, dates,units)


def _valid(data, attrs):
    arr = np.asarray(data, dtype=np.float64)
    for key in ('NO_DATA_VALUE', 'NoDataValue', 'NoData', '_FillValue', 'missing_value'):
        try:
            val = float(attrs[key])
            arr[arr == val] = np.nan
        except (KeyError, TypeError, ValueError):
            pass
    arr[~np.isfinite(arr)] = np.nan
    return arr


def hdf_attrs(info, ds):
    attrs = dict(info.attrs)
    # MintPy inherits source zero-NoData metadata into relative displacement products.
    # Zero at a reference date/pixel is a valid measurement, not missing data.
    if str(attrs.get('FILE_TYPE', '')) in ('timeseries', 'velocity'):
        for key in ('NO_DATA_VALUE', 'NoDataValue', 'NoData'):
            try:
                if float(attrs.get(key, 'nan')) == 0:
                    attrs.pop(key, None)
            except (TypeError, ValueError):
                pass
    return {**attrs, **dict(ds.attrs)}


def preview(info: RasterInfo, dataset: str, index=0, limit=1000):
    shape = info.shapes[dataset]
    h, w = shape[-2:]
    sy, sx = max(1, math.ceil(h/limit)), max(1, math.ceil(w/limit))
    if Path(info.path).suffix.lower() in ('.tif', '.tiff'):
        with rasterio.open(info.path) as ds:
            data = ds.read(int(dataset.split()[-1]), out_shape=(math.ceil(h/sy), math.ceil(w/sx)),
                           masked=True, resampling=Resampling.nearest)
            data = data.astype('float64').filled(np.nan)
    else:
        with h5py.File(info.path, 'r') as f:
            ds = f[dataset]
            selection = (index, slice(None, None, sy), slice(None, None, sx)) if len(shape) == 3 else (slice(None, None, sy), slice(None, None, sx))
            data = _valid(ds[selection], hdf_attrs(info, ds))
    return apply_view_mask(info, data, slice(None,None,sy), slice(None,None,sx))


def apply_view_mask(info, data, rows=slice(None), cols=slice(None)):
    """Apply an explicit display mask, preserving actual computed zero values."""
    mask = getattr(info, 'view_mask', None)
    if mask is None:
        return data
    data = np.array(data, dtype=float, copy=True)
    selected = mask[rows, cols]
    if data.shape[-2:] != selected.shape:
        raise ValueError('Display mask and sampled data shapes differ.')
    data[..., ~selected] = np.nan
    return data


def linked_pixel(info, dataset, row, col, index=0):
    value, series = pixel(info, dataset, row, col, index)
    if series is not None:
        return value, series, info, dataset
    from .result_files import final_timeseries
    final = final_timeseries(Path(info.path).parent)
    for path in ([final] if final is not None else []):
        other = inspect(str(path))
        ds = 'timeseries'
        if ds not in other.shapes or len(other.shapes[ds]) != 3:
            continue
        if (other.shapes[ds][-2:] != info.shapes[dataset][-2:]
                or other.transform != info.transform or other.crs != info.crs):
            continue
        other.view_mask = info.view_mask
        other.mask_label = info.mask_label
        other.mask_mode = info.mask_mode
        other.mask_threshold = info.mask_threshold
        other.network_quality = info.network_quality
        _, series = pixel(other, ds, row, col)
        return value, series, other, ds
    return value, None, info, dataset


def pixel(info: RasterInfo, dataset: str, row: int, col: int, index=0):
    h, w = info.shapes[dataset][-2:]
    if not (0 <= row < h and 0 <= col < w):
        raise ValueError('The pixel is outside the image.')
    if Path(info.path).suffix.lower() in ('.tif', '.tiff'):
        with rasterio.open(info.path) as ds:
            data = ds.read(int(dataset.split()[-1]), window=Window(col, row, 1, 1), masked=True)
            value = float(data[0, 0]) if not np.ma.is_masked(data[0, 0]) else float('nan')
        return value, None
    with h5py.File(info.path, 'r') as f:
        ds = f[dataset]
        attrs = hdf_attrs(info, ds)
        series = _valid(ds[:, row, col], attrs) if ds.ndim == 3 else None
        value = float(series[index]) if series is not None else float(_valid(np.array([ds[row, col]]), attrs)[0])
        if info.view_mask is not None and not info.view_mask[row, col]:
            value = float('nan')
            if series is not None:series[:] = np.nan
        return value, series


def export_tiff(info: RasterInfo, dataset: str, index: int, target: str):
    if Path(target).resolve() == Path(info.path).resolve():
        raise ValueError('Cannot overwrite the source file.')
    if info.transform is None or info.crs is None:
        raise ValueError('No map coordinates or CRS are available. Geocode the data before exporting.')
    h, w = info.shapes[dataset][-2:]
    temp = Path(target).with_name(f'.{Path(target).name}.{uuid.uuid4().hex}.tmp')
    try:
        with rasterio.open(temp, 'w', driver='GTiff', width=w, height=h, count=1,
                           dtype='float32', transform=info.transform, crs=info.crs,
                           nodata=np.nan, compress='deflate', tiled=True, BIGTIFF='IF_SAFER') as out:
            if Path(info.path).suffix.lower() in ('.tif', '.tiff'):
                with rasterio.open(info.path) as src:
                    for _, win in out.block_windows(1):
                        data = src.read(int(dataset.split()[-1]), window=win, masked=True).astype('float32').filled(np.nan)
                        out.write(data, 1, window=win)
            else:
                with h5py.File(info.path, 'r') as src:
                    ds = src[dataset]
                    for _, win in out.block_windows(1):
                        rs = slice(int(win.row_off), int(win.row_off+win.height))
                        cs = slice(int(win.col_off), int(win.col_off+win.width))
                        data = ds[index, rs, cs] if ds.ndim == 3 else ds[rs, cs]
                        data = apply_view_mask(info, _valid(data, hdf_attrs(info, ds)), rs, cs)
                        out.write(data.astype('float32'), 1, window=win)
            out.update_tags(SOURCE=Path(info.path).name, DATASET=dataset,
                            UNIT=str(info.attrs.get('UNIT', 'unknown')), SLICE=str(index), QUALITY_MASK=info.mask_label)
        os.replace(temp, target)
    finally:
        temp.unlink(missing_ok=True)
