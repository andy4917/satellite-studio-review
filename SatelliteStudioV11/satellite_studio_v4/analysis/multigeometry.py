"""Explicit, independently testable ASC/DESC fusion. No MintPy source changes.

Arrays are cumulative metres, positive LOS toward the satellite. Grid transforms
use affine order (a,b,c,d,e,f), mapping pixel *corners*, not GDAL tuple order.
See Guide-v11.html for source conventions and interpretation limits.
"""
from __future__ import annotations

from dataclasses import dataclass, field, asdict
from pathlib import Path
import hashlib
import json
import math
import re

import numpy as np
from pyproj import CRS, Geod, Transformer


@dataclass(frozen=True)
class GridSpec:
    shape: tuple[int, int]
    transform: tuple[float, float, float, float, float, float]
    crs: str

    def __post_init__(self):
        if len(self.shape) != 2 or any(int(v) != v or v <= 0 for v in self.shape):
            raise ValueError('Grid shape must contain two positive integers.')
        if len(self.transform) != 6 or not np.isfinite(self.transform).all():
            raise ValueError('Six finite affine coefficients are required.')
        a, b, _, d, e, _ = self.transform
        if a * e - b * d == 0:
            raise ValueError('Singular grid transform.')
        CRS.from_user_input(self.crs)

    def coordinates(self, rows, cols):
        a, b, c, d, e, f = self.transform
        return a * cols + b * rows + c, d * cols + e * rows + f

    def centers(self):
        rows, cols = np.indices(self.shape, dtype=float)
        return self.coordinates(rows + .5, cols + .5)

    def crop(self, window):
        r0, r1, c0, c1 = map(int, window)
        if not (0 <= r0 < r1 <= self.shape[0] and 0 <= c0 < c1 <= self.shape[1]):
            raise ValueError('Crop window is outside the reference grid.')
        a, b, _, d, e, _ = self.transform
        x, y = self.coordinates(r0, c0)
        return GridSpec((r1 - r0, c1 - c0), (a, b, x, d, e, y), self.crs)


def _dates(values):
    out = []
    for value in values:
        value = value.decode() if isinstance(value, bytes) else str(value)
        if re.fullmatch(r'\d{8}', value):
            value = value[:4] + '-' + value[4:6] + '-' + value[6:]
        if not re.fullmatch(r'\d{4}-\d{2}-\d{2}', value):
            raise ValueError('Acquisition dates must be YYYYMMDD or YYYY-MM-DD; sub-day times are not inferred.')
        out.append(np.datetime64(value, 'D'))
    result = np.asarray(out, dtype='datetime64[D]')
    if result.size == 0 or np.isnat(result).any() or np.any(np.diff(result.astype('i8')) <= 0):
        raise ValueError('Dates must be valid, unique and strictly increasing.')
    return result


def _date_labels(values):
    return tuple(str(v).replace('-', '') for v in values)


@dataclass
class LOSStack:
    values: np.ndarray
    dates: tuple[str, ...]
    grid: GridSpec
    incidence_deg: np.ndarray | float
    azimuth_deg: np.ndarray | float
    valid: np.ndarray | None = None
    name: str = ''
    unit: str = 'm'
    metadata: dict = field(default_factory=dict)

    def __post_init__(self):
        self.values = np.asarray(self.values, dtype=np.float64)
        self.dates = _date_labels(_dates(self.dates))
        if self.values.shape != (len(self.dates), *self.grid.shape):
            raise ValueError('LOS values must have shape (date,row,column) on the declared grid.')
        if self.unit != 'm':
            raise ValueError('Explicit cumulative displacement in metres is required; velocity/phase are not displacement.')
        for key in ('incidence_deg', 'azimuth_deg'):
            value = np.asarray(getattr(self, key), dtype=float)
            if value.ndim not in (0, 2) or (value.ndim == 2 and value.shape != self.grid.shape):
                raise ValueError(key + ' must be a scalar or a map on the LOS grid.')
            setattr(self, key, np.broadcast_to(value, self.grid.shape))
        if self.valid is None:
            self.valid = np.isfinite(self.values)
        else:
            raw = np.asarray(self.valid)
            if raw.shape not in (self.grid.shape, self.values.shape):
                raise ValueError('Mask must be a spatial map or a per-date cube on the LOS grid.')
            self.valid = np.broadcast_to(np.isfinite(raw) & (raw != 0), self.values.shape) & np.isfinite(self.values)


@dataclass
class DecompositionConfig:
    reference_track: str
    target_dates: tuple[str, ...]
    reference_date: str
    reference_area_mask: np.ndarray
    reference_area_description: str
    aoi_bounds: tuple[float, float, float, float] | None = None
    aoi_mask: np.ndarray | None = None
    max_gap_days: float | None = None
    max_condition_number: float | None = None
    safe_margin_pixels: int = 1


