"""Read-only, bounded source reads for slope display; no implicit LOS conversion."""
from dataclasses import dataclass
from pathlib import Path
import hashlib,json
import math
import numpy as np
import h5py
from affine import Affine
from satellite_studio_v4.core import raster, view_masks


@dataclass
class SlopeInput:
    info: object
    dataset: str
    component: str
    dates: tuple
    transform: object
    crs: str
    shape: tuple
    preview: dict
    incidence: object = None
    multi: object = None
    incidence_origin: object = None
    source_stat: object = None


def component(info):
    value=str(info.attrs.get('V3_COMPONENT',info.attrs.get('COMPONENT','LOS'))).lower()
    if value in ('up','vertical','u'):return 'up'
    if value in ('east','e'):return 'east'
    return 'los' if value in ('los','line_of_sight') else value


def incidence_for(info):
    folder=Path(info.path).parent
    for path in (folder/'inputs/geometryGeo.h5',folder/'geometryGeo.h5'):
        if not path.is_file():continue
        try:
            other=raster.inspect(str(path))
            if (other.shapes.get('incidenceAngle')!=info.shapes['timeseries'][-2:] or
                    other.transform!=info.transform or other.crs!=info.crs):continue
            with h5py.File(path,'r') as h:angles=raster._valid(h['incidenceAngle'][...],dict(h['incidenceAngle'].attrs))
            stat=path.stat();return angles,dict(kind='geometry',path=str(path),stat=[stat.st_size,stat.st_mtime_ns])
        except (OSError,ValueError,KeyError):continue
    for key in ('INCIDENCE_ANGLE','incidenceAngle'):
        try:
            value=float(info.attrs[key])
            if 0<value<89:return value,dict(kind='source_attribute',attribute=key,value=value)
        except (KeyError,ValueError,TypeError):pass
    return None,None


def multi_identity(result):
    """Bind saved edits to the exact E/U run, even if another run shares its grid."""
    digest=hashlib.sha256()
    digest.update(json.dumps(dict(dates=list(result.dates),grid=dict(shape=list(result.grid.shape),
        transform=list(result.grid.transform),crs=str(result.grid.crs)),provenance=result.provenance),sort_keys=True,default=str).encode())
    for values in (result.up,result.east,result.valid):
        a=np.asarray(values)
        for slab in a:digest.update(np.ascontiguousarray(slab).tobytes())
    return digest.hexdigest()


def prepare_input(path=None,view_info=None,multi=None):
    if multi is not None:
        a=np.where(multi.valid[-1],multi.up[-1],np.nan)
        tr=Affine(*multi.grid.transform)
        return SlopeInput(None,'timeseries','east_up',tuple(multi.dates),tr,str(multi.grid.crs),
            tuple(multi.grid.shape),dict(values=a,transform=tr,crs=str(multi.grid.crs),stride=1,row_offset=0,col_offset=0),multi=multi,source_stat=multi_identity(multi))
    info=view_info or raster.inspect(str(path))
    if str(info.attrs.get('FILE_TYPE',''))=='soilMoisture' or info.attrs.get('SOURCE')=='NISAR SME2':
        raise ValueError('토양수분은 변위가 아닙니다. 누적 변위 시계열을 선택하세요.')
    original=info
    dataset='timeseries'
    if dataset not in info.shapes or len(info.shapes[dataset])!=3:
        folder=Path(info.path).parent;linked=str(info.attrs.get('FILE_PATH','')).replace('\\','/')
        candidates=[]
        if linked:
            explicit=folder/Path(linked).name
            if explicit.is_file():candidates=[explicit]
        if not candidates:
            candidates=list(folder.glob('timeseries*.h5'))
            if len(candidates)>1:raise ValueError('여러 보정 시계열이 있습니다. 사용할 timeseries 산출물을 결과 보기에서 직접 선택하세요.')
        for candidate in candidates:
            if not candidate.is_file():continue
            other=raster.inspect(str(candidate))
            if dataset not in other.shapes or len(other.shapes[dataset])!=3:continue
            shape=next(iter(info.shapes.values()))[-2:]
            if other.shapes[dataset][-2:]!=shape or other.transform!=info.transform or other.crs!=info.crs:continue
            other.view_mask=info.view_mask;other.mask_label=info.mask_label
            other.mask_mode=info.mask_mode;other.mask_threshold=info.mask_threshold;info=other;break
    if dataset not in info.shapes or len(info.shapes[dataset])!=3:
        raise ValueError('날짜가 있는 누적 변위 timeseries HDF5를 선택하세요. 속도·위상·고도만으로는 분석할 수 없습니다.')
    if not info.crs or info.transform is None:raise ValueError('원본 격자의 좌표계가 필요합니다.')
    unit=info.dataset_units.get(dataset,info.attrs.get('UNIT',''))
    if unit not in ('m','mm','cm'):raise ValueError('누적 변위 단위가 m, cm 또는 mm여야 합니다.')
    if len(info.dates)!=info.shapes[dataset][0]:raise ValueError('시계열 날짜와 관측 수가 일치하지 않습니다.')
    if dataset == 'timeseries':
        info = view_masks.for_analysis(info)
    shape=info.shapes[dataset][-2:];step=max(1,math.ceil(max(shape)/700))
    with h5py.File(info.path,'r') as h:
        ds=h[dataset];a=raster._valid(ds[-1,::step,::step],raster.hdf_attrs(info,ds))
    a=raster.apply_view_mask(info,a,slice(None,None,step),slice(None,None,step))
    a*=dict(m=1.,cm=.01,mm=.001)[unit]
    inc,origin=incidence_for(info);stat=Path(info.path).stat()
    return SlopeInput(info,dataset,component(info),tuple(info.dates),info.transform,info.crs,shape,
        dict(values=a,transform=info.transform,crs=info.crs,stride=step,row_offset=0,col_offset=0),inc,
        incidence_origin=origin,source_stat=[stat.st_size,stat.st_mtime_ns])


