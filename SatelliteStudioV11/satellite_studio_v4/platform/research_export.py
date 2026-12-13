"""Export one saved map rectangle from verified HyP3 interferograms without warping."""
from concurrent.futures import CancelledError
from dataclasses import dataclass
import json
import math
from pathlib import Path, PurePosixPath, PureWindowsPath
import re
import stat
import tempfile
from zipfile import ZipFile

import numpy as np
import rasterio
from rasterio.enums import ColorInterp, MaskFlags
from rasterio.windows import Window
from rasterio.warp import transform,transform_bounds
from shapely import wkt
from shapely.geometry import Polygon, box

from satellite_studio_v4.core.area import plan_area, window_for
from satellite_studio_v4.core.input_check.grids import inspect_grids
from satellite_studio_v4.core.input_check.identify import hyp3_name, pair_parts
from satellite_studio_v4.core.input_check.models import GridSpec
from satellite_studio_v4.core.input_check.scanner import scan


@dataclass
class Product:
    stem: str
    key: tuple
    layers: dict
    notes: dict
    omitted: list


def _check_cancel(cancelled):
    if cancelled and cancelled():
        raise CancelledError('내보내기를 취소했습니다.')


def _safe_relative(name):
    parts=name.rstrip('/').split('/')
    if (not parts or any(not p or p in ('.','..') or p.endswith((' ','.'))
                         or PureWindowsPath(p).is_reserved() or re.search(r'[<>:"|?*\\\x00-\x1f]',p)
                         for p in parts)):
        raise ValueError('허용되지 않는 ZIP 경로가 있습니다.')
    return PurePosixPath(*parts)


def _describe(names, uri, note):
    phases=[n for n in names if pair_parts(n.name)]
    if len(phases)!=1:
        raise ValueError('ZIP 또는 추출 폴더마다 HyP3 언래핑 위상 파일 1개가 필요합니다.')
    phase=phases[0]
    stem,variant=pair_parts(phase.name)
    identity=hyp3_name(stem)
    if not identity:
        raise ValueError(f'지원하는 HyP3 간섭쌍 이름이 아닙니다: {stem}')
    metadata=phase.with_name(stem+'.txt')
    if metadata not in names or phase.with_name(stem+'_corr'+variant+'.tif') not in names:
        raise ValueError(f'제품 메타데이터 또는 상관도 파일이 없습니다: {stem}')
    notes={metadata.name:note(metadata)}
    readme=phase.with_name(stem+'_README.md.txt')
    if readme in names:notes[readme.name]=note(readme)
    fields={}
    for line in notes[metadata.name].decode('utf-8-sig').splitlines():
        key,sep,value=line.partition(':')
        if sep:fields[key.replace(' ','')]=value.strip()
    direction=fields.get('ReferencePassDirection','').upper()
    if direction not in ('ASCENDING','DESCENDING') or fields.get('SecondaryPassDirection','').upper()!=direction:
        raise ValueError(f'동일한 상승·하강 방향을 확인할 수 없습니다: {stem}')
    key=tuple(identity[k] for k in ('format','region','swath','relative_orbit','polarization'))+(direction,)
    layers={};omitted=[]
    for n in names:
        if n.parent!=phase.parent or not n.name.startswith(stem+'_'):continue
        if n.suffix.lower() not in ('.tif','.tiff'):continue
        if re.search(r'_rdr(?:_clip(?:ped)?)?\.tiff?$',n.name,re.I):
            # These arrays are indexed by radar line/sample, even when tagged EPSG:4326.
            omitted.append(n.name)
        else:
            layers[n.name]=uri(n)
    return Product(stem,key,layers,notes,sorted(omitted))


def _product(source):
    if source.is_file() and source.suffix.lower()=='.zip':
        with ZipFile(source) as archive:
            names={};seen=set()
            for entry in archive.infolist():
                name=_safe_relative(entry.filename)
                if stat.S_ISLNK(entry.external_attr>>16) or name.as_posix().casefold() in seen:
                    raise ValueError('중복된 ZIP 경로 또는 심볼릭 링크가 있습니다.')
                seen.add(name.as_posix().casefold())
                if not entry.is_dir():names[name]=entry
            def read_zip(n):
                if names[n].file_size>2_000_000:raise ValueError('HyP3 메타데이터가 너무 큽니다.')
                return archive.read(names[n])
            return _describe(names,lambda n:'/vsizip/'+source.as_posix()+'/'+n.as_posix(),read_zip)
    if not source.is_dir():raise ValueError(f'완료된 제품 ZIP 또는 추출 폴더가 필요합니다: {source.name}')
    names={}
    for path in source.rglob('*'):
        if path.is_symlink() or (hasattr(path,'is_junction') and path.is_junction()):
            raise ValueError('추출 폴더의 링크는 내보낼 수 없습니다.')
        if path.is_file():names[PurePosixPath(path.relative_to(source).as_posix())]=path
    def read_file(n):
        if names[n].stat().st_size>2_000_000:raise ValueError('HyP3 메타데이터가 너무 큽니다.')
        return names[n].read_bytes()
    return _describe(names,lambda n:str(names[n]),read_file)