@dataclass
class DecompositionResult:
    grid: GridSpec
    dates: tuple[str, ...]
    east: np.ndarray
    up: np.ndarray
    valid: np.ndarray
    increments_east: np.ndarray
    increments_up: np.ndarray
    interval_valid: np.ndarray
    condition_number: np.ndarray
    support_mask: np.ndarray
    reference_mask: np.ndarray
    asc_referenced: np.ndarray
    desc_referenced: np.ndarray
    provenance: dict


def heading_to_azimuth(heading_deg, look_direction='right'):
    """MintPy heading clockwise from north -> LOS azimuth anticlockwise."""
    if look_direction not in ('right', 'left'):
        raise ValueError('Look direction must explicitly be right or left.')
    result = -np.asarray(heading_deg, dtype=float) + (90 if look_direction == 'right' else -90)
    return result - np.round(result / 360) * 360


def look_vectors(incidence_deg, azimuth_deg):
    """Return E,N,U coefficients for positive motion toward the satellite."""
    inc, azi = np.broadcast_arrays(np.asarray(incidence_deg, float), np.asarray(azimuth_deg, float))
    valid = np.isfinite(inc) & np.isfinite(azi) & (inc >= 0) & (inc <= 90)
    inc, azi = np.deg2rad(inc), np.deg2rad(azi)
    vectors = np.stack((-np.sin(inc) * np.sin(azi), np.sin(inc) * np.cos(azi), np.cos(inc)), axis=-1)
    return np.where(valid[..., None], vectors, np.nan)


def _sampling_coordinates(source: GridSpec, target: GridSpec):
    x, y = target.centers()
    if CRS(source.crs) != CRS(target.crs):
        x, y = Transformer.from_crs(target.crs, source.crs, always_xy=True).transform(x, y)
    a, b, c, d, e, f = source.transform
    det = a * e - b * d
    col = (e * (x - c) - b * (y - f)) / det - .5
    row = (-d * (x - c) + a * (y - f)) / det - .5
    # Roundoff only, not an extrapolation allowance or an AOI expansion.
    for coord in (row, col):
        near = np.abs(coord - np.rint(coord)) <= 32 * np.finfo(float).eps * np.maximum(1, np.abs(coord))
        coord[near] = np.rint(coord[near])
    return row, col


def resample_bilinear(values, source: GridSpec, target: GridSpec, valid=None):
    """Sample only with valid nonzero-weight stencil members; never extrapolate.

    Exact coincident sample centres need only that sample, including outermost
    centres. A half-pixel interpolation requires all four finite members. There
    is no renormalization around holes, implicit 0 fill, or nearest fallback.
    """
    data = np.asarray(values, dtype=float)
    if data.shape[-2:] != source.shape:
        raise ValueError('Source array and grid differ.')
    mask = np.isfinite(data)
    if valid is not None:
        raw = np.asarray(valid)
        if raw.shape not in (source.shape, data.shape):
            raise ValueError('Source mask shape differs.')
        mask &= np.isfinite(raw) & (raw != 0)
    row, col = _sampling_coordinates(source, target)
    inside = np.isfinite(row) & np.isfinite(col) & (row >= 0) & (col >= 0) & (row <= source.shape[0] - 1) & (col <= source.shape[1] - 1)
    rr = np.where(inside, row, 0); cc = np.where(inside, col, 0)
    r0 = np.floor(rr).astype(int); c0 = np.floor(cc).astype(int)
    fr, fc = rr - r0, cc - c0
    output = np.zeros((*data.shape[:-2], *target.shape), float)
    good = np.broadcast_to(inside, output.shape).copy()
    for dr, dc, weight in ((0, 0, (1-fr)*(1-fc)), (0, 1, (1-fr)*fc), (1, 0, fr*(1-fc)), (1, 1, fr*fc)):
        ri, ci = np.minimum(r0+dr, source.shape[0]-1), np.minimum(c0+dc, source.shape[1]-1)
        needed = weight > 0
        good &= ~needed | mask[..., ri, ci]
        output += np.where(mask[..., ri, ci], data[..., ri, ci], 0) * weight
    return np.where(good, output, np.nan), good


