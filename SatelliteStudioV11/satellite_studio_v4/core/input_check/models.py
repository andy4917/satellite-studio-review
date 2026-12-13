from dataclasses import dataclass, asdict
import math
import rasterio
from rasterio.windows import Window


@dataclass(frozen=True)
class GridSpec:
    path: str
    crs: str | None
    width: int
    height: int
    transform: tuple
    bounds: tuple
    nodata: tuple
    dtypes: tuple
    band_count: int

    @classmethod
    def read(cls, path):
        # Header plus bounded samples: do not claim a full-file corruption scan.
        with rasterio.open(path) as ds:
            if ds.width < 1 or ds.height < 1 or ds.count < 1:
                raise ValueError('Empty raster')
            ds.read(1, window=Window(0, 0, 1, 1))
            ds.read(1, window=Window(ds.width-1, ds.height-1, 1, 1))
            return cls(str(path), ds.crs.to_string() if ds.crs else None,
                       ds.width, ds.height, tuple(ds.transform)[:6], tuple(ds.bounds),
                       tuple(None if v is None else 'NaN' if math.isnan(v) else v for v in ds.nodatavals),
                       tuple(ds.dtypes), ds.count)

    def to_dict(self):
        return asdict(self)


def issue(code, message, path='', severity='ERROR', action='Review or replace the affected input files.'):
    return {'code': code, 'severity': severity, 'message': message, 'file': str(path), 'action': action}
