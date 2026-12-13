"""Display the canonical spatial figure on a free map without changing its data."""
import html
import math
import numpy as np
from affine import Affine
from matplotlib.colors import BoundaryNorm


def figure_payload(layer, figure):
    axes = [axis for axis in figure.axes if axis.images]
    if layer is None or not axes:
        return None
    axis = axes[0]
    artist = axis.images[0]
    masked = np.ma.asarray(artist.get_array())
    if masked.ndim != 2:
        return None
    values = masked.astype(float).filled(np.nan)
    stride = max(1, math.ceil(max(values.shape) / 1200))
    low, high = artist.get_clim()
    bar = figure.axes[-1] if len(figure.axes) > 1 else None
    unit = bar.get_ylabel() if bar is not None else layer.unit

    def swatch(value):
        color = artist.to_rgba(value, bytes=True)
        return '<span style="background:#{:02x}{:02x}{:02x}">&nbsp;&nbsp;&nbsp;</span>'.format(*color[:3])

    if isinstance(artist.norm, BoundaryNorm) and bar is not None:
        items = [(tick, label.get_text()) for tick, label in zip(bar.get_yticks(), bar.get_yticklabels())]
        legend = ' &nbsp; '.join(swatch(value) + ' ' + html.escape(label) for value, label in items)
        if unit:legend += ' · ' + html.escape(unit)
    else:
        legend = (f'{low:.6g} ' + ''.join(swatch(value) for value in np.linspace(low, high, 11))
                  + f' {high:.6g} {html.escape(unit)}')
    legend += f' · 원본 지도 색상/마스크 · 표시 간격 {stride}'
    left, right, bottom, top = artist.get_extent()
    height, width = values.shape
    grid = getattr(layer, 'grid', {}) or {}
    transform = (Affine((right-left)/width, 0, left, 0, (bottom-top)/height, top)
                 if grid.get('transform') is not None else None)
    payload = dict(values=values[::stride, ::stride], stride=stride, row_offset=0, col_offset=0,
                   rendered_rgba=np.ascontiguousarray(artist.to_rgba(masked, bytes=True)[::stride, ::stride]),
                   color_range=(low, high), legend=legend, transform=transform, crs=grid.get('crs'))
    return payload, axis.get_title(), unit
