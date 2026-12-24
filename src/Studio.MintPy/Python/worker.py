"""Fixed scientific calls. The host supplies data through a private working directory."""
import json
from importlib import import_module
from importlib.metadata import version
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))


def check_background():
    if sys.stdin.isatty() or sys.stdout.isatty() or sys.stderr.isatty():
        raise RuntimeError('The scientific worker requires non-interactive pipes.')
    if os.environ.get('MPLBACKEND') != 'Agg' or os.environ.get('QT_QPA_PLATFORM') != 'offscreen':
        raise RuntimeError('Non-interactive graphics backends are required.')
    if os.name == 'nt':
        import ctypes
        console = ctypes.windll.kernel32.GetConsoleWindow
        console.restype = ctypes.c_void_p
        handle = console()
        if handle and ctypes.windll.user32.IsWindowVisible(ctypes.c_void_p(handle)):
            raise RuntimeError('The scientific worker cannot use a visible console.')
        foreground = ctypes.windll.user32.GetForegroundWindow
        foreground.restype = ctypes.c_void_p
        owner = ctypes.c_ulong()
        ctypes.windll.user32.GetWindowThreadProcessId(ctypes.c_void_p(foreground()), ctypes.byref(owner))
        if owner.value == os.getpid():
            raise RuntimeError('The scientific worker cannot own the foreground window.')


def background_only():
    check_background()

    # All supported science uses in-process APIs. In particular the optional Git
    # probe inside mintpy.version must not launch another console application.
    def no_external_commands(event, args):
        if event in ('subprocess.Popen', 'os.system', 'os.startfile', 'os.spawn', 'os.exec', 'os.posix_spawn'):
            raise PermissionError('External commands are disabled inside the scientific worker.')

    sys.addaudithook(no_external_commands)
    print('Background worker: non-interactive pipes, Agg, offscreen.', flush=True)


def versions():
    from osgeo import gdal
    import mintpy
    import numpy as np

    for dependency in ("h5py", "pyproj", "rasterio"):
        import_module(dependency)

    if (sys.version_info[:2] != (3, 11) or version('mintpy') != '1.6.4'
            or mintpy.__version__ != '1.6.4' or int(np.__version__.split('.')[0]) >= 2):
        raise ValueError('Expected Python 3.11, MintPy 1.6.4 and NumPy 1.x.')
    return dict(pythonVersion=sys.version.split()[0], mintPyVersion=mintpy.__version__,
                gdalVersion=gdal.VersionInfo('RELEASE_NAME'))


def inspect_hyp3(folder):
    from studio_check.scanner import scan
    from studio_check.identify import pair_parts

    report = scan(folder)
    pairs = []
    for path in report['pairs']:
        stem, variant = pair_parts(path)
        pairs.append(dict(path=path, stem=stem, variant=variant))
    return dict(status=report['status'], pairs=pairs, dates=report['dates'],
                sources=list(report['fingerprint']),
                width=report['width'], height=report['height'], messages=report['messages'],
                directions=[g['evidence'].get('direction', '') for g in report['groups']])


def inspect_nisar(files):
    from studio_nisar.products import batch_check, inspect

    products = [inspect(path) for path in files]
    check = batch_check(products)
    height, width = products[0].layers[0].shape
    return dict(kind=check['kind'], fileCount=check['count'], dates=check['dates'],
                width=width, height=height, timeSeriesReady=check['time_series_ready'])


def displacement(folder, version):
    import h5py
    import numpy as np

    def finite(dataset):
        if dataset.ndim not in (2, 3) or 0 in dataset.shape:
            return False
        height, width = dataset.shape[-2:]
        columns = min(width, 262144)
        rows = 262144 // columns
        for prefix in np.ndindex(dataset.shape[:-2]):
            for y in range(0, height, rows):
                for x in range(0, width, columns):
                    window = prefix + (slice(y, y + rows), slice(x, x + columns))
                    if np.isfinite(dataset[window]).any():
                        return True
        return False

    with h5py.File(folder / 'timeseries.h5', 'r') as file:
        series = file['timeseries']
        count, height, width = series.shape
        dates = [item.decode('ascii') for item in file['date'][:]]
        has_series = count == len(dates) and finite(series)
        row = int(file.attrs['REF_Y']) if 'REF_Y' in file.attrs else None
        col = int(file.attrs['REF_X']) if 'REF_X' in file.attrs else None
        date = file.attrs.get('REF_DATE')
        if isinstance(date, bytes):
            date = date.decode('ascii')
    with h5py.File(folder / 'velocity.h5', 'r') as file:
        velocity = file['velocity']
        has_velocity = velocity.shape == (height, width) and finite(velocity)
    return dict(engineVersion=version, width=width, height=height, dates=dates,
                hasVelocity=has_velocity, hasTimeSeries=has_series,
                refRow=row, refColumn=col, refDate=None if date is None else str(date))


