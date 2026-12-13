"""Scientific figures shared by the workbench and reproducible paper exports.

Display choices never change the arrays, support mask, weights or inference.
Moran uses n/S0 times the raw lag, so the through-origin slope equals I for
both binary and row-standardized weights, including zero-neighbour rows.
"""
from datetime import date
import io
import numpy as np
from matplotlib.figure import Figure
TITLES = {'S008': "Global Moran's I", 'S009': 'Moran correlogram', 'S013': 'Local Moran / LISA', 'S047': 'Bivariate Moran', 'S048': 'Local bivariate Moran', 'S056': 'Moran eigenvectors', 'S057': 'Moran I over time', 'S058': 'LISA transitions', 'S069': 'Conditional block permutation', 'S072': 'Weight sensitivity'}
from matplotlib import colormaps, colors, dates as mdates
BLUE = '#2874a6'
RED = '#c74b35'

def title(result):
    mid = result['report'].get('method_id', '')
    return mid + ' · ' + TITLES[mid] if mid in TITLES else result['report'].get('method', 'Moran analysis')

def primary_map(result):
    mid = result['report'].get('method_id')
    a = result.get('arrays', {})
    preferred = {'S013': 'map_cluster' if 'map_cluster' in a else 'map_statistic', 'S048': 'map_cluster' if 'map_cluster' in a else 'map_statistic'}
    if mid in preferred and (preferred[mid] is None or preferred[mid] in a):
        return preferred[mid]
    return next((k for k in a if k.startswith('map_')), None)

def context(layer):
    r = layer.report
    period = r.get('period', {})
    when = r.get('date') or ''
    if isinstance(period, dict) and period.get('start'):
        when = f"{period['start']}–{period['end']}"
    return f"{r.get('dataset', 'Input')} · {when} · n = {int(layer.valid.sum()):,}"

def label_unit(name, unit):
    return name + (f' ({unit})' if unit else '')

