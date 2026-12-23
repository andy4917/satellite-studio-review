"""NISAR HDF5 readers. No source writes, implicit resampling or phase corrections.

Paths/flag semantics: JPL D-107677 Rev C (SME2), D-102272 Rev E (GUNW).
Grid coordinates denote pixel centres. A display preview is never an analysis input.
"""
from dataclasses import dataclass, asdict
from pathlib import Path
from datetime import datetime
import math
import h5py
import numpy as np
from affine import Affine
from pyproj import CRS, Transformer

IDENT = '/science/LSAR/identification'
ROOT = '/science/LSAR'

def text(value):
    if isinstance(value, np.ndarray) and value.size == 1: value = value.reshape(-1)[0]
    if isinstance(value, (bytes, np.bytes_)): return value.decode('utf-8').strip('\x00 ')
    return str(value)

def scalar(h, path, default=''):
    return text(h[path][()]) if path in h else default

def unit(ds):
    return text(ds.attrs.get('units', ds.attrs.get('unit', '')))

def clean(ds, selection):
    values = np.asarray(ds[selection], dtype=np.float64)
    valid = np.isfinite(values)
    for key in ('_FillValue', 'missing_value'):
        if key in ds.attrs:
            for fill in np.asarray(ds.attrs[key]).reshape(-1): valid &= values != fill
    # HDF5's implicit zero fill is NOT a scientific NoData declaration.
    if 'valid_min' in ds.attrs: valid &= values >= ds.attrs['valid_min']
    if 'valid_max' in ds.attrs: valid &= values <= ds.attrs['valid_max']
    if 'valid_range' in ds.attrs:
        low, high = ds.attrs['valid_range']; valid &= (values >= low) & (values <= high)
    return np.where(valid, values, np.nan)

@dataclass
class Layer:
    path: str
    name: str
    unit: str
    shape: tuple
    x: np.ndarray
    y: np.ndarray
    epsg: int
    quality: str = ''
    surface_quality: str = ''
    uncertainty: str = ''
    components: str = ''
    quality_rule: str = 'clear'

    @property
    def transform(self):
        dx, dy = float(self.x[1]-self.x[0]), float(self.y[1]-self.y[0])
        return Affine(dx, 0, float(self.x[0]-dx/2), 0, dy, float(self.y[0]-dy/2))

    @property
    def bounds(self):
        transform = self.transform
        a, b = transform @ (0, 0), transform @ (len(self.x), len(self.y))
        return min(a[0],b[0]),min(a[1],b[1]),max(a[0],b[0]),max(a[1],b[1])

    def same_grid(self, other):
        return self.epsg == other.epsg and self.shape == other.shape and np.array_equal(self.x,other.x) and np.array_equal(self.y,other.y)

@dataclass
class Product:
    file: str
    kind: str
    metadata: dict
    layers: list
    size: int
    modified_ns: int

    @property
    def date(self):
        return self.metadata.get('zeroDopplerStartTime') or self.metadata.get('secondaryZeroDopplerStartTime','')

    def unchanged(self):
        p = Path(self.file); s = p.stat()
        if (s.st_size,s.st_mtime_ns) != (self.size,self.modified_ns):
            raise ValueError('검사 이후 파일이 변경됐습니다. 입력 검사를 다시 실행하세요: '+p.name)

    def record(self):
        return dict(file=self.file,kind=self.kind,metadata=self.metadata,size=self.size,modified_ns=self.modified_ns,
                    layers=[dict(path=l.path,unit=l.unit,shape=l.shape,epsg=l.epsg,bounds=l.bounds,quality=l.quality,quality_rule=l.quality_rule,surface_quality=l.surface_quality,uncertainty=l.uncertainty,components=l.components) for l in self.layers])

