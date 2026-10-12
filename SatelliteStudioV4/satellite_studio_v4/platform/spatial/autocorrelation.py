"""PySAL adapters with explicit W and inference conventions."""
import numpy as np
from scipy.stats import false_discovery_control
from .common import number, result, mapped, secondary
from .core import weights, cancelled
IDS = {48, 13, 47}

def pysal_weights(W):
    from libpysal.weights import WSP
    return WSP(W).to_W(silence_warnings=True)

def run(code, layer, p, event=None):
    if code not in IDS:
        raise ValueError('Analysis is not included in Version 1.0.')
    from .registry import weight_options
    import esda
    other = None
    if code in (47, 48):
        layer, other = secondary(layer, p)
    options = weight_options(p)
    W, ids, info = weights(layer, event=event, **options)
    v = layer.values.ravel()[ids]
    n = len(v)
    if np.std(v) == 0:
        raise ValueError('Statistic undefined for constant valid values.')
    B = number(p, 'permutations', 0, minimum=0, maximum=9999, integer=True)
    seed = number(p, 'seed', 0, minimum=0, integer=True)
    w = pysal_weights(W)
    transform = 'R' if options['normalization'] == 'row' else 'B'
    arrays = {'pixel_index': ids}
    report = dict(weights=info, engine='esda ' + esda.__version__, permutations=B, seed=seed)
    if code in (13, 48):
        connected = np.asarray(W.getnnz(axis=1)).ravel() > 0
        report['island_policy'] = 'Retain all observations in standardization; isolated local statistics and p-values are undefined (NaN).'
        if B * n > 20000000:
            raise ValueError('RESOURCE_LIMIT: local permutation workload exceeds 20,000,000 cell-permutations. Reduce the AOI or permutation count.')
        alternative = p.get('alternative', 'greater')
        if alternative not in ('greater', 'lesser'):
            raise ValueError('Choose the declared upper or lower permutation tail.')
        kw = dict(permutations=B, n_jobs=1, keep_simulations=False, seed=seed, alternative=alternative)
        if code == 13:
            model = esda.Moran_Local(v, w, transformation=transform, **kw)
            stat = model.Is
            arrays['map_quadrant'] = mapped(layer, ids, model.q)
            report.update(formula_variant='(n-1)*e_i*(W e)_i/sum(e²)', quadrants='1 HH, 2 LH, 3 LL, 4 HL; quadrant alone is not significance')
        else:
            q = other.values.ravel()[ids]
            if np.std(q) == 0:
                raise ValueError('Secondary values are constant.')
            model = esda.Moran_Local_BV(v, q, w, transformation=transform, **kw)
            stat = model.Is
            arrays['map_quadrant'] = mapped(layer, ids, model.q)
            report['formula_variant'] = 'esda (n-1)*zx_i*(W zy)_i/sum(zx²), separate population-standardized variables'
        stat = np.asarray(stat, dtype=float).copy()
        stat[~connected] = np.nan
        if 'map_quadrant' in arrays:
            arrays['map_quadrant'].ravel()[ids[~connected]] = np.nan
        cancelled(event)
        arrays['map_statistic'] = mapped(layer, ids, stat)
        report['undefined_count'] = int((~np.isfinite(stat)).sum())
        if report['undefined_count']:
            report['status'] = 'PARTIAL'
        if B:
            raw = np.asarray(model.p_sim, dtype=float)
            eligible = np.isfinite(raw) & np.isfinite(stat)
            if np.any((raw[eligible] <= 0) | (raw[eligible] > 1)):
                raise ValueError('Engine returned invalid permutation p-values.')
            correction = p.get('correction', 'by')
            adjusted = np.full(n, np.nan)
            adjusted[eligible] = false_discovery_control(raw[eligible], method=correction)
            alpha = number(p, 'alpha', 0.05, minimum=0, maximum=1)
            arrays['map_p'] = mapped(layer, ids, np.where(eligible, raw, np.nan))
            arrays['map_adjusted_p'] = mapped(layer, ids, adjusted)
            arrays['map_significant'] = mapped(layer, ids, np.where(eligible, (adjusted <= alpha).astype(float), np.nan))
            if 'map_quadrant' in arrays:
                arrays['map_cluster'] = np.where(np.isfinite(arrays['map_adjusted_p']), np.where(arrays['map_adjusted_p'] <= alpha, arrays['map_quadrant'], 0), np.nan)
            report.update(null='conditional randomization with focal value fixed; exchangeability of other values', tail=alternative, p_definition='(1+inclusive tail exceedances)/(B+1)', minimum_p=1 / (B + 1), correction=correction, family_size=int(eligible.sum()), alpha=alpha)
        else:
            report['inference'] = 'statistic only; no significance labels'
    else:
        rows, cols = W.nonzero()
        wv = np.asarray(W[rows, cols]).ravel()
        den = float(np.sum((v - v.mean()) ** 2))
        S0 = info['S0']
        q = other.values.ravel()[ids]
        if np.std(q) == 0:
            raise ValueError('Secondary values are constant.')
        u = (v - v.mean()) / v.std(ddof=1)
        q = (q - q.mean()) / q.std(ddof=1)
        model = esda.Moran_BV(v, other.values.ravel()[ids], w, transformation=transform, permutations=0)
        value = float(model.I)
        statistic = lambda z: float(u @ (W @ z) / (n - 1))
        v = q
        name = 'I_BV'
        null = 'permute secondary values, primary values and W fixed'
        report['formula_variant'] = 'esda sample-standardized u.T W v/(n-1); no n/S0 correction'
        report[name] = value
        if B:
            rng = np.random.default_rng(seed)
            sim = np.empty(B)
            for b in range(B):
                cancelled(event)
                sim[b] = statistic(rng.permutation(v))
            upper = (1 + int((sim >= value).sum())) / (B + 1)
            lower = (1 + int((sim <= value).sum())) / (B + 1)
            report.update(p_upper=upper, p_lower=lower, p_two_sided=min(1.0, 2 * min(upper, lower)), null=null, p_definition='inclusive tails with +1; two-sided = min(1, 2*min(tails))')
            arrays['simulation'] = sim
    output = result(f'S{code:03d}', arrays, {k: 'dimensionless' for k in arrays if k.startswith('map_')}, **report)
    output['weights'] = W
    return (layer, output)
