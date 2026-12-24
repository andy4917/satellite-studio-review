"""Windowed SME2 calculation with date-specific evidence for every retained or excluded cell."""
import csv
from contextlib import ExitStack
from datetime import datetime, timezone
import json
from pathlib import Path
import uuid

from affine import Affine
import h5py
import numpy as np
from pyproj import Transformer
import rasterio

from studio_nisar.products import batch_check, check_retrieval_quality, clean, quality_valid, selection


TILE = 256
LAYER = '/science/LSAR/SME2/grids/soilMoisture'
MISSING, OUTSIDE, RETRIEVAL, SURFACE, UNKNOWN, RECOMMENDED = range(1, 7)


def tiles(height, width):
    for y in range(0, height, TILE):
        for x in range(0, width, TILE):
            yield slice(y, min(height, y + TILE)), slice(x, min(width, x + TILE))


def check_tiles(ds):
    if ds.chunks and np.prod(ds.chunks, dtype=object) * ds.dtype.itemsize > 32 * 1024**2:
        raise ValueError('A single decompressed SME2 chunk exceeds the working memory per layer.')


def read_tile(src, layer, window, transform, area, outside):
    raw = clean(src[layer.path], window)
    values = {}
    for name, path in [('retrievalQualityFlag', layer.quality), ('surfaceQualityFlag', layer.surface_quality),
                       ('soilMoistureUncertainty', layer.uncertainty)]:
        if path:
            field = clean(src[path], window)
            if name.endswith('Flag'):
                valid = field[np.isfinite(field)]
                if np.any((valid < 0) | (valid > 4294967295) | (valid != np.trunc(valid))):
                    raise ValueError('Invalid SME2 quality flag.')
            values[name] = field

    status = np.full(raw.shape, RECOMMENDED, dtype='u1')
    if layer.surface_quality:
        surface = values['surfaceQualityFlag']
        status[~np.isfinite(surface) | (surface != 0)] = SURFACE
    if layer.quality and layer.quality_rule != 'unknown':
        status[~quality_valid(values['retrievalQualityFlag'], layer.quality_rule)] = RETRIEVAL
    else:
        status[status == RECOMMENDED] = UNKNOWN
    status[~np.isfinite(raw)] = MISSING
    if area and outside is None:
        rs, cs = window
        lon, lat = transform.transform(*np.meshgrid(layer.x[cs], layer.y[rs]), errcheck=True, inplace=True)
        west, south, east, north = area
        outside = (lon < west) | (lon > east) | (lat < south) | (lat > north)
    if outside is not None:
        status[outside] = OUTSIDE
        raw[outside] = np.nan
        for value in values.values():
            value[outside] = np.nan
    return raw, status, values


def summarize(values, counts, mean, m2, low, high):
    valid = values[np.isfinite(values)]
    if not valid.size:
        return counts, mean, m2, low, high
    n = int(valid.size)
    center = float(valid.mean(dtype='f8'))
    diff = center - mean
    total = counts + n
    delta = valid.astype('f8') - center
    return (total, mean + diff * n / total,
            m2 + float(np.sum(delta * delta)) + diff * diff * counts * n / total,
            min(low, float(valid.min())), max(high, float(valid.max())))