def grid(h, path):
    parent=h[path].parent
    while parent.name.startswith(ROOT) and not all(k in parent for k in ('xCoordinates','yCoordinates','projection')):
        parent=parent.parent
    if not all(k in parent for k in ('xCoordinates','yCoordinates','projection')):
        raise ValueError('좌표/투영 정보가 없습니다: '+path)
    x=np.asarray(parent['xCoordinates'][()],dtype=float); y=np.asarray(parent['yCoordinates'][()],dtype=float)
    for name,a in (('X',x),('Y',y)):
        if a.ndim!=1 or a.size<2 or not np.isfinite(a).all(): raise ValueError('유효하지 않은 '+name+' 좌표')
        d=np.diff(a)
        if d[0]==0 or not np.allclose(d,d[0],rtol=1e-8,atol=1e-6): raise ValueError('규칙 격자가 아닙니다: '+name)
    if h[path].shape != (y.size,x.size): raise ValueError('래스터 크기와 좌표 길이가 다릅니다: '+path)
    epsg=int(parent['projection'][()]); CRS.from_epsg(epsg)
    return x,y,epsg

def product_type(h):
    kind = scalar(h, IDENT + '/productType').upper()
    mission = scalar(h, IDENT + '/missionId').upper()
    if kind not in ('GUNW', 'SME2') or ROOT + '/' + kind not in h:
        raise ValueError('NISAR GUNW 또는 SME2의 내부 구조가 아닙니다. 파일명만으로 판별하지 않습니다.')
    if mission and mission != 'NISAR':
        raise ValueError('NISAR 임무 데이터가 아닙니다.')
    return kind


def inspect(path):
    p=Path(path).resolve(); layers=[]
    with h5py.File(p,'r') as h:
        kind = product_type(h)
        fields=('missionId','productType','productVersion','productSpecificationVersion','processingType',
                'processingDateTime','productDoi','granuleId','trackNumber','frameNumber','orbitPassDirection',
                'lookDirection','radarBand','zeroDopplerStartTime','zeroDopplerEndTime',
                'referenceZeroDopplerStartTime','secondaryZeroDopplerStartTime')
        meta={k:scalar(h,IDENT+'/'+k) for k in fields}
        if kind=='SME2':
            roots=[ROOT+'/SME2/grids']
            roots += [ROOT+'/SME2/grids/algorithmCandidates/'+a for a in ('DSG','TSR','PMI')]
            for base in roots:
                for name in ('soilMoisture','soilMoistureUncertainty','retrievalQualityFlag'):
                    path=base+'/'+name
                    if path not in h: continue
                    x,y,epsg=grid(h,path); u=unit(h[path])
                    if name.startswith('soilMoisture'):
                        if u and u.replace(' ','').lower() not in ('m^3/m^3','m3/m3','meter^3/meter^3','meters^3/meters^3','m³/m³','m**3/m**3','1','unitless'):
                            raise ValueError('지원하지 않는 토양수분 단위: '+u)
                        u='m³/m³' # Unit defined for this exact product path by JPL specification.
                    label=('기본' if base==roots[0] else base.split('/')[-1])+' · '+name
                    optional=lambda suffix: base+'/'+suffix if base+'/'+suffix in h else ''
                    surface=next((v for v in (ROOT+'/SME2/grids/surfaceQualityFlag',ROOT+'/SME2/grids/ancillaryData/surfaceQualityFlag') if v in h),'')
                    l=Layer(path,label,u or 'flag',h[path].shape,x,y,epsg,
                            optional('retrievalQualityFlag'),surface if surface in h else '',optional('soilMoistureUncertainty'))
                    if l.quality:
                        description=text(h[l.quality].attrs.get('description','')).lower()
                        if 'least significant bit' in description and '0 = recommended' in description:
                            l.quality_rule='recommended_bit0'
                        elif '0 means clear' not in description and meta['productSpecificationVersion'] not in ('1.0.0','1.0.1'):
                            l.quality_rule='unknown'
                    if name=='retrievalQualityFlag': l.quality=l.surface_quality=''
                    layers.append(l)
            if not any(l.path==roots[0]+'/soilMoisture' for l in layers): raise ValueError('기본 soilMoisture 데이터가 없습니다.')
        else:
            paths=[]
            h[ROOT+'/GUNW/grids'].visititems(lambda name,o: paths.append(o.name) if isinstance(o,h5py.Dataset) and name.endswith('/unwrappedPhase') else None)
            for path in sorted(paths):
                base=path.rsplit('/',1)[0]; pol=base.split('/')[-1]
                for name in ('unwrappedPhase','coherenceMagnitude','connectedComponents','ionospherePhaseScreen'):
                    ds=base+'/'+name
                    if ds not in h:continue
                    x,y,epsg=grid(h,ds); u=unit(h[ds])
                    expected='rad' if name in ('unwrappedPhase','ionospherePhaseScreen') else '1'
                    if name=='unwrappedPhase' and u and u not in ('radians','radian','rad'):raise ValueError('위상 단위를 확인하세요: '+u)
                    cc=base+'/connectedComponents'
                    layers.append(Layer(ds,pol+' · '+name,u or expected,h[ds].shape,x,y,epsg,components=cc if cc in h and name!='connectedComponents' else ''))
                freq=next(part for part in path.split('/') if part.startswith('frequency'))
                frequency=ROOT+'/GUNW/grids/'+freq+'/centerFrequency'
                if frequency in h:meta[freq+'Hz']=float(h[frequency][()])
            if not layers:raise ValueError('geocoded unwrappedPhase 데이터가 없습니다.')
        for layer in layers:
            for extra in (layer.quality,layer.surface_quality,layer.uncertainty,layer.components):
                if extra and h[extra].shape!=layer.shape:raise ValueError('품질/불확실도 격자의 크기가 다릅니다: '+extra)
    s=p.stat()
    return Product(str(p),kind,meta,layers,s.st_size,s.st_mtime_ns)

