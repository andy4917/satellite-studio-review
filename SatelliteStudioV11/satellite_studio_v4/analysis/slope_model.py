"""Slope geometry driven by declared displacement components, never by colours.

Distances are metres and displacements are cumulative metres. Geometry at a
date is baseline + (observation(date) - observation(reference)); cumulative
observations are never accumulated again. Range surfaces retain each strip's
centreline and share interpolated boundary vertices for display only.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import math

import numpy as np
from pyproj import CRS, Geod, Transformer


class SlopeInputError(ValueError):
    """A requested geometry or physical interpretation is not supported."""


def _positive(value, name, *, zero=False):
    value=float(value)
    if not math.isfinite(value) or value<0 or (not zero and value==0):
        raise SlopeInputError(f'{name} must be finite and '+('nonnegative.' if zero else 'positive.'))
    return value


def _date_key(value):
    try:
        value=str(value)
        date=datetime.strptime(value,'%Y%m%d') if len(value)==8 and value.isdigit() else datetime.fromisoformat(value.replace('Z','+00:00'))
        return date.replace(tzinfo=timezone.utc).timestamp() if date.tzinfo is None else date.timestamp()
    except (ValueError,OverflowError) as exc:
        raise SlopeInputError('Use actual unique acquisition dates in chronological order.') from exc


@dataclass
class SlopeSource:
    """Explicit up/east/north observations on one unchanged source grid.

