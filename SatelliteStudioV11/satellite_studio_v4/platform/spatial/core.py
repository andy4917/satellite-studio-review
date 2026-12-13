"""Auditable spatial weights, global Moran and actual-date period velocity."""
from __future__ import annotations
import copy
import numpy as np
from scipy import sparse
from scipy.spatial import cKDTree
from scipy.sparse.csgraph import connected_components
from .data import Layer, read_array, finite_mask, no_data_values, dates_from, unchanged

# Pair-based geostatistical algorithms retain their separate working-set cap.
MAX_EDGES = 4_000_000
MAX_GRAPH_BYTES = 256 * 1024 * 1024
_DISTANCE_COUNTS = {}


def distance_geometry(layer, valid=None):
    ids = np.flatnonzero(layer.valid if valid is None else valid)
    x, y = layer.coordinates(metric=True)
    return ids, np.column_stack((x.ravel()[ids], y.ravel()[ids]))


def distance_rows(tree, xy, radius, inner, angle, tolerance, event=None, metric=2):
    # Bound temporary Python neighbour lists; never materialize all pairs/COO.
    for start in range(0, len(xy), 64):
        cancelled(event)
        neighbours = tree.query_ball_point(xy[start:start+64], radius, p=metric, eps=0, return_sorted=True)
        for row, candidates in enumerate(neighbours, start):
            col = np.asarray(candidates, dtype=np.int32)
            delta = xy[col] - xy[row]
            distance = np.hypot(delta[:, 0], delta[:, 1]) if metric == 2 else np.max(np.abs(delta),axis=1)
            keep = distance > inner
            if angle is not None:
                az = np.degrees(np.arctan2(delta[:, 1], delta[:, 0])) % 180
                keep &= np.abs((az-angle+90) % 180-90) <= tolerance
            yield row, col[keep]


def distance_plan(xy, radius, inner=0., angle=None, tolerance=22.5, event=None, metric=2):
    if radius is None or not np.isfinite(radius) or not np.isfinite(inner) or radius <= 0 or inner < 0 or inner >= radius:
        raise ValueError('Distance band needs 0 <= inner < outer radius, in metres.')
    if angle is not None and (not np.isfinite(angle) or not np.isfinite(tolerance) or not 0 < tolerance <= 90):
        raise ValueError('Direction tolerance must be in (0, 90] degrees.')
    if metric not in (2,np.inf):raise ValueError('Unknown distance metric.')
    cancelled(event)
    key = (__import__('hashlib').sha256(xy.tobytes()).digest(), float(radius), float(inner), angle, tolerance, metric)
    count = _DISTANCE_COUNTS.get(key)
    if count is None:
        tree = cKDTree(xy)
        if angle is None:
            # Both counts include self/duplicates: subtraction implements (inner, outer].
            count = int(tree.count_neighbors(tree, radius, p=metric)) - int(tree.count_neighbors(tree, inner, p=metric))
        else:
            count = sum(len(col) for _, col in distance_rows(tree, xy, radius, inner, angle, tolerance, event,metric))
        if len(_DISTANCE_COUNTS) >= 16: _DISTANCE_COUNTS.pop(next(iter(_DISTANCE_COUNTS)))
        _DISTANCE_COUNTS[key] = count
    cancelled(event)
    size = count * 12 + (len(xy)+1) * 4  # float64 data + int32 indices/indptr
    return dict(edges=count, csr_bytes=size, graph_budget_bytes=MAX_GRAPH_BYTES)


class GraphResourceLimit(ValueError):
    pass


def check_graph_budget(plan):
    if plan['csr_bytes'] > MAX_GRAPH_BYTES:
        raise GraphResourceLimit(f"RESOURCE_LIMIT: exact distance graph has {plan['edges']:,} directed edges "
                         f"({plan['csr_bytes']/2**20:.1f} MiB CSR; budget {MAX_GRAPH_BYTES/2**20:.0f} MiB). "
                         'Choose a smaller radius or analysis extent. No radius or data was changed.')


