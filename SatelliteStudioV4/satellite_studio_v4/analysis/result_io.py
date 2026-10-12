"""Read and validate saved V3 fusion results without rerunning an inversion.

Call from a worker: hashing HDF5 files and optional DEM alignment perform I/O.
Stored hashes detect corruption/mixed files; they are not digital signatures.
"""
from __future__ import annotations

import json
from pathlib import Path
import re

import h5py
import numpy as np
from pyproj import CRS

from .multigeometry import (GridSpec, DecompositionResult, align_dem,
                            _dates, _date_labels, _file_fingerprint, _text)


SCHEMA = 'SatelliteStudioV3.multigeometry/1'
FILES = {'east': 'timeseries_east.h5', 'up': 'timeseries_up.h5', 'audit': 'fusion_audit.h5'}


def _error(message):
    raise ValueError('Invalid saved V3 result: '+message)


def _no_constant(value):
    _error('non-finite JSON constant '+value)


def _require(condition, message):
    if not condition:
        _error(message)


def _read(h, name, shape, mask=False):
    _require(name in h and isinstance(h[name], h5py.Dataset), f'missing dataset {name}')
    _require(h[name].shape == tuple(shape), f'{name} has shape {h[name].shape}; expected {tuple(shape)}')
    data = np.asarray(h[name][...])
    _require(data.dtype.kind in ('f', 'i', 'u', 'b'), name+' must be numeric')
    if mask:
        _require(np.isfinite(data).all() and np.isin(data, (0, 1)).all(), name+' must contain only 0/1')
        return data.astype(bool)
    return data.astype(float)


def _saved_grid(provenance):
    raw = provenance.get('output_grid')
    _require(isinstance(raw, dict), 'output_grid record is missing')
    try:
        return GridSpec(tuple(raw['shape']), tuple(raw['transform']), str(raw['crs']))
    except (KeyError, TypeError, ValueError) as exc:
        _error('output_grid is malformed: '+str(exc))


def _component(path, component, grid, dates, reference_date):
    a, b, c, d, e, f = grid.transform
    _require(b == 0 and d == 0, 'saved MintPy component grid is not axis-aligned')
    with h5py.File(path, 'r') as h:
        attrs = {key: _text(value) for key, value in h.attrs.items()}
        _require(attrs.get('FILE_TYPE') == 'timeseries', path.name+' is not a cumulative timeseries')
        _require(attrs.get('UNIT') == 'm', path.name+' must be in metres')
        _require(attrs.get('V3_COMPONENT') == component, path.name+' component label differs')
        _require(attrs.get('V3_COMPONENT_MODEL') == 'ASC/DESC E/U with N=0', path.name+' has another component model')
        _require(attrs.get('V3_LOS_CONVERSION_REQUIRED') == 'no', path.name+' has an unsupported LOS conversion flag')
        _require(attrs.get('REF_DATE') == reference_date, path.name+' reference date differs from provenance')
        _require('date' in h, path.name+' has no date dataset')
        actual_dates = _date_labels(_dates(tuple(_text(v) for v in h['date'][...])))
        _require(actual_dates == dates, path.name+' dates differ from provenance')
        for key, expected in (('LENGTH', grid.shape[0]), ('WIDTH', grid.shape[1]), ('X_FIRST', c), ('Y_FIRST', f), ('X_STEP', a), ('Y_STEP', e)):
            try:
                _require(float(attrs[key]) == expected, path.name+' '+key+' differs from provenance')
            except (KeyError, ValueError):
                _error(path.name+' '+key+' is missing or incompatible')
        _require('CRS' in attrs and CRS(attrs['CRS']) == CRS(grid.crs), path.name+' CRS differs from provenance')
        if 'timeseries' in h and 'UNIT' in h['timeseries'].attrs:
            _require(_text(h['timeseries'].attrs['UNIT']) == 'm', path.name+' dataset unit differs from root unit')
        return _read(h, 'timeseries', (len(dates), *grid.shape))