def rectangle_geometry(value):
    try:geom=wkt.loads(value)
    except Exception as exc:raise ValueError('저장한 WGS84 사각형이 필요합니다.') from exc
    if geom.geom_type!='Polygon' or geom.is_empty or not geom.is_valid or geom.has_z:
        raise ValueError('지도에서 면적이 있는 사각형을 저장하세요.')
    west,south,east,north=geom.bounds
    if (not all(math.isfinite(v) for v in geom.bounds) or not -180<=west<east<=180
        or not -90<=south<north<=90 or east-west>180 or not geom.equals(box(west,south,east,north))):
        raise ValueError('경도·위도 축에 맞춘 WGS84 사각형만 내보낼 수 있습니다.')
    return geom


def _projected(geom,crs):
    # Transform the complete rectangle boundary, including points along curved projected edges.
    corners=list(box(*geom.bounds).exterior.coords)
    xs=[];ys=[]
    for a,b in zip(corners,corners[1:]):
        for f in np.linspace(0,1,65,endpoint=False):
            xs.append(a[0]+f*(b[0]-a[0]));ys.append(a[1]+f*(b[1]-a[1]))
    xx,yy=transform('EPSG:4326',crs,xs,ys)
    poly=Polygon(zip(xx,yy))
    if not poly.is_valid or poly.is_empty:raise ValueError('저장 영역 좌표를 제품 좌표계로 변환할 수 없습니다.')
    return poly


def _header(path):
    with rasterio.open(path,driver='GTiff') as ds:
        return GridSpec(path,ds.crs.to_string() if ds.crs else None,ds.width,ds.height,
                        tuple(ds.transform)[:6],tuple(ds.bounds),(),ds.dtypes,ds.count)


def _tags(tags):
    spatial={'WIDTH','LENGTH','X_FIRST','Y_FIRST','X_LAST','Y_LAST','FILE_LENGTH'}
    return {k:v for k,v in tags.items() if k.upper() not in spatial
            and not k.upper().startswith(('STATISTICS_','LAT_REF','LON_REF'))}


def _write_window(source,destination,area,cancelled,phase):
    has_data=False
    with rasterio.open(source,driver='GTiff') as src:
        win=window_for(src,area)
        profile=src.profile.copy()
        profile.update(driver='GTiff',width=int(win.width),height=int(win.height),
                       transform=src.window_transform(win),tiled=True,blockxsize=256,blockysize=256,
                       compress='deflate',BIGTIFF='IF_SAFER')
        flags=src.mask_flag_enums
        shared=all(MaskFlags.per_dataset in f and MaskFlags.alpha not in f for f in flags)
        if any(not f for f in flags):
            raise ValueError(f'별도 밴드 마스크가 있는 입력은 손실 없이 복사할 수 없습니다: {destination.name}')
        with rasterio.open(destination,'w',**profile) as dst:
            dst.colorinterp=src.colorinterp;dst.scales=src.scales;dst.offsets=src.offsets;dst.descriptions=src.descriptions
            dst.update_tags(**_tags(src.tags()))
            for i in src.indexes:
                dst.update_tags(i,**_tags(src.tags(i)))
                if src.units[i-1]:dst.set_band_unit(i,src.units[i-1])
                if src.colorinterp[i-1]==ColorInterp.palette:dst.write_colormap(i,src.colormap(i))
            for _,block in dst.block_windows(1):
                _check_cancel(cancelled)
                original=Window(win.col_off+block.col_off,win.row_off+block.row_off,block.width,block.height)
                data=src.read(window=original);dst.write(data,window=block)
                if shared:dst.write_mask(src.dataset_mask(window=original),window=block)
                if phase and not has_data:
                    has_data=bool(np.any(np.isfinite(data[0]) & (src.read_masks(1,window=original)!=0)))
    if phase and not has_data:raise ValueError(f'선택 영역에 유효한 위상 픽셀이 없습니다: {destination.name}')


