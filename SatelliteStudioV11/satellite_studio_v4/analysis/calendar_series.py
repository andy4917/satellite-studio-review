"""Calendar aggregation shared by maps, point series and comparison statistics."""
from datetime import date
import numpy as np


def day(value):
    text=str(value)
    if len(text)==8 and text.isdigit():text=f'{text[:4]}-{text[4:6]}-{text[6:]}'
    return np.datetime64(date.fromisoformat(text[:10]),'D')


def windows(dates,config):
    start,end=day(config['start']),day(config['end'])
    if end<=start:return []
    unit=config['unit']
    if unit=='total':return [(f'{start} ~ {end}',start,end)]
    if unit=='observed':
        obs=sorted({day(value) for value in dates if start<=day(value)<=end})
        if config['quantity']=='stored':
            # Paper SKATER uses the actual last acquisition in each selected year.
            by_year={str(value)[:4]:value for value in obs
                     if value!=end or str(end)[5:]!='01-01'}
            return [(int(y),start,t) for y,t in by_year.items()]
        return [(str(b),a,b) for a,b in zip(obs,obs[1:])]
    if unit=='weekly':
        monday=start-np.timedelta64(start.astype(object).weekday(),'D')
        starts=np.arange(monday,end,np.timedelta64(7,'D'))
        return [(str(a),a,a+7) for a in starts if start<=a and a+7<=end]
    if unit=='quarterly':
        first=start.astype('datetime64[M]');first-=int(first.astype(int))%3
        starts=np.arange(first,end.astype('datetime64[M]')+1,3)
        return [(str(a)[:4]+' Q'+str(1+int(a.astype(int))%12//3),a.astype('datetime64[D]'),(a+3).astype('datetime64[D]'))
                for a in starts if start<=a.astype('datetime64[D]') and (a+3).astype('datetime64[D]')<=end]
    scale='Y' if unit=='annual' else 'M'
    ticks=np.arange(start.astype('datetime64['+scale+']'),end.astype('datetime64['+scale+']')+2)
    if config.get('partial') and config['quantity'] in ('change','cumulative'):
        return [(int(str(t)) if scale=='Y' else str(t),max(start,a),min(end,b))
                for t,a,b in zip(ticks,ticks.astype('datetime64[D]'),ticks[1:].astype('datetime64[D]'))
                if max(start,a)<min(end,b)]
    bounds=ticks.astype('datetime64[D]')
    return [(int(str(tick)) if scale=='Y' else str(tick),a,b) for tick,a,b in zip(ticks,bounds,bounds[1:]) if start<=a<b<=end]


class Series:
    """Order once. Interpolate adjacent samples only, without filling missing pixels."""
    def __init__(self,dates,values):
        keys=np.array([day(d) for d in dates],dtype='datetime64[D]')
        self.order=np.argsort(keys)
        self.days=keys[self.order]
        if len(set(keys))!=len(keys):raise ValueError('관측일이 중복됩니다.')
        self.values=np.asarray(values)
        if len(self.values)!=len(keys):raise ValueError('관측일과 자료 수가 다릅니다.')

    def at(self,t,gap):
        i=int(self.days.searchsorted(t))
        if i<len(self.days) and self.days[i]==t:return self.values[self.order[i]]
        if 0<i<len(self.days):
            length=int((self.days[i]-self.days[i-1]).astype(int))
            if gap==0 or length<=gap:
                w=int((t-self.days[i-1]).astype(int))/length
                return (1-w)*self.values[self.order[i-1]]+w*self.values[self.order[i]]
        return np.full(self.values.shape[1:],np.nan)

    def evaluate(self,interval,config):
        _,a,b=interval
        q=config['quantity'];gap=config.get('gap',0)
        if q=='stored':return self.at(b,gap)
        if q=='cumulative':a=day(config['start'])
        if q=='ols':
            which=(self.days>=a)&(self.days<=b)
            t=(self.days[which]-a).astype(float)/365.25
            v=self.values[self.order[which]]
            t=t.reshape((len(t),)+(1,)*(v.ndim-1))
            finite=np.isfinite(v);n=finite.sum(axis=0)
            with np.errstate(divide='ignore',invalid='ignore'):
                x=t-np.where(finite,t,0.).sum(axis=0)/n
                y=v-np.where(finite,v,0.).sum(axis=0)/n
                den=np.where(finite,x*x,0.).sum(axis=0)
                slope=np.where(finite,x*y,0.).sum(axis=0)/den
            return np.where((n>=config.get('minimum',3))&(den>0),slope,np.nan)
        delta=self.at(b,gap)-self.at(a,gap)
        return delta*365.25/int((b-a).astype(int)) if q=='rate' else delta


def grid_features(grid,config,intervals=None,away=False):
    periods=windows(grid.dates,config) if intervals is None else intervals
    if not periods:raise ValueError('선택 기간에 완전한 집계 구간이 없습니다.')
    series=Series(grid.dates,grid.values)
    values=np.stack([series.evaluate(interval,config) for interval in periods])
    values=np.where(grid.valid_mask,values,np.nan)
    if not np.isfinite(values).any():raise ValueError('분석 범위에 유효 셀이 없습니다.')
    if away:values=-values
    return values,dict(years=[label for label,a,b in periods],feature_dates=[str(b) for label,a,b in periods],
                       reference=config['start'],sign='away positive' if away else 'source LOS',
                       intervals=[[str(a),str(b)] for label,a,b in periods])
