"""Explicit raster input contracts, pixel alignment and shared validity masks."""
from __future__ import annotations
from dataclasses import dataclass
from pathlib import Path
from datetime import datetime
import hashlib
import numpy as np
import h5py
from rasterio.crs import CRS

MAX_PIXELS = 2_000_000  # Resource limit, not a scientific acceptance threshold.
MAX_CUBE_BYTES = 512 * 1024**2

def scalar(v):
    if isinstance(v, bytes): return v.decode('utf-8')
    if isinstance(v, np.ndarray): return [scalar(x) for x in v.tolist()]
    if isinstance(v, np.generic): return v.item()
    return v

def fingerprint(path):
    path = Path(path)
    before = path.stat()
    digest = hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda: f.read(1024**2), b''): digest.update(block)
    after = path.stat()
    if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
        raise ValueError('Input changed while being read. Run Data Check again.')
    return dict(path=str(path.resolve()), size=after.st_size, modified_ns=after.st_mtime_ns, sha256=digest.hexdigest())

def unchanged(records):
    for record in records:
        if fingerprint(record['path'])['sha256'] != record['sha256']:
            raise ValueError('Input changed since Data Check: '+record['path'])

def dates_from(values):
    dates = [str(scalar(v)) for v in values]
    try: days = np.array([datetime.strptime(v, '%Y%m%d').date().toordinal() for v in dates], dtype=np.int64)
    except ValueError as exc: raise ValueError('Dates must be real YYYYMMDD acquisition dates.') from exc
    if len(days) == 0 or np.any(np.diff(days) <= 0):
        raise ValueError('Acquisition dates must be unique and strictly increasing.')
    return dates, days

def inspect(path):
    path = Path(path).resolve()
    if path.suffix.lower() not in ('.h5', '.hdf5', '.he5'):
        raise ValueError('Spatial input currently requires a MintPy HDF5 result.')
    with h5py.File(path, 'r') as f:
        attrs = {str(k): scalar(v) for k, v in f.attrs.items()}
        datasets = []
        def visit(name, obj):
            if isinstance(obj, h5py.Dataset) and obj.ndim in (2, 3) and obj.dtype.kind in 'biuf':
                datasets.append(dict(name=name, shape=list(obj.shape), dtype=str(obj.dtype), attrs={str(k):scalar(v) for k,v in obj.attrs.items()}))
        f.visititems(visit)
        dates, days = dates_from(f['date'][:]) if 'date' in f else ([], [])
    if not datasets: raise ValueError('No numeric 2D raster or dated 3D raster found.')
    return dict(path=str(path), attrs=attrs, datasets=datasets, dates=dates)

def geometry(attrs, shape):
    grid = dict(shape=list(shape), crs=None, transform=None, metric=False, coordinate_unit='pixel')
    for key, actual in [('LENGTH', shape[0]), ('WIDTH', shape[1])]:
        if key in attrs and int(attrs[key]) != actual: raise ValueError(key+' metadata disagrees with the dataset shape.')
    keys = ('X_FIRST','Y_FIRST','X_STEP','Y_STEP')
    if all(k in attrs for k in keys):
        transform = [float(attrs[k]) for k in keys]
        if not np.all(np.isfinite(transform)) or transform[2] == 0 or transform[3] == 0:
            raise ValueError('Invalid grid transform.')
        grid['transform'] = transform
    if attrs.get('EPSG'):
        try: crs = CRS.from_user_input('EPSG:'+str(attrs['EPSG']).removeprefix('EPSG:'))
        except Exception as exc: raise ValueError('Invalid EPSG metadata.') from exc
        grid['crs'] = crs.to_string()
        if crs.is_projected and grid['transform']:
            name, factor = crs.linear_units_factor
            declared = [str(attrs.get(k,'')).lower() for k in ('X_UNIT','Y_UNIT')]
            meter_names = ('m','meter','meters','metre','metres')
            if factor == 1 and all(v in meter_names for v in declared):
                grid.update(metric=True, coordinate_unit='m')
            elif any(v in meter_names for v in declared) and factor != 1:
                raise ValueError('CRS and declared coordinate units conflict.')
        elif crs.is_geographic:
            grid['coordinate_unit'] = 'degrees'
    return grid

def aligned(a, b):
    if a['shape'] != b['shape'] or not a['transform'] or not a['crs'] or not b['transform'] or not b['crs']:
        raise ValueError('Mask/secondary raster needs the same shape, explicit CRS and grid transform. No implicit resampling.')
    if CRS.from_user_input(a['crs']) != CRS.from_user_input(b['crs']) or not np.allclose(a['transform'], b['transform'], rtol=0, atol=1e-9):
        raise ValueError('Mask/secondary raster is not aligned to the input grid.')