def graph(figure, layer, result):
    figure.clear()
    a = result.get('arrays', {})
    r = result['report']
    mid = r.get('method_id', '')
    ax = figure.add_subplot(111)
    kind = 'diagnostic'
    if 'z' in a and 'lag' in a:
        x = np.asarray(a['z'])
        raw = np.asarray(a['lag'])
        w = r['weights']
        factor = len(x) / w['S0']
        y = factor * raw
        slope = float(x @ y / (x @ x))
        # A uniform zero-width edge keeps the same unoutlined points while
        # allowing Agg's cached marker path instead of per-point path drawing.
        ax.scatter(x, y, s=7, alpha=0.4, c='#468ac4', edgecolors='#468ac4', linewidths=0, rasterized=True)
        lo, hi = (float(x.min()), float(x.max()))
        xx = np.array([lo, hi])
        ax.plot(xx, slope * xx, color=RED, lw=1.8, label=f'Through-origin fit · slope = I = {slope:.5f}')
        ax.axhline(0, color='#8996a5', lw=0.8)
        ax.axvline(0, color='#8996a5', lw=0.8)
        ax.set_xlabel('Standardized LOS velocity z' if layer.unit == 'm/year' else 'Standardized LOS displacement z' if layer.unit == 'm' else 'Standardized value z')
        ax.set_ylabel('Normalized spatial lag (n / S0) Wz')
        ax.set_title('Moran scatterplot', loc='left', fontsize=12, fontweight='bold')
        p = r.get('p_two_sided')
        inference = f"Conditional two-sided p = {p:.4g}; B = {r['permutations']:,}" if p is not None else 'Significance not tested (0 permutations)'
        info = f"I = {r['I']:.5f}   E[I] = {r['expected_I']:.5g}\nn = {len(x):,}   S0 = {w['S0']:.6g}   isolates = {w['islands']}\n{w.get('kind', '')} · {w.get('normalization', '')} weights\n{inference}"
        if w.get('kind') in ('square', 'distance'):
            info += f"\nDistance band: ({w.get('inner_m', 0):g}, {w.get('radius_m', 0):g}] m"
        ax.text(0.02, 0.98, info, transform=ax.transAxes, va='top', fontsize=9)
        ax.margins(x=0.08, y=0.22)
        xmin, xmax = ax.get_xlim()
        ymin, ymax = ax.get_ylim()
        for x0, y0, text in ((xmax / 2, ymax / 2, 'HH'), (xmin / 2, ymin / 2, 'LL'), (xmin * 0.8, ymax * 0.2, 'LH'), (xmax / 2, ymin / 2, 'HL')):
            ax.text(x0, y0, text, ha='center', fontsize=10, alpha=0.65)
        ax.legend(loc='lower right', fontsize=8, framealpha=0.85)
        ax.margins(x=0.08, y=0.22)
        kind = 'moran'
    elif 'scatter_x' in a and 'scatter_y' in a:
        ax.scatter(a['scatter_x'], a['scatter_y'], s=8, alpha=0.3, c=BLUE, rasterized=True)
        ax.set_xlabel(label_unit('Primary', layer.unit))
        ax.set_ylabel(label_unit('Secondary', layer.report.get('secondary', {}).get('unit', layer.unit)))
    elif 'heatmap' in a:
        xx = np.asarray(a['heatmap_x'])
        is_date = 'ordinal' in r.get('x_label', '')
        if is_date:
            xx = ordinal_dates(xx)
        im = ax.pcolormesh(xx, a['heatmap_y'], a['heatmap'], shading='nearest', cmap='viridis', rasterized=True)
        figure.colorbar(im, ax=ax, label=r.get('power_unit', 'm²' if mid == 'S061' else 'Statistic'))
        if 'cone_of_influence' in a:
            ax.plot(xx, a['cone_of_influence'], color=RED, ls='--', label='Cone of influence')
            ax.legend(fontsize=8)
        ax.set_xlabel('Acquisition date' if is_date else r.get('x_label', 'X'))
        ax.set_ylabel(r.get('y_label', 'Y'))
        if is_date:
            date_axis(ax)
    elif 'curve_x' in a and 'curve_y' in a:
        xx = np.asarray(a['curve_x'])
        yy = np.asarray(a['curve_y'])
        xlabel = r.get('x_label', 'X')
        is_date = 'ordinal' in xlabel
        if is_date:
            xx = ordinal_dates(xx)
            xlabel = 'Acquisition date'
        elif mid in ('S057', 'S060') and r.get('rows'):
            key = 'date' if mid == 'S057' else 'end'
            labels = [row[key] for row in r['rows']]
            if all((len(v) == 8 for v in labels)):
                xx = [date(int(v[:4]), int(v[4:6]), int(v[6:8])) for v in labels]
                xlabel = 'Acquisition date'
                is_date = True
        ax.plot(xx, yy, 'o-', ms=3, lw=1, color=BLUE, label='Observed' if mid.startswith('N') and mid not in ('N006', 'N007', 'N012') else 'Statistic')
        if 'fitted_curve' in a:
            fit = np.asarray(a['fitted_curve'])
            xf = xx if len(fit) == len(xx) else np.asarray(xx)[np.isfinite(yy)]
            ax.plot(xf, fit, color=RED, lw=1.6, label='Fitted model')
            ax.legend(fontsize=9)
        ax.set_xlabel(xlabel)
        ax.set_ylabel(r.get('y_label', 'Value'))
        if is_date:
            date_axis(ax)
        if r.get('pixel') is not None:
            ax.text(0.02, 0.98, f"Pixel row, column = {r['pixel']} · n = {r.get('valid_count', '')}", transform=ax.transAxes, va='top', fontsize=9)
    elif 'temporal_components' in a or 'temporal_mixing' in a:
        curves = a['temporal_components'].T if 'temporal_components' in a else a['temporal_mixing']
        labels = r.get('dates', [])
        xx = [date(int(v[:4]), int(v[4:6]), int(v[6:8])) for v in labels] if len(labels) == len(curves) else np.arange(len(curves))
        for j in range(curves.shape[1]):
            ax.plot(xx, curves[:, j], label=f'Component {j + 1}', lw=1.2)
        ax.set_xlabel('Acquisition date' if labels else 'Acquisition index')
        ax.set_ylabel('Temporal loading')
        ax.legend(fontsize=8)
        if labels:
            date_axis(ax)
    elif r.get('rows') and any(('I' in row for row in r['rows'])):
        rows = r['rows']
        ax.plot([row.get('radius_m', i) for i, row in enumerate(rows)], [row.get('I', np.nan) for row in rows], 'o-', color=BLUE, ms=4)
        ax.axhline(0, color='#8996a5', lw=0.8)
        ax.set_xlabel('Distance bin upper edge (m)')
        ax.set_ylabel("Moran's I")
        if mid == 'S009':
            shape = 'Square (Chebyshev)' if r.get('geometry') == 'square' else 'Circular (Euclidean)'
            direction = 'All directions' if r.get('angle_degrees') is None else f"Axis {r['angle_degrees']:g}° ± {r['direction_half_width']:g}° from east"
            ax.text(0.98, 0.98, f"{shape} · {r.get('bin_definition', '')}\n{r.get('normalization', '')} weights · {direction}", transform=ax.transAxes, ha='right', va='top', fontsize=8)
            ax.margins(y=0.25)
    elif 'simulation' in a and len(a['simulation']):
        ax.hist(a['simulation'], bins='auto', color=BLUE, alpha=0.8)
        ax.set_xlabel('Conditional null statistic')
        ax.set_ylabel('Permutation count')
        for key in ('C', 'G', 'BB', 'I_BV'):
            if key in r:
                ax.axvline(r[key], color=RED, label=f'Observed {key} = {r[key]:.5g}')
                ax.legend(fontsize=9)
                break
    else:
        maps = {k: v for k, v in a.items() if k.startswith('map_') and np.asarray(v).shape == layer.values.shape}
        key = primary_map(result)
        v = np.asarray(maps[key]) if key in maps else layer.values
        valid = np.isfinite(v) & layer.extras.get('analysis_scope', np.ones(v.shape, bool))
        if not key:
            valid &= layer.valid
        v = v[valid]
        unit = result.get('map_units', {}).get(key, layer.unit)
        if len(v):
            ax.hist(v, bins='auto', color=BLUE, alpha=0.85)
        ax.set_xlabel(label_unit(key[4:].replace('_', ' ') if key else 'Input distribution', unit))
        ax.set_ylabel('Pixel count')
        stats = [f'{name} = {r[name]:.6g}' for name in ('C', 'G', 'BB', 'I_BV', 'L', 'mean', 'median', 'variance_population', 'area_m2') if isinstance(r.get(name), (int, float))]
        ax.text(0.98, 0.98, '\n'.join(stats + ['Descriptive distribution', 'No significance inference']), ha='right', va='top', transform=ax.transAxes, fontsize=9)
        kind = 'distribution'
    if kind != 'moran':
        ax.set_title(title(result), fontsize=11, loc='left', pad=12)
    ax.grid(True, alpha=0.18)
    ax.set_axisbelow(True)
    figure.supxlabel(context(layer), fontsize=8)
    return kind

