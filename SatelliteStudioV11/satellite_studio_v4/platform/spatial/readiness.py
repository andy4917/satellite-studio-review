"""Cheap, explicit input preflight. Never substitutes data or scientific assumptions."""
from pathlib import Path
import numpy as np
from .core import GraphResourceLimit
OPTIONAL = {'roi', 'aoi_bounds', 'start', 'end', 'exclude', 'angle', 'region1', 'region2', 'previous_path', 'dem_provenance', 'predictor_description', 'null_source'}

def defaults(method, layer=None):
    from .registry import parameter_schema
    p = {k: d for k, _, d, _ in parameter_schema(method)}
    if layer is None:
        return p
    if 'exclude' in p:
        p['exclude'] = ','.join(layer.report.get('suggested_excluded_dates', []))
    if method in ('S008', 'S009'):
        dates = layer.report.get('temporal_support', {}).get('dates', [])
        if dates:
            p.update(start=dates[0], end=dates[-1])
    tr = layer.grid.get('transform')
    if layer.grid['metric'] and tr:
        step = max(abs(tr[2]), abs(tr[3]))
        if 'radii' in p:
            p['radii'] = ','.join((f'{step * i:g}' for i in range(1, 7)))
        if 'radius' in p:
            p['radius'] = f'{step * 3:g}'
    if 'row' in p:
        support = layer.valid.copy()
        rc = np.argwhere(support)
        if len(rc):
            center = (np.array(support.shape) - 1) / 2
            order = np.argsort(((rc - center) ** 2).sum(axis=1), kind='stable')
            r, c = rc[order[0]]
            p.update(row=int(r), column=int(c))
            if 'row2' in p:
                r, c = rc[order[min(len(order) - 1, max(1, len(order) // 2))]]
                p.update(row2=int(r), column2=int(c))
    return p

def check(method, layer, p):
    from .registry import capability, parameter_schema
    state, reason = capability(method, layer)
    if state in ('BLOCKED_INPUT', 'NOT_IMPLEMENTED'):
        return (state, reason)
    try:
        scope = np.ones(layer.values.shape, bool)
        if p.get('roi'):
            from .common import numbers
            b = numbers(p, 'roi')
            if len(b) != 4 or np.any(b != b.astype(int)):
                return ('NEEDS_INPUT', '분석 영역은 r0,r1,c0,c1 정수 4개로 입력하세요.')
            r0, r1, c0, c1 = b.astype(int)
            h, w = scope.shape
            if not (0 <= r0 < r1 <= h and 0 <= c0 < c1 <= w):
                return ('NEEDS_INPUT', '분석 영역이 원본 격자 밖입니다.')
            scope[:] = False
            scope[r0:r1, c0:c1] = True
        period_mode = method in ('S008', 'S009') and p.get('input_map', 'selected') != 'selected'
        period_hint = ''
        calendar=p.get('calendar')
        if calendar:
            from ...analysis.calendar_series import windows
            support=layer.report.get('temporal_support',{})
            if layer.report.get('dataset')!='timeseries' or support.get('resource_limit'):
                return ('NEEDS_INPUT',support.get('resource_limit') or 'Select a dated displacement timeseries dataset.')
            intervals=windows(support['dates'],calendar)
            multiple=method in ('S057','S058')
            if (multiple and len(intervals)<2) or (not multiple and calendar.get('selected') not in [row[0] for row in intervals]):
                return ('NEEDS_INPUT','계산할 구간을 선택하세요.')
            period_mode=True
            valid=layer.extras.get('spatial_eligibility',layer.valid) & scope
            if multiple and int(valid.sum())*len(intervals)*max(1,float(p.get('permutations',0)))>20000000:
                return ('NEEDS_INPUT','Reduce the analysis extent, date span or number of permutations.')
            if method=='S058' and float(p.get('permutations',0))<1:
                return ('NEEDS_INPUT','LISA 전이는 유의성 검정이 필요합니다.')
        elif period_mode:
            from .core import moran_period_bounds
            mode = p.get('input_map')
            start, end = moran_period_bounds(layer, p)
            if mode not in ('period_displacement', 'period_velocity'):
                return ('NEEDS_INPUT', '분석할 값의 종류를 선택하세요.')
            dates = layer.report['temporal_support']['dates']
            if mode == 'period_velocity':
                if layer.report['temporal_support'].get('resource_limit'):
                    return ('NEEDS_INPUT', layer.report['temporal_support']['resource_limit'])
                excluded = set(str(p.get('exclude', '')).replace(' ', '').split(',')) - {''}
                if excluded - set(dates):
                    return ('NEEDS_INPUT', '제외 날짜는 실제 관측일로 입력하세요.')
                chosen = [d for d in dates if start <= d <= end and d not in excluded]
                minimum = float(p.get('min_samples', 3))
                if minimum != int(minimum) or not 2 <= minimum <= len(chosen):
                    return ('NEEDS_INPUT', '최소 관측 수는 선택 기간의 유효 날짜 수 이내 정수로 입력하세요.')
            elif {start, end} & set(layer.report['temporal_support'].get('empty_dates', [])):
                return ('NEEDS_INPUT', '시작·종료일에 유효 관측이 없습니다. 날짜와 실제 0 변위 보존을 확인하세요.')
            valid = layer.extras.get('spatial_eligibility', layer.valid) & scope
            period_hint = f' · {start}–{end} · 실제 계산 시 기간별 결측 적용'
        else:
            valid = layer.valid & scope
        n = int(valid.sum())
        if method in {f'S{i:03}' for i in range(8, 17)}:
            if n < 3:
                return ('NEEDS_INPUT', '공간 통계에는 최소 3개의 유효 픽셀이 필요합니다.')
            if not period_mode and np.ptp(layer.values[valid]) == 0:
                return ('NOT_APPLICABLE', '선택 지도 값이 모두 같습니다. 변동이 있는 날짜나 결과를 선택하세요.')
        optional = OPTIONAL | ({'radius', 'inner'} if p.get('kind') in ('rook', 'queen') else set())
        if method in ('S008', 'S009') and p.get('input_map', 'selected') != 'period_velocity':
            optional |= {'min_samples', 'exclude'}
        missing = [label for k, label, _, _ in parameter_schema(method) if k not in optional and p.get(k) in ('', None)]
        if missing:
            return ('NEEDS_INPUT', '입력 필요: ' + ', '.join(missing[:3]) + '. 항목의 설명을 확인하세요.')
        for key, v in p.items():
            if key.endswith('_path') and v and (not Path(v).is_file()):
                return ('NEEDS_INPUT', '파일을 찾을 수 없습니다: ' + key)
        limits = {**{f'S{i:03}': 1500 for i in (25, 26, 27, 28, 29, 46, 51, 52, 53, 56, 74)}, **{f'S{i:03}': 10000 for i in (39, 40, 41)}}
        if method in limits and n > limits[method]:
            return ('NEEDS_INPUT', f'현재 {n:,}개 / 이 정확 계산의 한도 {limits[method]:,}개. 분석 영역(행·열)을 직접 좁혀주세요.')
        graph_hint = ''
        if p.get('kind') in ('distance', 'square') and 'radius' in p and (not period_mode):
            from .core import distance_geometry, distance_plan, check_graph_budget
            _, xy = distance_geometry(layer, valid)
            angle = float(p['angle']) if p.get('angle') not in ('', None) else None
            plan = distance_plan(xy, float(p['radius']), float(p.get('inner') or 0), angle, float(p.get('tolerance_angle') or 22.5), metric=np.inf if p.get('kind') == 'square' else 2)
            check_graph_budget(plan)
            if not plan['edges']:
                return ('NEEDS_INPUT', '이 거리 범위에 이웃이 없습니다. 반경·분석 영역을 확인하세요.')
            graph_hint = f" · 연결 {plan['edges']:,}개 · 가중치 {plan['csr_bytes'] / 2 ** 20:.1f} MiB"
        if method == 'S009':
            from .common import numbers
            radii = numbers(p, 'radii')
            if not 1 <= len(radii) <= 20 or np.any(~np.isfinite(radii)) or np.any(radii <= 0) or np.any(np.diff(radii) <= 0):
                return ('NEEDS_INPUT', '거리 구간은 증가하는 양수 1~20개로 입력하세요.')
            if p.get('angle') not in ('', None):
                angle = float(p['angle'])
                tol = float(p.get('tolerance_angle', 22.5))
                if not np.isfinite(angle) or not np.isfinite(tol) or (not 0 < tol <= 90):
                    return ('NEEDS_INPUT', '방향과 0 초과 90 이하의 허용폭을 입력하세요.')
            if not layer.grid['metric']:
                return ('NEEDS_INPUT', '거리 구간은 미터 단위 투영 좌표가 필요합니다.')
        confirmations = {'S069': ('block_null', 'exchangeable', '블록 교환가능성 가정을 확인해야 합니다.')}
        if method in confirmations:
            k, v, msg = confirmations[method]
            if p.get(k) != v:
                return ('NEEDS_INPUT', msg)
        if method in ('S069',):
            if np.any(scope & ~valid):
                return ('NOT_APPLICABLE', '결측 없는 직사각형 영역이 필요한 분석입니다. 분석 영역을 지정하세요. 빈 곳을 0으로 채우지 않습니다.')
        if 'row' in p:
            for suffix in ('', '2') if 'row2' in p else ('',):
                r, c = (float(p['row' + suffix]), float(p['column' + suffix]))
                if r != int(r) or c != int(c) or (not (0 <= r < valid.shape[0] and 0 <= c < valid.shape[1])) or (not valid[int(r), int(c)]):
                    return ('NEEDS_INPUT', '지도 상단 Pick point로 유효한 지점을 선택하세요.')
        support = layer.report.get('temporal_support', {})
        dates = support.get('dates', [])
        if not calendar and dates and (method.startswith('N') or method in {f'S{i:03}' for i in range(57, 67)}):
            if support.get('resource_limit'):
                return ('NEEDS_INPUT', support['resource_limit'])
            start = p.get('start') or dates[0]
            end = p.get('end') or dates[-1]
            excluded = set(str(p.get('exclude', '')).replace(' ', '').split(',')) - {''}
            if start not in dates or end not in dates or start >= end or excluded - set(dates):
                return ('NEEDS_INPUT', '실제 관측 날짜로 시작·종료·제외 날짜를 지정하세요.')
            chosen = [d for d in dates if start <= d <= end and d not in excluded]
            if len(chosen) < 2:
                return ('NEEDS_INPUT', '최소 2개 관측 날짜를 선택하세요.')
            empty = set(support.get('empty_dates', [])) & set(chosen)
            if method in ('S057', 'S058') and empty:
                why = '기준일의 실제 0 값이 NoData로 제외됩니다. 데이터 탭의 ‘실제 0 변위 보존’을 켜고 다시 확인하세요.' if empty & set(support.get('zero_reference_dates', [])) else '선택 기간에 유효 관측이 없는 날짜가 있습니다. 기간·제외 날짜를 확인하세요.'
                return ('NEEDS_INPUT', why)
            if method == 'S058' and float(p.get('permutations', 0)) < 1:
                return ('NEEDS_INPUT', 'LISA 전이는 유의성 검정이 필요합니다. 순열 횟수와 다중검정 보정을 지정하세요.')
            if method in ('S057', 'S058') and n * len(chosen) * max(1, float(p.get('permutations', 0))) > 20000000:
                return ('NEEDS_INPUT', '현재 픽셀×날짜×순열 수가 계산 한도를 넘습니다. 영역·기간·순열 횟수를 줄여주세요.')
        if 'cutoff' in p:
            cutoff = float(p['cutoff'])
            if not np.isfinite(cutoff):
                return ('NEEDS_INPUT', '임계값은 유한한 숫자로 입력하세요.')
        support_label = '마스크 통과 후보' if period_mode else '유효'
        return ('AVAILABLE', f'실행 가능 · {support_label} {n:,}개{graph_hint}{period_hint}. 설정값·단위·분석 범위를 확인한 뒤 실행하세요.')
    except GraphResourceLimit as exc:
        return ('NEEDS_INPUT', '계산 메모리 한도: ' + str(exc))
    except (ValueError, TypeError, KeyError, ZeroDivisionError) as exc:
        return ('NEEDS_INPUT', '입력 형식을 확인하세요: ' + str(exc))
