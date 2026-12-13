"""Landfill settlement monitoring-network design on a native InSAR grid.

Computes each analysis step independently so
that the spatial-analysis workspace can run, store and reopen it per run:

* distance Moran's I (circular / square, cumulative / outer band, analysis mask,
  reference points without neighbours excluded and the mean recomputed over the
  participating points, row-standardised weights w_ij = 1/q),
* the neighbours actually used for one reference cell (for display),
* Moran's I of point data restricted to pairs in the same block (plates),
* SKATER on year-end cumulative displacement vectors, k = 1..K per block with
  T(k), the within-group SSE summed over blocks and over all selected dates,
* within-block relative ranks of annual displacement, and the representative
  rank (median over years); interior / boundary adjacent-pair comparison,
* representative cells (annual displacement closest to the group mean) and the
  supplementary cells needed so that every cell is covered (all four corners
  inside one same-group site's radius).

No function writes files or modifies its inputs.
"""
from __future__ import annotations

from datetime import date
import math

import numpy as np

from .plates import (PlateGrid, PlateInputError, annual_los_features, year_end_feature_indices,
                     _calendar_observations, _coverage)

AWAY_POSITIVE_NOTE = 'LOS 부호: 위성에서 멀어지는 방향 + (MintPy 값 × −1)'


# ----------------------------------------------------------------------------
# Grid geometry
# ----------------------------------------------------------------------------
def cell_spacing(grid: PlateGrid):
    """Cell size in metres along columns (x) and rows (y) of an axis-aligned grid.

    A projected metre CRS uses the affine coefficients directly. A geographic
    grid is converted at the grid centre with the WGS84 ellipsoid and the
    approximation is reported, never hidden.
    """
    a, b, c, d, e, f = grid.transform
    if abs(b) > 1e-12 * max(abs(a), 1) or abs(d) > 1e-12 * max(abs(e), 1):
        raise PlateInputError('A rotated raster is not supported for distance neighbourhoods.')
    from pyproj import CRS, Geod
    crs = CRS.from_user_input(grid.crs)
    if crs.is_projected:
        unit = crs.axis_info[0].unit_conversion_factor if crs.axis_info else 1.
        return abs(a) * unit, abs(e) * unit, 'projected CRS cell size'
    rows, cols = grid.shape
    lon = c + a * cols / 2; lat = f + e * rows / 2
    geod = Geod(ellps='WGS84')
    _, _, dx = geod.inv(lon, lat, lon + a, lat)
    _, _, dy = geod.inv(lon, lat, lon, lat + e)
    return abs(dx), abs(dy), 'geographic grid: metres at grid centre (approximation)'


def _offsets(dx, dy, radius, shape):
    reach_c = int(math.floor(radius / dx + 1e-9)); reach_r = int(math.floor(radius / dy + 1e-9))
    rr, cc = np.mgrid[-reach_r:reach_r + 1, -reach_c:reach_c + 1]
    rr = rr.ravel(); cc = cc.ravel(); keep = (rr != 0) | (cc != 0)
    rr, cc = rr[keep], cc[keep]
    if shape == 'circle':
        dist = np.hypot(rr * dy, cc * dx)
    elif shape == 'square':
        dist = np.maximum(np.abs(rr) * dy, np.abs(cc) * dx)
    else:
        raise PlateInputError("Neighbourhood shape must be 'circle' or 'square'.")
    return rr, cc, dist


def _shift(array, dr, dc, fill):
    out = np.full_like(array, fill)
    h, w = array.shape
    r0, r1 = max(0, dr), min(h, h + dr); c0, c1 = max(0, dc), min(w, w + dc)
    if r0 < r1 and c0 < c1:
        out[r0 - dr:r1 - dr, c0 - dc:c1 - dc] = array[r0:r1, c0:c1]
    return out


def radii(step, maximum):
    if not (np.isfinite(step) and np.isfinite(maximum)) or step <= 0 or maximum < step:
        raise PlateInputError('Distance step and maximum radius must be positive with maximum ≥ step.')
    count = int(math.floor(maximum / step + 1e-9))
    if count > 400:
        raise PlateInputError('At most 400 distance steps are supported.')
    return [round(step * (i + 1), 9) for i in range(count)]


