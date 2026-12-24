"""Typed observations and lossless preparation of private MintPy input copies."""
from datetime import datetime
import json
import math
from pathlib import Path

from affine import Affine
import h5py
import numpy as np
from pyproj import CRS, Transformer
import rasterio
from rasterio.windows import Window

from studio_check.identify import hyp3_name, pair_parts, text_fields
from studio_check.network import check_network
from studio_check.scanner import scan


def coverage(epsg, bounds):
    left, bottom, right, top = bounds
    west, south, east, north = Transformer.from_crs(epsg, 4326, always_xy=True).transform_bounds(
        left, bottom, right, top, densify_pts=21, errcheck=True)
    return dict(epsg=epsg, left=left, bottom=bottom, right=right, top=top,
                geographic=dict(west=west, south=south, east=east, north=north))


def pair_details(report):
    grid = report['grid']
    area = None
    if grid.get('common_bounds') and grid.get('reference', {}).get('crs'):
        epsg = CRS.from_user_input(grid['reference']['crs']).to_epsg()
        if epsg:
            area = coverage(epsg, grid['common_bounds'])
    pairs = []
    for name in report['pairs']:
        stem, _ = pair_parts(name)
        info = hyp3_name(stem)
        baseline = None
        try:
            fields = text_fields(Path(name).with_name(stem + '.txt'))
            heading = float(fields['Heading']) % 360. - 360.
            orbit = 'ASCENDING' if abs(heading) < 90 else 'DESCENDING'
            if orbit != fields.get('ReferencePassDirection', '').upper():
                report['messages'].append(dict(code='ORBIT_HEADING', message=f'Heading disagrees with pass direction for {stem}.'))
            value = float(fields['Baseline'])
            if math.isfinite(value):
                baseline = value
        except (ValueError, KeyError, OSError):
            pass
        dates = info['dates'] if info else (None, None)
        pairs.append(dict(product=stem, first=dates[0], second=dates[1], baseline=baseline))
    components = sum(g['network']['component_count'] for g in report['groups'] if g.get('network'))
    return dict(gridStatus=grid['status'], commonArea=area, networkComponents=components,
                componentPairs=report['component_count'], hasIncidence='incAngleFile' in report['geometry'],
                hasAzimuth='azAngleFile' in report['geometry'], pairs=pairs)


def product_details(products):
    first = products[0]
    layer = first.layers[0]
    corrections = []
    flags = False
    if first.kind == 'SME2':
        flags = all(p.layers[0].quality and p.layers[0].quality_rule != 'unknown' for p in products)
    else:
        inlet = layer.path.rsplit('/', 1)[0]
        radar = '/science/LSAR/GUNW/metadata/radarGrid/'
        available = dict(ionosphere=[inlet + '/ionospherePhaseScreen'],
                         troposphere=[radar + 'wetTroposphericPhaseScreen', radar + 'hydrostaticTroposphericPhaseScreen'],
                         tides=[radar + 'slantRangeSolidEarthTidesPhase'])
        for product in products:
            with h5py.File(product.file, 'r') as h:
                available = {name: keys for name, keys in available.items() if all(key in h for key in keys)}
        corrections = list(available)
    meta = first.metadata
    return dict(track=meta['trackNumber'], frame=meta['frameNumber'], orbit=meta['orbitPassDirection'],
                coverage=coverage(layer.epsg, layer.bounds), hasRecommendedFlags=flags, corrections=corrections)


def crop_source(path, bounds, width, height, epsg):
    target = path.with_suffix('.subset')
    with rasterio.open(path) as src:
        if src.crs.to_epsg() != epsg:
            raise ValueError('The source EPSG changed since inspection.')
        start = ~src.transform * (bounds[0], bounds[3])
        x, y = map(round, start)
        if (abs(start[0] - x) > 1e-6 or abs(start[1] - y) > 1e-6 or x < 0 or y < 0 or
                x + width > src.width or y + height > src.height):
            raise ValueError('A lossless crop must lie on the source lattice and inside every image.')
        if (x, y, width, height) == (0, 0, src.width, src.height):
            return
        transform = src.transform * Affine.translation(x, y)
        with rasterio.open(target, 'w', driver='GTiff', width=width, height=height, count=1, dtype=src.dtypes[0],
                           transform=transform, crs=src.crs, nodata=src.nodata, compress='deflate',
                           tiled=True, blockxsize=256, blockysize=256) as dst:
            for _, tile in dst.block_windows(1):
                source = Window(tile.col_off + x, tile.row_off + y, tile.width, tile.height)
                dst.write(src.read(1, window=source), 1, window=tile)
            dst.update_tags(**src.tags())
            if src.units[0]:
                dst.set_band_unit(1, src.units[0])
    target.replace(path)