def distance_matrix(xy, radius, inner, angle, tolerance, event=None, metric=2):
    plan = distance_plan(xy, radius, inner, angle, tolerance, event,metric)
    check_graph_budget(plan)
    if not plan['edges']: raise ValueError('No valid neighbour pairs. Change the mask or weight settings.')
    indices = np.empty(plan['edges'], dtype=np.int32)
    indptr = np.empty(len(xy)+1, dtype=np.int32); indptr[0] = 0
    offset = 0
    for row, col in distance_rows(cKDTree(xy), xy, radius, inner, angle, tolerance, event,metric):
        indices[offset:offset+len(col)] = col
        offset += len(col); indptr[row+1] = offset
    if offset != plan['edges']: raise RuntimeError('Distance neighbour count changed during construction.')
    return sparse.csr_matrix((np.ones(offset), indices, indptr), shape=(len(xy), len(xy)))


def cancelled(event):
    if event is not None and event.is_set(): raise InterruptedError('Analysis cancelled; no successful result saved.')

def weights(layer, kind='rook', normalization='row', radius=None, inner=0., angle=None, tolerance=22.5, event=None):
    cancelled(event)
    ids = np.flatnonzero(layer.valid)
    n = len(ids)
    if n < 3: raise ValueError('At least 3 valid pixels are required.')
    if kind in ('rook','queen'):
        lookup = np.full(layer.values.size,-1,dtype=np.int64);lookup[ids]=np.arange(n)
        lookup = lookup.reshape(layer.values.shape)
        pairs = []
        offsets=[(0,1),(1,0)] + ([(1,1),(1,-1)] if kind=='queen' else [])
        h,w=lookup.shape
        for dr,dc in offsets:
            r0,r1=max(0,-dr),min(h,h-dr);c0,c1=max(0,-dc),min(w,w-dc)
            a=lookup[r0:r1,c0:c1].ravel();b=lookup[r0+dr:r1+dr,c0+dc:c1+dc].ravel()
            keep=(a>=0)&(b>=0);pairs.append(np.column_stack((a[keep],b[keep])))
        pairs=np.concatenate(pairs)
    elif kind in ('distance','square'):
        _,xy=distance_geometry(layer)
        W=distance_matrix(xy,radius,inner,angle,tolerance,event,np.inf if kind=='square' else 2)
    else: raise ValueError('Unknown spatial weight definition.')
    if kind in ('rook','queen'):
        if pairs.size==0: raise ValueError('No valid neighbour pairs. Change the mask or weight settings.')
        r=np.r_[pairs[:,0],pairs[:,1]];c=np.r_[pairs[:,1],pairs[:,0]]
        if len(r)>MAX_EDGES: raise ValueError('Spatial graph exceeds the edge memory limit.')
        W=sparse.csr_matrix((np.ones(len(r)),(r,c)),shape=(n,n))
    degree=np.diff(W.indptr)
    islands=int((degree==0).sum())
    if normalization=='row':
        inverse=np.zeros(n);np.divide(1.,degree,out=inverse,where=degree>0)
        for start in range(0,n,256):
            cancelled(event)
            end=min(start+256,n)
            W.data[W.indptr[start]:W.indptr[end]] *= np.repeat(inverse[start:end],degree[start:end])
    elif normalization!='binary': raise ValueError('Choose binary or row-standardized weights.')
    info=dict(kind=kind,normalization=normalization,radius_m=radius if kind in ('distance','square') else None,inner_m=inner if kind in ('distance','square') else None,
        distance_definition='Euclidean (sqrt(dx²+dy²))' if kind=='distance' else 'square Chebyshev (max(abs(dx),abs(dy)))' if kind=='square' else 'grid adjacency',
        direction_degrees_east_counterclockwise=angle if kind in ('distance','square') else None,direction_tolerance=tolerance if angle is not None else None,
        n=n,edges=int(W.nnz),csr_bytes=int(W.data.nbytes+W.indices.nbytes+W.indptr.nbytes),construction='exact CSR; distance neighbours built in batches of 64 rows',S0=float(W.sum()),neighbours_min=int(degree.min()),neighbours_max=int(degree.max()),neighbours_mean=float(degree.mean()),islands=islands,components=int(connected_components(W,directed=False,return_labels=False)),
        diagonal='zero',island_policy='retain in n and centering, zero spatial lag',ordering='row-major valid pixel indices',
        mask_sha256=__import__('hashlib').sha256(layer.valid.tobytes()).hexdigest())
    cancelled(event)
    return W,ids,info