def interpolate_dates(values, source_dates, target_dates, max_gap_days=None):
    """Adjacent acquisition interpolation. Missing immediate endpoints stay missing."""
    source, target = _dates(source_dates), _dates(target_dates)
    data = np.asarray(values, float)
    if data.shape[0] != len(source):
        raise ValueError('Date count differs from cube.')
    if max_gap_days is not None and (not math.isfinite(max_gap_days) or max_gap_days <= 0):
        raise ValueError('Maximum temporal gap must be positive, or explicitly unset.')
    out = np.full((len(target), *data.shape[1:]), np.nan)
    records = []
    ticks = source.astype('i8')
    for k, tick in enumerate(target.astype('i8')):
        right = int(np.searchsorted(ticks, tick))
        if right < len(ticks) and ticks[right] == tick:
            out[k] = data[right]
            records.append(dict(date=str(target[k]), mode='observed', source_date=str(source[right]), gap_days=0))
        elif right == 0 or right == len(ticks):
            records.append(dict(date=str(target[k]), mode='outside_support'))
        else:
            left = right - 1; gap = int(ticks[right] - ticks[left])
            fraction = float((tick - ticks[left]) / gap)
            mode = 'linear' if max_gap_days is None or gap <= max_gap_days else 'gap_exceeded'
            if mode == 'linear':
                finite = np.isfinite(data[left]) & np.isfinite(data[right])
                out[k] = np.where(finite, (1-fraction)*data[left]+fraction*data[right], np.nan)
            records.append(dict(date=str(target[k]), mode=mode, left=str(source[left]), right=str(source[right]), gap_days=gap, fraction=fraction))
    return out, records


def common_dates(asc_dates, desc_dates, mode='reference', reference_track='ASC'):
    """Selectable date proposals restricted to common coverage, never outside it."""
    asc, desc = _dates(asc_dates), _dates(desc_dates)
    start, end = max(asc[0], desc[0]), min(asc[-1], desc[-1])
    if mode == 'intersection':
        dates = np.intersect1d(asc, desc)
    elif mode == 'union':
        dates = np.union1d(asc, desc)
    elif mode == 'reference':
        if reference_track not in ('ASC', 'DESC'):
            raise ValueError('Reference track must be ASC or DESC.')
        dates = asc if reference_track == 'ASC' else desc
    else:
        raise ValueError('Date mode must be reference, union or intersection.')
    return _date_labels(dates[(dates >= start) & (dates <= end)])


def _whole_cell_aoi(grid, bounds):
    if bounds is None:
        return np.ones(grid.shape, bool)
    w, s, e, n = map(float, bounds)
    if not np.isfinite(bounds).all() or not (w < e and s < n):
        raise ValueError('AOI bounds must be west,south,east,north in the reference CRS.')
    rows, cols = np.indices(grid.shape, dtype=float)
    valid = np.ones(grid.shape, bool)
    for dr, dc in ((0, 0), (0, 1), (1, 0), (1, 1)):
        x, y = grid.coordinates(rows+dr, cols+dc)
        valid &= (x >= w) & (x <= e) & (y >= s) & (y <= n)
    return valid


def _array_fingerprint(value):
    a = np.ascontiguousarray(value)
    digest = hashlib.sha256(str(a.shape).encode()+a.dtype.str.encode())
    digest.update(memoryview(a).cast('B'))
    return digest.hexdigest()


def _file_fingerprint(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024*1024), b''):
            digest.update(block)
    return digest.hexdigest()


def _inside_source_inner_footprint(source, target, margin):
    """Whole target pixel corners inside the source's explicit inset footprint."""
    rows, cols = np.indices(target.shape, dtype=float)
    a, b, c, d, e, f = source.transform
    det = a*e-b*d
    transform = None if CRS(source.crs) == CRS(target.crs) else Transformer.from_crs(target.crs, source.crs, always_xy=True)
    inside = np.ones(target.shape, bool)
    # Midpoints additionally check the transformed cell boundary when CRSs differ.
    for dr, dc in ((0, 0), (0, 1), (1, 0), (1, 1), (0, .5), (.5, 0), (1, .5), (.5, 1)):
        x, y = target.coordinates(rows+dr, cols+dc)
        if transform:
            x, y = transform.transform(x, y)
        sc = (e*(x-c)-b*(y-f))/det; sr = (-d*(x-c)+a*(y-f))/det
        for coord in (sc, sr):
            near = np.abs(coord-np.rint(coord)) <= 32*np.finfo(float).eps*np.maximum(1, np.abs(coord))
            coord[near] = np.rint(coord[near])
        inside &= np.isfinite(sr) & np.isfinite(sc) & (sr >= margin) & (sc >= margin) & (sr <= source.shape[0]-margin) & (sc <= source.shape[1]-margin)
    return inside


def _check_orbit(stack, expected):
    aliases = {'ASC': 'ASC', 'ASCENDING': 'ASC', 'DESC': 'DESC', 'DESCENDING': 'DESC'}
    for metadata in (stack.metadata, stack.metadata.get('source_attributes', {})):
        for key in ('ORBIT_DIRECTION', 'orbitPassDirection', 'orbit_direction'):
            if key in metadata and str(metadata[key]).strip():
                value = str(metadata[key]).strip().upper()
                if aliases.get(value) != expected:
                    raise ValueError(f'{expected} slot contains incompatible {key}={metadata[key]}.')