def guard_empty_histogram(version):
    """MintPy 1.6.4 requests a zero-bin PNG even with mintpy.plot=no.

    Its closure calculation and mask have already been committed at this
    point. Do not change the mask or hide any failure of the calculation.
    """
    if version != '1.6.4':
        return
    import h5py
    import numpy as np
    from mintpy.utils import plot

    original = plot.plot_num_triplet_with_nonzero_integer_ambiguity

    def render(path, *args, **kwargs):
        with h5py.File(path, 'r') as file:
            counts = file['mask'][:]
        if np.any(counts == 0) and np.all((counts == 0) | np.isnan(counts)):
            print('Closure counts are all zero. Numeric HDF5 retained. Skipped zero-bin diagnostic PNG.')
            return
        return original(path, *args, **kwargs)

    plot.plot_num_triplet_with_nonzero_integer_ambiguity = render


def run_hyp3(folder, version):
    import hyp3_compat
    from mintpy.cli.smallbaselineApp import main as sbas

    hyp3_compat.install()
    guard_empty_histogram(version)
    os.chdir(folder)
    sbas([str(folder / 'studio.cfg'), '--dir', str(folder), '--end', 'velocity'])
    return displacement(folder, version)


def run_sme2(request):
    import h5py
    import rasterio
    from studio_nisar.products import inspect
    from studio_nisar.analysis import analyze_sme2

    products = [inspect(path) for path in request['files']]
    result = analyze_sme2(products, request['folder'], request['area'], request['qualityOnly'])
    folder = Path(result['folder'])
    with h5py.File(folder / 'soil_moisture.h5', 'r') as file:
        count, height, width = file['soilMoisture'].shape
        dates = [item.decode('utf-8') for item in file['date'][:]]
        if count != len(dates) or file.attrs['UNIT'] != 'm^3/m^3':
            raise ValueError('Invalid SME2 time series or units.')
    with rasterio.open(folder / 'latest_soil_moisture.tif') as tif:
        if tif.shape != (height, width) or not tif.crs:
            raise ValueError('SME2 GeoTIFF grid differs from the time series.')
    return dict(name=folder.name, dates=dates, width=width, height=height)


def run_gunw(request, version):
    import rasterio
    from pyproj import Transformer
    from studio_nisar.gunw import run
    from studio_nisar.products import batch_check, inspect, selection

    products = [inspect(path) for path in request['files']]
    check = batch_check(products)
    if check['kind'] != 'GUNW' or not check['time_series_ready']:
        raise ValueError('The staged GUNW observations are not connected.')
    area = request['area']
    layer = next(layer for layer in products[0].layers if layer.path.endswith('/unwrappedPhase'))
    selection(layer, area)
    with rasterio.open(request['demFile']) as dem:
        if dem.driver != 'GTiff' or not dem.crs or dem.count != 1:
            raise ValueError('Use a single-band GeoTIFF DEM with a declared CRS.')
        w, s, e, n = Transformer.from_crs(4326, dem.crs, always_xy=True).transform_bounds(*area, densify_pts=21)
        if not (dem.bounds.left <= w and dem.bounds.right >= e and dem.bounds.bottom <= s and dem.bounds.top >= n):
            raise ValueError('The DEM does not cover the selected area.')

    folder = Path(request['folder'])
    parts = layer.path.split('/')
    manifest = folder / 'request.json'
    inputs = dict(version='2.0.0', kind='GUNW', inputs=[product.record() for product in products],
                  dem=request['demFile'], dem_vertical_datum='ellipsoid; declared by user',
                  aoi_wgs84=area, frequency=next(p[-1] for p in parts if p.startswith('frequency')),
                  polarization=parts[-2], corrections=request['corrections'], dem_error=request['demError'],
                  loader_commit='9e0d46b2593483ba89452102efd21c1575662190')
    with manifest.open('x', encoding='utf-8') as output:
        json.dump(inputs, output, ensure_ascii=False, allow_nan=False)
    guard_empty_histogram(version)
    run(folder, inputs)
    return displacement(folder, version)


def main():
    background_only()
    scratch = Path.cwd()
    operation, = sys.argv[1:]
    request = json.loads((scratch / 'request.json').read_text(encoding='utf-8'))
    info = versions()
    print(f"MintPy {info['mintPyVersion']} / {operation}", flush=True)
    if operation == 'Probe':
        response = info
    elif operation == 'InspectHyP3':
        response = inspect_hyp3(request['folder'])
    elif operation == 'InspectNisar':
        response = inspect_nisar(request['files'])
    elif operation == 'RunHyP3':
        response = run_hyp3(Path(request['folder']), info['mintPyVersion'])
    elif operation == 'RunSme2':
        response = run_sme2(request)
    elif operation == 'RunGunw':
        response = run_gunw(request, info['mintPyVersion'])
    else:
        raise ValueError('Unknown scientific operation.')
    check_background()
    if any(name.startswith(('PySide', 'PyQt')) for name in sys.modules):
        raise RuntimeError('The scientific worker cannot load a Qt runtime.')
    with (scratch / 'response.json').open('x', encoding='utf-8') as output:
        json.dump(response, output, ensure_ascii=False, allow_nan=False)


if __name__ == '__main__':
    main()
