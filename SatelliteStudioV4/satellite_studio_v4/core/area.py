"""Pixel-aligned AOI planning and lossless window copies, independent of Qt."""
from pathlib import Path
import math
import numpy as np
import rasterio
from rasterio.windows import Window


def plan_area(report, bounds):
    grid=report['grid']
    if grid['status'] not in ('EXACT_MATCH','CROP_ONLY'):
        raise ValueError('Area cropping requires a common CRS, pixel spacing and integer pixel lattice.')
    ref=grid['reference']; a,b,c,d,e,f=ref['transform']
    if len(bounds)!=4 or not all(math.isfinite(float(v)) for v in bounds): raise ValueError('Invalid area coordinates.')
    left,bottom,right,top=map(float,bounds)
    cl,cb,cr,ct=grid['common_bounds']; tolerance=max(abs(a),abs(e))*1e-6
    if left>=right or bottom>=top: raise ValueError('Draw an area with nonzero width and height.')
    if left<cl-tolerance or bottom<cb-tolerance or right>cr+tolerance or top>ct+tolerance:
        raise ValueError('Select an area inside the green common-coverage outline, or choose Use Common Area.')
    x0=math.ceil((left-c)/a-1e-7); x1=math.floor((right-c)/a+1e-7)
    y0=math.ceil((top-f)/e-1e-7); y1=math.floor((bottom-f)/e+1e-7)
    if x1<=x0 or y1<=y0: raise ValueError('The selected area contains no complete source pixels.')
    snapped=[c+x0*a,f+y1*e,c+x1*a,f+y0*e]
    return {'root':str(Path(report['root']).resolve()),'crs':ref['crs'],'bounds':snapped,
            'width':x1-x0,'height':y1-y0,'snap_policy':'INWARD; original pixel values; no resampling'}


def window_for(dataset, area):
    if str(dataset.crs)!=area['crs']: raise ValueError('AOI CRS differs from source raster.')
    left,bottom,right,top=area['bounds']
    t=dataset.transform
    if t.b or t.d or t.a<=0 or t.e>=0: raise ValueError('Unsupported source transform.')
    values=[(left-t.c)/t.a,(top-t.f)/t.e,(right-left)/t.a,(bottom-top)/t.e]
    if any(abs(v-round(v))>1e-5 for v in values): raise ValueError('AOI is not aligned to source pixels.')
    x,y,w,h=map(round,values)
    if w<=0 or h<=0 or x<0 or y<0 or x+w>dataset.width or y+h>dataset.height: raise ValueError('AOI is outside a required raster.')
    return Window(x,y,w,h)


def apply_area(report, selection, cancelled=None):
    if not selection: return report
    r=dict(report)
    r["messages"] = list(report["messages"])
    try:
        if selection.get('root')!=str(Path(report['root']).resolve()): raise ValueError('Saved area belongs to a different input folder.')
        if selection.get('crs')!=report['grid'].get('reference',{}).get('crs'): raise ValueError('Saved area CRS no longer matches the data.')
        area=plan_area(report,selection['bounds'])
        estimated=0
        # Validate each target window and ensure there is at least some valid data.
        for item in report['rasters']:
            if cancelled and cancelled(): raise ValueError('Data Check cancelled.')
            with rasterio.open(item['path']) as ds:
                win=window_for(ds,area)
                has_data=False
                for y in range(0,int(win.height),256):
                    if cancelled and cancelled(): raise ValueError('Data Check cancelled.')
                    block=Window(win.col_off,win.row_off+y,win.width,min(256,win.height-y))
                    values=ds.read(1,window=block,masked=True)
                    if np.any((~np.ma.getmaskarray(values)) & np.isfinite(values.data)):
                        has_data=True; break
                if not has_data:
                    name=Path(item['path']).name
                    if name.endswith('_conncomp.tif'):
                        r['messages'].append({'code':'EMPTY_COMPONENT_LABELS','severity':'WARNING',
                            'message':f'No valid connected-component labels in the selected area: {name}. This alone does not mean the unwrapped phase is empty.',
                            'file':item['path'],
                            'action':'Default MintPy inversion does not use connected-component masking. If you enable component masking or unwrapping correction, this pair may be excluded or those steps may fail. Review their results.'})
                    else:
                        r['messages'].append({'code':'EMPTY_AREA_DATA','severity':'WARNING',
                            'message':f'No finite unmasked samples in this selected window: {name}',
                            'file':item['path'], 'basis':'Studio observation, not a MintPy rejection',
                            'action':'Actual MintPy validation determines whether the selected workflow can run.'})
                estimated+=area['width']*area['height']*(np.dtype(ds.dtypes[0]).itemsize+1)
        r.update(aoi=area,width=area['width'],height=area['height'],staging_bytes=estimated)
        eligible = report.get('analysis_support', '').startswith('ENABLED')
        if eligible and report['status'] in ('READY','PREPROCESSING REQUIRED') and report['grid']['status'] in ('EXACT_MATCH','CROP_ONLY'):
            r.update(status='READY',compatibility='AREA PREPARED; MINTPY NOT TESTED')
        elif not eligible and r['status']=='READY':
            r['status']='REVIEW REQUIRED'
        r['grid']={**report['grid'], 'reason':'Source grid classification: '+report['grid']['status']+'. The selected pixel window has been validated; working copies will share this exact window.', 'selected_bounds':area['bounds']}
        r['area_check']='Studio pixel-window checks passed. Working copies will be cropped for actual MintPy validation.'
        empty_count=sum(m['code']=='EMPTY_COMPONENT_LABELS' for m in r['messages'])
        if empty_count: r['area_check']+=f' Warning: {empty_count} pairs have no component labels in this area; see Data Check Report.'
    except (ValueError,KeyError,OSError,rasterio.errors.RasterioError) as exc:
        r.update(status='BLOCKED',area_check=str(exc))
        r['messages']=[*r['messages'],{'code':'INVALID_AREA','severity':'ERROR','basis':'Satellite Studio crop limitation, not a MintPy requirement','message':str(exc),'file':report['root'],'action':'Select and save an area supported by the lossless crop tool, or clear the area to test the original files in MintPy.'}]
    return r


def crop_raster(source, target, area):
    source=Path(source).resolve(); target=Path(target).resolve()
    if source==target or target.exists(): raise ValueError('Crop destination must be a new working-copy file.')
    target.parent.mkdir(parents=True,exist_ok=True)
    with rasterio.Env(GDAL_TIFF_INTERNAL_MASK=True), rasterio.open(source) as src:
        win=window_for(src,area)
        profile=src.profile.copy()
        profile.update(driver='GTiff',width=int(win.width),height=int(win.height),transform=src.window_transform(win),
                       tiled=True,blockxsize=256,blockysize=256,compress='deflate',BIGTIFF='IF_SAFER')
        with rasterio.open(target,'w',**profile) as dst:
            dst.update_tags(**{k:v for k,v in src.tags().items() if not k.startswith('STATISTICS_')})
            dst.scales=src.scales;dst.offsets=src.offsets;dst.descriptions=src.descriptions
            for band in range(1,src.count+1):
                dst.update_tags(band,**{k:v for k,v in src.tags(band).items() if not k.startswith('STATISTICS_')})
                if src.units[band-1]: dst.set_band_unit(band,src.units[band-1])
            for _, block in dst.block_windows(1):
                source_window=Window(win.col_off+block.col_off,win.row_off+block.row_off,block.width,block.height)
                dst.write(src.read(window=source_window),window=block)
                dst.write_mask(src.dataset_mask(window=source_window),window=block)