def permutation_tails(simulation, value):
    # Any rounding at the last few ulps must not split a mathematical tie.
    tolerance = 64 * np.finfo(float).eps * max(1., abs(value))
    upper = (1 + int(np.count_nonzero(simulation >= value - tolerance))) / (len(simulation) + 1)
    lower = (1 + int(np.count_nonzero(simulation <= value + tolerance))) / (len(simulation) + 1)
    return upper, lower


def moran(layer, permutations=999, seed=0, event=None, **weight_options):
    if not isinstance(permutations,int) or not 0<=permutations<=9999: raise ValueError('Permutations must be an integer from 0 to 9999.')
    W,ids,info=weights(layer,event=event,**weight_options)
    values=layer.values.ravel()[ids]
    # Rescaling avoids overflow without changing I or the permutation null.
    scale=float(np.max(np.abs(values)))
    if scale==0:raise ValueError('Moran is undefined for a constant field.')
    z=values/scale;z=z-z.mean();den=float(z@z)
    if den<=0 or not np.isfinite(den): raise ValueError('Moran is undefined for zero or non-finite variance.')
    n=len(z);factor=n/info['S0']/den
    I=float(factor*(z@(W@z)));expected=-1/(n-1)
    rng=np.random.default_rng(seed);simulation=np.empty(permutations)
    for b in range(permutations):
        cancelled(event);zp=rng.permutation(z);simulation[b]=factor*(zp@(W@zp))
    # Predeclared upper/lower alternatives; inclusive ties, +1 Monte Carlo correction.
    upper, lower = permutation_tails(simulation, I) if permutations else (None, None)
    sd=np.sqrt(den/n);standard=z/sd
    report=dict(method='Global Moran I',I=I,expected_I=expected,p_upper=upper,p_lower=lower,
        p_two_sided=min(1.,2*min(upper,lower)) if permutations else None,permutations=permutations,seed=seed,
        p_definition='min(1, 2*min((1+#I_perm>=I)/(B+1), (1+#I_perm<=I)/(B+1))); inclusive ties',
        null='random labeling conditional on fixed values, mask and W; assumes exchangeability',
        formula='I=(n/S0)*(z.T W z)/(z.T z), z=x-mean(x)',weights=info,
        warnings=['Random-label permutation significance is conditional, not evidence of a physical cause.']+
            (['Isolated pixels retained with zero lag.'] if info['islands'] else []))
    return dict(report=report,arrays=dict(pixel_index=ids,z=standard,lag=W@standard,simulation=simulation),weights=W)

def correlogram(layer, radii, permutations=999, seed=0, normalization='row', cumulative=True, angle=None, tolerance=22.5,event=None, geometry='distance'):
    if geometry not in ('distance','square'):raise ValueError('Choose Euclidean or square distance bins.')
    radii=np.asarray(radii,dtype=float)
    if not 1<=len(radii)<=20 or not np.all(np.isfinite(radii)) or np.any(radii<=0) or np.any(np.diff(radii)<=0):
        raise ValueError('Enter 1–20 strictly increasing positive radii in metres.')
    rows=[];previous=0.
    for radius in radii:
        cancelled(event)
        try:
            result=moran(layer,permutations,seed,event,kind=geometry,radius=float(radius),inner=0. if cumulative else previous,
                normalization=normalization,angle=angle,tolerance=tolerance)
            row=dict(radius_m=float(radius),inner_m=0. if cumulative else previous,**result['report'])
        except ValueError as exc: row=dict(radius_m=float(radius),inner_m=0. if cumulative else previous,error=str(exc))
        rows.append(row);previous=float(radius)
    if all('error' in row for row in rows): raise ValueError('No distance bin could be calculated: '+rows[0]['error'])
    from scipy.stats import false_discovery_control
    eligible=[i for i,r in enumerate(rows) if r.get('p_two_sided') is not None]
    if eligible:
        adjusted=false_discovery_control([rows[i]['p_two_sided'] for i in eligible],method='by')
        for i,q in zip(eligible,adjusted):rows[i]['p_adjusted_BY']=float(q)
    return dict(report=dict(method='Moran correlogram',rows=rows,bin_definition='cumulative' if cumulative else '(inner, outer]',geometry=geometry,normalization=normalization,angle_degrees=angle,direction_half_width=tolerance,permutations=permutations,
        status='PARTIAL' if any('error' in r for r in rows) else 'COMPLETE',correction='BY across defined distance bins',warnings=['Exploratory correlogram; conditional random-label inference.']),arrays={},weights=None)

