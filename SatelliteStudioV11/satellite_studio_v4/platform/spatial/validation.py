"""Measurement covariance, declared block nulls and leakage-free spatial holdouts."""
import numpy as np
from .common import number, numbers, result
from .core import cancelled, weights, moran
IDS = {72, 69}

def observed_rectangle(layer):
    rows, cols = np.where(layer.valid)
    r0, r1 = (rows.min(), rows.max() + 1)
    c0, c1 = (cols.min(), cols.max() + 1)
    if not layer.valid[r0:r1, c0:c1].all():
        raise ValueError('NOT_APPLICABLE: this window correction requires a completely observed rectangular AOI. Missing cells cannot be treated as unobserved empty space.')
    return (r0, r1, c0, c1)

def run(code, layer, p, event=None):
    if code not in IDS:
        raise ValueError('Analysis is not included in Version 1.0.')
    from .registry import weight_options
    arrays = {}
    units = {}
    report = {}
    saved_W = None
    if code == 69:
        if p.get('block_null') != 'exchangeable':
            raise ValueError('Declare exchangeable equal-shaped blocks before requesting this conditional permutation test.')
        r0, r1, c0, c1 = observed_rectangle(layer)
        size = number(p, 'window', 3, minimum=1, integer=True)
        if (r1 - r0) % size or (c1 - c0) % size:
            raise ValueError('AOI dimensions must be divisible by block width; no cells are dropped.')
        cube = layer.values[r0:r1, c0:c1].reshape((r1 - r0) // size, size, (c1 - c0) // size, size).transpose(0, 2, 1, 3)
        blocks = cube.reshape(-1, size, size)
        if len(blocks) < 2:
            raise ValueError('At least two whole blocks are needed.')
        saved_W, ids, wi = weights(layer, **weight_options(p))
        v = layer.values.ravel()[ids]
        z = v - v.mean()
        den = z @ z
        if den == 0:
            raise ValueError('Constant field has undefined Moran statistic.')
        factor = len(ids) / wi['S0'] / den
        observed = float(factor * (z @ (saved_W @ z)))
        B = number(p, 'permutations', 99, minimum=1, maximum=9999, integer=True)
        seed = number(p, 'seed', 0, minimum=0, integer=True)
        if B * len(ids) > 20000000:
            raise ValueError('RESOURCE_LIMIT: reduce AOI or permutations.')
        rng = np.random.default_rng(seed)
        sim = np.empty(B)
        flat = np.empty_like(layer.values)
        for b in range(B):
            cancelled(event)
            shuffled = blocks[rng.permutation(len(blocks))].reshape(cube.shape).transpose(0, 2, 1, 3).reshape(r1 - r0, c1 - c0)
            flat[r0:r1, c0:c1] = shuffled
            z = flat.ravel()[ids] - v.mean()
            sim[b] = factor * (z @ (saved_W @ z))
        from .core import permutation_tails
        upper, lower = permutation_tails(sim, observed)
        arrays['simulation'] = sim
        report.update(I=observed, p_upper=upper, p_lower=lower, p_two_sided=min(1, 2 * min(upper, lower)), weights=wi, blocks=len(blocks), block_width_cells=size, permutations=B, seed=seed, null='fixed within-block arrangements, exchangeable block positions in a full rectangular AOI', warning='This null preserves within-block dependence only; arbitrary spatial dependence is not preserved.')
    else:
        rows = []
        settings = [dict(kind=k, normalization=n) for k in ('rook', 'queen') for n in ('binary', 'row')]
        angle = number(p, 'angle') if p.get('angle') not in ('', None) else None
        tolerance = number(p, 'tolerance_angle', 22.5, minimum=0, maximum=90)
        for radius in numbers(p, 'radii'):
            settings.extend((dict(kind='distance', normalization=n, radius=float(radius), angle=angle, tolerance=tolerance) for n in ('binary', 'row')))
        if len(settings) > 44:
            raise ValueError('At most 20 distance radii.')
        for setting in settings:
            cancelled(event)
            try:
                out = moran(layer, permutations=0, seed=0, event=event, **setting)
                rows.append(dict(**setting, I=out['report']['I'], weights=out['report']['weights']))
            except ValueError as exc:
                rows.append(dict(**setting, error=str(exc)))
        if all(('error' in r for r in rows)):
            raise ValueError('No valid sensitivity comparison.')
        arrays.update(curve_x=np.arange(len(rows)), curve_y=np.array([r.get('I', np.nan) for r in rows]))
        report.update(rows=rows, x_label='Neighbour / normalization scenario', y_label='Moran I', scope='W sensitivity with fixed observed values and validity mask; no resampling or change of reference', inference='sensitivity is not uncertainty', status='PARTIAL' if any(('error' in r for r in rows)) else 'COMPLETE')
    out = result(f'S{code:03d}', arrays, units, **report)
    out['weights'] = saved_W
    return (layer, out)