def run_decomposition(asc: LOSStack, desc: LOSStack, config: DecompositionConfig):
    if config.reference_track not in ('ASC', 'DESC'):
        raise ValueError('Reference track must be ASC or DESC.')
    _check_orbit(asc, 'ASC'); _check_orbit(desc, 'DESC')
    margin = config.safe_margin_pixels
    if isinstance(margin, bool) or not isinstance(margin, (int, np.integer)) or margin < 0:
        raise ValueError('Safe inner margin must be an explicitly specified nonnegative integer in native pixels.')
    if not config.reference_area_description.strip():
        raise ValueError('Describe the explicitly selected common reference area and datum assumption.')
    requested_target = _dates(config.target_dates); reference_date = _dates((config.reference_date,))[0]
    # MintPy-compatible REF_DATE must be represented in /date. This adds only
    # the explicitly requested datum date, never an automatically chosen epoch.
    target = np.union1d(requested_target, [reference_date])
    all_dates = np.union1d(target, [reference_date])
    common_start = max(_dates(asc.dates)[0], _dates(desc.dates)[0])
    common_end = min(_dates(asc.dates)[-1], _dates(desc.dates)[-1])
    if all_dates[0] < common_start or all_dates[-1] > common_end:
        raise ValueError('Target/reference date outside common ASC/DESC temporal support; extrapolation is disabled.')
    if config.max_condition_number is not None and (not math.isfinite(config.max_condition_number) or config.max_condition_number < 1):
        raise ValueError('Condition-number limit must be at least 1, or explicitly unset.')
    ref, other = (asc, desc) if config.reference_track == 'ASC' else (desc, asc)
    grid = ref.grid
    area = np.asarray(config.reference_area_mask)
    if area.shape != grid.shape:
        raise ValueError('Reference area mask must be on the selected native reference grid.')
    area = np.isfinite(area) & (area != 0)
    support = _whole_cell_aoi(grid, config.aoi_bounds)
    if config.aoi_mask is not None:
        aoi = np.asarray(config.aoi_mask)
        if aoi.shape != grid.shape:
            raise ValueError('AOI mask must be on the selected reference grid.')
        support &= np.isfinite(aoi) & (aoi != 0)
    before_margin = int(support.sum())
    support &= _inside_source_inner_footprint(grid, grid, margin)
    support &= _inside_source_inner_footprint(other.grid, grid, margin)
    after_margin = int(support.sum())

    ref_vectors = look_vectors(ref.incidence_deg, ref.azimuth_deg)
    other_vectors = look_vectors(other.incidence_deg, other.azimuth_deg)
    # Interpolate vector coefficients, avoiding an artificial angle wrap at ±180°.
    aligned_vectors, _ = resample_bilinear(np.moveaxis(other_vectors, -1, 0), other.grid, grid)
    aligned_vectors = np.moveaxis(aligned_vectors, 0, -1)
    # Keep weighted projection coefficients; normalization would change the
    # observation model of the weighted LOS values at the nonreference pixel.
    support &= np.isfinite(ref_vectors).all(axis=-1) & np.isfinite(aligned_vectors).all(axis=-1)
    support &= np.any(ref.valid, axis=0)
    _, other_static = resample_bilinear(np.ones(other.grid.shape), other.grid, grid, np.any(other.valid, axis=0))
    support &= other_static
    rows, cols = np.nonzero(support)
    if not rows.size:
        raise ValueError('No internal spatial overlap with valid interpolation support.')
    window = (int(rows.min()), int(rows.max()+1), int(cols.min()), int(cols.max()+1))
    r0, r1, c0, c1 = window; slices = (slice(r0, r1), slice(c0, c1))
    out_grid = grid.crop(window)
    support = support[slices]; area = area[slices] & support
    ref_data = np.where(ref.valid[(slice(None), *slices)], ref.values[(slice(None), *slices)], np.nan)
    other_data, _ = resample_bilinear(other.values, other.grid, out_grid, other.valid)
    ref_data = np.where(support, ref_data, np.nan); other_data = np.where(support, other_data, np.nan)
    dated_ref, ref_records = interpolate_dates(ref_data, ref.dates, _date_labels(all_dates), config.max_gap_days)
    dated_other, other_records = interpolate_dates(other_data, other.dates, _date_labels(all_dates), config.max_gap_days)
    common_reference = area & np.all(np.isfinite(dated_ref), axis=0) & np.all(np.isfinite(dated_other), axis=0)
    if not common_reference.any():
        raise ValueError('No common reference-area pixels valid for both tracks at every target/reference date.')
    # Fixed common support prevents a changing set of reference pixels creating
    # apparent motion. Only the reference area, not the output map, uses all dates.
    offsets_ref = np.mean(dated_ref[:, common_reference], axis=1)
    offsets_other = np.mean(dated_other[:, common_reference], axis=1)
    dated_ref = dated_ref - offsets_ref[:, None, None]
    dated_other = dated_other - offsets_other[:, None, None]
    t0 = int(np.searchsorted(all_dates, reference_date))
    dated_ref = dated_ref - dated_ref[t0]
    dated_other = dated_other - dated_other[t0]
    select = np.searchsorted(all_dates, target)
    dated_ref, dated_other = dated_ref[select], dated_other[select]
    ar, dr = (dated_ref, dated_other) if config.reference_track == 'ASC' else (dated_other, dated_ref)
    rv, ov = ref_vectors[slices], aligned_vectors[slices]
    av, dv = (rv, ov) if config.reference_track == 'ASC' else (ov, rv)
    a, b, c, d = av[..., 0], av[..., 2], dv[..., 0], dv[..., 2]
    matrix = np.stack((np.stack((a, b), axis=-1), np.stack((c, d), axis=-1)), axis=-2)
    finite = np.isfinite(matrix).all(axis=(-1, -2)) & support
    safe_matrix = np.where(finite[..., None, None], matrix, np.eye(2))
    singular = np.linalg.svd(safe_matrix, compute_uv=False)
    smax, smin = singular[..., 0], singular[..., 1]
    numerical_rank = smin > 2*np.finfo(float).eps*smax
    with np.errstate(divide='ignore', invalid='ignore'):
        condition = np.where(finite, smax/smin, np.nan)
    geom_valid = finite & numerical_rank
    if config.max_condition_number is not None:
        geom_valid &= condition <= config.max_condition_number
    determinant = a*d-b*c
    valid = np.isfinite(ar) & np.isfinite(dr) & geom_valid
    safe_det = np.where(geom_valid, determinant, 1)
    east = np.where(valid, (d*ar-b*dr)/safe_det, np.nan)
    up = np.where(valid, (-c*ar+a*dr)/safe_det, np.nan)
    if not valid.any():
        raise ValueError('No solvable ASC/DESC pixels; inspect geometry rank, dates, masks and reference support.')
    interval_valid = valid[1:] & valid[:-1]
    de, du = np.diff(east, axis=0), np.diff(up, axis=0)
    prov = dict(schema='SatelliteStudioV3.multigeometry/1', source_type='derived_EU_north_zero',
        component_units='m', los_sign='positive_toward_satellite', east_sign='positive_east', up_sign='positive_up',
        north_assumption='N=0; unobserved north motion may alias into E/U', reference_track=config.reference_track,
        native_reference_grid=asdict(grid), output_grid=asdict(out_grid), native_crop_window=list(window),
        safe_margin_pixels=int(margin), safe_margin_policy='Explicit ReferenceGrid Rev1 policy: inset both original footprints, checking whole target pixel corners and edge midpoints. No erosion around valid-mask holes.',
        pixels_before_footprint_inset=before_margin, pixels_after_footprint_inset=after_margin,
        spatial_resampling='Reference: exact native crop. Other: bilinear nonzero stencil, no extrapolation/void renormalization.',
        geometry_resampling='Weighted E,N,U look coefficients; no scalar-angle interpolation.',
        temporal_resampling='Adjacent acquisition linear interpolation in actual elapsed calendar days; no extrapolation or bridging missing endpoints.',
        date_resolution='day; source intraday offsets are not reconstructed', max_gap_days=config.max_gap_days,
        target_dates=list(_date_labels(target)), requested_target_dates=list(_date_labels(requested_target)),
        reference_date_added_to_output=bool(reference_date not in requested_target),
        reference_date=str(reference_date).replace('-', ''),
        common_reference_description=config.reference_area_description,
        reference_area_selected_pixels=int(area.sum()), reference_area_used_pixels=int(common_reference.sum()),
        reference_frame='Fixed common-area per-track LOS mean then common-date subtraction; assumes declared area provides comparable datum.',
        max_condition_number=config.max_condition_number, numerical_rank_tolerance='s_min > 2 * float64_epsilon * s_max',
        asc=dict(metadata=asc.metadata, name=asc.name, dates=list(asc.dates), values_sha256=_array_fingerprint(asc.values), mask_sha256=_array_fingerprint(asc.valid)),
        desc=dict(metadata=desc.metadata, name=desc.name, dates=list(desc.dates), values_sha256=_array_fingerprint(desc.values), mask_sha256=_array_fingerprint(desc.valid)),
        aligned_reference_dates=ref_records, aligned_other_dates=other_records,
        reference_los_offsets=offsets_ref.tolist(), other_los_offsets=offsets_other.tolist(),
        defined_pixels_per_date=valid.sum(axis=(1, 2)).tolist(),
        warnings=['Two LOS observations under N=0 provide no redundant observations for an independent fit-quality test.',
                  'No input uncertainty or interpolation covariance is propagated; numerical solvability is not physical accuracy.'])
    return DecompositionResult(out_grid, _date_labels(target), east, up, valid,
        np.where(interval_valid, de, np.nan), np.where(interval_valid, du, np.nan), interval_valid,
        condition, support, common_reference, ar, dr, prov)