def moran_period_bounds(layer,p):
    dates=layer.report.get('temporal_support',{}).get('dates',[])
    if layer.report.get('dataset')!='timeseries' or len(dates)<2:
        raise ValueError('Choose a dated displacement timeseries for period analysis.')
    scope=p.get('period_scope','full')
    if scope not in ('full','partial'):raise ValueError('Choose full or partial period.')
    start,end=(dates[0],dates[-1]) if scope=='full' else (p.get('start'),p.get('end'))
    if start not in dates or end not in dates or start>=end:
        raise ValueError('Choose two ordered observed acquisition dates.')
    return start,end


def period_displacement(layer, start, end, event=None):
    """Observed endpoint difference on matching source pixels; no temporal fill."""
    p=layer.report['parameters'];unchanged(layer.report['input'])
    dates=layer.report.get('temporal_support',{}).get('dates',[])
    if start not in dates or end not in dates or start>=end:
        raise ValueError('Choose two ordered observed acquisition dates.')
    if layer.report.get('dataset')!='timeseries' or layer.unit not in ('m','meter','metre','meters','metres'):
        raise ValueError('Period displacement requires a dated metre displacement time series.')
    first,attrs,grid,_=read_array(p['path'],'timeseries',dates.index(start))
    cancelled(event)
    last,_,_,_=read_array(p['path'],'timeseries',dates.index(end))
    support=layer.extras.get('spatial_eligibility',np.ones(first.shape,bool))
    nodata=no_data_values(attrs)
    valid=support & finite_mask(first,nodata,p['keep_zero']) & finite_mask(last,nodata,p['keep_zero'])
    values=last-first;valid &= np.isfinite(values)
    if valid.sum()<3:raise ValueError('Fewer than three pixels have both observed endpoint values.')
    report=copy.deepcopy(layer.report)
    report.update(dataset='period_displacement',date=None,unit='m',valid_count=int(valid.sum()),invalid_count=int(valid.size-valid.sum()),
        period=dict(start=start,end=end,definition='observed displacement at end minus observed displacement at start',excluded_dates_not_used=True),
        formula='d(end)-d(start); endpoint observations only; no interpolation or temporal fit',
        warnings=report['warnings']+['Endpoint difference is LOS displacement, not vertical settlement or a velocity.'])
    unchanged(report['input']);cancelled(event)
    return Layer(values,valid,np.isfinite(values),grid,'m',report,layer.extras.copy())