def _input_warnings(checked):
    """Allow clean products to be supplemented with a DEM or connecting dates later."""
    if len(checked['groups'])!=1 or checked['grid']['status']!='EXACT_MATCH':
        raise ValueError('내보낸 간섭쌍들의 관측 종류 또는 격자가 일치하지 않습니다.')
    group=checked['groups'][0]
    network=group['network']
    warnings=[];errors=[];needs_input=False
    # Studio intentionally makes its discovery report advisory for the engine.
    # At export a known identity/grid error must not publish a mixed dataset.
    advisory={'ADDITIONAL_DATA','OPTIONAL_COMPONENTS','MIXED_CONDITIONS','UNKNOWN_ORBIT'}
    for issue in checked['messages']:
        if issue['code']=='MISSING_DEM':
            needs_input=True
            warnings.append('DEM이 없습니다. 같은 격자의 DEM을 추가한 후 MintPy를 실행하세요.')
        elif (issue['code']=='INVALID_NETWORK' and network['messages'] and
              all(n['code']=='DISCONNECTED_NETWORK' for n in network['messages'])):
            needs_input=True
            warnings.append(f"관측일 연결망이 {network['component_count']}개로 나뉩니다. 연결 간섭쌍을 추가하거나 연결된 기간을 선택하세요.")
        elif issue['code']=='UNKNOWN_ORBIT' and checked['count']>1:
            errors.append('여러 간섭쌍의 상대궤도를 확인할 수 없습니다.')
        elif issue['code'] in advisory:warnings.append(issue['message'])
        else:errors.append(issue['message'])
    if errors:raise ValueError('데이터 인풋 검증 실패: '+' / '.join(errors[:3]))
    if checked['status']!='READY' and not warnings:raise ValueError('데이터 인풋 검증 실패: '+checked['status'])
    return ('BLOCKED' if needs_input else checked['status']),warnings


def export_aoi_products(sources,destination,aoi_wkt,*,cancelled=None,progress=None):
    """Publish one new input directory; expose no partial output after failure or cancellation."""
    geom=rectangle_geometry(aoi_wkt)
    target=Path(destination).resolve()
    paths=[Path(p).resolve() for p in sources]
    if not paths or len(paths)!=len(set(paths)):raise ValueError('서로 다른 완료 제품을 선택하세요.')
    if target.exists():raise FileExistsError(f'기존 내보내기 폴더를 덮어쓸 수 없습니다: {target}')
    if any(target.is_relative_to(p) for p in paths):raise ValueError('원본 제품 폴더 밖을 선택하세요.')
    products=[];grids=[];stems=set();key=None
    with rasterio.Env(GDAL_TIFF_INTERNAL_MASK=True):
        for i,path in enumerate(paths):
            _check_cancel(cancelled)
            if progress:progress(i,len(paths),'원본 제품·격자 확인')
            product=_product(path)
            if key is not None and key!=product.key:
                raise ValueError('서로 다른 궤도·방향·버스트·편파의 제품을 한 폴더로 내보낼 수 없습니다.')
            key=product.key
            if product.stem in stems:raise ValueError('같은 간섭쌍 제품이 두 번 선택되었습니다.')
            stems.add(product.stem);products.append(product)
            for layer in product.layers.values():
                _check_cancel(cancelled);grids.append(_header(layer))
        grid=inspect_grids(grids)
        if grid['status'] not in ('EXACT_MATCH','CROP_ONLY'):raise ValueError(grid['reason'])
        requested=_projected(geom,grid['reference']['crs'])
        common=box(*grid['common_bounds']);coverage=requested.intersection(common)
        if coverage.is_empty or coverage.area<=0:raise ValueError('저장한 영역과 선택 제품들의 공통 피복이 겹치지 않습니다.')
        area=plan_area({'root':str(target),'grid':grid},coverage.bounds)
        report=dict(folder=str(target),pairs=len(products),rasters=len(grids),aoi_wkt=geom.wkt,
                    requested_bounds_wgs84=list(geom.bounds),requested_bounds=list(requested.bounds),
                    common_bounds=grid['common_bounds'],clipped=not common.covers(requested),
                    **{k:area[k] for k in ('crs','width','height','bounds','snap_policy')})
        report['window_policy']='Native north-up window inside the projected envelope of the WGS84 rectangle intersected with common coverage; inward snap, no resampling.'
        report['actual_bounds_wgs84']=list(transform_bounds(area['crs'],'EPSG:4326',*area['bounds'],densify_pts=65))
        report['omitted_radar_layers']={p.stem:p.omitted for p in products if p.omitted}
        target.parent.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(prefix='.hyp3-export-',dir=target.parent) as scratch:
            stage=Path(scratch)/'products';stage.mkdir();done=0
            for product in products:
                folder=stage/product.stem;folder.mkdir()
                for name,raw in product.notes.items():(folder/name).write_bytes(raw)
                for name,source in product.layers.items():
                    _check_cancel(cancelled)
                    if progress:progress(done,len(grids),name)
                    _write_window(source,folder/name,area,cancelled,bool(pair_parts(name)));done+=1
            if progress:progress(done,len(grids),'Studio 데이터 인풋 검증')
            _check_cancel(cancelled)
            try:checked=scan(stage,cancelled=cancelled)
            except ValueError:
                _check_cancel(cancelled)
                raise
            report['input_status'],report['input_warnings']=_input_warnings(checked)
            (stage/'aoi-export.json').write_text(json.dumps(report,indent=2,ensure_ascii=False),encoding='utf8')
            _check_cancel(cancelled)
            if target.exists():raise FileExistsError(f'내보내기 폴더가 이미 존재합니다: {target}')
            stage.rename(target)
    return report
