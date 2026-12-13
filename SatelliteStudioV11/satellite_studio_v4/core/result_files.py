"""Discover viewable result files without scanning copied interferogram inputs."""
from pathlib import Path
import re

RASTER_SUFFIXES = {'.h5', '.he5', '.hdf5', '.tif', '.tiff'}
DOCUMENT_SUFFIXES = {'.png','.jpg','.jpeg','.pdf','.csv','.txt','.log','.cfg','.json','.xml','.kml','.kmz'}

# MintPy smallbaselineApp applies phase corrections in this order and appends one
# suffix per enabled step: [_LOD] [_SET] [_ion] [_tropHgt|_GACOS|_OPERA|_<weather model>] [_ramp] [_demErr].
# Defaults below are MintPy's values for "auto".
_MINTPY_AUTO = {
    'mintpy.solidEarthTides': 'no',
    'mintpy.ionosphericDelay.method': 'no',
    'mintpy.troposphericDelay.method': 'pyaps',
    'mintpy.troposphericDelay.weatherModel': 'ERA5',
    'mintpy.deramp': 'no',
    'mintpy.topographicResidual': 'yes',
}
_CHAIN = re.compile(r'^timeseries(?:_LOD)?(?:_SET)?(?:_ion)?(?:_[A-Za-z][A-Za-z0-9]*)?(?:_ramp)?(?:_demErr)?\.h5$')
_NOT_SERIES = ('_up.h5', '_east.h5', '_north.h5', '_horz.h5', '_vert.h5')


def run_settings(folder):
    """MintPy run settings; Studio's custom template overrides the effective one."""
    values = {}
    for name in ('smallbaselineApp.cfg', 'nisar.cfg', 'studio.cfg'):
        path = Path(folder)/name
        if path.is_file():
            try:
                text = path.read_text(encoding='utf-8-sig')
            except (OSError, UnicodeDecodeError):
                continue
            for line in text.splitlines():
                line = line.split('#', 1)[0].strip()
                if '=' in line:
                    key, value = line.split('=', 1)
                    values[key.strip()] = value.strip()
    return values


def _setting(values, key):
    value = values.get(key, 'auto').strip()
    if value.lower() in ('auto', ''):
        value = _MINTPY_AUTO[key]
    return value


_CORRECTION_KEYS = ('mintpy.solidEarthTides', 'mintpy.ionosphericDelay.method',
                    'mintpy.troposphericDelay.method', 'mintpy.deramp', 'mintpy.topographicResidual')


def _complete_template(values):
    """MintPy's own smallbaselineApp.cfg lists every step; a partial custom template does not."""
    return all(key in values for key in _CORRECTION_KEYS)


def _enabled(value):
    return value.strip().lower() not in ('no', 'false', 'none', '0', 'off')


def _correction_steps(values):
    """Return explicit enabled suffixes or None for unsupported settings."""
    steps = []
    for key in ('mintpy.solidEarthTides','mintpy.topographicResidual'):
        value = _setting(values,key).lower()
        if _enabled(value) and value not in ('yes','true','1','on'):
            return None
    ramp = _setting(values,'mintpy.deramp').lower()
    if _enabled(ramp) and not re.fullmatch(r'(?:linear|quadratic)(?:_range|_azimuth)?',ramp):
        return None
    if 'mintpy.solidEarthTides' in values and _enabled(_setting(values,'mintpy.solidEarthTides')):
        steps.append('SET')
    if 'mintpy.ionosphericDelay.method' in values:
        ion = _setting(values,'mintpy.ionosphericDelay.method').lower()
        if ion == 'split_spectrum':
            steps.append('ion')
        elif _enabled(ion):
            return None
    if 'mintpy.troposphericDelay.method' in values:
        method = _setting(values,'mintpy.troposphericDelay.method').lower()
        if method == 'pyaps':
            model = _setting(values,'mintpy.troposphericDelay.weatherModel')
            if not re.fullmatch(r'[A-Za-z][A-Za-z0-9]*',model):
                return None
            steps.append(model)
        elif method in ('height_correlation','gacos','opera'):
            steps.append({'height_correlation':'tropHgt','gacos':'GACOS','opera':'OPERA'}[method])
        elif _enabled(method):
            return None
    for key, name in [('mintpy.deramp','ramp'), ('mintpy.topographicResidual','demErr')]:
        if key in values and _enabled(_setting(values,key)):
            steps.append(name)
    return steps