def load_saved_result(folder):
    """Return result/dem/paths/folder plus optional notes, compatible with UI payload.

    The exported components and audit file are sufficient even if original
    ASC/DESC inputs were moved. An embedded aligned DEM takes precedence over
    external terrain files. No missing analysis dataset is synthesized.
    """
    folder = Path(folder).expanduser().resolve()
    _require(folder.is_dir(), 'choose a saved fusion result directory')
    provenance_path = folder/'provenance.json'
    _require(provenance_path.is_file(), 'provenance.json is missing')
    try:
        provenance = json.loads(provenance_path.read_text(encoding='utf-8'), parse_constant=_no_constant)
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        _error('cannot read provenance.json: '+str(exc))
    _require(isinstance(provenance, dict), 'provenance must be an object')
    _require(provenance.get('schema') == SCHEMA, 'unsupported or missing schema')
    _require(provenance.get('source_type') == 'derived_EU_north_zero', 'not an ASC/DESC E/U result')
    _require(provenance.get('component_units') == 'm', 'component_units must be m')
    for key, expected in (('los_sign', 'positive_toward_satellite'), ('east_sign', 'positive_east'), ('up_sign', 'positive_up')):
        _require(provenance.get(key) == expected, 'unsupported '+key)
    _require(provenance.get('reference_track') in ('ASC', 'DESC'), 'reference_track must be ASC or DESC')
    _require(str(provenance.get('north_assumption', '')).startswith('N=0'), 'N=0 assumption is missing')
    grid = _saved_grid(provenance)
    try:
        dates = _date_labels(_dates(provenance['target_dates']))
        reference_date = _date_labels(_dates((provenance['reference_date'],)))[0]
    except (KeyError, TypeError, ValueError) as exc:
        _error('dates are malformed: '+str(exc))
    _require(reference_date in dates, 'reference date must be present in target dates')
    hashes = provenance.get('exported_files')
    _require(isinstance(hashes, dict), 'exported file hashes are missing')
    paths = {}
    for key, filename in FILES.items():
        path = folder/filename
        _require(path.is_file(), filename+' is missing')
        expected = hashes.get(filename)
        _require(isinstance(expected, str) and re.fullmatch(r'[0-9a-fA-F]{64}', expected) is not None, filename+' SHA256 is missing or malformed')
        _require(_file_fingerprint(path) == expected.lower(), filename+' failed SHA256 verification (modified, corrupt or mixed result files)')
        paths[key] = str(path)
    east = _component(Path(paths['east']), 'east', grid, dates, reference_date)
    up = _component(Path(paths['up']), 'up', grid, dates, reference_date)
    cube_shape = (len(dates), *grid.shape); increment_shape = (len(dates)-1, *grid.shape)
    with h5py.File(paths['audit'], 'r') as h:
        _require(_text(h.attrs.get('schema', '')) == SCHEMA, 'audit schema differs')
        valid = _read(h, 'valid', cube_shape, True)
        support = _read(h, 'support_mask', grid.shape, True)
        reference_mask = _read(h, 'reference_mask', grid.shape, True)
        condition = _read(h, 'condition_number', grid.shape)
        asc = _read(h, 'asc_referenced', cube_shape)
        desc = _read(h, 'desc_referenced', cube_shape)
        interval_valid = _read(h, 'interval_valid', increment_shape, True)
        de = _read(h, 'increment_east', increment_shape)
        du = _read(h, 'increment_up', increment_shape)
        for name, expected in (('interval_start', dates[:-1]), ('interval_end', dates[1:])):
            _require(name in h, 'missing '+name)
            actual = tuple(_text(v) for v in h[name][...])
            _require(actual == expected, name+' differs from consecutive output dates')
        dem = _read(h, 'height', grid.shape) if 'height' in h else None
    _require(np.array_equal(np.isfinite(east) & np.isfinite(up), valid), 'component finite support and saved valid mask differ')
    _require(np.isnan(east[~valid]).all() and np.isnan(up[~valid]).all(), 'excluded component pixels must stay NaN')
    _require(not np.any(valid & ~support), 'valid pixels outside the saved support mask')
    _require(reference_mask.any() and not np.any(reference_mask & ~support), 'reference mask is empty or outside support')
    _require(np.isfinite(asc[valid]).all() and np.isfinite(desc[valid]).all(), 'valid components lack both referenced LOS observations')
    _require(np.isfinite(condition[np.any(valid, axis=0)]).all(), 'valid components have no finite geometry condition number')
    _require(np.array_equal(interval_valid, valid[1:] & valid[:-1]), 'interval validity differs from endpoint support')
    _require(np.allclose(de, np.diff(east, axis=0), rtol=1e-12, atol=1e-12, equal_nan=True), 'east increments differ from cumulative endpoints')
    _require(np.allclose(du, np.diff(up, axis=0), rtol=1e-12, atol=1e-12, equal_nan=True), 'up increments differ from cumulative endpoints')
    if 'defined_pixels_per_date' in provenance:
        _require(provenance['defined_pixels_per_date'] == valid.sum(axis=(1, 2)).tolist(), 'per-date valid counts differ')
    if 'reference_area_used_pixels' in provenance:
        _require(provenance['reference_area_used_pixels'] == int(reference_mask.sum()), 'reference pixel count differs')
    ref_index = dates.index(reference_date)
    _require(np.all(east[ref_index][valid[ref_index]] == 0) and np.all(up[ref_index][valid[ref_index]] == 0), 'common reference date is not zero')
    result = DecompositionResult(grid, dates, east, up, valid, de, du, interval_valid,
        condition, support, reference_mask, asc, desc, provenance)
    notes = []
    if dem is None:
        terrain = provenance.get('terrain')
        if isinstance(terrain, dict) and terrain.get('path'):
            source = Path(terrain['path'])
            if source.is_file():
                datum = terrain.get('vertical_datum')
                _require(isinstance(datum, str) and bool(datum.strip()), 'external DEM vertical datum is unspecified')
                dem, _, _ = align_dem(source, grid, vertical_datum=datum, product=str(terrain.get('product', '')))
                notes.append('Terrain was aligned again from the recorded external DEM; the exported audit did not embed terrain.')
            else:
                notes.append('Recorded DEM is unavailable. E/U results are restored; 3D terrain requires selecting the DEM again.')
        else:
            notes.append('This saved result has no terrain DEM. E/U analysis results are restored.')
    else:
        notes.append('Restored the aligned DEM embedded in the saved audit; no original terrain file is required.')
    paths['provenance'] = str(provenance_path)
    return dict(result=result, dem=dem, paths=paths, folder=str(folder), notes=notes)