An omitted horizontal component means a declared zero-motion assumption; it
does not mean that component was measured. ``from_component`` is the only LOS
conversion here and requires the caller's explicit vertical-only assumption.
"""
    up: np.ndarray
    dates: tuple[str,...]
    transform: tuple
    crs: str
    east: np.ndarray | None = None
    north: np.ndarray | None = None
    valid_mask: np.ndarray | None = None
    provenance: dict = field(default_factory=dict)

    def __post_init__(self):
        self.up=np.asarray(self.up,dtype=float).copy()
        if self.up.ndim!=3 or not all(self.up.shape):
            raise SlopeInputError('Displacements must be date × row × column arrays in metres.')
        self.dates=tuple(str(d) for d in self.dates)
        if len(self.dates)!=len(self.up):raise SlopeInputError('One acquisition date is required for each displacement layer.')
        keys=np.asarray([_date_key(d) for d in self.dates])
        if np.any(np.diff(keys)<=0):raise SlopeInputError('Acquisition dates must be unique and strictly increasing.')
        self.transform=tuple(float(v) for v in self.transform)
        if len(self.transform)!=6 or not np.isfinite(self.transform).all():raise SlopeInputError('Six finite affine coefficients are required.')
        a,b,_,d,e,_=self.transform
        if a*e-b*d==0:raise SlopeInputError('Source raster transform is singular.')
        try:self.crs=CRS.from_user_input(self.crs).to_string()
        except Exception as exc:raise SlopeInputError('Source coordinate reference system is required.') from exc
        for name in ('east','north'):
            value=getattr(self,name)
            if value is not None:
                value=np.asarray(value,dtype=float).copy()
                if value.shape!=self.up.shape:raise SlopeInputError('All displacement components must use exactly the same grid and dates.')
                setattr(self,name,value)
        mask=np.ones(self.up.shape,dtype=bool) if self.valid_mask is None else np.asarray(self.valid_mask)
        if mask.shape not in (self.up.shape,self.up.shape[1:]) or not np.isin(mask,[0,1]).all():
            raise SlopeInputError('Use a boolean source mask matching the raster or complete time-series cube.')
        self.valid_mask=np.broadcast_to(mask,self.up.shape).astype(bool).copy()
        for name in ('up','east','north'):
            value=getattr(self,name)
            if value is not None:
                self.valid_mask &= np.isfinite(value)
                value.setflags(write=False)
        self.valid_mask.setflags(write=False)
        self.provenance=dict(self.provenance)
        self.provenance.setdefault('unit','m')
        if self.provenance['unit']!='m':raise SlopeInputError('Slope input must explicitly use displacement metres, not velocity or moisture.')
        zero=[name for name in ('east','north') if getattr(self,name) is None]
        if zero:self.provenance['zero_horizontal_components']=zero
        self.provenance['component_model']='up' + (' + east' if self.east is not None else '') + (' + north' if self.north is not None else '')

    @property
    def shape(self):return self.up.shape[1:]

    @classmethod
    def from_component(cls,values,component,dates,transform,crs,*,incidence_deg=None,
                       assume_vertical=False,valid_mask=None,provenance=None):
        component=str(component).strip().lower()
        provenance=dict(provenance or {})
        if component in ('up','vertical','u'):
            return cls(values,dates,transform,crs,valid_mask=valid_mask,provenance=provenance)
        if component!='los':raise SlopeInputError('Choose an up displacement source or verified paired East/Up results; a scalar horizontal source is insufficient.')
        if not assume_vertical or incidence_deg is None:
            raise SlopeInputError('LOS is not vertical displacement. Explicitly choose zero horizontal motion and provide incidence angle before conversion.')
        angles=np.asarray(incidence_deg,dtype=float)
        values=np.asarray(values,dtype=float)
        if angles.shape not in ((),values.shape[1:]):raise SlopeInputError('Incidence angle must be one value or the identical source raster grid.')
        cosine=np.cos(np.deg2rad(angles))
        good=np.isfinite(angles)&(angles>=0)&(angles<90)&(cosine>=1e-3)
        if not good.any():raise SlopeInputError('Incidence angle must be finite, from vertical, and safely below 90 degrees.')
        # Invalid geometry pixels cannot be converted. Keep them missing without
        # discarding valid neighbouring samples or filling geometry gaps.
        up=np.divide(values,cosine,out=np.full_like(values,np.nan),where=good)
        provenance.update(input_component='LOS',conversion='U = LOS / cos(incidence); E=N=0 explicitly assumed',
                          los_positive='toward satellite',vertical_assumption=True,
                          invalid_incidence_pixels=int(np.count_nonzero(~good)))
        return cls(up,dates,transform,crs,valid_mask=valid_mask,provenance=provenance)


@dataclass
class SlopeGeometry:
    baseline: np.ndarray
    displacement: np.ndarray
    valid: np.ndarray
    faces: np.ndarray
    face_strips: np.ndarray
    endpoints: np.ndarray
    dates: tuple[str,...]
    reference_index: int
    metadata: dict
    vertex_strips: np.ndarray | None = None

    @property
    def strip_count(self):return len(self.endpoints)

    @property
    def mode(self):return self.metadata['mode']

    def _epoch(self,epoch):
        if isinstance(epoch,(bool,np.bool_)) or int(epoch)!=epoch or not 0<=int(epoch)<len(self.dates):
            raise SlopeInputError('Date index is outside the slope time series.')
        return int(epoch)

    def points(self,epoch,scale=1.):
        epoch=self._epoch(epoch);scale=_positive(scale,'Display displacement scale')
        return np.where(self.valid[epoch,:,None],self.baseline+self.displacement[epoch]*scale,np.nan)

    def face_valid(self,epoch):
        return np.all(self.valid[self._epoch(epoch),self.faces],axis=1)

    def metrics(self,epoch):
        epoch=self._epoch(epoch);points=self.points(epoch);records=[]
        for strip,(ia,ib) in enumerate(self.endpoints):
            base=self.baseline[ib]-self.baseline[ia]
            base_horizontal=float(np.hypot(base[0],base[1]))
            base_height=float(-base[2]);base_angle=math.degrees(math.atan2(base_height,base_horizontal))
            record=dict(strip=strip,valid=bool(self.valid[epoch,ia] and self.valid[epoch,ib]),
                initial_distance_m=base_horizontal,initial_height_m=base_height,initial_angle_deg=base_angle)
            if record['valid']:
                delta=points[ib]-points[ia];horizontal=float(np.hypot(delta[0],delta[1]));height=float(-delta[2])
                angle=math.degrees(math.atan2(height,horizontal))
                record.update(horizontal_distance_m=horizontal,height_difference_m=height,
                    angle_deg=angle,angle_change_deg=angle-base_angle,length_m=float(np.linalg.norm(delta)),
                    ratio_h_over_v=horizontal/height if abs(height)>1e-12 else None,
                    grade_percent=100*height/horizontal if horizontal>1e-12 else None,
                    point_a_m=points[ia].tolist(),point_b_m=points[ib].tolist(),
                    displacement_a_m=self.displacement[epoch,ia].tolist(),displacement_b_m=self.displacement[epoch,ib].tolist())
            else:
                record.update(horizontal_distance_m=None,height_difference_m=None,angle_deg=None,
                    angle_change_deg=None,length_m=None,ratio_h_over_v=None,grade_percent=None,
                    point_a_m=None,point_b_m=None,displacement_a_m=None,displacement_b_m=None)
            records.append(record)
        result=dict(date=self.dates[epoch],reference_date=self.dates[self.reference_index],
                    per_strip=records,valid_strips=sum(r['valid'] for r in records),strip_count=self.strip_count)
        if self.mode=='pair':result.update(records[0])
        return result


def _indices(source,rows,cols,reference_index):
    rows=np.asarray(rows);cols=np.asarray(cols)
    if rows.shape!=cols.shape or not np.issubdtype(rows.dtype,np.integer) or not np.issubdtype(cols.dtype,np.integer):
        raise SlopeInputError('Use integer source row/column indices.')
    if np.any(rows<0) or np.any(cols<0) or np.any(rows>=source.shape[0]) or np.any(cols>=source.shape[1]):
        raise SlopeInputError('Selected cells are outside the source grid.')
    if isinstance(reference_index,bool) or int(reference_index)!=reference_index or not 0<=int(reference_index)<len(source.dates):
        raise SlopeInputError('Reference date is outside the source time series.')
    return rows,cols,int(reference_index)


def _world(source,rows,cols):
    a,b,c,d,e,f=source.transform
    return a*(cols+.5)+b*(rows+.5)+c,d*(cols+.5)+e*(rows+.5)+f


def _frame(source,rows,cols):
    x,y=_world(source,rows,cols)
    to_geo=Transformer.from_crs(source.crs,4326,always_xy=True)
    lon,lat=to_geo.transform(x,y)
    if not np.isfinite(lon).all() or not np.isfinite(lat).all():raise SlopeInputError('Selected coordinates cannot be projected to ground metres.')
    lon0=float(np.mean(lon));lat0=float(np.mean(lat))
    local=CRS.from_proj4(f'+proj=aeqd +lat_0={lat0:.14g} +lon_0={lon0:.14g} +datum=WGS84 +units=m')
    transform=Transformer.from_crs(4326,local,always_xy=True)
    xx,yy=transform.transform(lon,lat)
    return np.stack((xx,yy),axis=-1),np.asarray(lon),np.asarray(lat),transform,local.to_string(),to_geo


def _motion(source,rows,cols,reference_index,basis,lon,lat,transform):
    """Project geographical E/N onto the local section, including grid rotation."""
    valid=source.valid_mask[:,rows,cols] & source.valid_mask[reference_index,rows,cols][None,...]
    up=source.up[:,rows,cols]-source.up[reference_index,rows,cols]
    zeros=np.zeros_like(up)
    east=zeros if source.east is None else source.east[:,rows,cols]-source.east[reference_index,rows,cols]
    north=zeros if source.north is None else source.north[:,rows,cols]-source.north[reference_index,rows,cols]
    origin=np.stack(transform.transform(lon,lat),axis=-1)
    # One-metre geodesic directions account for meridian convergence. The
    # first-order transformation preserves common translations at identical
    # orientation and is appropriate to local displacement, not terrain scale.
    geod=Geod(ellps='WGS84')
    east_lon,east_lat,_=geod.fwd(lon,lat,np.full_like(lon,90.),np.ones_like(lon))
    north_lon,north_lat,_=geod.fwd(lon,lat,np.zeros_like(lon),np.ones_like(lon))
    evec=np.stack(transform.transform(east_lon,east_lat),axis=-1)-origin
    nvec=np.stack(transform.transform(north_lon,north_lat),axis=-1)-origin
    horizontal=east[...,None]*evec[None,...,:]+north[...,None]*nvec[None,...,:]
    x=horizontal[...,0]*basis[0]+horizontal[...,1]*basis[1]
    y=-horizontal[...,0]*basis[1]+horizontal[...,1]*basis[0]
    displacement=np.stack((x,y,up),axis=-1)
    return np.where(valid[...,None],displacement,np.nan),valid


def _basis(vector):
    norm=float(np.linalg.norm(vector))
    if not math.isfinite(norm) or norm<=1e-7:raise SlopeInputError('Choose distinct cells separated by a positive horizontal distance.')
    return np.asarray(vector)/norm,norm


def build_pair(source: SlopeSource,cells,ratio=.5,distance=None,height=None,reference_index=0):
    """Initial A=(0,height), B=(distance,0); both endpoints subsequently move."""
    cells=np.asarray(cells)
    if cells.shape!=(2,2):raise SlopeInputError('Choose exactly two source cells as (row,column).')
    rows,cols,reference_index=_indices(source,cells[:,0],cells[:,1],reference_index)
    xy,lon,lat,transform,local,_=_frame(source,rows,cols)
    basis,native_distance=_basis(xy[1]-xy[0])
    length=native_distance if distance is None else _positive(distance,'Horizontal distance')
    height=length*_positive(ratio,'Vertical/horizontal slope ratio',zero=True) if height is None else _positive(height,'Height difference',zero=True)
    baseline=np.array([[0.,0.,height],[length,0.,0.]])
    displacement,valid=_motion(source,rows,cols,reference_index,basis,lon,lat,transform)
    if not valid[reference_index].all():raise SlopeInputError('Both selected cells need a valid observation on the reference date.')
    return SlopeGeometry(baseline,displacement,valid,np.empty((0,3),dtype=np.int64),np.empty(0,dtype=np.int64),
        np.array([[0,1]],dtype=np.int64),source.dates,reference_index,
        dict(mode='pair',cells=cells.tolist(),source=dict(source.provenance),local_crs=local,
             original_map_distance_m=native_distance,input_distance_m=length,input_height_m=height,
             distance_overridden=distance is not None,metric_units='m',angle_units='degrees',
             axis='X: A to B horizontal; Y: transverse; Z: Up',
             displacement_reference='observed date minus chosen reference date'),np.zeros(2,dtype=np.int64))


def _groups(groups,nstrips,default_ratio,native_lengths):
    lengths=np.asarray(native_lengths,dtype=float).copy();heights=lengths*default_ratio
    membership=np.full(nstrips,-1,dtype=np.int64);records=[];seen=set()
    for index,group in enumerate(groups or []):
        raw=np.asarray(group.get('strips',[]))
        if raw.ndim!=1 or not len(raw) or not np.issubdtype(raw.dtype,np.integer):raise SlopeInputError('A slope part requires integer strip IDs.')
        strips=[int(v) for v in raw]
        if len(set(strips))!=len(strips) or any(v<0 or v>=nstrips for v in strips):raise SlopeInputError('Slope part strip IDs are duplicated or outside the selected surface.')
        if seen.intersection(strips):raise SlopeInputError('Slope parts overlap. Explicitly remove a strip from its previous part before assigning it again.')
        seen.update(strips)
        has_distance=group.get('distance') is not None;has_height=group.get('height') is not None
        if has_distance!=has_height:raise SlopeInputError('A part distance override requires both horizontal distance and height difference.')
        if has_distance:
            length=_positive(group['distance'],'Part horizontal distance');height=_positive(group['height'],'Part height difference',zero=True)
            lengths[strips]=length;heights[strips]=height
        else:
            ratio=_positive(group.get('ratio',default_ratio),'Part vertical/horizontal ratio',zero=True)
            heights[strips]=lengths[strips]*ratio
        membership[strips]=index
        records.append(dict(id=group.get('id',index+1),name=str(group.get('name',f'사면부분 {index+1}')),
            strips=strips,input_mode='distance_height' if has_distance else 'ratio',
            original_map_distance_m=native_lengths[strips].tolist(),
            input_distance_m=lengths[strips].tolist(),input_height_m=heights[strips].tolist(),
            ratio_v_over_h=(heights[strips]/lengths[strips]).tolist()))
    return lengths,heights,membership,records


def build_range(source: SlopeSource,bounds,direction='rows',ratio=.5,reference_index=0,groups=None):
    """A surface of native-width strips, sharing interpolated display boundaries.

