"""Immutable downstream run bundles with portable project records."""
from __future__ import annotations
import csv
import json
import uuid
from pathlib import Path
from datetime import datetime, timezone
import importlib.metadata
import numpy as np
from scipy import sparse
from .data import Layer, fingerprint, unchanged
from .core import cancelled

def versions():
    found={}
    for name in ('numpy','scipy','h5py','esda','libpysal','scikit-learn'):
        try:found[name]=importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:pass
    return found

def json_value(v):
    if isinstance(v,np.ndarray):return v.tolist()
    if isinstance(v,np.generic):return v.item()
    if isinstance(v,Path):return str(v)
    raise TypeError(type(v).__name__)

def clean_json(v):
    if isinstance(v,np.ndarray):return clean_json(v.tolist())
    if isinstance(v,np.generic):return clean_json(v.item())
    if isinstance(v,float) and not np.isfinite(v):return None
    if isinstance(v,dict):return {str(k):clean_json(x) for k,x in v.items()}
    if isinstance(v,(list,tuple)):return [clean_json(x) for x in v]
    if isinstance(v,Path):return str(v)
    return v


def write_run(project,layer,result,settings,png=None,event=None,figures=None):
    """Write in a worker; project indexing is a separate GUI-thread commit."""
    unchanged(layer.report['input'])
    cancelled(event)
    run_id=datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S_')+uuid.uuid4().hex[:8]
    folder=project.root/'results'/'spatial'/run_id
    folder.mkdir(parents=True,exist_ok=False)
    arrays=dict(values=layer.values,valid=layer.valid,intrinsic=layer.intrinsic)
    arrays.update({'layer_'+k:v for k,v in layer.extras.items()})
    arrays.update({'result_'+k:v for k,v in result.get('arrays',{}).items()})
    if any(np.asarray(a).dtype.hasobject for a in arrays.values()):raise ValueError('Result arrays must not contain Python objects.')
    np.savez_compressed(folder/'arrays.npz',**arrays)
    if result.get('weights') is not None:sparse.save_npz(folder/'weights.npz',result['weights'])
    if result.get('vectors') is not None:(folder/'regions.geojson').write_text(json.dumps(clean_json(result['vectors']),ensure_ascii=False,allow_nan=False),encoding='utf-8')
    with (folder/'pixels.csv').open('w',newline='',encoding='utf-8-sig') as f:
        maps={k:np.asarray(v) for k,v in result.get('arrays',{}).items() if k.startswith('map_') and np.asarray(v).shape==layer.values.shape}
        writer=csv.writer(f);writer.writerow(['row','column','x','y','coordinate_unit','valid','value','unit']+list(maps))
        x,y=layer.coordinates()
        for r,c in np.ndindex(layer.values.shape):
            if c==0:cancelled(event)
            writer.writerow([r,c,x[r,c],y[r,c],layer.grid['coordinate_unit'],int(layer.valid[r,c]),layer.values[r,c] if layer.valid[r,c] else '',layer.unit]+[v[r,c] if np.isfinite(v[r,c]) else '' for v in maps.values()])
    report=result['report']
    rows=report.get('rows')
    if rows:
        # Nested provenance remains in JSON; CSV contains scalar statistics only.
        keys=list(dict.fromkeys(k for row in rows for k,v in row.items() if not isinstance(v,(dict,list))))
        with (folder/'statistics.csv').open('w',newline='',encoding='utf-8-sig') as f:
            writer=csv.DictWriter(f,fieldnames=keys,extrasaction='ignore');writer.writeheader();writer.writerows(rows)
    else:
        with (folder/'statistics.csv').open('w',newline='',encoding='utf-8-sig') as f:
            writer=csv.writer(f);writer.writerow(['statistic','value'])
            writer.writerows((k,v) for k,v in report.items() if not isinstance(v,(dict,list)))
    if png is not None:(folder/'figure.png').write_bytes(png)
    for name,data in (figures or {}).items():
        if Path(name).name!=name:raise ValueError('Figure artifact must be a filename.')
        cancelled(event);(folder/name).write_bytes(data)
    if layer.grid['crs'] and layer.grid['transform']:
        import rasterio
        from rasterio.transform import Affine
        tr=layer.grid['transform'];transform=Affine(tr[2],0,tr[0],0,tr[3],tr[1])
        export_maps={'input':np.where(layer.valid,layer.values,np.nan),**maps}
        for name,values in export_maps.items():
            cancelled(event)
            with rasterio.open(folder/(name+'.tif'),'w',driver='GTiff',height=values.shape[0],width=values.shape[1],count=1,dtype='float64',crs=layer.grid['crs'],transform=transform,nodata=np.nan,compress='deflate') as dst:
                dst.write(values.astype(float),1);dst.set_band_description(1,name);dst.update_tags(unit=layer.unit if name=='input' else result.get('map_units',{}).get(name,''),method_id=report.get('method_id',''),source_role='downstream derived analysis' if name!='input' or layer.report.get('moran_input_mode','selected')!='selected' else 'observed selected input')
    provenance=[]
    for rec in layer.report['input']:
        rec=dict(rec);rec['location']=project.location(rec.pop('path'));provenance.append(rec)
    # Persist exact inputs by portable location, not a second mutable data source.
    from satellite_studio_v4.platform import __version__
    manifest=dict(schema=1,id=run_id,created=datetime.now(timezone.utc).isoformat(),application_version=__version__,
        layer=layer.report,result=report,settings=settings,map_units=result.get('map_units',{}),versions=versions(),inputs=provenance,
        artifacts={p.name:fingerprint(p)['sha256'] for p in folder.iterdir() if p.is_file()})
    manifest['geotiff_export']='written' if layer.grid['crs'] and layer.grid['transform'] else 'unavailable: explicit CRS and transform required'
    cancelled(event);unchanged(layer.report['input'])
    temp=folder/'run.json.partial';temp.write_text(json.dumps(clean_json(manifest),indent=2,ensure_ascii=False,allow_nan=False),encoding='utf-8');temp.replace(folder/'run.json')
    return folder/'run.json'


