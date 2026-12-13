"""Explicit method routing and parameter forms; no manifest eval."""
import copy
import numpy as np
from .catalog import BY_ID
from .common import number, numbers
from .data import unchanged
from .core import cancelled

def field(key, label, default='', choices=None):
    return (key, label, default, choices)
WEIGHT = [field('kind', 'Neighbours', 'rook', [('4 neighbours', 'rook'), ('8 neighbours', 'queen'), ('Metric distance band', 'distance')]), field('normalization', 'Weights', 'binary', [('Binary', 'binary'), ('Row standardized', 'row')]), field('radius', 'Outer radius (m)'), field('inner', 'Inner radius (m)', 0)]
INFERENCE = [field('permutations', 'Permutations · 0 = statistic only', 0), field('seed', 'Random seed', 0)]
SECONDARY = [field('secondary_path', 'Secondary result'), field('secondary_dataset', 'Secondary dataset', 'velocity'), field('secondary_epoch', 'Secondary date index · starts at 0', 0)]
PERIOD = [field('start', 'Start acquisition · YYYYMMDD'), field('end', 'End acquisition · YYYYMMDD'), field('exclude', 'Excluded acquisitions · comma separated')]
MORAN_SOURCE = [field('input_map', 'Map values', 'selected', [('Selected map / acquisition', 'selected'), ('End minus start · LOS displacement', 'period_displacement'), ('Period LOS velocity · dated OLS', 'period_velocity')])]
POINT = [field('row', 'Point 1 row · starts at 0', 0), field('column', 'Point 1 column · starts at 0', 0)]
POINT2 = [field('row2', 'Point 2 row', 0), field('column2', 'Point 2 column', 1)]
THRESHOLD = [field('cutoff', 'Active when value < threshold')]
CORRECTION = [field('correction', 'Multiple testing', 'by', [('BY', 'by'), ('BH', 'bh')]), field('alpha', 'Significance level', 0.05)]

def parameter_schema(method):
    n = int(method[1:])
    fields = [field('roi', 'Analysis rows/columns · r0,r1,c0,c1, end exclusive · blank = full')]
    if method in ('S008', 'S009'):
        fields += MORAN_SOURCE + [field('period_scope', 'Period', 'full', [('Full period', 'full'), ('Partial period', 'partial')])] + PERIOD + [field('min_samples', 'Minimum valid acquisitions', 3)]
    if n == 8:
        fields += [(*WEIGHT[0][:3], WEIGHT[0][3] + [('Square distance band', 'square')])] + WEIGHT[1:]
    elif n in (13, 47, 48, 56, 57, 58, 69):
        fields += WEIGHT
    if n in (8, 9, 13, 47, 48, 57, 58, 69):
        fields += INFERENCE
    if n in (47, 48):
        fields += SECONDARY
    if n in (13, 48, 58):
        fields += CORRECTION
    if n in (13, 48, 58):
        fields += [field('alternative', 'Permutation tail', 'greater', [('Upper tail', 'greater'), ('Lower tail', 'lesser')])]
    if n in (57, 58):
        fields += PERIOD
    if n in (9, 72):
        fields += [field('radii', 'Distance bin upper edges (m)'), field('angle', 'Direction (degrees from east) · blank = all'), field('tolerance_angle', 'Direction half-width (degrees)', 22.5)]
    if n == 9:
        fields += [field('geometry', 'Distance definition', 'distance', [('Euclidean radius · metres', 'distance'), ('Square / Queen ring · metres', 'square')]), field('normalization', 'Weights', 'binary', [('Binary', 'binary'), ('Row standardized', 'row')]), field('bin_type', 'Distance bins', 'ring', [('Disjoint rings', 'ring'), ('Cumulative radii', 'cumulative')])]
    if n == 56:
        fields += [field('clusters', 'Eigenvectors', 3)]
    if n == 57:
        fields += [field('temporal_maps', 'Map definition', 'acquisition', [('Acquisition displacement', 'acquisition'), ('Annual period velocity', 'annual')])]
    if n == 69:
        fields += [field('window', 'Square block width (cells)', 3), field('block_null', 'Block exchangeability', 'unconfirmed', [('Unconfirmed', 'unconfirmed'), ('Conditional exchangeable blocks', 'exchangeable')])]
    return fields

def implemented(method):
    return method in BY_ID

def capability(method, layer):
    if not implemented(method):
        return ('NOT_IMPLEMENTED', 'This analysis is not included in Version 1.0.')
    if layer is None:
        return ('BLOCKED_INPUT', 'Run Data Check.')
    if method in ('S057', 'S058') and layer.report.get('dataset') != 'timeseries':
        return ('BLOCKED_INPUT', 'Select a dated displacement timeseries dataset.')
    return ('NEEDS_PARAMETERS', 'Review the method inputs and parameters.')