def prepare_hyp3(folder, area, reference):
    staged = folder / 'inputs_source'
    report = scan(staged)
    spatial = report['grid']
    if spatial['status'] not in ('EXACT_MATCH', 'CROP_ONLY'):
        raise ValueError('HyP3 rasters require the same CRS, resolution and pixel lattice.')
    left, bottom, right, top = spatial['common_bounds']
    dx, dy = spatial['resolution']
    epsg = CRS.from_user_input(spatial['reference']['crs']).to_epsg()
    if not epsg:
        raise ValueError('HyP3 working rasters require a declared EPSG code.')
    width, height = spatial['width'], spatial['height']
    x0, y0 = 0, 0
    if area:
        w, s, e, n = Transformer.from_crs(4326, epsg, always_xy=True).transform_bounds(
            *area, densify_pts=21, errcheck=True)
        x0, x1 = max(0, math.ceil((w - left) / dx - 1e-7)), min(width, math.floor((e - left) / dx + 1e-7))
        y0, y1 = max(0, math.ceil((top - n) / dy - 1e-7)), min(height, math.floor((top - s) / dy + 1e-7))
        width, height = x1 - x0, y1 - y0
        if width < 1 or height < 1:
            raise ValueError('The selected area contains no complete common HyP3 cells.')
        left += dx * x0
        top -= dy * y0
    bounds = [left, top - dy * height, left + dx * width, top]
    if reference:
        reference = dict(row=reference['row'] - y0, column=reference['column'] - x0)
        if not (0 <= reference['row'] < height and 0 <= reference['column'] < width):
            raise ValueError('The reference cell lies outside the selected HyP3 area.')
    if area or spatial['status'] == 'CROP_ONLY':
        for path in sorted(staged.rglob('*.tif')):
            crop_source(path, bounds, width, height, epsg)
        report = scan(staged)
    grid = report['grid']
    if (report['status'] != 'READY' or grid['status'] != 'EXACT_MATCH' or grid['width'] != width or
            grid['height'] != height or not np.allclose(grid['common_bounds'], bounds, rtol=0, atol=1e-6 * max(dx, dy))):
        raise ValueError('The private HyP3 inputs do not match the selected common area.')
    return dict(row=y0, column=x0, width=width, height=height, coverage=coverage(epsg, bounds), reference=reference)


def validate_stack(folder, acquisitions):
    stack_path = folder / 'inputs/ifgramStack.h5'
    geometry = folder / 'inputs/geometryGeo.h5'
    with h5py.File(stack_path) as stack, h5py.File(geometry) as geo:
        count, height, width = stack['unwrapPhase'].shape
        if (count < 1 or stack['date'].shape != (count, 2) or stack['bperp'].shape != (count,) or
                stack['coherence'].shape != (count, height, width) or geo['height'].shape != (height, width)):
            raise ValueError('The prepared interferograms and geometry do not agree.')
        keep = stack['dropIfgram'][:].astype(bool) if 'dropIfgram' in stack else np.ones(count, dtype=bool)
        if keep.shape != (count,) or not np.all(np.isfinite(stack['bperp'][:][keep])):
            raise ValueError('Missing or non-finite perpendicular baseline in the active network.')
        dates = np.array([[x.decode('ascii') for x in pair] for pair in stack['date'][:]])
        active = [dict(path=str(i), dates=sorted(pair)) for i, pair in enumerate(dates[keep])]
        network = check_network(active)
        if network['status'] != 'PASS' or network['dates'] != [x.replace('-', '') for x in acquisitions]:
            raise ValueError('Loaded interferograms do not connect the checked acquisition dates.')
        for day in network['dates']:
            datetime.strptime(day, '%Y%m%d')
        return dict(width=width, height=height, dates=network['dates'], activePairs=int(keep.sum()),
                    baselineMin=float(stack['bperp'][:][keep].min()), baselineMax=float(stack['bperp'][:][keep].max()))


def write_validation(folder, result):
    with (folder / 'validation.json').open('x', encoding='utf-8') as file:
        json.dump(result, file, allow_nan=False, ensure_ascii=False)