def period_velocity(layer, start, end, exclude=(), min_samples=3,event=None):
    p=layer.report['parameters']
    unchanged(layer.report['input'])
    cube,attrs,grid,meta=read_array(p['path'],'timeseries',cube=True)
    if str(attrs.get('UNIT','')).lower() not in ('m','meter','metre','meters','metres'):
        raise ValueError('Period velocity requires displacement explicitly recorded in metres.')
    dates,days=dates_from(meta['dates'])
    if start not in dates or end not in dates or dates.index(start)>=dates.index(end): raise ValueError('Choose two distinct ordered acquisition dates.')
    if set(exclude)-set(dates): raise ValueError('Excluded dates must occur in the input.')
    selected=np.array([start<=d<=end and d not in exclude for d in dates])
    if not 2<=min_samples<=int(selected.sum()): raise ValueError('Minimum samples must be at least 2 and no greater than the selected date count.')
    cube=cube[selected];t=(days[selected]-days[selected][0])/365.25
    nodata=no_data_values(attrs);valid=finite_mask(cube,nodata,p['keep_zero'])
    # Static spatial eligibility is reconstructed without the selected epoch validity.
    # load_layer's mask can exclude a pixel solely because that one date is absent.
    from .data import load_layer
    spatial=layer.extras.get('spatial_eligibility',np.ones(layer.values.shape,dtype=bool)).copy()
    if p['mask_path']:
        m,ma,mg,_=read_array(p['mask_path'],'mask');spatial &= finite_mask(m,no_data_values(ma))&(m==1)
    if p['quality_path']:
        q,qa,qg,_=read_array(p['quality_path'],'temporalCoherence');spatial &= finite_mask(q,no_data_values(qa))&(q>=p['threshold'])
    y=cube.reshape(len(t),-1);good=valid.reshape(len(t),-1)
    n=good.sum(axis=0);eligible=spatial.ravel()&(n>=min_samples)
    slope=np.full(y.shape[1],np.nan);intercept=slope.copy();rmse=slope.copy();condition=slope.copy()
    failures=[]
    # Solve together only for pixels sharing the exact same finite observation pattern.
    columns=np.flatnonzero(eligible)
    if not len(columns):raise ValueError('No pixel has enough valid dated observations.')
    packed=np.packbits(good[:,columns],axis=0).T
    patterns,inverse=np.unique(packed,axis=0,return_inverse=True)
    for group in range(len(patterns)):
        cancelled(event);cols=columns[inverse==group];ok=good[:,cols[0]]
        times=t[ok];center=float(times.mean());A=np.column_stack((np.ones(len(times)),times-center))
        try:
            coef,_,rank,s=np.linalg.lstsq(A,y[np.ix_(ok,cols)],rcond=None)
            cond=float(s[0]/s[-1]) if s[-1]>0 else np.inf
            if rank!=2 or not np.isfinite(cond):raise ValueError('Rank deficient date design.')
            prediction=A@coef;residual=y[np.ix_(ok,cols)]-prediction
            slope[cols]=coef[1];intercept[cols]=coef[0]-coef[1]*center
            rmse[cols]=np.sqrt(np.mean(residual**2,axis=0));condition[cols]=cond
        except (np.linalg.LinAlgError,ValueError) as exc:
            failures.append(dict(pixel_indices=cols.tolist(),reason=str(exc)))
    output=slope.reshape(layer.values.shape);mask=np.isfinite(output)&spatial
    fit_status=np.where(mask,0,np.where(spatial,1,3)).astype(np.uint8)
    for failure in failures:fit_status.ravel()[failure['pixel_indices']]=2
    if not mask.any():raise ValueError('All least-squares fits failed.')
    report=copy.deepcopy(layer.report)
    report.update(dataset='period_velocity',date=None,unit='m/year',valid_count=int(mask.sum()),invalid_count=int(mask.size-mask.sum()),
        method='N001 Period velocity',period=dict(start=start,end=end,excluded=list(exclude),dates=np.array(dates)[selected].tolist(),min_samples=min_samples),
        formula='d(t)=intercept+velocity*t; unweighted OLS with centered actual elapsed days / 365.25',
        rank_required=2,condition_max=float(np.nanmax(condition)),fit_failures=failures,fit_status_codes={'0':'fitted','1':'insufficient dates','2':'failed design','3':'outside analysis support'},
        status='PARTIAL' if np.any(spatial & ~mask) else 'COMPLETE',
        warnings=report['warnings']+['Unweighted linear LOS trend. RMSE is a fit residual, not velocity uncertainty. No confidence interval: temporal error covariance is not supplied.'])
    unchanged(report['input'])
    return Layer(output,mask,np.isfinite(output),grid,'m/year',report,{**layer.extras,**dict(sample_count=n.reshape(output.shape),
        intercept=intercept.reshape(output.shape),rmse=rmse.reshape(output.shape),condition=condition.reshape(output.shape),fit_status=fit_status)})

def summary(layer):
    x=layer.values[layer.valid]
    return dict(count=int(len(x)),unit=layer.unit,min=float(x.min()),max=float(x.max()),mean=float(x.mean()),median=float(np.median(x)),
        standard_deviation_population=float(x.std(ddof=0)),q05=float(np.quantile(x,.05)),q25=float(np.quantile(x,.25)),q75=float(np.quantile(x,.75)),q95=float(np.quantile(x,.95)))