def selection(layer,aoi=None):
    if not aoi:return slice(0,len(layer.y)),slice(0,len(layer.x))
    w,s,e,n=map(float,aoi)
    if not (-180<=w<e<=180 and -90<=s<n<=90):raise ValueError('영역 좌표는 서, 남, 동, 북 순서입니다.')
    tr=Transformer.from_crs(4326,layer.epsg,always_xy=True)
    left,bottom,right,top=tr.transform_bounds(w,s,e,n,densify_pts=21)
    cols=np.flatnonzero((layer.x>=left)&(layer.x<=right));rows=np.flatnonzero((layer.y>=bottom)&(layer.y<=top))
    if not len(cols) or not len(rows):raise ValueError('선택 구역 안에 격자 중심점이 없습니다. 영역을 넓혀주세요.')
    return slice(int(rows[0]),int(rows[-1])+1),slice(int(cols[0]),int(cols[-1])+1)

def quality_valid(values,rule):
    if rule=='unknown':raise ValueError('품질 플래그 정의를 확인할 수 없습니다. 품질 포함 표시는 가능하지만 권장값 분석은 보류합니다.')
    finite=np.isfinite(values)
    if rule=='recommended_bit0':return finite & ((np.where(finite,values,1).astype(np.int64)&1)==0)
    return finite & (values==0)


def check_retrieval_quality(layer):
    if layer.path.endswith(('/soilMoisture','/soilMoistureUncertainty')) and (
            not layer.quality or layer.quality_rule=='unknown'):
        raise ValueError('SME2 권장값 분석에 필요한 품질 플래그가 없거나 정의를 알 수 없습니다. 품질 필터 설정을 확인하세요.')


def read(product,layer,aoi=None,quality=True,max_side=None):
    if quality:check_retrieval_quality(layer)
    product.unchanged(); rs,cs=selection(layer,aoi)
    step=max(1,math.ceil(max(rs.stop-rs.start,cs.stop-cs.start)/(max_side or 10**12)))
    rs=slice(rs.start,rs.stop,step);cs=slice(cs.start,cs.stop,step)
    with h5py.File(product.file,'r') as h:
        values=clean(h[layer.path],(rs,cs))
        if layer.components:
            cc=clean(h[layer.components],(rs,cs));values[~np.isfinite(cc)|(cc<=0)]=np.nan
        if quality and layer.quality:
            q=clean(h[layer.quality],(rs,cs));values[~quality_valid(q,layer.quality_rule)]=np.nan
        if quality and layer.surface_quality:
            q=clean(h[layer.surface_quality],(rs,cs));values[~np.isfinite(q)|(q!=0)]=np.nan
    x,y=layer.x[cs],layer.y[rs]
    if aoi:
        # Bounding-box selection in projected CRS is only a candidate window.
        # Apply geographic centre-in-AOI selection to the actual source cells.
        lon,lat=Transformer.from_crs(layer.epsg,4326,always_xy=True).transform(*np.meshgrid(x,y))
        w,s,e,n=aoi;values[(lon<w)|(lon>e)|(lat<s)|(lat>n)]=np.nan
    return dict(values=values,x=x,y=y,row_offset=rs.start,col_offset=cs.start,stride=step,layer=layer)

