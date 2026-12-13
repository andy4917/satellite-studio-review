"""Shared contracts for downstream method adapters."""
import copy
import numpy as np
from .data import Layer, load_layer, aligned, read_array, finite_mask, no_data_values, dates_from

def number(p, key, default=None, minimum=None, maximum=None, integer=False):
    raw = p.get(key, default)
    if raw in ('', None):
        raise ValueError('Set ' + key.replace('_', ' ') + '.')
    try:
        value = float(raw)
    except (ValueError, TypeError):
        raise ValueError('Invalid number: ' + key)
    if not np.isfinite(value) or (minimum is not None and value < minimum) or (maximum is not None and value > maximum):
        raise ValueError('Out of range: ' + key)
    if integer:
        if value != int(value):
            raise ValueError(key + ' must be an integer.')
        return int(value)
    return value

def numbers(p, key, default=None):
    v = p.get(key, default)
    if isinstance(v, str):
        v = [s.strip() for s in v.split(',') if s.strip()]
    elif np.isscalar(v) and v is not None:
        v = [v]
    try:
        a = np.asarray(v, dtype=float)
    except (ValueError, TypeError):
        raise ValueError('Enter comma-separated numbers for ' + key)
    if a.ndim != 1 or not len(a) or (not np.all(np.isfinite(a))):
        raise ValueError('Invalid list: ' + key)
    return a

def result(method, arrays=None, units=None, **report):
    return dict(report=dict(method=method, **report), arrays=arrays or {}, map_units=units or {}, weights=None)

def mapped(layer, ids, values):
    out = np.full(layer.values.size, np.nan)
    out[ids] = values
    return out.reshape(layer.values.shape)

def secondary(layer, p, match_reference=False):
    path = p.get('secondary_path', '')
    if not path:
        raise ValueError('Select an existing secondary MintPy raster.')
    other = load_layer(path, p.get('secondary_dataset', 'velocity'), epoch=number(p, 'secondary_epoch', 0, minimum=0, integer=True), keep_zero=True)
    aligned(layer.grid, other.grid)
    if match_reference:
        if layer.unit != other.unit or not layer.report.get('reference') or layer.report['reference'] != other.report.get('reference'):
            raise ValueError('Comparison requires identical explicit units and reference metadata.')
    layer = copy.deepcopy(layer)
    layer.valid &= other.valid
    if not layer.valid.any():
        raise ValueError('No common valid cells.')
    layer.report['input'] += other.report['input']
    layer.report['secondary'] = other.report
    return (layer, other)

def time_cube(layer, p, complete=False):
    source = layer.report['parameters']['path']
    a, attrs, grid, meta = read_array(source, 'timeseries', cube=True)
    if str(attrs.get('UNIT', '')) != 'm':
        raise ValueError('Time analysis requires explicit displacement unit m.')
    dates, days = dates_from(meta['dates'])
    start = p.get('start') or dates[0]
    end = p.get('end') or dates[-1]
    if start not in dates or end not in dates or start >= end:
        raise ValueError('Choose an ordered acquisition period (YYYYMMDD).')
    exclude = set(str(p.get('exclude', '')).replace(' ', '').split(',')) - {''}
    if exclude - set(dates):
        raise ValueError('An excluded date does not exist.')
    use = np.array([start <= d <= end and d not in exclude for d in dates])
    a = a[use]
    days = days[use]
    dates = np.array(dates)[use].tolist()
    if len(dates) < 2:
        raise ValueError('At least two selected dates are needed.')
    good = finite_mask(a, no_data_values(attrs), layer.report['parameters']['keep_zero'])
    spatial = layer.extras.get('spatial_eligibility', layer.valid)
    good &= spatial[None, :, :]
    if complete:
        good &= good.all(axis=0)[None, :, :]
    return (a, good, dates, days)


def calendar_maps(layer, cfg, *, sequence, event=None):
    from ...analysis.calendar_series import Series, windows
    from .core import cancelled
    dates=layer.report.get('temporal_support',{}).get('dates',[])
    periods=windows(dates,cfg)
    if not sequence:
        periods=[item for item in periods if item[0]==cfg['selected']]
    if not periods or (sequence and len(periods)<2):
        raise ValueError('계산할 구간을 선택하세요.')
    if layer.report['temporal_support'].get('resource_limit'):
        raise ValueError(layer.report['temporal_support']['resource_limit'])
    if len(periods)*layer.valid.size>20000000:
        raise ValueError('Reduce the number of time intervals or the extent of the source grid.')
    values,valid,dates,_=time_cube(layer,{})
    observations=Series(dates,np.where(valid,values,np.nan))
    maps=[]
    for item in periods:
        cancelled(event)
        maps.append(observations.evaluate(item,cfg))
    return np.stack(maps),[str(item[0]) for item in periods],('m/year' if cfg['quantity'] in ('ols','rate') else 'm')