def grid_from_mintpy(metadata, shape, crs=None):
    """Geocoded MintPy only. Require an explicit CRS if metadata are ambiguous."""
    if not all(k in metadata for k in ('X_FIRST', 'Y_FIRST', 'X_STEP', 'Y_STEP')):
        raise ValueError('Geocoded MintPy coordinates required; radar coordinates need geocoding first.')
    epsg = metadata.get('EPSG')
    if crs is None and epsg:
        crs = str(epsg) if ':' in str(epsg) else 'EPSG:'+str(epsg)
    if crs is None and metadata.get('UTM_ZONE'):
        zone = str(metadata['UTM_ZONE']).strip().upper()
        m = re.fullmatch(r'(\d{1,2})([NS])', zone)
        if not m or not 1 <= int(m.group(1)) <= 60:
            raise ValueError('Ambiguous UTM zone/hemisphere; supply an explicit CRS.')
        crs = 'EPSG:'+str((32600 if m.group(2) == 'N' else 32700)+int(m.group(1)))
    if crs is None and str(metadata.get('X_UNIT', '')).lower() in ('degree', 'degrees') and str(metadata.get('Y_UNIT', '')).lower() in ('degree', 'degrees'):
        crs = 'EPSG:4326'
    if crs is None:
        raise ValueError('Coordinate reference system is ambiguous; supply an explicit CRS.')
    return GridSpec(tuple(shape), (float(metadata['X_STEP']), 0., float(metadata['X_FIRST']),
                                  0., float(metadata['Y_STEP']), float(metadata['Y_FIRST'])), str(crs))