def register_run(project,path):
    report=json.loads(Path(path).read_text(encoding='utf-8'));location=project.location(path)
    project.data.setdefault('spatial',{}).setdefault('runs',[]).append(dict(id=report['id'],method=report['result']['method'],location=location))
    project.data['spatial']['last_run']=location;project.save()


def save_run(project,layer,result,settings,figure=None):
    import io
    png=None
    if figure is not None:
        buffer=io.BytesIO();figure.savefig(buffer,format='png',dpi=180,facecolor=figure.get_facecolor());png=buffer.getvalue()
    path=write_run(project,layer,result,settings,png);register_run(project,path);return path

def open_run(path):
    path=Path(path);report=json.loads(path.read_text(encoding='utf-8'))
    if report.get('schema')!=1:raise ValueError('Unsupported spatial result bundle.')
    from .catalog import BY_ID
    if report.get('result',{}).get('method_id') not in BY_ID:raise ValueError('This analysis is not included in Version 1.0. The saved result was not modified.')
    for name,digest in report['artifacts'].items():
        f=(path.parent/name).resolve()
        if f.parent!=path.parent.resolve():raise ValueError('Result artifact escapes run folder.')
        if fingerprint(f)['sha256']!=digest:raise ValueError('Saved result was changed: '+name)
    with np.load(path.parent/'arrays.npz',allow_pickle=False) as values:
        arrays={k:values[k].copy() for k in values.files}
    info=report['layer']
    layer=Layer(arrays.pop('values'),arrays.pop('valid'),arrays.pop('intrinsic'),info['grid'],info['unit'],info,
        {k[6:]:v for k,v in arrays.items() if k.startswith('layer_')})
    result=dict(report=report['result'],arrays={k[7:]:v for k,v in arrays.items() if k.startswith('result_')},weights=sparse.load_npz(path.parent/'weights.npz') if (path.parent/'weights.npz').exists() else None,map_units=report.get('map_units',{}))
    if (path.parent/'regions.geojson').exists():result['vectors']=json.loads((path.parent/'regions.geojson').read_text(encoding='utf-8'))
    return layer,result,report