def store_cube(products, layers, folder, rs, cs, area, quality, profile):
    rows, cols = rs.stop - rs.start, cs.stop - cs.start
    shape = len(products), rows, cols
    chunks = (1, min(TILE, rows), min(TILE, cols))
    first = layers[0]
    affine = first.transform * Affine.translation(cs.start, rs.start)
    transform = Transformer.from_crs(first.epsg, 4326, always_xy=True) if area else None
    summaries = []
    with ExitStack() as files, h5py.File(folder / 'soil_moisture.h5', 'x', rdcc_nbytes=1024**2) as out:
        out.attrs.update(FILE_TYPE='soilMoisture', UNIT='m^3/m^3', EPSG=str(first.epsg),
                         QUALITY_POLICY=profile, QUALITY_STATUS_VERSION='1',
                         X_FIRST=affine.c, Y_FIRST=affine.f, X_STEP=affine.a, Y_STEP=affine.e,
                         WIDTH=cols, LENGTH=rows)
        out.create_dataset('date', data=np.asarray([p.date.encode('ascii') for p in products]))
        modes = [({'recommended_bit0': 2, 'clear': 1}.get(l.quality_rule, 0) if l.quality else 0) +
                 (4 if l.surface_quality else 0) for l in layers]
        out.create_dataset('qualityRule', data=np.asarray(modes, dtype='u1'))
        out.create_dataset('xCoordinates', data=first.x[cs])
        out.create_dataset('yCoordinates', data=first.y[rs])
        arrays = [('soilMoisture', 'f4'), ('qualityStatus', 'u1')]
        if quality:
            arrays.append(('soilMoistureRaw', 'f4'))
        flag_dtypes = {'retrievalQualityFlag': 'f4', 'surfaceQualityFlag': 'f4'}
        for product, layer in zip(products, layers):
            with h5py.File(product.file, 'r') as src:
                for name, path in [('retrievalQualityFlag', layer.quality), ('surfaceQualityFlag', layer.surface_quality)]:
                    if path and src[path].dtype.itemsize > 2:
                        flag_dtypes[name] = 'f8'
        for name, attr, code in [('retrievalQualityFlag', 'quality', flag_dtypes['retrievalQualityFlag']),
                                 ('surfaceQualityFlag', 'surface_quality', flag_dtypes['surfaceQualityFlag']),
                                 ('soilMoistureUncertainty', 'uncertainty', 'f4')]:
            if any(getattr(layer, attr) for layer in layers):
                arrays.append((name, code))
        data = {name: out.create_dataset(name, shape, dtype=dtype, chunks=chunks, compression='gzip', compression_opts=1,
                                         shuffle=dtype != 'u1',
                                         fillvalue=0 if dtype == 'u1' else np.nan)
                for name, dtype in arrays}
        def raster(name):
            dst = files.enter_context(rasterio.open(folder / name, 'w', driver='GTiff', height=rows, width=cols,
                                       count=1, dtype='float32', crs=first.epsg, transform=affine, nodata=np.nan,
                                       compress='deflate', zlevel=1, tiled=True, blockxsize=TILE, blockysize=TILE))
            dst.set_band_unit(1, 'm^3/m^3')
            dst.update_tags(SOURCE='NISAR SME2', QUALITY_POLICY=profile)
            return dst

        latest = raster('latest_soil_moisture.tif')
        delta = raster('change_last_minus_first.tif') if len(products) > 1 else None
        for i, (product, layer) in enumerate(zip(products, layers)):
            print(f'SME2 {i + 1}/{len(products)} {product.date}', flush=True)
            product.unchanged()
            stats = (0, 0., 0., np.inf, -np.inf)
            reasons = np.zeros(7, dtype='i8')
            with h5py.File(product.file, 'r', rdcc_nbytes=1024**2) as src:
                sources = {p: src[p] for p in (layer.path, layer.quality, layer.surface_quality, layer.uncertainty) if p}
                for channel in sources.values():
                    check_tiles(channel)
                for row, col in tiles(rows, cols):
                    window = (slice(rs.start + row.start, rs.start + row.stop),
                              slice(cs.start + col.start, cs.start + col.stop))
                    outside = data['qualityStatus'][0, row, col] == OUTSIDE if area and i else None
                    values, status, detail = read_tile(sources, layer, window, transform, area, outside)
                    index = i, row, col
                    for name, arr in detail.items():
                        data[name][index] = arr
                    data['qualityStatus'][index] = status
                    reasons += np.bincount(status.ravel(), minlength=7)
                    if quality:
                        data['soilMoistureRaw'][index] = values
                        values[status != RECOMMENDED] = np.nan
                    values = values.astype('f4')
                    data['soilMoisture'][index] = values
                    stats = summarize(values, *stats)
                    if i == len(products) - 1:
                        tile = (row.start, row.stop), (col.start, col.stop)
                        latest.write(values, 1, window=tile)
                        if delta is not None:
                            delta.write(values - data['soilMoisture'][0, row, col], 1, window=tile)
            count, mean, m2, low, high = stats
            summaries.append(dict(date=product.date, n=count, mean=mean if count else None,
                                  std=float(np.sqrt(m2 / count)) if count else None,
                                  min=low if count else None, max=high if count else None,
                                  qualityCounts=reasons[1:].tolist()))
    return summaries


def analyze_sme2(products, root, area, quality):
    check = batch_check(products)
    if check['kind'] != 'SME2':
        raise ValueError('Expected NISAR SME2 observations.')
    products = sorted(products, key=lambda p: p.date)
    layers = [next(l for l in p.layers if l.path == LAYER) for p in products]
    if any(not layer.same_grid(layers[0]) for layer in layers):
        raise ValueError('SME2 grids differ.')
    if quality:
        for layer in layers:
            check_retrieval_quality(layer)
    rs, cs = selection(layers[0], area)
    if (rs.stop - rs.start) * (cs.stop - cs.start) > 20_000_000:
        raise ValueError('Reduce the selected SME2 area to 20,000,000 cells.')
    folder = Path(root) / ('sme2_' + uuid.uuid4().hex)
    folder.mkdir()
    profile = 'recommended' if quality else 'all finite retrievals, including flagged'
    started = datetime.now(timezone.utc)
    summaries = store_cube(products, layers, folder, rs, cs, area, quality, profile)
    with (folder / 'area_summary.csv').open('x', newline='', encoding='utf-8-sig') as file:
        writer = csv.DictWriter(file, fieldnames=['date', 'n', 'mean', 'std', 'min', 'max'], extrasaction='ignore')
        writer.writeheader()
        writer.writerows(summaries)
    filters = [dict(date=p.date, retrieval=l.quality, rule=l.quality_rule, surface=l.surface_quality)
               for p, l in zip(products, layers)]
    manifest = dict(version='2.1.0', method='Native SME2 surface moisture; no retrieval recalculation',
                    aoi_wgs84=area, quality_rule=profile, quality_filters=filters, layer_path=LAYER, unit='m³/m³',
                    qualityCodes=['missing', 'outside', 'retrieval', 'surface', 'unknown', 'recommended'],
                    inputs=[p.record() for p in products], status='completed', summary=summaries,
                    start=started.isoformat(), finished=datetime.now(timezone.utc).isoformat())
    with (folder / 'provenance.json').open('x', encoding='utf-8') as output:
        json.dump(manifest, output, ensure_ascii=False, allow_nan=False)
    return dict(folder=str(folder))
