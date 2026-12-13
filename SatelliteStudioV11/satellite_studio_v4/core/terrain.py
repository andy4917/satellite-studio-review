"""DEM meshes built from source pixels. Display sampling never changes analysis."""
from pathlib import Path
import math
import h5py
import numpy as np
import rasterio
from rasterio.crs import CRS
from rasterio.warp import transform
from . import raster


def read_samples(info, dataset, index, step):
    if Path(info.path).suffix.lower() in ('.tif','.tiff'):
        with rasterio.open(info.path) as src:
            # Window rows bound temporary memory; select exact source pixels.
            h,w = src.height,src.width
            data = np.empty((len(range(0,h,step)),len(range(0,w,step))),dtype='float32')
            for i,row in enumerate(range(0,h,step)):
                a=src.read(int(dataset.split()[-1]),window=rasterio.windows.Window(0,row,w,1),masked=True)
                data[i]=a.astype('float32').filled(np.nan)[0,::step]
            return data
    with h5py.File(info.path,'r') as src:
        ds=src[dataset]
        a=ds[index,::step,::step] if ds.ndim==3 else ds[::step,::step]
        return raster.apply_view_mask(info,raster._valid(a,raster.hdf_attrs(info,ds)),slice(None,None,step),slice(None,None,step)).astype('float32')


def dem_candidates(info):
    p=Path(info.path)
    candidates=[p] if 'height' in info.datasets else []
    for folder in (p.parent,p.parent/'inputs',p.parent.parent/'inputs'):
        candidates.extend(folder/name for name in ('geometryGeo.h5','geo_geometryRadar.h5','geometryRadar.h5'))
    return list(dict.fromkeys(str(p) for p in candidates if p.is_file()))


def matching_dem(info,dataset,path):
    dem=raster.inspect(path)
    name='height' if 'height' in dem.datasets else dem.datasets[0]
    if len(dem.shapes[name])!=2:
        raise ValueError('DEM must be a 2D elevation raster.')
    if not info.crs or not info.transform or not dem.crs or not dem.transform:
        raise ValueError('3D terrain requires geocoded result and DEM coordinates. Geocode radar-coordinate data first.')
    if CRS.from_user_input(info.crs)!=CRS.from_user_input(dem.crs):
        raise ValueError('DEM and result CRS differ. Supply a matching DEM; this viewer does not resample analysis values.')
    if info.shapes[dataset][-2:]!=dem.shapes[name] or not np.allclose(tuple(info.transform),tuple(dem.transform),rtol=0,atol=1e-8):
        raise ValueError('DEM and result pixel grids differ. Choose geometry from this analysis or an exactly aligned DEM.')
    return dem,name


def prepare(info,dataset,index,dem_path=None,budget=1_000_000,height_unit='Auto'):
    errors=[]
    for path in [dem_path] if dem_path else dem_candidates(info):
        try:
            dem,dem_ds=matching_dem(info,dataset,path)
            break
        except ValueError as exc:
            errors.append(str(exc))
    else:
        raise ValueError('Choose DEM: no matching geocoded elevation raster found. '+(' '.join(errors[:1])))
    unit=str(dem.attrs.get('UNIT','')).lower()
    if Path(dem.path).suffix.lower() not in ('.tif','.tiff'):
        with h5py.File(dem.path,'r') as f:
            unit=str(raster.plain(f[dem_ds].attrs.get('UNIT',unit))).lower()
        if dem_ds=='height' and str(dem.attrs.get('FILE_TYPE'))=='geometry':
            unit='m'  # MintPy geometry height dataset contract, not a guessed CRS.
    unit=unit if height_unit=='Auto' else height_unit.lower()
    factors={'m':1.,'meter':1.,'meters':1.,'metre':1.,'metres':1.,'ft':.3048,'feet':.3048}
    if unit not in factors:
        raise ValueError('DEM elevation unit is unknown. Select m or ft explicitly in DEM units.')
    h,w=info.shapes[dataset][-2:]
    step=max(1,math.ceil(math.sqrt(h*w/budget)))
    z=read_samples(dem,dem_ds,0,step)*factors[unit]
    colors=read_samples(info,dataset,index,step)
    rows,cols=np.meshgrid(np.arange(0,h,step),np.arange(0,w,step),indexing='ij')
    t=info.transform
    x=t.c+(cols+.5)*t.a+(rows+.5)*t.b
    y=t.f+(cols+.5)*t.d+(rows+.5)*t.e
    crs=CRS.from_user_input(info.crs)
    if crs.is_projected:
        factor=crs.linear_units_factor[1]
        x=x*factor
        y=y*factor
        frame=f'{crs.to_string()} projected axes (meters)'
    elif crs.is_geographic:
        # A display-only metric map centered on the actual dataset, retaining datum.
        lon=float(np.mean(x));lat=float(np.mean(y))
        local=CRS.from_proj4(f'+proj=aeqd +lat_0={lat} +lon_0={lon} +datum=WGS84 +units=m')
        shape=x.shape
        x,y=transform(crs,local,x.ravel(),y.ravel())
        x=np.asarray(x).reshape(shape);y=np.asarray(y).reshape(shape)
        frame=f'Local azimuthal equidistant display; source {crs.to_string()}'
    else:
        raise ValueError('Unsupported coordinate system for metric terrain display.')
    origin=(float(np.mean(x)),float(np.mean(y)))
    xyz=np.stack([x-origin[0],y-origin[1],z],axis=-1).astype('float64')
    spacing_x=float(np.nanmedian(np.hypot(np.diff(x,axis=1),np.diff(y,axis=1)))) if w>1 and x.shape[1]>1 else None
    spacing_y=float(np.nanmedian(np.hypot(np.diff(x,axis=0),np.diff(y,axis=0)))) if h>1 and x.shape[0]>1 else None
    return dict(xyz=xyz,values=colors,rows=rows,cols=cols,dem=dem.path,step=step,
                frame=frame,origin=origin,shape=(h,w),height_unit=unit,
                datum=str(dem.attrs.get('VERTICAL_DATUM','Not supplied by source')),
                unit=str(info.attrs.get('UNIT','source units')),dataset=dataset,index=index,
                source=info.path,grid_spacing_m=(spacing_x,spacing_y))


def grid_segments(xyz):
    """Row/column lattice edges only, with no triangle diagonals or missing-data bridges."""
    h,w=xyz.shape[:2];ids=np.arange(h*w,dtype=np.int64).reshape(h,w)
    good=np.isfinite(xyz).all(axis=2)
    horizontal=good[:,:-1]&good[:,1:];vertical=good[:-1,:]&good[1:,:]
    return np.concatenate([np.stack([ids[:,:-1][horizontal],ids[:,1:][horizontal]],axis=1),
                           np.stack([ids[:-1,:][vertical],ids[1:,:][vertical]],axis=1)])


def triangles(xyz):
    """Do not connect across missing DEM samples or invent elevations."""
    h,w=xyz.shape[:2]
    ids=np.arange(h*w,dtype=np.int64).reshape(h,w)
    good=np.isfinite(xyz).all(axis=2)
    valid=good[:-1,:-1]&good[1:,:-1]&good[:-1,1:]&good[1:,1:]
    a,b,c,d=(x[valid] for x in (ids[:-1,:-1],ids[1:,:-1],ids[:-1,1:],ids[1:,1:]))
    return np.concatenate([np.stack([a,b,c],axis=1),np.stack([b,d,c],axis=1)])
