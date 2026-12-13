"""V4-only clarification of Moran quadrant legends; scientific arrays are untouched."""
from functools import lru_cache, wraps
import io
import numpy as np


@lru_cache(maxsize=1)
def _korean_font():
    from matplotlib.font_manager import FontProperties, findfont
    for family in ('Malgun Gothic', 'Noto Sans CJK KR', 'NanumGothic'):
        try:
            return FontProperties(fname=findfont(FontProperties(family=family), fallback_to_default=False))
        except ValueError:
            pass
    return None


def clarify_quadrants(ax, bar, valid, result):
    """Change artist text/legend only, never the image array or statistical maps."""
    values = np.asarray(result['arrays']['map_quadrant'])
    has_zero = bool(np.any((values == 0) & np.asarray(valid, dtype=bool)))
    ticks = [0, 1, 2, 3, 4] if has_zero else [1, 2, 3, 4]
    labels = ['Undefined', 'HH', 'LH', 'LL', 'HL'] if has_zero else ['HH', 'LH', 'LL', 'HL']
    bar.set_ticks(ticks, labels=labels)
    # A categorical colourbar can retain an unused colour even without its
    # label. Crop only its axis; the map's values, colour norm and mask remain.
    bar.ax.set_ylim(-.5 if has_zero else .5, 4.5)
    context = ax.get_title().partition('\n')[2]
    from satellite_studio_v4.input.language import active_language
    language=active_language()
    font = _korean_font() if language is None or language.lang=='ko' else None
    label = '사분면 분류 (유의성은 p값 별도)' if font else 'Quadrant classes (significance: see p-values)'
    kwargs = {'fontproperties': font} if font else {}
    ax.set_title(label + ('\n' + context if context else ''), fontsize=10, pad=10, **kwargs)


def localize_moran_graph(figure,code):
    """Update the rendered scatterplot in place, retaining zoom, data and user labels."""
    labels={
        'Moran scatterplot':'Moran 산점도',
        'Standardized LOS velocity z':'표준화 LOS 속도 z',
        'Standardized LOS displacement z':'표준화 LOS 변위 z',
        'Standardized value z':'표준화 값 z',
        'Normalized spatial lag (n / S0) Wz':'정규화 공간 지연 (n / S0) Wz',
        'Distance bin upper edge (m)':'거리 구간 상한 (m)',
        'Conditional null statistic':'조건부 귀무분포 통계량',
        'Permutation count':'순열 횟수',
    }
    for ax in figure.axes:
        artists=[ax.xaxis.label,ax.yaxis.label]
        title=ax.get_title(loc='left')
        if title in ('Moran scatterplot','Moran 산점도'):
            ax.set_title('Moran 산점도' if code=='ko' else 'Moran scatterplot',loc='left')
            legend=ax.get_legend()
            if legend:artists.extend(legend.get_texts())
            artists.extend(ax.texts)
        for artist in artists:
            # Each graph() call creates new artists from the canonical labels.
            original=getattr(artist,'_studio_source_text',artist.get_text())
            translated=labels.get(original)
            if translated is None and original.startswith('Through-origin fit · slope = I = '):
                translated=original.replace('Through-origin fit · slope','원점 통과 적합 · 기울기',1)
            if translated is None and original.startswith('I = ') and '\n' in original:
                translated=original.replace('isolates = ','고립 격자 = ').replace(' weights\n',' 가중치\n')
                translated=translated.replace('Significance not tested (0 permutations)','유의성 미검정 (순열 0회)')
                translated=translated.replace('Conditional two-sided p = ','조건부 양측 p = ').replace('Distance band: ','거리 구간: ')
            if translated is not None:
                artist._studio_source_text=original
                artist.set_text(translated if code=='ko' else original)


def install(workspace=None):
    """Install once in the V4 process, for both on-screen and saved figures.

    ``workspace`` is accepted for a uniform workflow hook; no data or controls
    are replaced. V3 source files and numerical computation are unchanged.
    """
    from satellite_studio_v4.platform.spatial import figures
    if getattr(figures.map_figure, '_v4_quadrant_legend', False):
        return
    original_map = figures.map_figure
    original_exports = figures.exports

    @wraps(original_map)
    def map_figure(figure, layer, result=None, key=None, all_finite=False, gray=False):
        output = original_map(figure, layer, result, key, all_finite, gray)
        if key == 'map_quadrant' and result is not None:
            ax, bar, valid, _ = output
            clarify_quadrants(ax, bar, valid, result)
        return output

    @wraps(original_exports)
    def exports(layer, result, key=None):
        files = original_exports(layer, result, key)
        if key != 'map_quadrant':
            return files
        # A compiled baseline may call its internal function directly. Build
        # only this selected map again so every exported format is guaranteed
        # to use the same clarified legend as the V4 screen.
        from matplotlib import rc_context
        from matplotlib.figure import Figure
        style = {'font.family': 'DejaVu Sans', 'font.size': 10, 'axes.labelsize': 10,
            'xtick.labelsize': 9, 'ytick.labelsize': 9, 'pdf.fonttype': 42, 'svg.fonttype': 'none',
            'figure.facecolor': 'white', 'axes.facecolor': 'white', 'axes.edgecolor': '#333333',
            'axes.labelcolor': '#222222', 'text.color': '#222222', 'xtick.color': '#333333',
            'ytick.color': '#333333', 'savefig.facecolor': 'white'}
        with rc_context(style):
            fig = Figure(figsize=(7.2, 5.8), layout='constrained', facecolor='white')
            map_figure(fig, layer, result, key)
            for extension in ('png', 'pdf', 'svg'):
                stream = io.BytesIO()
                fig.savefig(stream, format=extension, dpi=300, facecolor='white', bbox_inches='tight')
                files['map.' + extension] = stream.getvalue()
            fig.clear()
        note = ('\nQuadrant map: 1 HH, 2 LH, 3 LL, 4 HL. These classes describe value and spatial-lag signs; '
                'they do not imply statistical significance. Consult p-values, adjusted p-values and the cluster map '
                'with its stated test/correction. Undefined/no-neighbour cells retain the original mask/NaN values.\n')
        files['figure-captions.txt'] = files.get('figure-captions.txt', b'') + note.encode('utf-8')
        return files

    map_figure._v4_quadrant_legend = True
    figures.map_figure = map_figure
    figures.exports = exports
