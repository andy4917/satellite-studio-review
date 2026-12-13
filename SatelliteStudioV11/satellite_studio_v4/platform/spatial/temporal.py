"""Common-support temporal spatial statistics and explicit time-space models."""
import copy
import numpy as np
from .common import number, result, time_cube
from .core import cancelled, moran, weights
IDS = {57, 58}

def run(code, layer, p, event=None):
    if code not in IDS:
        raise ValueError('Analysis is not included in Version 1.0.')
    from .registry import weight_options
    if p.get('calendar'):
        from .common import calendar_maps
        values,labels,unit=calendar_maps(layer,p['calendar'],sequence=True,event=event)
        _,H,W=values.shape
        common=np.isfinite(values).all(axis=0)
        report=dict(dates=labels,calendar=p['calendar'],map_unit=unit)
        arrays={};units={}
        base=copy.deepcopy(layer);base.valid=common
    else:
        a, good, dates, days = time_cube(layer, p)
        T, H, W = a.shape
        report = dict(dates=dates, time_coordinates='actual acquisition ordinal days', filled_observations=0)
        arrays = {}
        units = {}
        saved_W = None
        common = good.all(axis=0)
        base = copy.deepcopy(layer)
        base.valid = common
        values = a
        labels = dates
        if code == 57 and p.get('temporal_maps', 'acquisition') == 'annual':
            years = sorted(set((d[:4] for d in dates)))
            values = []
            labels = []
            for year in years:
                use = np.array([d.startswith(year) for d in dates])
                t = (days[use] - days[use].mean()) / 365.25
                if use.sum() < 3:
                    continue
                values.append(np.tensordot(t, a[use], axes=(0, 0)) / np.dot(t, t))
                labels.append(year)
            if len(values) < 2:
                raise ValueError('Annual comparison needs at least two years with three acquired dates each.')
            values = np.asarray(values)
            report['map_unit'] = 'm/year'
        else:
            report['map_unit'] = 'm'
    saved_W, ids, wi = weights(base, **weight_options(p))
    report.update(common_support_cells=int(common.sum()), weights=wi, support='intersection of validity masks across selected analysis maps')
    rows = []
    B = number(p, 'permutations', 0, minimum=0, maximum=9999, integer=True)
    seed = number(p, 'seed', 0, minimum=0, integer=True)
    if len(values) * max(B, 1) * len(ids) > 20000000:
        raise ValueError('RESOURCE_LIMIT: reduce date span, AOI or permutations.')
    if code == 58 and (not B):
        raise ValueError('LISA transitions need permutation significance and a declared multiple-testing correction.')
    clusters = []
    for label, v in zip(labels, values):
        cancelled(event)
        base.values = v
        try:
            if code == 57:
                out = moran(base, B, seed, event, **weight_options(p))
                rows.append(dict(date=label, **{k: out['report'][k] for k in ('I', 'p_two_sided', 'permutations')}))
            else:
                from .autocorrelation import run as local_run
                _, out = local_run(13, base, p, event)
                clusters.append(out['arrays']['map_cluster'])
                rows.append(dict(date=label, significant=int(np.nansum(out['arrays']['map_significant']))))
        except ValueError as exc:
            rows.append(dict(date=label, error=str(exc)))
            if code == 58:
                clusters.append(np.full((H, W), np.nan))
    if all(('error' in r for r in rows)):
        raise ValueError('No selected map has a defined statistic: ' + rows[0]['error'])
    if code == 57:
        from scipy.stats import false_discovery_control
        eligible = [i for i, r in enumerate(rows) if r.get('p_two_sided') is not None]
        if eligible:
            adjusted = false_discovery_control([rows[i]['p_two_sided'] for i in eligible], method='by')
            for i, q in zip(eligible, adjusted):
                rows[i]['p_adjusted_BY_across_dates'] = float(q)
        arrays.update(curve_x=np.arange(len(rows)), curve_y=np.array([r.get('I', np.nan) for r in rows]))
        report.update(x_label='Selected date / annual map index', y_label='Moran I', correction='BY across defined date tests')
    else:
        arrays['cluster_cube'] = np.asarray(clusters)
        transitions = []
        for t in range(len(clusters) - 1):
            left, right = clusters[t:t + 2]
            valid = np.isfinite(left) & np.isfinite(right)
            table = np.zeros((5, 5), int)
            for u, v in zip(left[valid].astype(int), right[valid].astype(int)):
                table[u, v] += 1
            transitions.append(dict(start=labels[t], end=labels[t + 1], counts=table.tolist(), valid_cells=int(valid.sum()), missing=int((~valid & common).sum())))
        arrays['map_first_cluster'] = clusters[0]
        arrays['map_last_cluster'] = clusters[-1]
        units = {k: '0 nonsignificant; 1 HH, 2 LH, 3 LL, 4 HL; NaN unavailable' for k in arrays if k.startswith('map_')}
        report.update(transitions=transitions, correction_scope='same procedure, separately within each date; transitions descriptive, not joint temporal inference')
    report.update(rows=rows, status='PARTIAL' if any(('error' in r for r in rows)) else 'COMPLETE')
    cancelled(event)
    out = result(f'S{code:03d}', arrays, units, **report)
    out['weights'] = saved_W
    return (layer, out)