# ----------------------------------------------------------------------------
# Long-term LOS velocity
# ----------------------------------------------------------------------------
def los_velocity(grid: PlateGrid, min_samples=3):
    """Least-squares slope of displacement over actual dates (m/year), per cell."""
    days, order, ordinal = _calendar_observations(grid)
    t = (ordinal - ordinal[order[0]]) / 365.25
    values = grid.values.reshape(len(t), -1)
    finite = np.isfinite(values)
    n = finite.sum(axis=0)
    tt = np.where(finite, t[:, None], 0.); vv = np.where(finite, values, 0.)
    with np.errstate(invalid='ignore', divide='ignore'):
        tm = tt.sum(0) / n; vm = vv.sum(0) / n
        cov = (np.where(finite, (t[:, None] - tm) * (values - vm), 0.)).sum(0)
        var = (np.where(finite, (t[:, None] - tm) ** 2, 0.)).sum(0)
        slope = cov / var
    slope[(n < min_samples) | ~(var > 0)] = np.nan
    slope = slope.reshape(grid.shape)
    slope[~grid.valid_mask] = np.nan
    return slope, dict(definition='OLS slope of LOS displacement on actual dates', unit='m/year',
                       first_date=grid.dates[order[0]], last_date=grid.dates[order[-1]], dates=len(t),
                       min_samples=int(min_samples))


# ----------------------------------------------------------------------------
# Distance Moran on a grid
# ----------------------------------------------------------------------------
def _ring_sums(values, domain, rr, cc):
    """Sum of neighbour values and neighbour counts over the given offsets."""
    x = np.where(domain, values, 0.)
    s = np.zeros(values.shape); q = np.zeros(values.shape, dtype=np.int64)
    m = domain.astype(np.int64)
    h, w = values.shape
    for dr, dc in zip(rr.tolist(), cc.tolist()):
        r0,r1 = max(0, dr), min(h, h+dr)
        c0,c1 = max(0, dc), min(w, w+dc)
        if r0 < r1 and c0 < c1:
            s[r0-dr:r1-dr,c0-dc:c1-dc] += x[r0:r1,c0:c1]
            q[r0-dr:r1-dr,c0-dc:c1-dc] += m[r0:r1,c0:c1]
    s[~domain] = 0.; q[~domain] = 0
    return s, q