def export_hdf_eos(folder, validation):
    """MintPy's HDF-EOS writer does not require a fabricated UNAVCO orbit for single bursts."""
    from mintpy.save_hdfeos5 import write_hdf5_file

    output = folder / 'displacement.he5'
    series = folder / 'timeseries.h5'
    with h5py.File(series, 'r') as source:
        metadata = {key: value for key, value in source.attrs.items()
                    if not key.lower().startswith(('mintpy.', 'isce.')) and
                    (key == 'UNIT' or '/' not in str(value).replace('\\', '/'))}
    metadata.update(FILE_TYPE='HDFEOS', processing_type='LOS_TIMESERIES',
                    first_date=datetime.strptime(validation['dates'][0], '%Y%m%d').date().isoformat(),
                    last_date=datetime.strptime(validation['dates'][-1], '%Y%m%d').date().isoformat())
    if 'track' in validation:
        metadata.update(mission='NISAR', relative_orbit=validation['track'], frame=validation['frame'])
    else:
        metadata.update(mission='S1')
    write_hdf5_file(metadata, str(output), str(series), str(folder / 'temporalCoherence.h5'),
                    str(folder / 'avgSpatialCoh.h5'), str(folder / 'maskTempCoh.h5'),
                    str(folder / 'inputs/geometryGeo.h5'))
    with h5py.File(output, 'r+') as result:
        observation = result['HDFEOS/GRIDS/timeseries/observation']
        dates = [d.decode('ascii') for d in observation['date'][:]]
        values = observation['displacement']
        if dates != validation['dates'] or values.shape != (
                len(dates), validation['height'], validation['width']):
            raise ValueError('HDF-EOS5 grid or dates differ from the processed observations.')
        # A zero LOS change is valid, including every point at its time origin.
        values.attrs['MissingValue'] = values.attrs['_FillValue'] = np.float32(np.nan)


def local_ionosphere(folder):
    from mintpy import iono_split_spectrum

    run = iono_split_spectrum.run_iono_split_spectrum

    def relative(options):
        # MintPy 1.6.4 splits absolute filenames on whitespace when it calls its own CLI.
        if not folder.samefile(Path.cwd()):
            raise ValueError('Ionospheric correction requires the private working directory.')
        for name in ('template_file', 'iono_stack_file', 'iono_file', 'dis_file', 'cor_dis_file'):
            path = Path(getattr(options, name)).resolve().relative_to(folder.resolve())
            setattr(options, name, str(path))
        run(options)

    iono_split_spectrum.run_iono_split_spectrum = relative


def local_weather(folder, dates, area):
    from contextlib import chdir
    from mintpy import tropo_pyaps3
    import pygrib

    # PyAPS reads three consecutive fields at each pressure level by position.
    levels = (1, 2, 3, 5, 7, 10, 20, 30, 50, 70, 100, 125, 150, 175, 200, 225,
              250, 300, 350, 400, 450, 500, 550, 600, 650, 700, 750, 775, 800,
              825, 850, 875, 900, 925, 950, 975, 1000)
    fields = [(level, name) for level in levels for name in ('z', 't', 'q')]
    with h5py.File(folder / 'inputs/ifgramStack.h5') as stack:
        hour = tropo_pyaps3.closest_weather_model_hour(stack.attrs['CENTER_LINE_UTC'])
    paths = []
    with chdir(folder):
        available = {tuple(p.stem.rsplit('_', 2)[-2:]): p for p in Path('weather').glob('*.grb')}
        for day in dates:
            path = available.get((day, hour))
            if path is None:
                raise ValueError(f'Missing local ERA5 file for {day} at {hour}:00 UTC.')
            with pygrib.open(str(path)) as records:
                if records.messages != len(fields):
                    raise ValueError('Expected 37 ERA5 pressure levels with geopotential, temperature and humidity.')
                timestamp = datetime.strptime(day + hour, '%Y%m%d%H')
                for index, ((level, name), record) in enumerate(zip(fields, records, strict=True)):
                    if (record.typeOfLevel != 'isobaricInhPa' or record.level != level or
                            record.shortName != name or record.validDate != timestamp):
                        raise ValueError(f'Incompatible ERA5 field or time at message {index + 1} for {day}.')
                    if index and record.md5GridSection != grid:
                        raise ValueError(f'Inconsistent ERA5 field grids for {day}.')
                    if index == 0:
                        grid = record.md5GridSection
                        south, north = sorted((record.latitudeOfFirstGridPointInDegrees,
                                               record.latitudeOfLastGridPointInDegrees))
                        west, east = record.longitudeOfFirstGridPointInDegrees, record.longitudeOfLastGridPointInDegrees
                        if east < west:
                            east += 360
                        if not (south <= area['south'] <= area['north'] <= north and
                                any(west <= area['west'] + delta <= area['east'] + delta <= east
                                    for delta in (-360, 0, 360))):
                            raise ValueError(f'ERA5 does not cover the selected area on {day}.')
            paths.append(str(path))

    def selected(grib_files, tropo_model='ERA5', **_):
        requested = [Path(p).stem.rsplit('_', 2)[-2:] for p in grib_files]
        if (tropo_model != 'ERA5' or not folder.samefile(Path.cwd()) or
                requested != [[date, hour] for date in dates]):
            raise ValueError('MintPy requested weather outside the verified local set.')
        return paths

    tropo_pyaps3.dload_grib_files = selected