def point(product,layer,row,col,quality=True):
    if quality:check_retrieval_quality(layer)
    product.unchanged()
    if not (0<=row<layer.shape[0] and 0<=col<layer.shape[1]):raise IndexError('격자 밖 지점입니다.')
    with h5py.File(product.file,'r') as h:
        value=float(clean(h[layer.path],(row,col)));detail={}
        for label,path in (('retrievalQualityFlag',layer.quality),('surfaceQualityFlag',layer.surface_quality),('uncertainty',layer.uncertainty),('connectedComponents',layer.components)):
            if path:detail[label]=float(clean(h[path],(row,col)))
        valid=math.isfinite(value)
        if layer.components:valid &= math.isfinite(detail['connectedComponents']) and detail['connectedComponents']>0
        if quality:
            if 'retrievalQualityFlag' in detail:valid &= bool(quality_valid(np.asarray(detail['retrievalQualityFlag']),layer.quality_rule))
            if 'surfaceQualityFlag' in detail:valid &= math.isfinite(detail['surfaceQualityFlag']) and detail['surfaceQualityFlag']==0
    return dict(value=value,valid=valid,row=row,col=col,x=float(layer.x[col]),y=float(layer.y[row]),unit=layer.unit,**detail)

def batch_check(products):
    if not products:raise ValueError('파일을 추가하세요.')
    kinds={p.kind for p in products}
    if len(kinds)!=1:raise ValueError('GUNW와 SME2는 별도 입력 묶음으로 분석하세요.')
    first=products[0];keys=('trackNumber','frameNumber','orbitPassDirection','lookDirection','productVersion','productSpecificationVersion','processingType')
    for p in products:
        p.unchanged()
        for key in keys:
            if len(products)>1 and (not p.metadata.get(key) or p.metadata.get(key)!=first.metadata.get(key)):
                raise ValueError(f'{key}가 없거나 서로 다릅니다. 동일한 관측/제품 버전을 선택하세요: '+Path(p.file).name)
        if not first.layers[0].same_grid(p.layers[0]):raise ValueError('파일 간 격자가 일치하지 않습니다. 동일한 track/frame 자료를 선택하세요. 자동 리샘플링하지 않습니다.')
        if first.layers[0].path!=p.layers[0].path:raise ValueError('편파/주파수 또는 제품 레이어가 서로 다릅니다.')
        for key in ('radarBand','frequencyAHz','frequencyBHz'):
            if p.metadata.get(key)!=first.metadata.get(key):raise ValueError('레이더 대역/주파수가 서로 다릅니다: '+key)
    if first.kind=='GUNW':
        adj={};pairs=set()
        for p in products:
            a=p.metadata['referenceZeroDopplerStartTime'][:10];b=p.metadata['secondaryZeroDopplerStartTime'][:10]
            for d in (a,b):datetime.fromisoformat(d)
            edge=tuple(sorted((a,b)))
            if a==b or edge in pairs:raise ValueError('중복되거나 같은 날짜의 간섭쌍입니다.')
            pairs.add(edge);adj.setdefault(a,set()).add(b);adj.setdefault(b,set()).add(a)
        seen=set();queue=[next(iter(adj))]
        while queue:
            v=queue.pop()
            if v in seen:continue
            seen.add(v);queue.extend(adj[v]-seen)
        if len(seen)!=len(adj):raise ValueError('간섭쌍 날짜 연결망이 끊어져 있습니다. 연결되는 GUNW를 추가하세요.')
        return dict(kind='GUNW',count=len(products),dates=sorted(adj),time_series_ready=len(adj)>=3)
    dates=[p.date for p in products]
    for d in dates:datetime.fromisoformat(d.replace('Z','+00:00'))
    if len(set(dates))!=len(dates):raise ValueError('같은 관측 시각의 SME2가 중복되어 있습니다.')
    return dict(kind='SME2',count=len(products),dates=sorted(dates),time_series_ready=len(dates)>1)