def _text(value):
    return value.decode() if isinstance(value, bytes) else str(value)


def _read_dataset(dataset):
    data = np.asarray(dataset[...], float)
    valid = np.isfinite(data)
    for key in ('_FillValue', 'missing_value'):
        if key in dataset.attrs:
            for fill in np.asarray(dataset.attrs[key]).reshape(-1):
                valid &= data != fill
    return np.where(valid, data, np.nan)


def load_mintpy_stack(timeseries_path, geometry_path, *, mask_path=None, crs=None,
                      allow_heading_geometry=False, look_direction=None):
    """Read explicit files. Keep the user's mask and exclude verified inversion gaps."""
    import h5py
    source, geometry = Path(timeseries_path).resolve(), Path(geometry_path).resolve()
    with h5py.File(source, 'r') as f:
        if 'timeseries' not in f or 'date' not in f:
            raise ValueError('MintPy cumulative timeseries and date datasets are required.')
        meta = {k: _text(v) for k, v in f.attrs.items()}
        if 'V3_COMPONENT' in meta and meta['V3_COMPONENT'].lower() not in ('los', 'line_of_sight'):
            raise ValueError('Derived '+meta['V3_COMPONENT']+' component is not a LOS observation; E/U must not be decomposed again.')
        if meta.get('V3_LOS_CONVERSION_REQUIRED', '').lower() == 'no':
            raise ValueError('This derived product forbids further LOS conversion; select original ASC/DESC LOS time series.')
        unit = _text(f['timeseries'].attrs.get('UNIT', meta.get('UNIT', '')))
        if unit != 'm':
            raise ValueError('Cumulative timeseries UNIT=m is required.')
        data = _read_dataset(f['timeseries']); dates = tuple(_text(d) for d in f['date'][...])
        grid = grid_from_mintpy(meta, data.shape[-2:], crs)
    with h5py.File(geometry, 'r') as f:
        gm = {k: _text(v) for k, v in f.attrs.items()}
        if 'incidenceAngle' not in f:
            raise ValueError('A geometry incidenceAngle map is required; an angle is not guessed.')
        for key in ('incidenceAngle', 'azimuthAngle'):
            if key not in f:
                continue
            for unit_key in ('UNIT', 'units', 'unit'):
                if unit_key in f[key].attrs and _text(f[key].attrs[unit_key]).lower() not in ('degree', 'degrees', 'deg'):
                    raise ValueError(f'{key} must use degrees under the MintPy geometry schema.')
        inc = _read_dataset(f['incidenceAngle'])
        gg = grid_from_mintpy(gm, inc.shape, crs)
        if gg != grid:
            raise ValueError('LOS and geometry grids differ; supply matching geometry.')
        if 'azimuthAngle' in f:
            # V10 bundled a pre-PR1519 loader. Do not silently rotate third-party
            # geometry or assume a look convention from the filename alone.
            manifest = geometry.parent.parent / 'request.json'
            if ('STUDIO_LOS_AZIMUTH' not in gm and geometry.parent.name == 'inputs'
                    and manifest.is_file()):
                request = json.loads(manifest.read_text(encoding='utf-8-sig'))
                if (request.get('kind') == 'GUNW'
                        and request.get('loader_commit') == '9e0d46b2593483ba89452102efd21c1575662190'
                        and not request.get('loader_changes')):
                    raise ValueError('이전 NISAR 기하 파일의 방위각이 90도 어긋났을 수 있습니다. 최신 버전에서 기하 파일을 다시 만드세요.')
            azi = _read_dataset(f['azimuthAngle']); geometry_source = '2D incidenceAngle/azimuthAngle'
        elif allow_heading_geometry and look_direction in ('right', 'left') and 'HEADING' in meta:
            azi = heading_to_azimuth(float(meta['HEADING']), look_direction)
            geometry_source = 'Explicit heading approximation with declared '+look_direction+' look direction'
        else:
            raise ValueError('No azimuthAngle map. Heading fallback requires explicit opt-in and look direction.')
    mask = None
    if mask_path:
        with h5py.File(mask_path, 'r') as f:
            if 'mask' not in f:
                raise ValueError('Selected mask file must contain a mask dataset.')
            mask = _read_dataset(f['mask'])
            if mask.shape != grid.shape:
                raise ValueError('Mask shape differs from the LOS grid.')
            mm = {k: _text(v) for k, v in f.attrs.items()}
            if all(k in mm for k in ('X_FIRST', 'Y_FIRST', 'X_STEP', 'Y_STEP')) and grid_from_mintpy(mm, mask.shape, crs) != grid:
                raise ValueError('Mask coordinate grid differs from LOS.')
    from ..core import raster, network_quality
    valid, quality = network_quality.inversion_support(raster.inspect(str(source)))
    if valid is not None:
        mask=valid if mask is None else (np.isfinite(mask) & (mask!=0) & valid)
    metadata = dict(source_path=str(source), geometry_path=str(geometry), mask_path=str(mask_path or ''),
                    network_quality=quality,
                    source_attributes=meta, geometry_source=geometry_source, original_reference_date=meta.get('REF_DATE', ''),
                    angle_units='degrees; explicit dataset attributes checked, otherwise MintPy documented geometry schema',
                    zero_policy='Keep valid zero displacement. Exclude missing data, explicit masks and verified inversion gaps.')
    return LOSStack(data, dates, grid, inc, azi, mask, source.name, unit, metadata)