def ordinal_dates(values):
    return [date.fromordinal(int(x)) for x in values]

def date_axis(ax):
    locator = mdates.AutoDateLocator(minticks=3, maxticks=7)
    ax.xaxis.set_major_locator(locator)
    ax.xaxis.set_major_formatter(mdates.ConciseDateFormatter(locator))

def map_figure(figure, layer, result=None, key=None, all_finite=False, gray=False):
    figure.clear()
    ax = figure.add_subplot(111)
    values = np.asarray(result['arrays'][key]) if key and result else layer.values
    prediction = bool(key and any((s in key for s in ('prediction', 'model_variance', 'ensemble'))))
    scope = layer.extras.get('analysis_scope', np.ones(values.shape, bool))
    support = scope if prediction else layer.extras.get('spatial_eligibility', layer.valid) if key else layer.valid
    valid = scope & support & np.isfinite(values)
    shown = np.ma.array(values, mask=~(np.isfinite(values) & scope if all_finite and (not key) else valid))
    unit = result.get('map_units', {}).get(key, 'see method') if key and result else layer.unit
    categorical = bool(key and ('ID' in unit or key in ('map_quadrant', 'map_cluster', 'map_first_cluster', 'map_last_cluster', 'map_significant', 'map_fit_status')))
    cmap = colormaps['tab20' if categorical else 'viridis'].copy()
    norm = None
    category_ticks = None
    if key in ('map_quadrant', 'map_cluster', 'map_first_cluster', 'map_last_cluster'):
        cmap = colors.ListedColormap(['#d4d7dc', '#c43c39', '#85b5e3', '#3264ad', '#eca69b'])
        norm = colors.BoundaryNorm(np.arange(-0.5, 5.5), 5)
        category_ticks = [0, 1, 2, 3, 4]
    elif not categorical and unit in ('m', 'm/year', 'm/year²') and shown.count() and (shown.min() < 0 < shown.max()):
        bound = float(np.max(np.abs(shown.compressed())))
        cmap = colormaps['RdBu_r'].copy()
        norm = colors.Normalize(-bound, bound)
    cmap.set_bad('#a5aab3' if gray else (0, 0, 0, 0))
    tr = layer.grid['transform']
    extent = [tr[0], tr[0] + values.shape[1] * tr[2], tr[1] + values.shape[0] * tr[3], tr[1]] if tr else None
    im = ax.imshow(shown, origin='upper', interpolation='nearest', cmap=cmap, norm=norm, extent=extent)
    metric = layer.grid['metric']
    ax.set_xlabel('Easting (m)' if metric else label_unit('X', layer.grid['coordinate_unit']))
    ax.set_ylabel('Northing (m)' if metric else label_unit('Y', layer.grid['coordinate_unit']))
    ax.ticklabel_format(style='plain', useOffset=False)
    name = key[4:].replace('_', ' ') if key else 'LOS displacement' if layer.report.get('dataset') == 'timeseries' else layer.report.get('dataset', 'Input')
    period = layer.report.get('period', {})
    when = str(layer.report.get('date') or '')
    if period.get('start'):
        when = period['start'] + '–' + period['end']
    ax.set_title(name + '\n' + (when + ' · ' + str(layer.grid.get('crs') or 'pixel grid')), fontsize=10, pad=10)
    bar = figure.colorbar(im, ax=ax, label=unit or 'Unit unspecified', shrink=0.82, ticks=category_ticks)
    if category_ticks is not None:
        bar.ax.set_yticklabels(['Not significant', 'HH', 'LH', 'LL', 'HL'])
    return (ax, bar, valid, prediction)

