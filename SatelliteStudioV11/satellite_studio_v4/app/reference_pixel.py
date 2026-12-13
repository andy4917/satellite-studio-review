"""Read the spatial zero of the selected MintPy result without changing it."""
from math import isfinite

from pyproj import Transformer
from pyproj.exceptions import ProjError


def reference_pixel(info, dataset):
    shape = info.shapes.get(dataset, ())
    if len(shape) < 2:
        return None
    try:
        row, column = (float(info.attrs[key]) for key in ('REF_Y', 'REF_X'))
    except (KeyError, TypeError, ValueError, OverflowError):
        return None
    if not (row.is_integer() and column.is_integer() and
            0 <= row < shape[-2] and 0 <= column < shape[-1]):
        return None
    row, column = int(row), int(column)
    geographic = None
    try:
        if info.transform is not None and info.crs:
            x, y = info.transform * (column + .5, row + .5)
            lon, lat = Transformer.from_crs(info.crs, 4326, always_xy=True).transform(x, y, errcheck=True)
        else:
            lon, lat = float(info.attrs['REF_LON']), float(info.attrs['REF_LAT'])
        if isfinite(lon) and isfinite(lat) and abs(lon) <= 180 and abs(lat) <= 90:
            geographic = (lon, lat)
    except (KeyError, TypeError, ValueError, OverflowError, ProjError):
        pass
    return row, column, geographic