def align_dem(dem_path, target_grid: GridSpec, *, vertical_datum: str, product=''):
    """DEM-to-reference alignment for terrain, not a LOS correction or new DEM epoch."""
    import rasterio
    if not vertical_datum.strip():
        raise ValueError('Declare the DEM vertical datum; it is not inferred from horizontal CRS.')
    path = Path(dem_path).resolve()
    with rasterio.open(path) as ds:
        if ds.crs is None:
            raise ValueError('DEM has no horizontal CRS.')
        source = GridSpec((ds.height, ds.width), tuple(ds.transform)[:6], ds.crs.to_string())
        # Limit raster read to this AOI plus a bilinear stencil, including for a
        # 3601x3601 ASTER tile. Source file and geoid heights remain unchanged.
        rows, cols = _sampling_coordinates(source, target_grid)
        finite = np.isfinite(rows) & np.isfinite(cols)
        if not finite.any():
            raise ValueError('DEM and target grid have no coordinate overlap.')
        r0 = max(0, int(np.floor(rows[finite].min()))); r1 = min(ds.height, int(np.ceil(rows[finite].max()))+1)
        c0 = max(0, int(np.floor(cols[finite].min()))); c1 = min(ds.width, int(np.ceil(cols[finite].max()))+1)
        if r1 <= r0 or c1 <= c0:
            raise ValueError('DEM does not overlap the target grid.')
        block = ds.read(1, window=((r0, r1), (c0, c1)), masked=True).astype(float)
        values = block.filled(np.nan)
        if product == 'ASTER_GDEM_V3':
            values[values == -9999] = np.nan
        scale = ds.scales[0]; offset = ds.offsets[0]
        values = values * scale + offset
        mapped, valid = resample_bilinear(values, source.crop((r0, r1, c0, c1)), target_grid)
    return mapped, valid, dict(path=str(path), product=product, source_grid=asdict(source), vertical_datum=vertical_datum,
        vertical_datum_conversion='none', resampling='bilinear valid stencil; no extrapolation',
        original_resolution_preserved_in_metadata=True,
        epoch_warning='ASTER GDEM V3 is a 2000–2013 composite, not a measured 2025 baseline surface.' if product == 'ASTER_GDEM_V3' else 'DEM epoch must be checked against displacement reference date.')


