"""Native SME2 summaries and auditable export; no soil-moisture inversion or MintPy."""
from pathlib import Path
from datetime import datetime,timezone
import json,csv,uuid
import numpy as np
import h5py
import rasterio
from .products import batch_check,read,selection,check_retrieval_quality

def analyze_sme2(products,root,aoi=None,quality=True,layer_path='/science/LSAR/SME2/grids/soilMoisture'):
    check=batch_check(products)
    if check['kind']!='SME2':raise ValueError('SME2 입력이 아닙니다.')
    if not layer_path.endswith('/soilMoisture'):raise ValueError('분석할 토양수분 레이어를 선택하세요.')
    products=sorted(products,key=lambda p:p.date)
    layers=[next((l for l in p.layers if l.path==layer_path),None) for p in products]
    if any(l is None for l in layers) or any(not l.same_grid(layers[0]) for l in layers):raise ValueError('알고리즘 레이어/격자가 서로 다릅니다.')
    if quality:
        for l in layers:check_retrieval_quality(l)
    run=Path(root)/('sme2_'+datetime.now().strftime('%Y%m%d_%H%M%S')+'_'+uuid.uuid4().hex[:6]);run.mkdir(parents=True)
    manifest=dict(version='2.0.0',method='Native SME2 surface moisture; no retrieval recalculation',
                  aoi_wgs84=aoi,quality_rule='recommended' if quality else 'all finite retrievals, including flagged',
                  quality_filters=[dict(date=p.date,retrieval=l.quality if quality else '',
                                        rule=l.quality_rule if quality else '',
                                        surface=l.surface_quality if quality else '') for p,l in zip(products,layers)],
                  layer_path=layer_path,unit='m³/m³',inputs=[p.record() for p in products],
                  status='running',start=datetime.now(timezone.utc).isoformat())
    mpath=run/'provenance.json';mpath.write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf-8')
    try:
        summaries=[];first=None;last=None
        rs,cs=selection(layers[0],aoi);shape=(len(products),rs.stop-rs.start,cs.stop-cs.start)
        if shape[1]*shape[2]>20_000_000:raise ValueError('분석 구역이 큽니다. OSM에서 구역을 줄여주세요.')
        with h5py.File(run/'soil_moisture.h5','w') as out:
            out.attrs.update(FILE_TYPE='soilMoisture',UNIT='m^3/m^3',EPSG=str(layers[0].epsg),
                DESCRIPTION='NISAR surface soil moisture, not displacement or subsurface moisture',
                QUALITY_POLICY=manifest['quality_rule'])
            ds=out.create_dataset('soilMoisture',shape,dtype='f4',chunks=(1,min(256,shape[1]),min(256,shape[2])),compression='gzip',fillvalue=np.nan)
            out.create_dataset('date',data=np.asarray([p.date.encode() for p in products]))
            for i,(p,l) in enumerate(zip(products,layers)):
                payload=read(p,l,aoi,quality);a=payload['values'];ds[i]=a;last=a
                if i==0:
                    first=a.copy();out.create_dataset('xCoordinates',data=payload['x']);out.create_dataset('yCoordinates',data=payload['y'])
                    transform=l.transform*__import__('affine').Affine.translation(cs.start,rs.start)
                    out.attrs.update(X_FIRST=transform.c,Y_FIRST=transform.f,X_STEP=transform.a,Y_STEP=transform.e,WIDTH=shape[2],LENGTH=shape[1])
                valid=a[np.isfinite(a)]
                summaries.append(dict(date=p.date,n=int(valid.size),mean=float(valid.mean()) if valid.size else None,
                                      std=float(valid.std()) if valid.size else None,min=float(valid.min()) if valid.size else None,max=float(valid.max()) if valid.size else None))
        with (run/'area_summary.csv').open('w',newline='',encoding='utf-8-sig') as f:
            writer=csv.DictWriter(f,fieldnames=['date','n','mean','std','min','max']);writer.writeheader();writer.writerows(summaries)
        for name,a in [('latest_soil_moisture.tif',last)]+([('change_last_minus_first.tif',last-first)] if len(products)>1 else []):
            with rasterio.open(run/name,'w',driver='GTiff',height=a.shape[0],width=a.shape[1],count=1,dtype='float32',crs=layers[0].epsg,transform=transform,nodata=np.nan,compress='deflate') as dst:
                dst.write(a.astype('f4'),1);dst.set_band_unit(1,'m^3/m^3');dst.update_tags(SOURCE='NISAR SME2',QUALITY_POLICY=manifest['quality_rule'])
        manifest.update(status='completed',summary=summaries,finished=datetime.now(timezone.utc).isoformat())
        mpath.write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf-8')
        return dict(folder=str(run),summaries=summaries,manifest=manifest)
    except Exception as exc:
        manifest.update(status='failed',error=str(exc));mpath.write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf-8');raise

def dem_on_grid(path,payload):
    """Display-only DEM sampling at physical NISAR grid centres; preserve data grids."""
    from pyproj import Transformer
    with rasterio.open(path) as ds:
        if ds.crs is None:raise ValueError('DEM에 좌표계가 없습니다.')
        l=payload['layer'];x,y=np.meshgrid(payload['x'],payload['y'])
        xx,yy=Transformer.from_crs(l.epsg,ds.crs,always_xy=True).transform(x.ravel(),y.ravel())
        data=np.ma.asarray(list(ds.sample(zip(xx,yy),indexes=1,masked=True)),dtype=float).filled(np.nan).reshape(x.shape)
        if not np.isfinite(data).any():raise ValueError('DEM이 선택한 구역과 겹치지 않습니다.')
        return data