def no_data_values(attrs):
    values = []
    for key in ('_FillValue','NO_DATA_VALUE','NoDataValue','missing_value'):
        if key in attrs:
            try: value = float(attrs[key])
            except (ValueError,TypeError): raise ValueError('Non-numeric NoData metadata: '+key)
            if value not in values: values.append(value)
    return values


def aligned_source(grid, other, role, source, auxiliary):
    try:
        aligned(grid,other)
    except ValueError as exc:
        raise ValueError(
            f'{role} does not match the result grid.\n'
            f'Result: {Path(source).resolve()}\nGrid: {grid}\n'
            f'{role}: {Path(auxiliary).resolve()}\nGrid: {other}\n'
            'Choose a matching file from this analysis result folder, or explicitly prepare an aligned input. '
            'The selected mask/quality filter has not been removed or resampled.\n'+str(exc)) from exc

def finite_mask(values, nodata, keep_zero=False):
    good = np.isfinite(values)
    for value in nodata:
        if np.isfinite(value) and not (keep_zero and value == 0): good &= values != value
    return good

def read_array(path, dataset, epoch=None, cube=False):
    meta = inspect(path)
    item = next((d for d in meta['datasets'] if d['name'] == dataset), None)
    if item is None: raise ValueError('Select an existing numeric dataset.')
    shape = item['shape']
    if np.prod(shape[-2:]) > MAX_PIXELS: raise ValueError('Raster exceeds the 2,000,000-pixel memory limit. Use an explicitly prepared subset; no automatic sampling.')
    if len(shape) == 3:
        if dataset != 'timeseries' or len(meta['dates']) != shape[0]: raise ValueError('Only dated MintPy /timeseries cubes are supported.')
        if cube and np.prod(shape)*8 > MAX_CUBE_BYTES: raise ValueError('Time-series cube exceeds the 512 MiB decoded memory limit. Prepare a subset.')
        if not cube and (epoch is None or not 0 <= epoch < shape[0]): raise ValueError('Select an acquisition date.')
    elif cube: raise ValueError('This operation needs a dated time series.')
    attrs = {**meta['attrs'], **item['attrs']}
    with h5py.File(path,'r') as f:
        values = np.asarray(f[dataset][:] if len(shape)==2 or cube else f[dataset][epoch], dtype=np.float64)
    return values, attrs, geometry(attrs, shape[-2:]), meta

@dataclass
class Layer:
    values: np.ndarray
    valid: np.ndarray
    intrinsic: np.ndarray
    grid: dict
    unit: str
    report: dict
    extras: dict

    def coordinates(self, metric=False):
        r,c = np.indices(self.values.shape)
        if metric and not self.grid['metric']: raise ValueError('This method requires a projected CRS with declared metre coordinates.')
        tr = self.grid['transform']
        if tr:
            return tr[0]+(c+.5)*tr[2], tr[1]+(r+.5)*tr[3]
        return c.astype(float),r.astype(float)