def expected_timeseries_name(folder):
    """Final corrected time-series name MintPy writes for this run, or None without a template."""
    values = run_settings(folder)
    if not values:
        return None
    steps = _correction_steps({**_MINTPY_AUTO, **values})
    return None if steps is None else '_'.join(['timeseries', *steps]) + '.h5'


def final_timeseries(folder):
    """Return the run's final corrected cumulative time series.

    When the run template states every correction step, only the file matching the enabled
    corrections is accepted: an uncorrected or partially corrected series is never
    substituted. With no template, or one that leaves steps unstated, the existing
    series with the longest correction chain is used.
    """
    folder = Path(folder)
    values = run_settings(folder)
    required = _correction_steps(values)
    if required is None:
        return None
    expected = expected_timeseries_name(folder)
    if expected is not None:
        for name in (expected, expected.replace('timeseries', 'timeseries_LOD', 1)):
            if (folder/name).is_file():
                return folder/name
        if _complete_template(values):
            return None
    try:
        candidates = [p for p in folder.iterdir() if p.is_file() and _CHAIN.match(p.name)
                      and not p.name.endswith(_NOT_SERIES)
                      and set(required).issubset(p.stem.split('_')[1:])]
    except OSError:
        return None
    if not candidates:
        return None
    return max(candidates, key=lambda p: (p.name.count('_'), p.name))


def missing_timeseries_message(folder):
    if _correction_steps(run_settings(folder)) is None:
        return '지원하지 않는 보정 설정입니다. 최종 보정 시계열을 직접 선택하세요.'
    expected = expected_timeseries_name(folder)
    if expected is None or final_timeseries(folder) is not None:
        return ''
    return (f'설정된 보정이 모두 적용된 최종 시계열 {expected}을(를) 찾지 못했습니다. '
            '보정 전 시계열로 대신하지 않습니다. 분석 로그를 확인하거나 시계열 파일을 직접 선택하세요.')


def is_primary(path):
    path = Path(path)
    if path.name == 'velocity.h5':
        return True
    if not path.name.startswith('timeseries'):
        return False
    final = final_timeseries(path.parent)
    return final is not None and final.name == path.name


def is_intermediate_series(path):
    """A cumulative series of the correction chain that is not this run's final one.

    Such a file (for example the uncorrected timeseries.h5) must never be chosen on the
    user's behalf, even when the final series and velocity.h5 are both missing.
    """
    path = Path(path)
    if path.name == 'timeseries_before_dem_error.h5':
        return True
    if not _CHAIN.match(path.name) or path.name.endswith(_NOT_SERIES):
        return False
    final = final_timeseries(path.parent)
    return final is None or final.name != path.name


def preferred_names(folder):
    """Display preference for one run folder: final series, decompositions, velocity."""
    final = final_timeseries(folder)
    return tuple(([final.name] if final else []) + ['timeseries_up.h5', 'timeseries_east.h5', 'velocity.h5'])


def result_products(root):
    """Bounded directory listing, never walk original interferogram trees."""
    root=Path(root)
    folders=[root]+[root/name for name in ('inputs','geo','pic','figures','plots','uncorrected')]
    return sorted({p.resolve() for folder in folders if folder.is_dir() for p in folder.iterdir()
        if p.is_file() and p.suffix.lower() in RASTER_SUFFIXES|DOCUMENT_SUFFIXES},
        key=lambda p:(p.suffix.lower() not in RASTER_SUFFIXES,not is_primary(p),str(p)))


def discover_results(filename):
    file = Path(filename).resolve()
    root = file.parent
    if root.name in ('inputs', 'geo') and any((root.parent/name).exists()
                                              for name in ('studio.cfg', 'smallbaselineApp.cfg', 'velocity.h5', 'timeseries.h5')):
        root = root.parent
    files = {p for p in result_products(root) if p.suffix.lower() in RASTER_SUFFIXES}
    files.add(file)
    return root, sorted(files, key=lambda p: (not is_primary(p), str(p)))