def terrain_coordinates(result: DecompositionResult, dem, date_index, *, displacement_scale=1., height_scale=1.):
    """Local metre coordinates: actual E/U once, with explicitly labelled exaggeration."""
    if not (0 <= date_index < len(result.dates)):
        raise ValueError('Date index is outside the result.')
    if not all(math.isfinite(v) and v > 0 for v in (displacement_scale, height_scale)):
        raise ValueError('Display scales must be finite and positive.')
    dem = np.asarray(dem, float)
    if dem.shape != result.grid.shape:
        raise ValueError('DEM must already be aligned to the result grid.')
    x, y = result.grid.centers()
    lon, lat = Transformer.from_crs(result.grid.crs, 'EPSG:4326', always_xy=True).transform(x, y)
    # E is geographic east, not necessarily projected grid X. Move each vertex
    # geodesically before projecting to local metre coordinates.
    delta = np.where(result.valid[date_index], result.east[date_index]*displacement_scale, 0.)
    shifted_lon, shifted_lat, _ = Geod(ellps='WGS84').fwd(lon, lat, np.where(delta >= 0, 90., -90.), np.abs(delta))
    local_crs = CRS.from_proj4(f'+proj=aeqd +lat_0={float(np.mean(lat))} +lon_0={float(np.mean(lon))} +datum=WGS84 +units=m')
    xx, yy = Transformer.from_crs(4326, local_crs, always_xy=True).transform(shifted_lon, shifted_lat)
    zz = dem*height_scale + result.up[date_index]*displacement_scale
    valid = result.valid[date_index] & np.isfinite(dem) & np.isfinite(xx) & np.isfinite(yy)
    return np.where(valid, xx, np.nan), np.where(valid, yy, np.nan), np.where(valid, zz, np.nan), dict(
        horizontal_crs=local_crs.to_string(), displacement_scale=displacement_scale, height_scale=height_scale,
        label='DEM + relative E/U (N=0); visual exaggeration' if displacement_scale != 1 or height_scale != 1 else 'DEM + relative E/U (N=0); physical scale',
        motion='cumulative E/U applied once; no accumulation of cumulative frames; no LOS incidence conversion')


def export_result(result: DecompositionResult, folder, *, dem=None, dem_metadata=None):
    """Create component HDF5 time series and full audit bundle; never overwrite."""
    import h5py
    folder = Path(folder)
    if folder.exists() and any(folder.iterdir()):
        raise FileExistsError('Result folder must be empty; previous analyses are preserved.')
    folder.mkdir(parents=True, exist_ok=True)
    a, b, c, d, e, f = result.grid.transform
    if b != 0 or d != 0:
        raise ValueError('MintPy-style HDF5 export requires an axis-aligned grid; native rotated results remain available in memory.')
    attrs = dict(FILE_TYPE='timeseries', UNIT='m', LENGTH=result.grid.shape[0], WIDTH=result.grid.shape[1],
        X_FIRST=c, Y_FIRST=f, X_STEP=a, Y_STEP=e, CRS=result.grid.crs, REF_DATE=result.provenance['reference_date'],
        V3_COMPONENT_MODEL='ASC/DESC E/U with N=0', V3_LOS_CONVERSION_REQUIRED='no', V3_DATUM='relative common date and common area')
    crs = CRS(result.grid.crs)
    if crs.to_epsg():
        attrs['EPSG'] = str(crs.to_epsg())
    attrs['X_UNIT'] = attrs['Y_UNIT'] = 'degrees' if crs.is_geographic else crs.axis_info[0].unit_name
    paths = {}
    for component, values in (('east', result.east), ('up', result.up)):
        path = folder / ('timeseries_'+component+'.h5')
        with h5py.File(path, 'w') as h:
            h.attrs.update(attrs); h.attrs['V3_COMPONENT'] = component
            h.create_dataset('date', data=np.asarray(result.dates, dtype='S8'))
            h.create_dataset('timeseries', data=values, compression='gzip').attrs['UNIT'] = 'm'
        paths[component] = str(path)
    path = folder/'fusion_audit.h5'
    with h5py.File(path, 'w') as h:
        h.attrs['schema'] = 'SatelliteStudioV3.multigeometry/1'
        for name, data in (('valid', result.valid), ('support_mask', result.support_mask), ('reference_mask', result.reference_mask),
                           ('condition_number', result.condition_number), ('asc_referenced', result.asc_referenced),
                           ('desc_referenced', result.desc_referenced), ('interval_valid', result.interval_valid),
                           ('increment_east', result.increments_east), ('increment_up', result.increments_up)):
            h.create_dataset(name, data=data, compression='gzip')
        h.create_dataset('interval_start', data=np.asarray(result.dates[:-1], dtype='S8'))
        h.create_dataset('interval_end', data=np.asarray(result.dates[1:], dtype='S8'))
        if dem is not None:
            if np.shape(dem) != result.grid.shape:
                raise ValueError('DEM grid differs from result.')
            h.create_dataset('height', data=dem, compression='gzip')
    paths['audit'] = str(path)
    provenance = dict(result.provenance)
    if dem_metadata:
        provenance['terrain'] = dem_metadata
    provenance['exported_files'] = {Path(v).name: _file_fingerprint(v) for v in paths.values()}
    path = folder/'provenance.json'
    path.write_text(json.dumps(provenance, indent=2, ensure_ascii=False, allow_nan=False), encoding='utf-8')
    paths['provenance'] = str(path)
    return paths