def load_layer(path, dataset, epoch=0, mask_path='', quality_path='', threshold=None, keep_zero=True):
    paths = [str(Path(p).resolve()) for p in (path,mask_path,quality_path) if p]
    counts = Path(path).parent/'numInvIfgram.h5'
    check_network = dataset in ('timeseries', 'velocity', 'velocityStd')
    if check_network and counts.is_file():
        paths.append(str(counts.resolve()))
    records = [fingerprint(p) for p in dict.fromkeys(paths)]
    values,attrs,grid,meta = read_array(path,dataset,epoch)
    nodata = no_data_values(attrs)
    intrinsic = finite_mask(values,nodata,keep_zero)
    valid = intrinsic.copy()
    rules = ['finite values', 'declared NoData excluded'+(' except zero (explicit override)' if keep_zero else '')]
    support, network = None, {}
    if check_network:
        from satellite_studio_v4.core import raster, network_quality
        support, network = network_quality.inversion_support(raster.inspect(str(path)))
        if support is not None:
            valid &= support
            rules.append('numInvIfgram > 0 and no proven acquisition-network disconnection')
            network['support_sha256'] = hashlib.sha256(support.tobytes()).hexdigest()
    if mask_path:
        m,ma,mg,_ = read_array(mask_path,'mask')
        aligned_source(grid,mg,'Mask source',path,mask_path)
        mv = finite_mask(m,no_data_values(ma))
        if not np.all(np.isin(m[mv],[0,1])): raise ValueError('Mask must contain binary 0 / 1 values.')
        valid &= mv & (m == 1)
        rules.append('mask == 1: '+str(Path(mask_path).resolve()))
    if quality_path:
        if threshold is None or not np.isfinite(threshold) or not 0 <= threshold <= 1: raise ValueError('Enter an explicit temporal-coherence threshold in [0, 1].')
        q,qa,qg,_ = read_array(quality_path,'temporalCoherence')
        aligned_source(grid,qg,'Quality source',path,quality_path)
        qv = finite_mask(q,no_data_values(qa))
        if np.any((q[qv]<0)|(q[qv]>1)): raise ValueError('Temporal coherence has values outside [0, 1].')
        valid &= qv & (q >= threshold)
        rules.append('temporal coherence >= '+str(threshold))
    if not np.any(valid): raise ValueError('No valid pixels pass these rules.')
    warnings = ['LOS measurements are not vertical settlement or a physical cause diagnosis.']
    if network:
        warnings.append(network_quality.summary(network, 'en'))
    if 0 in nodata: warnings.append('Declared NoData is zero. Genuine reference zeros may also be zero; the explicit zero override changes this rule.')
    if not mask_path: warnings.append('No quality mask selected; finite values alone do not establish observation quality.')
    if not grid['metric']: warnings.append('Metric distance/area/derivative methods unavailable; no coordinate system inferred.')
    unit = str(attrs.get('UNIT','')).strip()
    dataset_attrs=next(d['attrs'] for d in meta['datasets'] if d['name']==dataset)
    if 'UNIT' not in dataset_attrs and dataset not in ('velocity','velocityStd','timeseries','temporalCoherence','coherence','height','mask'):
        unit='';warnings.append('File-level UNIT does not establish the physical unit of this auxiliary dataset. Unit-dependent interpretation is unavailable.')
    if not unit: warnings.append('Value unit is missing; unit-dependent methods unavailable.')
    selected = meta['dates'][epoch] if values.ndim==2 and any(d['name']==dataset and len(d['shape'])==3 for d in meta['datasets']) else None
    report = dict(input=records,dataset=dataset,date=selected,unit=unit,grid=grid,mask_rules=rules,nodata=nodata,keep_zero=keep_zero,
        valid_count=int(valid.sum()),invalid_count=int(valid.size-valid.sum()),warnings=warnings,
        reference={k:attrs[k] for k in ('REF_DATE','REF_X','REF_Y','REF_LAT','REF_LON') if k in attrs},
        parameters=dict(path=str(Path(path).resolve()),dataset=dataset,epoch=epoch,mask_path=mask_path,quality_path=quality_path,threshold=threshold,keep_zero=keep_zero))
    unchanged(records)
    spatial = np.ones(values.shape,dtype=bool)
    if network: report['network_quality'] = network
    if support is not None: spatial &= support
    if mask_path:spatial &= mv & (m == 1)
    if quality_path:spatial &= qv & (q >= threshold)
    extras={'spatial_eligibility':spatial}
    if dataset=='timeseries' and len(meta['dates'])*values.size*8>MAX_CUBE_BYTES:
        report['temporal_support']=dict(dates=meta['dates'],resource_limit='Time-series cube exceeds the 512 MiB decoded limit. Single-date spatial analysis remains available.')
    elif dataset=='timeseries':
        # Inspect actual temporal support once at Data Check, not on every UI edit.
        cube,_,_,_=read_array(path,dataset,cube=True)
        good=finite_mask(cube,nodata,keep_zero)&spatial[None]
        extras['temporal_complete']=good.all(axis=0)
        extras['temporal_count']=good.sum(axis=0)
        report['temporal_support']=dict(dates=meta['dates'],valid_per_date=good.sum(axis=(1,2)).tolist(),
            complete_pixels=int(extras['temporal_complete'].sum()),
            empty_dates=[d for d,n in zip(meta['dates'],good.sum(axis=(1,2))) if n==0],
            zero_reference_dates=[d for d,v in zip(meta['dates'],cube) if np.all(v[spatial]==0)])
        exclusion=Path(path).parent/'exclude_date.txt'
        if exclusion.is_file():
            record=fingerprint(exclusion)
            tokens=[line.split('#',1)[0].strip() for line in exclusion.read_text(encoding='utf-8-sig').splitlines()]
            selected=[token for token in tokens if token in meta['dates']]
            if selected:
                report['suggested_excluded_dates']=selected;report['exclusion_source']=str(exclusion.resolve());records.append(record)
        if grid['transform'] and 'REF_X' in attrs and 'REF_Y' in attrs:
            tr=grid['transform'];rx=float(attrs['REF_X']);ry=float(attrs['REF_Y'])
            report['reference_grid_location']=dict(x=tr[0]+(rx+.5)*tr[2],y=tr[1]+(ry+.5)*tr[3],crs=grid['crs'],basis='pixel center from REF_X / REF_Y and explicit grid transform')
        if abs(float(attrs.get('REF_LAT',0)))>90 or abs(float(attrs.get('REF_LON',0)))>180:
            report['warnings'].append('Source REF_LAT/REF_LON are outside geographic-degree bounds. Maps use the explicit projected grid and REF_X/REF_Y; raw reference metadata is retained, not treated as latitude/longitude.')
        unchanged(records)
    return Layer(values,valid,intrinsic,grid,unit,report,extras)