``bounds`` uses half-open (row0,row1,col0,col1). X follows the selected row/column
direction; each cross-direction cell column is one selectable strip. Along X,
observations remain at their original cell centres. Across Y, source centreline
vertices alternate with shared boundaries. Outer half-cell edges repeat the
nearest centreline motion solely to depict a cell footprint.
"""
    raw=np.asarray(bounds)
    if raw.shape!=(4,) or not np.issubdtype(raw.dtype,np.integer):raise SlopeInputError('Select an integer half-open row/column rectangle.')
    r0,r1,c0,c1=map(int,raw)
    if not (0<=r0<r1<=source.shape[0] and 0<=c0<c1<=source.shape[1]):raise SlopeInputError('Selected range is outside the source grid.')
    if direction not in ('rows','rows_reverse','cols','cols_reverse'):raise SlopeInputError('Choose row or column slope direction, optionally reversed.')
    rows,cols=np.meshgrid(np.arange(r0,r1),np.arange(c0,c1),indexing='ij')
    if direction.startswith('cols'):rows=rows.T;cols=cols.T
    if direction.endswith('_reverse'):rows=rows[::-1];cols=cols[::-1]
    rows,cols,reference_index=_indices(source,rows,cols,reference_index)
    along,nstrips=rows.shape
    if along<2:raise SlopeInputError('A continuous slope requires at least two cells along its direction.')
    if len(source.dates)*along*(2*nstrips+1)>40_000_000:raise SlopeInputError('Selected slope is too large for interactive playback; reduce the selection.')
    xy,lon,lat,transform,local,to_geo=_frame(source,rows,cols)
    basis,_=_basis(np.mean(xy[-1]-xy[0],axis=0));cross=np.array([-basis[1],basis[0]])
    xx=xy@basis;yy=xy@cross;xx=xx-xx[0:1,:];yy=yy-yy[0,0]
    native_lengths=xx[-1].copy()
    if np.any(native_lengths<=0) or np.any(np.diff(xx,axis=0)<=0):raise SlopeInputError('Selected slope direction is not monotonic in local ground coordinates.')
    ratio=_positive(ratio,'Vertical/horizontal slope ratio',zero=True)
    lengths,heights,membership,group_records=_groups(groups,nstrips,ratio,native_lengths)
    fraction=xx/native_lengths
    center=np.stack((fraction*lengths,yy,(1-fraction)*heights),axis=-1)
    motion,valid=_motion(source,rows,cols,reference_index,basis,lon,lat,transform)
    if not valid[reference_index].any():raise SlopeInputError('No valid observations exist on the chosen reference date.')
    # Determine true native cross-cell width even for a one-strip rectangle.
    extra_rows=rows+(1 if direction.startswith('cols') else 0)
    extra_cols=cols+(0 if direction.startswith('cols') else 1)
    wx,wy=_world(source,extra_rows,extra_cols);wlon,wlat=to_geo.transform(wx,wy)
    extra=np.stack(transform.transform(wlon,wlat),axis=-1)
    signed_width=np.sum((extra-xy)*cross,axis=-1)
    if np.any(np.abs(signed_width)<1e-7):raise SlopeInputError('Native cells have no width perpendicular to the selected slope direction.')
    nodes=2*nstrips+1
    baseline=np.empty((along,nodes,3));delta=np.empty((len(source.dates),along,nodes,3));support=np.empty((len(source.dates),along,nodes),dtype=bool)
    baseline[:,1::2]=center;delta[:,:,1::2]=motion;support[:,:,1::2]=valid
    if nstrips>1:
        baseline[:,2:-1:2]=(center[:,:-1]+center[:,1:])/2
        delta[:,:,2:-1:2]=(motion[:,:,:-1]+motion[:,:,1:])/2
        support[:,:,2:-1:2]=valid[:,:,:-1]&valid[:,:,1:]
    for boundary,strip,sign in ((0,0,-1),(-1,-1,1)):
        baseline[:,boundary]=center[:,strip]
        baseline[:,boundary,1]+=sign*signed_width[:,strip]/2
        delta[:,:,boundary]=motion[:,:,strip];support[:,:,boundary]=valid[:,:,strip]
    faces=[];face_strips=[]
    for i in range(along-1):
        for j in range(nodes-1):
            a=i*nodes+j;b=(i+1)*nodes+j;c=b+1;d=a+1
            faces.extend(((a,b,c),(a,c,d)));face_strips.extend((j//2,j//2))
    faces=np.asarray(faces,dtype=np.int64);flat=baseline.reshape(-1,3)
    if np.mean(np.cross(flat[faces[:,1]]-flat[faces[:,0]],flat[faces[:,2]]-flat[faces[:,0]])[:,2])<0:
        faces=faces[:,[0,2,1]]
    endpoints=np.asarray([(2*j+1,(along-1)*nodes+2*j+1) for j in range(nstrips)],dtype=np.int64)
    vertex_strips=np.tile(np.clip(np.arange(nodes)//2,0,nstrips-1),along)
    return SlopeGeometry(flat,delta.reshape(len(source.dates),-1,3),support.reshape(len(source.dates),-1),faces,
        np.asarray(face_strips,dtype=np.int64),endpoints,source.dates,reference_index,
        dict(mode='range',bounds=[r0,r1,c0,c1],direction=direction,source=dict(source.provenance),local_crs=local,
             grid_shape=[along,nstrips],vertex_grid_shape=[along,nodes],strip_count=nstrips,
             source_cells=np.stack((rows,cols),axis=-1).tolist(),
             original_map_distance_m=native_lengths.tolist(),input_distance_m=lengths.tolist(),input_height_m=heights.tolist(),
             native_strip_width_m=np.mean(np.abs(signed_width),axis=0).tolist(),
             groups=group_records,strip_groups=membership.tolist(),ratio_v_over_h=ratio,
             interpolation='Display only: source centrelines retained; shared boundary mean requires both neighbours valid; outer half-cell footprint repeats edge centreline',
             metric_units='m',angle_units='degrees',axis='X: selected slope direction; Y: transverse; Z: Up',
             displacement_reference='observed date minus chosen reference date'),vertex_strips)


def slope_epochs(dates, config):
    from .calendar_series import day, windows
    start, end = day(config['start']), day(config['end'])
    if config['unit'] == 'observed':
        return [str(day(d)) for d in dates if start <= day(d) <= end]
    periods = windows(dates, config)
    return sorted({str(t) for _, first, last in periods for t in (first, last)})


def sample_slope(source, config, epochs):
    from dataclasses import replace
    from .calendar_series import Series, day
    if not epochs:
        raise ValueError('선택 기간에 완전한 집계 구간이 없습니다.')
    if list(epochs) == [str(day(d)) for d in source.dates]:
        return source
    components = {}
    for name in ('up','east','north'):
        values = getattr(source, name)
        if values is not None:
            series = Series(source.dates, np.where(source.valid_mask, values, np.nan))
            components[name] = np.stack([series.at(day(t), config['gap']) for t in epochs])
    return replace(source, dates=tuple(epochs), valid_mask=None, **components)
