"""Pure series preparation for measured plates on a native InSAR calendar."""
from __future__ import annotations
import datetime as dt
import numpy as np


def day(value):
    value = str(value)
    if len(value) == 8 and value.isdigit(): value = f'{value[:4]}-{value[4:6]}-{value[6:]}'
    return np.datetime64(dt.date.fromisoformat(value[:10]), 'D')


def interpolate(dates, values, target):
    """Only adjacent recorded dates bracket an interpolated value; no extrapolation."""
    dates = np.asarray(dates, dtype='datetime64[D]'); target = np.asarray(target, dtype='datetime64[D]')
    values = np.asarray(values, float)
    if not len(dates): return np.full(len(target), np.nan)
    return np.interp(target.astype('int64'), dates.astype('int64'), values, left=np.nan, right=np.nan)


def prepare_series(grid, row, col, mean, plates, settings):
    plates = [dict(p, records=[r for r in p.get('records', [])
              if not settings.get('actual_only', True) or r.get('actual') is not False]) for p in plates]
    empty_ids = [p['id'] for p in plates if not p.get('records')]
    plates = [p for p in plates if p.get('records')]
    dates = np.array([day(d) for d in grid.dates])
    order = np.argsort(dates); dates = dates[order]
    if not len(dates) or len(np.unique(dates)) != len(dates): raise ValueError('InSAR 관측일이 비어 있거나 중복됩니다.')
    values = [np.asarray(grid.values[:, row, col], float)[order]]
    if mean is not None: values.append(np.asarray(mean, float)[order])
    source = getattr(grid, 'source', {}) or {}
    component = str(source.get('component', 'LOS')).upper()
    unit = grid.unit
    message = ''
    comparable = bool(plates)
    if comparable:
        from .plate_compare import _insar_mm
        try:
            converted = [_insar_mm(v, unit) for v in values]
            if 'LOS' not in component and component not in ('VERTICAL', 'UP', 'U', 'DOWN', '수직'):
                raise ValueError('이 InSAR 성분은 실측값 데이터 수직 변위와 직접 비교할 수 없습니다.')
            # Stored legacy conversion/sign controls never transform raw data.
            values = converted
            unit = 'mm'
        except ValueError as exc:
            comparable = False; message = str(exc)
    ground = []
    for plate in plates:
        records = sorted(plate.get('records', []), key=lambda r: r['date'])
        pd = np.array([day(r['date']) for r in records], dtype='datetime64[D]')
        pv = np.array([r['value_mm'] for r in records], float)
        if len(np.unique(pd)) != len(pd): raise ValueError(f"{plate['id']}: 중복 측정일")
        common = interpolate(pd, pv, dates)
        within = (pd >= dates[0]) & (pd <= dates[-1])
        # Merge all real breakpoints with the InSAR calendar. Drawing only the
        # InSAR samples would flatten kinks that occur between acquisitions.
        line_dates = np.unique(np.concatenate((dates, pd[within])))
        ground.append(dict(id=plate['id'], dates=dates, common=common, original_dates=pd, original_values=pv, actual_dates=pd[within],
            actual=pv[within], notes=[str(r.get('note', '')) for r, keep in zip(records, within) if keep],
            actual_flags=[r.get('actual', True) for r, keep in zip(records, within) if keep],
            line_dates=line_dates, line_values=interpolate(pd, pv, line_dates)))
    reference = None
    if comparable:
        requested = settings.get('reference_date')
        supports = [dates[np.isfinite(v)] for v in values] + [p['original_dates'] for p in ground]
        ref = day(requested) if requested else max(d[0] for d in supports if len(d))
        iv = [interpolate(dates, v, [ref])[0] for v in values]
        gv = [interpolate(p['original_dates'], p['original_values'], [ref])[0] for p in ground]
        if not requested and not np.isfinite(iv + gv).all():
            common_valid = np.logical_and.reduce([np.isfinite(v) for v in values] + [np.isfinite(p['common']) for p in ground])
            candidates = np.flatnonzero(common_valid)
            if len(candidates):
                index = int(candidates[0]); ref = dates[index]
                iv = [v[index] for v in values]; gv = [p['common'][index] for p in ground]
        if any(not len(d) for d in supports) or not np.isfinite(iv + gv).all():
            comparable = False
            message = '모든 선택 시계열에 공통인 유효 기준일이 없어 실측값 데이터를 별도 축에 표시합니다.'
            values = [np.asarray(grid.values[:, row, col], float)[order]]
            if mean is not None: values.append(np.asarray(mean, float)[order])
            unit = grid.unit
        else:
            reference = str(ref)
            values = [v-baseline for v, baseline in zip(values, iv)]
            for p, baseline in zip(ground, gv):
                p['line_dates'] = np.unique(np.append(p['line_dates'], ref))
                p['line_values'] = interpolate(p['original_dates'], p['original_values'], p['line_dates'])
                for key in ('common', 'actual', 'line_values'): p[key] = p[key]-baseline
    return dict(dates=dates, values=values, unit=unit, ground=ground, comparable=comparable,
                separate=bool(ground) and not comparable, reference=reference, message=message,
                component=component, los_assumption=False, empty_ids=empty_ids,
                direction_note='원본 부호 유지 · 각도 환산 없음 · InSAR LOS와 실측값 데이터 수직은 서로 다른 관측 방향' if 'LOS' in component else '원본 부호 유지 · 각도 환산 없음')