def _moran_from(values, domain, s, q):
    part = domain & (q > 0)
    n = int(part.sum())
    if n < 3:
        return dict(I=float('nan'), n=n, pairs=int(q[part].sum() // 2), excluded=int((domain & ~part).sum()))
    x = values[part]
    if np.ptp(x) == 0:
        return dict(I=float('nan'), n=n, pairs=int(q[part].sum() // 2), excluded=int((domain & ~part).sum()))
    mean = float(x.mean()); z = x - mean
    den = float(z @ z)
    lag = s[part] / q[part] - mean
    I = float(z @ lag / den) if den > 0 else float('nan')
    return dict(I=I, n=n, pairs=int(q[part].sum() // 2), excluded=int((domain & ~part).sum()), mean=mean,
                z=z / math.sqrt(den / n) if den > 0 else z, lag=lag / math.sqrt(den / n) if den > 0 else lag,
                participants=np.flatnonzero(part.ravel()))


def band_inner(radius, width):
    if not np.isfinite(width) or width <= 0:
        raise PlateInputError('Band width must be finite and positive.')
    return max(0., radius-width)


def distance_moran(values, domain, spacing, *, shape='circle', mode='cumulative', step=20., maximum=800.,
                   threshold=.5, width=None, cancel=None, progress=None):
    """Global Moran's I for each distance step.

    mode 'cumulative': all neighbours with 0 < d ≤ r; 'band': max(0, r − width) < d ≤ r.
    Neighbours and reference points are chosen inside ``domain`` only. A
    reference point without neighbours is excluded and the mean is recomputed
    over the participating points; w_ij = 1/q_i, so S0 = n.
    """
    values = np.asarray(values, float); domain = np.asarray(domain, bool) & np.isfinite(values)
    if mode not in ('cumulative', 'band'):
        raise PlateInputError("Neighbourhood mode must be 'cumulative' or 'band'.")
    dx, dy = spacing[:2]
    steps = radii(step, maximum)
    rr, cc, dist = _offsets(dx, dy, steps[-1], shape)
    rows = []; S = np.zeros(values.shape); Q = np.zeros(values.shape, dtype=np.int64); inner = 0.
    for k, r in enumerate(steps):
        if cancel is not None and cancel():
            raise InterruptedError('Cancelled')
        if mode == "band":
            inner = band_inner(r, step if width is None else width)
        ring = (dist > inner + 1e-9) & (dist <= r + 1e-9)
        s, q = _ring_sums(values, domain, rr[ring], cc[ring])
        if mode == 'cumulative':
            S += s; Q += q; s, q = S, Q
        res = _moran_from(values, domain, s, q)
        rows.append(dict(radius_m=float(r), inner_m=0. if mode == 'cumulative' else float(inner), I=res['I'],
                         n=res['n'], pairs=res['pairs'], excluded=res['excluded']))
        inner = r
        if progress:
            progress(k + 1, len(steps))
    crossing = next((row['radius_m'] for row in rows if np.isfinite(row['I']) and row['I'] < threshold), None)
    return dict(rows=rows, crossing_m=crossing, threshold=float(threshold), shape=shape, mode=mode,
                step_m=float(step), width_m=(float(step if width is None else width) if mode=='band' else None), maximum_m=float(maximum), cells=int(domain.sum()),
                weights='row standardised, w_ij = 1/q_i', island_policy='reference points without neighbours excluded; mean over participants')


def moran_at(values, domain, spacing, radius, *, shape='circle', mode='cumulative', step=20., width=None):
    """Moran's I, standardised value z and neighbour lag Wz at one distance (scatter plot)."""
    values = np.asarray(values, float); domain = np.asarray(domain, bool) & np.isfinite(values)
    inner = band_inner(radius, step if width is None else width) if mode == 'band' else 0.
    rr, cc, dist = _offsets(spacing[0], spacing[1], radius, shape)
    sel = (dist > inner + 1e-9) & (dist <= radius + 1e-9)
    s, q = _ring_sums(values, domain, rr[sel], cc[sel])
    out = _moran_from(values, domain, s, q)
    out.update(radius_m=float(radius), inner_m=float(max(inner, 0.)))
    return out


def neighbour_cells(domain, spacing, ref, radius, *, shape='circle', mode='cumulative', step=20., width=None):
    """Cells inside the neighbourhood of one reference cell: (used, excluded) masks.

    ``used`` are inside the analysis domain and enter the calculation; ``excluded``
    lie in the same distance range but outside the domain (mask, scope, missing).
    """
    domain = np.asarray(domain, bool)
    h, w = domain.shape; r0, c0 = divmod(int(ref), w)
    inner = band_inner(radius, step if width is None else width) if mode == 'band' else 0.
    rr, cc, dist = _offsets(spacing[0], spacing[1], radius, shape)
    sel = (dist > inner + 1e-9) & (dist <= radius + 1e-9)
    rows = r0 + rr[sel]; cols = c0 + cc[sel]
    inside = (rows >= 0) & (rows < h) & (cols >= 0) & (cols < w)
    rows, cols = rows[inside], cols[inside]
    used = np.zeros_like(domain); excluded = np.zeros_like(domain)
    ok = domain[rows, cols]
    used[rows[ok], cols[ok]] = True; excluded[rows[~ok], cols[~ok]] = True
    return used, excluded


# ----------------------------------------------------------------------------
# Plate (point) Moran within blocks
# ----------------------------------------------------------------------------
def plate_moran(xy, values, blocks, distances, *, mode='cumulative', width=None, permutations=999, seed=0,
                restricted=False):
    """Moran's I of point values using only pairs in the same block.

    ``distances``: cumulative radii (0 < d ≤ r) or, for mode 'band', band upper
    limits with lower limit ``upper − width`` (exclusive). At each distance only
    points with at least one neighbour participate; the mean and weights are
    recomputed over them. The one-sided p value is (#{I_perm ≥ I} + 1)/(B + 1),
    with values permuted among the participants (``restricted``: only within the
    same block).
    """
    xy = np.asarray(xy, float); values = np.asarray(values, float); blocks = np.asarray(blocks)
    n = len(values)
    if xy.shape != (n, 2) or blocks.shape != (n,):
        raise PlateInputError('Plate coordinates, values and blocks must align.')
    if mode not in ('cumulative', 'band') or (mode == 'band' and (width is None or not np.isfinite(width) or width <= 0)):
        raise PlateInputError("Invalid point neighbourhood mode or width.")
    if not np.isfinite(values).all() or not np.isfinite(xy).all():
        raise PlateInputError("Use finite plate coordinates and measurements.")
    if not isinstance(permutations, (int, np.integer)) or permutations < 0:
        raise PlateInputError("Invalid permutation count.")
    d = np.hypot(*(xy[:, None, :] - xy[None, :, :]).transpose(2, 0, 1))
    same = (blocks[:, None] == blocks[None, :]) & ~np.eye(n, dtype=bool)
    rng = np.random.default_rng(seed); rows = []
    for r in distances:
        lower = (r - width) if mode == 'band' else 0.
        adj = same & (d > 0) & (d <= r + 1e-9)
        if mode == 'band' and lower > 0:
            adj &= d > lower + 1e-9
        q = adj.sum(1); part = np.flatnonzero(q > 0)
        row = dict(distance_m=float(r), lower_m=float(max(lower, 0.)), n=int(len(part)), pairs=int(adj[np.ix_(part, part)].sum() // 2))
        row.update(excluded=n - len(part), inference='undefined')
        if len(part) < 3 or np.ptp(values[part]) == 0:
            row.update(I=None, p=None); rows.append(row); continue
        W = adj[np.ix_(part, part)].astype(float); W /= W.sum(1, keepdims=True)
        x = values[part]

        def stat(v):
            z = v - v.mean(); den = z @ z
            return float(z @ (W @ z) / den) if den > 0 else float('nan')
        I = stat(x)
        if not np.isfinite(I):
            row.update(I=None, p=None)
            rows.append(row)
            continue
        row.update(I=I, inference='disabled')
        if permutations:
            groups = [np.flatnonzero(blocks[part] == b) for b in np.unique(blocks[part])] if restricted else [np.arange(len(part))]
            count = 0
            for _ in range(int(permutations)):
                v = x.copy()
                for g in groups:
                    v[g] = v[rng.permutation(g)]
                count += stat(v) >= I - 1e-12
            row.update(p=(count + 1) / (permutations + 1), inference='Monte Carlo +1', draws=int(permutations))
        else:
            row['p'] = None
        rows.append(row)
    return dict(rows=rows, mode=mode, permutations=int(permutations), restricted=bool(restricted),
                seed=int(seed), p_definition='upper inclusive, 1e-12 tolerance, unadjusted by distance, Monte Carlo +1',
                neighbour_rule='same block only, Euclidean distance')


# ----------------------------------------------------------------------------
# SKATER on cumulative displacement histories
# ----------------------------------------------------------------------------
def cumulative_features(grid: PlateGrid, start_year=2019, end_year=2025, feature_indices=None, reference_date=None):
    """Year-end cumulative LOS vectors (m), optionally re-zeroed at a reference date."""
    idx = year_end_feature_indices(grid, start_year, end_year) if feature_indices is None else grid.indices(feature_indices)
    feats = grid.values[idx].copy()
    ref_note = grid.source.get('reference_date') or 'as stored'
    if reference_date:
        key = str(reference_date).replace('-', '')
        dates = [str(v).replace('-', '') for v in grid.dates]
        if key not in dates:
            raise PlateInputError(f'Reference date {reference_date} is not an observation date.')
        feats = feats - grid.values[dates.index(key)][None]
        ref_note = str(reference_date)
    return feats, dict(feature_dates=[grid.dates[i] for i in idx], unit='m', reference=ref_note)


def _tree_cut(component, adjacency, F):
    start = component[0]; parent = {start: -1}; order = [start]
    for u in order:
        for v in adjacency[u]:
            if v != parent[u]:
                parent[v] = u; order.append(v)
    count = {u: 1 for u in component}; sums = {u: F[u].copy() for u in component}
    total = F[component].sum(0); n = len(component); best = None
    for u in reversed(order):
        p = parent[u]
        if p == -1:
            continue
        nl = count[u]; nr = n - nl
        diff = sums[u] / nl - (total - sums[u]) / nr
        gain = float(nl * nr / n * (diff @ diff))
        edge = (min(u, p), max(u, p))
        if best is None or gain > best[0] or (gain == best[0] and edge < best[1]):
            best = (gain, edge)
        count[p] += count[u]; sums[p] += sums[u]
    return best


def _components(nodes, adjacency):
    seen = set(); out = []
    for s in nodes:
        if s in seen:
            continue
        comp = [s]; seen.add(s)
        for u in comp:
            for v in adjacency[u]:
                if v not in seen:
                    seen.add(v); comp.append(v)
        out.append(sorted(comp))
    return sorted(out, key=lambda c: c[0])


def _sse(F, comp):
    x = F[comp]; return float(((x - x.mean(0)) ** 2).sum())


def skater_sweep(features, sectors, k_max=7, *, adjacency_mode="rook", cut_features=None, cancel=None, progress=None):
    """SKATER per block for k = 1..k_max.

    Rook adjacency inside each block, Euclidean MST of the feature vectors, then
    repeatedly remove the tree edge with the largest SSE reduction. Returns the
    labels for every k (label = block * 1000 + group), T(k) per block and total.
    """
    features = np.asarray(features, float)
    sectors = np.asarray(sectors)
    T, H, Wd = features.shape
    if not T or sectors.shape != (H, Wd) or not np.isfinite(sectors).all() or not np.equal(sectors, np.floor(sectors)).all() or np.any(sectors < 0):
        raise PlateInputError('Expected non-negative integer sectors matching a nonempty feature stack.')
    support = (sectors > 0) & np.all(np.isfinite(features), axis=0)
    F = features.reshape(T, -1).T
    cuts = F
    if cut_features is not None:
        cut_features = np.asarray(cut_features, dtype=float)
        if cut_features.ndim != 3 or len(cut_features) == 0 or cut_features.shape[1:] != (H, Wd):
            raise PlateInputError('연결망과 분할 자료의 격자 크기가 다릅니다.')
        support &= np.all(np.isfinite(cut_features), axis=0)
        cuts = cut_features.reshape(len(cut_features), -1).T
    flat_sec = sectors.ravel(); ids = np.flatnonzero(support.ravel())
    if not len(ids):
        raise PlateInputError('선택한 구역에 모든 집계 구간의 연결망·분할 값이 유효한 셀이 없습니다. 기간과 관측 누락을 확인하세요.')
    if not isinstance(k_max, (int, np.integer)) or k_max < 1 or k_max > 50:
        raise PlateInputError('k must be between 1 and 50.')
    blocks, counts = np.unique(flat_sec[ids], return_counts=True)
    if len(blocks) != len(np.unique(sectors[sectors > 0])):
        raise PlateInputError('A block has no valid cells at all required dates.')
    if adjacency_mode not in ('rook', 'queen'):
        raise PlateInputError('Invalid adjacency mode.')
    k_max = min(k_max, int(counts.min()))
    k_min = 1
    labels = {k: np.zeros(H * Wd, np.int64) for k in range(1, k_max + 1)}
    sse = {}; blocks = sorted(int(b) for b in np.unique(flat_sec[ids]))
    for bi, b in enumerate(blocks):
        if cancel is not None and cancel():
            raise InterruptedError('Cancelled')
        nodes = [int(i) for i in ids if flat_sec[i] == b]
        node_set = set(nodes); edges = []
        for i in nodes:
            c = i % Wd
            adjacent=[i+1 if c<Wd-1 else -1,i+Wd]
            if adjacency_mode=='queen':adjacent.extend((i+Wd-1 if c>0 else -1,i+Wd+1 if c<Wd-1 else -1))
            for j in adjacent:
                if j >= 0 and j in node_set:
                    edges.append((float(np.linalg.norm(F[i] - F[j])), i, j))
        edges.sort()
        parent = {v: v for v in nodes}

        def root(v):
            while parent[v] != v:
                parent[v] = parent[parent[v]]; v = parent[v]
            return v
        adjacency = {v: set() for v in nodes}
        for _, i, j in edges:
            ri, rj = root(i), root(j)
            if ri != rj:
                parent[rj] = ri; adjacency[i].add(j); adjacency[j].add(i)
        k_min = max(k_min, len(_components(nodes, adjacency)))
        if k_min > k_max:
            raise PlateInputError(f'No common feasible k. At least {k_min} connected components, maximum k = {k_max}.')
        sse[b] = []
        for k in range(1, k_max + 1):
            comps = _components(nodes, adjacency)
            if k > len(comps):
                best = None
                for comp in comps:
                    if len(comp) > 1:
                        cut = _tree_cut(comp, adjacency, cuts)
                        if cut and (best is None or cut[0] > best[0]):
                            best = cut
                if best is not None:
                    u, v = best[1]; adjacency[u].discard(v); adjacency[v].discard(u)
                    comps = _components(nodes, adjacency)
            for g, comp in enumerate(comps, 1):
                labels[k][comp] = b * 1000 + g
            sse[b].append(sum(_sse(cuts, c) for c in comps))
        if progress:
            progress(bi + 1, len(blocks))
    total = [float(sum(sse[b][k] for b in blocks)) for k in range(k_max)]
    # Keep 1-based indexing for old saved runs, with no invalid labels or SSE
    # presented under a smaller, unattainable k.
    for k in range(1, k_min):
        labels.pop(k)
        total[k-1] = None
        for b in blocks:
            sse[b][k-1] = None
    return dict(k_min=k_min, labels={k: v.reshape(H, Wd) for k, v in labels.items()}, sse_by_block={int(b): v for b, v in sse.items()},
                T=total, blocks=blocks, support=support, k_max=int(k_max),
                definition='SSE over all cells and all selected dates (m²)')


def selected_sse(sweep, k_default, k_by_block=None):
    """SSE of the partition actually shown, including block overrides."""
    if not k_by_block:
        return sweep['T'][k_default-1]
    if not sweep.get('sse_by_block'):
        return None
    return float(sum(sweep['sse_by_block'][b][k_by_block.get(b, k_default) - 1]
                     for b in sweep['blocks']))


def compose_labels(sweep, k_default, k_by_block=None):
    """Labels with one k per block (overrides) from a sweep."""
    k_by_block = dict(k_by_block or {})
    first = sweep['labels'][sweep.get('k_min', 1)]
    out = np.zeros_like(first)
    sectors = first // 1000
    for b in sweep['blocks']:
        k = int(k_by_block.get(b, k_default))
        if k not in sweep['labels']:
            raise PlateInputError(f'Invalid k={k} for block {b}.')
        mask = sectors == b
        out[mask] = sweep['labels'][k][mask]
    return out


# ----------------------------------------------------------------------------
# Annual displacement, within-block ranks
# ----------------------------------------------------------------------------
def annual_displacement(grid: PlateGrid, start_year=2019, end_year=2025, away_positive=True):
    """Calendar-year LOS change (m): LOS(next Jan 1) − LOS(Jan 1), interpolated."""
    res = annual_los_features(grid, start_year, end_year)
    values = -res['values'] if away_positive else res['values']
    meta = dict(res['metadata'], sign=AWAY_POSITIVE_NOTE if away_positive else 'LOS sign as stored')
    return values, meta


def block_ranks(annual, sectors, *, ascending=False, summary="median"):
    """Relative rank P = r/N × 100 per year inside each block (largest value = 1).

    Ties receive the average rank. Returns P (T, H, W) and the median S over years.
    """
    from scipy.stats import rankdata
    annual = np.asarray(annual, float); sectors = np.asarray(sectors)
    P = np.full(annual.shape, np.nan)
    for t in range(annual.shape[0]):
        a = annual[t]
        for b in np.unique(sectors[sectors > 0]):
            m = (sectors == b) & np.isfinite(a)
            if not m.any():
                continue
            r = rankdata(a[m] if ascending else -a[m], method='average')
            P[t][m] = r / m.sum() * 100.
    import warnings
    with np.errstate(all='ignore'), warnings.catch_warnings():
        warnings.simplefilter('ignore', RuntimeWarning)  # cells outside every block are all-NaN
        S = (np.nanmean if summary=='mean' else np.nanmedian)(np.where(np.isfinite(P), P, np.nan), axis=0) if P.shape[0] else np.full(sectors.shape, np.nan)
    S[np.isnan(P).all(axis=0)] = np.nan
    return P, S


def pair_rank_differences(S, labels, sectors):
    """Mean absolute representative-rank difference of rook pairs per block.

    Pairs inside the same block are split into interior (same group) and
    boundary (different groups) pairs.
    """
    S = np.asarray(S, float); labels = np.asarray(labels); sectors = np.asarray(sectors)
    out = {}
    for a, b in (((slice(None), slice(None, -1)), (slice(None), slice(1, None))),
                 ((slice(None, -1), slice(None)), (slice(1, None), slice(None)))):
        sa, sb = sectors[a], sectors[b]; ok = (sa > 0) & (sa == sb) & np.isfinite(S[a]) & np.isfinite(S[b]) & (labels[a] > 0) & (labels[b] > 0)
        diff = np.abs(S[a] - S[b]); same = labels[a] == labels[b]
        for blk in np.unique(sa[ok]):
            m = ok & (sa == blk); row = out.setdefault(int(blk), dict(interior=[0., 0], boundary=[0., 0]))
            for key, sel in (('interior', m & same), ('boundary', m & ~same)):
                row[key][0] += float(diff[sel].sum()); row[key][1] += int(sel.sum())
    result = {}
    for blk, row in out.items():
        result[blk] = {k: dict(mean=(v[0] / v[1]) if v[1] else None, pairs=v[1]) for k, v in row.items()}
    return result


# ----------------------------------------------------------------------------
# Representatives and coverage
# ----------------------------------------------------------------------------
def representatives(labels, annual_year, *, target="mean"):
    """Per group: the cell whose annual displacement is closest to the group mean.

    Ties are broken by the smaller row-major cell index.
    """
    if target not in ('mean', 'median'):
        raise PlateInputError('Invalid representative target.')
    labels = np.asarray(labels).ravel(); a = np.asarray(annual_year, float).ravel()
    reps = {}
    for g in np.unique(labels[labels > 0]):
        ids = np.flatnonzero((labels == g) & np.isfinite(a))
        if not len(ids):
            raise PlateInputError(f'Group {g} has no valid representative for this period.')
        mean = a[ids].mean(); center=np.median(a[ids]) if target=='median' else mean; dev = np.abs(a[ids] - center)
        best = ids[np.flatnonzero(dev == dev.min())[0]]
        reps[int(g)] = dict(cell=int(best), group_mean=float(mean),target_value=float(center), value=float(a[best]))
    return reps


def coverage_layout(grid: PlateGrid, labels, reps, radius_m, *, time_limit_s=10., cancel=None, progress=None):
    """Representatives fixed, then the fewest supplementary cell centres.

    Coverage: all four corners of a cell within one site's radius, same group
    only. Solved per group with scipy.optimize.milp (HiGHS); a group whose
    optimum is not proved within the time limit is reported as such and the
    total is then *not* a proven minimum.
    """
    from .plates import plan_plates
    labels = np.asarray(labels)
    required = set(np.unique(labels[labels > 0]))
    if not required or set(reps) != required:
        raise PlateInputError('Every group needs one representative.')
    for group, rep in reps.items():
        cell = rep['cell']
        if not 0 <= cell < labels.size or labels.ravel()[cell] != group:
            raise PlateInputError('Representative must belong to its group.')
    sector_like = PlateGrid(grid.values[-1:], grid.valid_mask, grid.transform, grid.crs, grid.dates[-1:], grid.unit,
                            np.where(labels > 0, labels // 1000 if labels.max() >= 1000 else 1, 0), grid.source, grid.distance_crs)
    fixed = [r['cell'] for r in reps.values()]
    initial = np.zeros(labels.shape, bool)
    for g, r in reps.items():
        ids = np.flatnonzero(labels.ravel() == g)
        cov, _ = _coverage(sector_like, ids, float(radius_m), 'cell', 5_000_000, cancel)
        j = int(np.flatnonzero(ids == r['cell'])[0])
        hit = cov[:, j].toarray().ravel() > 0
        initial.ravel()[ids[hit]] = True
    plan = plan_plates(sector_like, labels, radius_m=float(radius_m), coverage_mode='cell', fixed_ids=fixed,
                       time_limit_s=float(time_limit_s), cancel=cancel, progress=progress)
    sup = [s['grid_index'] for s in plan['stations'] if s['source'] != 'fixed']
    proven = all(g['minimum_proven'] for g in plan['groups'])
    cells = int((labels > 0).sum())
    return dict(radius_m=float(radius_m), representatives=sorted(fixed), supplementary=sorted(sup),
                initially_covered=initial, initially_covered_count=int(initial.sum()), cells=cells,
                covered=plan['covered'], covered_count=int(plan['covered'].sum()),
                minimum_proven=bool(proven), groups=plan['groups'],
                rule='all four cell corners within one same-group site radius', solver='scipy.optimize.milp (HiGHS) per group')
