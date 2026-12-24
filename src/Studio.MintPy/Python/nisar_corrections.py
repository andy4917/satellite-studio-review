"""Apply native GUNW phase screens to a NEW MintPy input stack only.

All screens use radians. NISAR's SET cube uses reference-minus-secondary
ground motion and therefore has the opposite sign from ref*conj(sec) IFG
ground-motion phase: ADD SET, SUBTRACT ionosphere and wet/dry troposphere.
Confirmed against ISCE3 solid_earth_tides.py and independent PySolid values.
The pinned official loader performs DEM-aware cube interpolation.
No screen is manufactured and no original observation is ever opened writable.
"""
from pathlib import Path
import json, shutil
import h5py
import numpy as np

STACKS={'ionosphere':'ionStack.h5','troposphere':'tropoStack.h5','tides':'setStack.h5'}
SIGNS={'ionosphere':-1,'troposphere':-1,'tides':1}

def check_dem_design(t,b):
    t=np.asarray(t,dtype=float);b=np.asarray(b,dtype=float)
    design=np.column_stack([np.ones_like(t),t,t*t,b]);norms=np.linalg.norm(design,axis=0)
    if len(t)<6 or not np.isfinite(design).all() or np.any(norms==0) or np.linalg.matrix_rank(design)<4 or np.linalg.cond(design/np.where(norms==0,1,norms))>1e6:
        raise ValueError('DEM residual is not identifiable independently of the temporal deformation model; add observations with different baselines')
    return design

def windows(shape):
    rows, cols = shape
    for row in range(0, rows, 256):
        for col in range(0, cols, 256):
            yield slice(row, min(row + 256, rows)), slice(col, min(col + 256, cols))


def support(source, screens, area):
    pairs = source['unwrapPhase'].shape[0]
    shape = (area[0].stop - area[0].start, area[1].stop - area[1].start)
    eligible = np.ones(shape, dtype=bool)
    total = np.zeros(shape, dtype=source['coherence'].dtype)
    count = np.zeros(shape, dtype='i4')
    for i in range(pairs):
        index = (i, *area)
        eligible &= np.isfinite(source['unwrapPhase'][index]) & (source['connectComponent'][index] > 0)
        for cube in screens.values():
            eligible &= np.isfinite(cube[index])
        values = source['coherence'][index]
        finite = np.isfinite(values)
        total[finite] += values[finite]
        count += finite
    available = eligible & (count > 0)
    np.divide(total, count, out=total, where=available)
    total[~available] = -np.inf
    return eligible, total


def process_tile(source, raw, screens, moments, area, eligible):
    for i in range(source['unwrapPhase'].shape[0]):
        index = (i, *area)
        phase = source['unwrapPhase'][index]
        phase[~eligible] = np.nan
        raw['unwrapPhase'][index] = phase
        corrected = phase.astype('f8')
        for name, cube in screens.items():
            screen = cube[index].astype('f8')
            corrected += SIGNS[name] * screen
            values = screen[eligible]
            if values.size:
                stats = moments[name]
                stats[0] = min(stats[0], float(values.min()))
                stats[1] = max(stats[1], float(values.max()))
                stats[2] += float(np.sum(values * values))
        source['unwrapPhase'][index] = corrected.astype('f4')
        for layer in ('connectComponent', 'coherence'):
            values = source[layer][index]
            values[~eligible] = 0
            source[layer][index] = values
            raw[layer][index] = values