def load_selection(data,bounds,*,assume_vertical=False,manual_incidence=None):
    """Read just the requested native pixel window, preserving its mask and dates."""
    from satellite_studio_v4.analysis.slope_model import SlopeSource
    if data.info and data.source_stat:
        stat=Path(data.info.path).stat()
        if [stat.st_size,stat.st_mtime_ns]!=data.source_stat:raise ValueError('원본 파일이 바뀌었습니다. 자료를 다시 불러온 뒤 분석하세요.')
    r0,r1,c0,c1=map(int,bounds);h,w=data.shape
    if not (0<=r0<r1<=h and 0<=c0<c1<=w):raise ValueError('선택 범위가 원본 격자 밖입니다.')
    if len(data.dates)*(r1-r0)*(c1-c0)*8*4>512*1024**2:
        raise ValueError('선택 범위의 시계열이 큽니다. 범위를 줄여 주세요(준비 메모리 512 MB 제한).')
    tr=data.transform*Affine.translation(c0,r0)
    provenance=dict(source=str(data.info.path) if data.info else 'ASC+DESC E/U',
        bounds=[r0,r1,c0,c1],quality_mask=data.info.mask_label if data.info else 'E/U valid mask',component=data.component)
    if data.multi is not None:
        result=data.multi;sel=(slice(None),slice(r0,r1),slice(c0,c1))
        provenance.update(north_assumption='N=0',decomposition=result.provenance,source_identity=data.source_stat)
        return SlopeSource(result.up[sel],data.dates,tuple(tr)[:6],data.crs,east=result.east[sel],
            valid_mask=result.valid[sel],provenance=provenance)
    if data.component=='east':raise ValueError('동서 변위만으로는 높이 변화를 계산할 수 없습니다. E/U 결합 결과 또는 수직 변위 결과를 선택하세요.')
    with h5py.File(data.info.path,'r') as h:
        ds=h[data.dataset];a=raster._valid(ds[:,r0:r1,c0:c1],raster.hdf_attrs(data.info,ds))
    a=raster.apply_view_mask(data.info,a,slice(r0,r1),slice(c0,c1))
    a*=dict(m=1.,cm=.01,mm=.001)[data.info.dataset_units.get(data.dataset,data.info.attrs.get('UNIT',''))]
    inc=data.incidence if manual_incidence is None else manual_incidence
    if inc is not None and np.ndim(inc)==2:inc=np.asarray(inc)[r0:r1,c0:c1]
    source=SlopeSource.from_component(a,data.component,data.dates,tuple(tr)[:6],data.crs,
        incidence_deg=inc,assume_vertical=assume_vertical)
    if data.component=='los':provenance['incidence_source']=data.incidence_origin if manual_incidence is None else dict(kind='manual',degrees=float(manual_incidence))
    source.provenance.update(provenance)
    return source
