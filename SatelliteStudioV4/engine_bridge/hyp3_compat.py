"""Rasterio reader compatibility for the user's Windows HyP3 workflow.

Applied only in the external engine process, on explicit HyP3 requests.
"""
import numpy as np
import rasterio
from rasterio.windows import Window


def install():
    from mintpy.utils import readfile

    def metadata(fname):
        with rasterio.open(fname) as ds:
            t = ds.transform
            if t.b or t.d:
                raise ValueError('HyP3 inputs must be north-up rasters (no rotation).')
            types = {'uint8': 'byte', 'int16': 'short', 'uint16': 'ushort',
                     'int32': 'int', 'uint32': 'uint', 'float32': 'float',
                     'float64': 'double', 'complex64': 'cfloat'}
            meta = dict(WIDTH=ds.width, LENGTH=ds.height, BANDS=ds.count,
                        DATA_TYPE=types.get(ds.dtypes[0], ds.dtypes[0]), INTERLEAVE='BIL',
                        X_FIRST=t.c, Y_FIRST=t.f, X_STEP=t.a, Y_STEP=t.e, NoDataValue=ds.nodata)
            if ds.crs:
                epsg = ds.crs.to_epsg()
                if epsg:
                    meta['EPSG'] = str(epsg)
                meta['X_UNIT'] = meta['Y_UNIT'] = 'degrees' if ds.crs.is_geographic else 'meters'
                if epsg and 32601 <= epsg <= 32660:
                    meta['UTM_ZONE'] = f'{epsg - 32600}N'
                elif epsg and 32701 <= epsg <= 32760:
                    meta['UTM_ZONE'] = f'{epsg - 32700}S'
            return readfile.standardize_metadata(meta)

    def read(fname, box=None, band=1, cpx_band='phase', xstep=1, ystep=1):
        with rasterio.open(fname) as ds:
            box = box or (0, 0, ds.width, ds.height)
            data = ds.read(band, window=Window(box[0], box[1], box[2]-box[0], box[3]-box[1]))
        if np.iscomplexobj(data):
            data = (data.real if cpx_band.startswith('real') else data.imag if cpx_band.startswith('imag')
                    else np.angle(data) if cpx_band.startswith('pha') else np.abs(data))
        if xstep * ystep > 1:
            data = data[int(ystep/2)::ystep, int(xstep/2)::xstep]
            data = data[:int((box[3]-box[1])/ystep), :int((box[2]-box[0])/xstep)]
        return data

    readfile.read_gdal_vrt = metadata
    readfile.read_gdal = read