def prepare(root, selected, verify_only=False):
    from contextlib import ExitStack

    root = Path(root)
    selected = list(selected)
    if len(set(selected)) != len(selected) or not selected or set(selected) - set(STACKS):
        raise ValueError('Unknown or duplicate GUNW correction')
    path = root / 'inputs/ifgramStack.h5'
    original = root / 'inputs/ifgramStack.original.h5'
    with ExitStack() as resources:
        raw = None
        if not verify_only:
            shutil.copy2(path, original)
            target = root / 'uncorrected/inputs'
            target.mkdir(parents=True)
            for name in ('ifgramStack.h5', 'geometryGeo.h5'):
                shutil.copy2(root / 'inputs' / name, target / name)
            raw = resources.enter_context(h5py.File(target / 'ifgramStack.h5', 'r+'))
        source = resources.enter_context(h5py.File(path, 'r' if verify_only else 'r+'))
        if 'NISAR_CORRECTIONS' in source.attrs:
            raise ValueError('Corrections already applied; start a new run')
        dates = source['date'][:]
        pairs, rows, cols = source['unwrapPhase'].shape
        screens = {}
        for name in selected:
            screen_file = root / 'inputs' / STACKS[name]
            if not screen_file.is_file():
                raise ValueError(f'{name}: requested native correction layer is missing')
            screen = resources.enter_context(h5py.File(screen_file, 'r'))
            if not np.array_equal(screen['date'][:], dates):
                raise ValueError(f'{name}: date pairs differ')
            for key in ('EPSG', 'X_FIRST', 'Y_FIRST', 'X_STEP', 'Y_STEP', 'WIDTH', 'LENGTH', 'WAVELENGTH'):
                if str(screen.attrs[key]) != str(source.attrs[key]):
                    raise ValueError(f'{name}: grid/metadata mismatch: {key}')
            cube = screen['unwrapPhase']
            if cube.shape != (pairs, rows, cols):
                raise ValueError(f'{name}: grid shape differs')
            screens[name] = cube

        moments = {name: [np.inf, -np.inf, 0.] for name in selected}
        best = -np.inf
        reference = rows * cols
        valid = 0
        for area in windows((rows, cols)):
            eligible, quality = support(source, screens, area)
            valid += int(eligible.sum())
            r, c = np.unravel_index(np.argmax(quality), quality.shape)
            candidate = (area[0].start + int(r)) * cols + area[1].start + int(c)
            score = quality[r, c]
            if score > best or (score == best and candidate < reference):
                best, reference = score, candidate
            if raw is not None:
                process_tile(source, raw, screens, moments, area, eligible)
        if not valid or not np.isfinite(best):
            raise ValueError('No common valid reference pixel across requested correction layers')
        if raw is not None:
            source.attrs['NISAR_CORRECTIONS'] = ','.join(selected)

    report = dict(selected=selected, common_valid_pixels=valid, reference_yx=list(divmod(reference, cols)),
                  reference_selection='maximum mean coherence on common valid support; not independently known stable')
    if verify_only:
        return report
    records = [dict(name=name, units='radians', operation='add' if SIGNS[name] > 0 else 'subtract',
                    min=low, max=high, rms=float(np.sqrt(squares / (valid * pairs))))
               for name, (low, high, squares) in moments.items()]
    report.update(screens=records, state='prepared', original_preserved=original.relative_to(root).as_posix(),
                  formula='corrected phase = original phase - ionosphere - (wet + hydrostatic troposphere) + NISAR solid Earth tides screen; selected terms only',
                  sign_source='https://github.com/isce-framework/isce3/blob/develop/python/packages/nisar/workflows/solid_earth_tides.py; ref*conj(sec) interferogram in cxx/isce3/signal/Crossmul.cpp',
                  source='https://nisar-docs.asf.alaska.edu/gunw/')
    (root / 'corrections.json').write_text(json.dumps(report, allow_nan=False, indent=2), encoding='utf-8')
    return report


def comparison(root, report):
    from osgeo import gdal, osr

    root = Path(root)
    gdal.UseExceptions()
    count = 0
    total = squares = 0.
    with (h5py.File(root / 'velocity.h5') as corrected,
          h5py.File(root / 'uncorrected/velocity.h5') as raw,
          h5py.File(root / 'maskTempCoh.h5') as cmask,
          h5py.File(root / 'uncorrected/maskTempCoh.h5') as umask):
        observed = corrected['velocity']
        baseline = raw['velocity']
        attrs = corrected.attrs
        if any(ds.shape != observed.shape for ds in (baseline, cmask['mask'], umask['mask'])):
            raise ValueError('Comparison grids differ')
        for key in ('REF_Y','REF_X','REF_DATE','START_DATE','END_DATE','EPSG','X_FIRST','Y_FIRST','X_STEP','Y_STEP'):
            if str(attrs.get(key)) != str(raw.attrs.get(key)):
                raise ValueError('Comparison grid, reference or period differs: ' + key)
        rows, cols = observed.shape
        driver = gdal.GetDriverByName('GTiff')
        dst = driver.Create(str(root / 'correction_velocity_change.tif'), cols, rows, 1, gdal.GDT_Float32,
                            options=['TILED=YES', 'COMPRESS=DEFLATE'])
        crs = osr.SpatialReference()
        crs.ImportFromEPSG(int(attrs['EPSG']))
        dst.SetProjection(crs.ExportToWkt())
        dst.SetGeoTransform((float(attrs['X_FIRST']), float(attrs['X_STEP']), 0,
                             float(attrs['Y_FIRST']), 0, float(attrs['Y_STEP'])))
        band = dst.GetRasterBand(1)
        band.SetNoDataValue(float('nan'))
        band.SetUnitType('m/year')
        for area in windows((rows, cols)):
            a, b = observed[area], baseline[area]
            valid = cmask['mask'][area].astype(bool) & umask['mask'][area].astype(bool) & np.isfinite(a) & np.isfinite(b)
            delta = np.where(valid, a - b, np.nan).astype('f4')
            band.WriteArray(delta, xoff=area[1].start, yoff=area[0].start)
            values = delta[valid].astype('f8')
            count += values.size
            total += float(np.sum(values))
            squares += float(np.sum(values * values))
        dst.SetMetadataItem('description', 'Corrected minus uncorrected LOS velocity; same reference, dates and grid; NOT accuracy against ground truth')
        dst.FlushCache()
        band = dst = None
    if not count:
        raise ValueError('No common valid output pixels for comparison')
    report.update(state='completed', comparison=dict(valid_pixels=count, mean_change_m_per_year=total / count,
                  rms_change_m_per_year=float(np.sqrt(squares / count)), ground_truth_accuracy=False))
    (root / 'corrections.json').write_text(json.dumps(report, allow_nan=False, indent=2), encoding='utf-8')
