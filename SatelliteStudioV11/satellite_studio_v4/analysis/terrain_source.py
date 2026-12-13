"""Terrain backgrounds are independent of the solved displacement components."""
from pathlib import Path
import h5py
import numpy as np
from .multigeometry import grid_from_mintpy, resample_bilinear, _text, _file_fingerprint


def geometry_terrain(path, target):
    path = Path(path)
    with h5py.File(path, 'r') as h:
        if 'height' not in h:
            raise ValueError('The matching MintPy geometry has no terrain height.')
        values = np.asarray(h['height'][...], dtype=float)
        attrs = {k: _text(v) for k, v in h.attrs.items()}
        grid = grid_from_mintpy(attrs, values.shape, crs=attrs.get("CRS"))
    height, valid = resample_bilinear(values, grid, target, np.isfinite(values))
    height[~valid] = np.nan
    if not valid.any():
        raise ValueError('MintPy terrain does not overlap the result grid.')
    return height, dict(path=str(path.resolve()), sha256=_file_fingerprint(path),
        product='MintPy geometry height', vertical_datum='Inherited from source DEM',
        dataset='height', role='Visualization baseline only; E/U unchanged')