def weight_options(p):
    kind = p.get('kind', 'rook')
    return dict(kind=kind, normalization=p.get('normalization', 'binary'), radius=number(p, 'radius', minimum=0) if kind in ('distance', 'square') else None, inner=number(p, 'inner', 0, minimum=0))

def execute(method, layer, p, event=None):
    if not implemented(method):
        raise ValueError('NOT_IMPLEMENTED: ' + method)
    cancelled(event)
    unchanged(layer.report['input'])
    layer = copy.deepcopy(layer)
    if p.get('roi'):
        bounds = numbers(p, 'roi')
        if len(bounds) != 4 or np.any(bounds != bounds.astype(int)):
            raise ValueError('ROI must be four integer bounds: r0,r1,c0,c1; end exclusive.')
        r0, r1, c0, c1 = bounds.astype(int)
        h, w = layer.values.shape
        if not (0 <= r0 < r1 <= h and 0 <= c0 < c1 <= w):
            raise ValueError('ROI bounds are outside the input grid.')
        scope = np.zeros((h, w), bool)
        scope[r0:r1, c0:c1] = True
        layer.valid &= scope
        layer.extras['analysis_scope'] = scope
        layer.extras['spatial_eligibility'] = layer.extras.get('spatial_eligibility', np.ones((h, w), bool)) & scope
        if not layer.valid.any() and not p.get('calendar') and (not (method in ('S008', 'S009') and p.get('input_map', 'selected') != 'selected')):
            raise ValueError('No valid cells in selected ROI.')
        layer.report['analysis_roi'] = [int(v) for v in bounds]
    if p.get('calendar') and method not in ('S057','S058'):
        from .common import calendar_maps
        values,labels,unit=calendar_maps(layer,p['calendar'],sequence=False,event=event)
        layer.values=values[0]
        layer.valid=np.isfinite(layer.values)
        layer.intrinsic=layer.valid.copy()
        if not layer.valid.any():raise ValueError('분석 범위에 유효 셀이 없습니다.')
        layer.unit=unit
        layer.report.update(unit=unit,calendar=p['calendar'],date=labels[0],moran_input_mode='calendar')
    elif method in ('S008', 'S009'):
        mode = p.get('input_map', 'selected')
        if mode != 'selected':
            if layer.report.get('dataset') != 'timeseries':
                raise ValueError('Period maps require a dated timeseries input.')
            from .core import moran_period_bounds
            start, end = moran_period_bounds(layer, p)
            if mode == 'period_displacement':
                from .core import period_displacement
                layer = period_displacement(layer, start, end, event)
            elif mode == 'period_velocity':
                from .core import period_velocity
                layer = period_velocity(layer, start, end, str(p.get('exclude', '')).replace(' ', '').split(',') if p.get('exclude') else [], number(p, 'min_samples', 3, minimum=2, integer=True), event)
            else:
                raise ValueError('Unknown Moran input map definition.')
        layer.report['moran_input_mode'] = mode
    if method == 'S008':
        from .core import moran
        output = moran(layer, number(p, 'permutations', 0, minimum=0, maximum=9999, integer=True), number(p, 'seed', 0, minimum=0, integer=True), event, **weight_options(p))
    elif method == 'S009':
        from .core import correlogram
        output = correlogram(layer, numbers(p, 'radii'), number(p, 'permutations', 0, minimum=0, maximum=9999, integer=True), number(p, 'seed', 0, minimum=0, integer=True), normalization=p.get('normalization', 'binary'), cumulative=p.get('bin_type', 'ring') == 'cumulative', angle=number(p, 'angle') if p.get('angle') not in ('', None) else None, tolerance=number(p, 'tolerance_angle', 22.5, minimum=0, maximum=90), event=event, geometry=p.get('geometry', 'distance'))
    else:
        from . import autocorrelation, regression, temporal, validation
        code = int(method[1:])
        module = autocorrelation if code in autocorrelation.IDS else regression if code in regression.IDS else temporal if code in temporal.IDS else validation
        layer, output = module.run(code, layer, p, event)
    cancelled(event)
    unchanged(layer.report['input'])
    spec = BY_ID[method]
    output['report'].update(method_id=method, method=method + ' · ' + spec['name'], parameters=p, representative_equation=spec['representative_equation'], conditions=spec['conditions'], source_urls=spec.get('source_urls', []))
    output['report'].setdefault('status', 'COMPLETE')
    layer.report['valid_count'] = int(layer.valid.sum())
    layer.report['invalid_count'] = int(layer.valid.size - layer.valid.sum())
    return (layer, output)