def exports(layer, result, key=None):
    """Fresh figures: independent of GUI theme, zoom, floating state and handles."""
    from matplotlib import rc_context
    files = {}
    with rc_context({'font.family': 'DejaVu Sans', 'font.size': 10, 'axes.labelsize': 10, 'xtick.labelsize': 9, 'ytick.labelsize': 9, 'pdf.fonttype': 42, 'svg.fonttype': 'none', 'figure.facecolor': 'white', 'axes.facecolor': 'white', 'axes.edgecolor': '#333333', 'axes.labelcolor': '#222222', 'text.color': '#222222', 'xtick.color': '#333333', 'ytick.color': '#333333', 'grid.color': '#999999', 'legend.facecolor': 'white', 'legend.edgecolor': '#aaaaaa', 'savefig.facecolor': 'white'}):
        for name in ('map', 'graph'):
            fig = Figure(figsize=(7.2, 5.8), layout='constrained', facecolor='white')
            if name == 'map':
                map_figure(fig, layer, result, key)
            else:
                graph(fig, layer, result)
            for fmt in ('png', 'pdf', 'svg'):
                stream = io.BytesIO()
                fig.savefig(stream, format=fmt, dpi=300, facecolor='white', bbox_inches='tight')
                files[f'{name}.{fmt}'] = stream.getvalue()
    r = result['report']
    caption = [r['method'], context(layer), f"Source: {layer.report['parameters']['path']}", f"CRS: {layer.grid['crs']}; units: {layer.unit}", f"Map: {key or 'input'}; original support and full data range retained."]
    if 'I' in r and 'z' in result.get('arrays', {}):
        caption += [f"Moran I = {r['I']:.10g}; expected I = {r['expected_I']:.10g}.", 'Scatter x = population-standardized observations; y = (n/S0) Wz. Through-origin slope equals I; raw Wz is preserved in arrays.npz.', f"Weights: {r['weights']}", f"Conditional permutations = {r['permutations']}; seed = {r['seed']}; two-sided p = {r.get('p_two_sided')}. Zero permutations means significance was not tested."]
    if layer.report.get('period'):
        caption += [f"Period definition: {layer.report['period']}", f"Formula: {layer.report.get('formula', '')}"]
    if r.get('method_id') == 'S009':
        caption += [f"Geometry: {r.get('geometry')}; bins: {r.get('bin_definition')}; weights: {r.get('normalization')}; direction: {r.get('angle_degrees')} degrees from east; half-width: {r.get('direction_half_width')} degrees.", f"Conditional permutations per bin: {r.get('permutations')}. Undefined bins are retained as errors in the result table. Zero permutations means significance was not tested."]
    caption += [f"Reference: {layer.report.get('reference')}", 'LOS displacement is not automatically vertical settlement. Figures describe the supplied result; they do not establish a physical cause.', *r.get('source_urls', [])]
    files['figure-captions.txt'] = '\n'.join(caption).encode('utf-8')
    a = result.get('arrays', {})
    if 'z' in a and 'lag' in a:
        data = np.column_stack((a['pixel_index'], a['z'], a['lag'], len(a['z']) / r['weights']['S0'] * a['lag']))
        stream = io.StringIO()
        np.savetxt(stream, data, delimiter=',', header='row_major_pixel_index,z,raw_Wz,normalized_lag_n_over_S0_Wz', comments='', fmt=['%d', '%.16g', '%.16g', '%.16g'])
        files['moran-scatter.csv'] = stream.getvalue().encode('utf-8')
    return files
