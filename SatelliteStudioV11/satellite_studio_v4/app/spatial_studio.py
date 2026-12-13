"""공간분석 통합 작업 화면.

한 화면 중앙에 큰 지도(필요하면 같은 위치·축척·색상의 비교 지도)와 그래프를 두고,
오른쪽 접이식 패널에서 기능(SKATER · Moran · 순위 · 대표점/피복 · 기울기 · 실측값 데이터)을
고르면 중앙 시각화와 설정이 함께 바뀝니다. 새 창은 열지 않습니다.

계산은 analysis.landfill_design을 사용하고, 실행마다 새 기록으로
저장합니다. 저장된 실행을 다시 열면 그 실행의 격자·구역·조건으로만 그립니다.
"""
from __future__ import annotations

from pathlib import Path
import math
from datetime import datetime,date

import matplotlib
matplotlib.rcParams['axes.unicode_minus'] = False

import numpy as np
from affine import Affine
from matplotlib import colormaps
from matplotlib.figure import Figure
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from pyproj import Transformer
from PySide6.QtCore import Qt, Signal, QPointF, QTimer, QRectF, QSignalBlocker
from PySide6.QtGui import QColor, QPen, QPainterPath, QPolygonF, QBrush, QPainter, QLinearGradient, QFont
from PySide6.QtWidgets import (
    QWidget, QFrame, QHBoxLayout, QVBoxLayout, QGridLayout, QLabel, QPushButton, QToolButton, QStackedWidget,
    QFormLayout, QSplitter, QScrollArea, QComboBox, QSpinBox, QDoubleSpinBox, QCheckBox, QSlider, QListWidget,
    QListWidgetItem, QButtonGroup, QRadioButton, QLineEdit, QTableWidget, QTableWidgetItem, QHeaderView,
    QGraphicsItem, QSizePolicy, QMessageBox, QFileDialog,
)

from satellite_studio_v4.analysis import landfill_design as ld
from ..analysis.calendar_series import Series,grid_features,windows
from ..analysis.calendar_series import day
from .period_settings import PeriodSettings,QUANTITIES,unit_label
from satellite_studio_v4.analysis.plates import PlateGrid
from .panel_splitter import PanelSplitter
from satellite_studio_v4.core.form_scroll import FormCheckBox, FormScrollArea
from .spatial_canvas import SpatialCanvas, label_color
from .spatial_controls import set_choice_enabled
from .analysis_captions import localize_figure
from satellite_studio_v4.input.language import display_text

ACCENT = '#0866ff'
# Dark-theme base colours; theme_color() maps them for the light theme.
INK_BASE, MUTED_BASE, BORDER_BASE, SURFACE_BASE = '#e4edf8', '#a1b3ca', '#2c405a', '#132238'


def tc(value):
    from satellite_studio_v4.platform.presentation import theme_color
    return theme_color(value)


INK = '#22314d'      # chart-only fallbacks (figures are restyled by the app theme)
MUTED = '#8391a4'
BLOCK_EDGE = '#1d2b44'
CLUSTER_EDGE = '#ffffff'
SPLIT_EDGE = '#ff5a36'
REP_COLOR = '#173d9c'
SUP_COLOR = '#e0463a'
PLATE_COLOR = '#ff6fba'

FUNCTIONS = (
    ('skater', 'SKATER 그룹화', '구역 팔레트 · 누적변위 그룹'),
    ('moran', 'Moran 공간자기상관', '거리별 Global I · 산점도'),
    ('rank', '순위 변환', '블록 내 연간변위 순위'),
    ('cover', '대표점 · 피복', '대표점 + 보충점 배치'),
    ('slope', '기울기 분석', '부등침하 기울기'),
    ('comparison', '실측·InSAR 비교', '실측과 LOS·수직 변위 및 속도 비교'),
)
RUN_KINDS = {'skater': 'studio_skater', 'moran': 'studio_moran', 'rank': 'studio_rank', 'cover': 'studio_cover'}


plt_font = {'family': ['Malgun Gothic', 'Yu Gothic']}


# ----------------------------------------------------------------------------
# Small helpers
# ----------------------------------------------------------------------------
def colorize(values, mask, cmap, lo, hi):
    v = np.asarray(values, float)
    ok = np.asarray(mask, bool) & np.isfinite(v)
    span = hi - lo if hi > lo else 1.
    rgba = colormaps[cmap](np.clip(np.nan_to_num((v - lo) / span), 0, 1), bytes=True)
    rgba[~ok, 3] = 0
    return np.ascontiguousarray(rgba)


def label_order(labels):
    ids = [int(i) for i in np.unique(labels) if i > 0]
    return {g: n + 1 for n, g in enumerate(ids)}


def categorical(labels, alpha=225):
    labels = np.asarray(labels)
    rgba = np.zeros(labels.shape + (4,), np.uint8)
    for g, n in label_order(labels).items():
        c = label_color(n)
        rgba[labels == g] = (c.red(), c.green(), c.blue(), alpha)
    return rgba


def symmetric_range(values, mask, pct=98):
    v = np.asarray(values, float)[np.asarray(mask, bool)]
    v = v[np.isfinite(v)]
    if not v.size:
        return -1., 1.
    m = float(np.percentile(np.abs(v), pct)) or float(np.abs(v).max()) or 1.
    return -m, m


def edge_masks(labels):
    padded = np.pad(np.asarray(labels), 1)
    horizontal = padded[:-1, 1:-1] != padded[1:, 1:-1]
    vertical = padded[1:-1, :-1] != padded[1:-1, 1:]
    return horizontal, vertical


def metric_grid(grid: PlateGrid):
    """Same grid with an explicit projected metre CRS for radius work.

    A projected grid keeps its CRS. A geographic grid gets the UTM zone of its
    centre as distance CRS (coordinates are projected, the raster is not
    resampled).
    """
    try:
        grid.metric_crs(); return grid
    except Exception:
        pass
    a, b, c, d, e, f = grid.transform
    h, w = grid.shape
    x,y=Affine(a,b,c,d,e,f)*(w/2,h/2)
    lon,lat=Transformer.from_crs(grid.crs,4326,always_xy=True).transform(x,y)
    if not math.isfinite(lon) or not -90<=lat<=90:raise ValueError('격자 중심 좌표를 확인하세요.')
    zone=max(1,min(60,int((lon+180)//6)+1))
    epsg=32661 if lat>84 else 32761 if lat< -80 else (32600 if lat>=0 else 32700)+zone
    return PlateGrid(grid.values, grid.valid_mask, grid.transform, grid.crs, grid.dates, grid.unit,
                     grid.sector_ids, grid.source, f'EPSG:{epsg}')


def _day(text):
    t = str(text).replace('-', '')[:8]
    return datetime(int(t[:4]), int(t[4:6]), int(t[6:8]))


def year_range(grid: PlateGrid):
    """Calendar years whose January 1 boundaries are bracketed by observations.

    Annual displacement interpolates LOS at January 1 of the year and of the
    next year; extrapolation is not used. Returns (start, end) or None.
    """
    days = sorted(_day(d) for d in grid.dates)
    first, last = days[0], days[-1]
    start = first.year if first <= datetime(first.year, 1, 1) else first.year + 1
    end = last.year - 1
    return (start, end) if end >= start else None


def crossing_label(threshold):
    return '반감거리' if math.isclose(threshold, .5) else '기준 통과 거리'


def plate_rates(data, input_positive='down', *, grid=None, sectors=None, blocks=None,temporal=None):
    """Per measured plate: lon, lat, mean settlement rate (mm/year) by least squares."""
    out = []
    for plate in (data or {}).get('plates', []):
        try:
            lon, lat = float(plate['lon']), float(plate['lat'])
        except (KeyError, TypeError, ValueError):
            continue
        if not (-180<=lon<=180 and -90<=lat<=90):continue
        block='all'
        if sectors is not None:
            from .settlement_data import plate_cell
            cell=plate_cell(plate,grid)
            if cell is None:continue
            block=int(sectors[cell])
            if block<=0 or (blocks is not None and block not in blocks):continue
        recs = []
        for r in plate.get('records', []):
            if r.get('actual') is False or r.get('is_actual') is False:continue
            try:
                day = datetime.fromisoformat(str(r['date'])[:10]).toordinal(); val = float(r['value_mm'])
            except (KeyError, TypeError, ValueError):
                continue
            if math.isfinite(val):
                recs.append((day, val))
        if len(recs) < 2:
            continue
        t = np.array([r[0] for r in recs], float) / 365.25; v = np.array([r[1] for r in recs], float)
        if np.ptp(t) <= 0:
            continue
        if temporal:
            cfg,interval=temporal
            days=[date.fromordinal(ordinal).isoformat() for ordinal,_ in recs]
            if len(set(days))!=len(days):continue
            slope=float(Series(days,v).evaluate(interval,cfg))
            if not math.isfinite(slope):continue
        else:slope = float(np.polyfit(t, v, 1)[0])
        if (data or {}).get('input_positive', input_positive) == 'up':
            slope = -slope
        pid = str(plate.get('id', ''))
        out.append(dict(id=pid, name=plate.get('name', ''), lon=lon, lat=lat, rate=slope,
                        block=block))
    return out


# ----------------------------------------------------------------------------
# Map
# ----------------------------------------------------------------------------
def marker_path(kind, size):
    s = size / 2.; p = QPainterPath()
    if kind == 'dot':
        p.addEllipse(QPointF(0, 0), s, s)
    elif kind == 'square':
        p.addRect(QRectF(-s, -s, size, size))
    elif kind == 'tri':
        p.addPolygon(QPolygonF([QPointF(0, -s * 1.15), QPointF(s, s * .8), QPointF(-s, s * .8)])); p.closeSubpath()
    elif kind == 'cross':
        p.moveTo(-s, -s); p.lineTo(s, s); p.moveTo(-s, s); p.lineTo(s, -s)
    elif kind == 'star':
        pts = []
        for i in range(10):
            r = s * 1.25 if i % 2 == 0 else s * .5; a = -math.pi / 2 + i * math.pi / 5
            pts.append(QPointF(r * math.cos(a), r * math.sin(a)))
        p.addPolygon(QPolygonF(pts)); p.closeSubpath()
    return p


class StudioMap(SpatialCanvas):
    """SpatialCanvas with replaceable colour image and named overlay layers."""
    view_moved = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(160, 160)
        self._lonlat = Transformer.from_crs(4326, 3857, always_xy=True)

    def set_language(self, code):
        super().set_language(code)
        from shiboken6 import isValid
        for item in self._overlays:
            if isValid(item) and (source := item.data(1001)):
                item.setToolTip(display_text(source))

    def load(self, grid, reset=True):
        if self.plate_grid is grid:
            return
        self.set_plate_grid(grid, reset)

    def paint(self, rgba, rng=(0., 1.)):
        self._velocity_layer = None
        g = self.plate_grid
        if g is None:
            return
        self.set_data(dict(values=g.values[-1], transform=Affine(*g.transform), crs=g.crs, stride=1,
                           row_offset=0, col_offset=0, rendered_rgba=np.ascontiguousarray(rgba),
                           color_range=(float(rng[0]), float(rng[1]))), reset=False)
        if self.grid is not None:
            self.grid.setZValue(8.6); self.grid.setVisible(self.grid_visible)
        self.set_insar_visible(self.insar_visible)

    # -- layers ------------------------------------------------------------
    def clear(self, key):
        self._replace_layer(key, lambda: None)

    def cells(self, key, mask, brush, z=9., pen=None):
        mask = np.asarray(mask, bool)

        def draw():
            cells = np.argwhere(mask)
            if len(cells) and self._corners is not None:
                self._add_path(self._path(cells), brush, z, pen)
        self._replace_layer(key, draw)

    def _edge_path(self, horizontal, vertical):
        path = QPainterPath(); k = self._corners
        for row, col in np.argwhere(horizontal):
            path.moveTo(QPointF(*k[row, col])); path.lineTo(QPointF(*k[row, col + 1]))
        for row, col in np.argwhere(vertical):
            path.moveTo(QPointF(*k[row, col])); path.lineTo(QPointF(*k[row + 1, col]))
        return path

    def edges(self, key, horizontal, vertical, color, width, z, style=Qt.PenStyle.SolidLine):
        def draw():
            if self._corners is None:
                return
            pen = QPen(QColor(color), width); pen.setCosmetic(True); pen.setStyle(style)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            item = self.scene().addPath(self._edge_path(horizontal, vertical), pen)
            item.setZValue(z); self._overlays.append(item)
        self._replace_layer(key, draw)

    def label_edges(self, key, labels, color, width, z, style=Qt.PenStyle.SolidLine):
        h, v = edge_masks(labels)
        self.edges(key, h, v, color, width, z, style)

    def _marker(self, point, kind, color, size, tip, z):
        path = marker_path(kind, size)
        if kind == 'cross':
            pen = QPen(QColor(color), 2.6); pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            item = self.scene().addPath(path, pen)
            halo = QPen(QColor(255, 255, 255, 220), 4.6); halo.setCapStyle(Qt.PenCapStyle.RoundCap)
            back = self.scene().addPath(path, halo)
            back.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIgnoresTransformations)
            back.setPos(point); back.setZValue(z - .01); self._overlays.append(back)
        else:
            item = self.scene().addPath(path, QPen(QColor('#ffffff'), 1.3), QBrush(QColor(color)))
        item.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIgnoresTransformations)
        item.setPos(point); item.setZValue(z); item.setToolTip(display_text(tip)); item.setData(1001, tip); self._overlays.append(item)

    def markers(self, key, items, z=18.):
        """items: (row, col, kind, colour, size, tooltip)."""
        def draw():
            if self.plate_grid is None:
                return
            for row, col, kind, color, size, tip in items:
                self._marker(self.source_point(row, col), kind, color, size, tip, z)
        self._replace_layer(key, draw)

    def lonlat_markers(self, key, items, z=19.):
        def draw():
            for lon, lat, kind, color, size, tip, text in items:
                x, y = self._lonlat.transform(lon, lat)
                if not np.isfinite([x, y]).all():
                    continue
                point = QPointF(float(x), float(-y))
                self._marker(point, kind, color, size, tip, z)
                if text:
                    self._add_text(text, point, QColor(color), z + .1)
        self._replace_layer(key, draw)

    def neighbourhood(self, key, ref, radius, inner, shape, spacing):
        """Outline of the distance definition around the reference cell centre."""
        if self.plate_grid is None:
            return
        w = self.plate_grid.shape[1]; r0, c0 = divmod(int(ref), w); dx, dy = spacing[:2]

        def ring(R):
            if shape == 'circle':
                t = np.linspace(0, 2 * math.pi, 145); X = R * np.cos(t); Y = R * np.sin(t)
            else:
                s = np.linspace(-R, R, 25)
                X = np.concatenate([s, np.full(25, R), s[::-1], np.full(25, -R)])
                Y = np.concatenate([np.full(25, -R), s, np.full(25, R), s[::-1]])
            pts = [self.source_point(r0 - y / dy, c0 + x / dx) for x, y in zip(X, Y)]
            path = QPainterPath(); path.addPolygon(QPolygonF(pts)); path.closeSubpath(); return path

        def draw():
            pen = QPen(QColor(ACCENT), 2.0); pen.setCosmetic(True); pen.setStyle(Qt.PenStyle.DashLine)
            item = self.scene().addPath(ring(radius), pen); item.setZValue(14); self._overlays.append(item)
            if inner > 0:
                pen2 = QPen(QColor('#7a8aa6'), 1.4); pen2.setCosmetic(True); pen2.setStyle(Qt.PenStyle.DotLine)
                item = self.scene().addPath(ring(inner), pen2); item.setZValue(14); self._overlays.append(item)
            self._marker(self.source_point(r0, c0), 'star', '#ffd21f', 15, '기준점', 21)
        self._replace_layer(key, draw)

    # -- view sync ---------------------------------------------------------
    def scrollContentsBy(self, dx, dy):
        super().scrollContentsBy(dx, dy); self.view_moved.emit()

    def wheelEvent(self, event):
        super().wheelEvent(event); self.view_moved.emit()


class Legend(QWidget):
    """Continuous colour bar or categorical symbol list under the map."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(44); self.mode = None; self.spec = {}

    def continuous(self, cmap, lo, hi, title, low_text=None, high_text=None):
        self.mode = 'bar'; self.spec = dict(cmap=cmap, lo=lo, hi=hi, title=title, low=low_text, high=high_text)
        self._fit_height()
        self.update()

    def symbols(self, title, items):
        self.mode = 'items'; self.spec = dict(title=title, items=items)
        self._fit_height()
        self.update()

    def set_language(self, code):
        self._fit_height()
        self.update()

    def _positions(self):
        x, y = 4, 22
        for kind, color, text in self.spec['items']:
            text = display_text(text)
            width = self.fontMetrics().horizontalAdvance(text) + 34
            if x > 4 and x + width > self.width():
                x, y = 4, y + 22
            yield x, y, kind, color, text
            x += width

    def _fit_height(self):
        height = max((y + 24 for _, y, *_ in self._positions()), default=22) if self.mode == 'items' else 64
        if self.height() != height:
            self.setFixedHeight(height)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit_height()

    def clear(self):
        self.mode = None; self.update()

    def paintEvent(self, event):
        if not self.mode:
            return
        p = QPainter(self); p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setFont(self.font()); ink = QColor(tc(INK_BASE)); muted = QColor(tc(MUTED_BASE))
        p.setPen(ink)
        title = display_text(self.spec['title']); tw = p.fontMetrics().horizontalAdvance(title) + 14
        p.drawText(QRectF(4, 0, tw, 22), Qt.AlignmentFlag.AlignVCenter, title)
        if self.mode == 'bar':
            x0, x1 = 4, min(self.width() - 10, 324)
            grad = QLinearGradient(x0, 0, x1, 0); cm = colormaps[self.spec['cmap']]
            for i in range(11):
                r, g, b, _ = cm(i / 10); grad.setColorAt(i / 10, QColor.fromRgbF(r, g, b))
            p.setPen(QPen(QColor(tc(BORDER_BASE)))); p.setBrush(QBrush(grad)); p.drawRect(QRectF(x0, 24, x1 - x0, 12))
            p.setPen(muted)
            lo = self.spec['low'] or f"{self.spec['lo']:.3g}"; hi = self.spec['high'] or f"{self.spec['hi']:.3g}"
            lo, hi = display_text(lo), display_text(hi)
            p.drawText(QRectF(x0, 39, 200, 18), Qt.AlignmentFlag.AlignLeft, lo)
            p.drawText(QRectF(x1 - 200, 39, 200, 18), Qt.AlignmentFlag.AlignRight, hi)
        else:
            for x, y, kind, color, text in self._positions():
                p.save(); p.translate(x + 7, y + 11)
                if kind == 'line':
                    p.setPen(QPen(QColor(color), 3)); p.drawLine(-7, 0, 7, 0)
                elif kind == 'hatch':
                    p.setPen(QPen(QColor(color), 1)); p.setBrush(QBrush(QColor(color), Qt.BrushStyle.BDiagPattern))
                    p.drawRect(QRectF(-6, -6, 12, 12))
                elif kind == 'fill':
                    p.setPen(QPen(QColor(tc(BORDER_BASE)))); p.setBrush(QColor(color)); p.drawRect(QRectF(-6, -6, 12, 12))
                elif kind == 'cross':
                    p.setPen(QPen(QColor(color), 2.4)); p.drawPath(marker_path('cross', 11))
                else:
                    p.setPen(QPen(QColor('#ffffff'), 1)); p.setBrush(QColor(color)); p.drawPath(marker_path(kind, 12))
                p.restore()
                p.setPen(ink); w = p.fontMetrics().horizontalAdvance(text)
                p.drawText(QRectF(x + 18, y, w + 4, 22), Qt.AlignmentFlag.AlignVCenter, text)

        p.end()


class CurrentSettings(QWidget):
    """Lay out only the active form, including its wrapped labels at the current width."""
    def __init__(self):
        super().__init__()
        self.form_layout = QVBoxLayout(self)
        self.form_layout.setContentsMargins(0, 0, 0, 0)
        self.form_layout.setAlignment(Qt.AlignTop)
        self.active = None

    def addWidget(self, page):
        self.form_layout.addWidget(page)
        page.hide()

    def currentWidget(self):
        return self.active

    def setCurrentWidget(self, page):
        if self.active is page:
            return
        if self.active is not None:
            self.active.hide()
        self.active = page
        page.show()


class AnalysisSplitter(QSplitter):
    def _arrange(self):
        orientation = Qt.Horizontal if getattr(self,'side_by_side',False) or self.width()>=650 else Qt.Vertical
        if self.count() < 2:
            return
        if self.orientation() != orientation:
            self.setOrientation(orientation)
        self.handle(1).setEnabled(False)
        extent = self.width() if orientation == Qt.Horizontal else self.height()
        extent = max(1, extent - self.handleWidth())
        if all(not self.widget(i).isHidden() for i in range(2)):
            map_size = int(.43 * extent) if getattr(self,'side_by_side',False) else extent // 2
            if orientation == Qt.Horizontal and getattr(self, 'map_count', 1) > 2:
                map_size = min(extent * 2 // 3, extent - 330)
            sizes = [map_size, extent - map_size]
            if self.sizes() != sizes:
                self.setSizes(sizes)

    def showEvent(self, event):
        super().showEvent(event)
        self._arrange()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.isVisible():
            self._arrange()


class ConditionBand(QFrame):
    """Always-visible title, preview/computed badge and the conditions used."""

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        top = QHBoxLayout()
        self.title = QLabel()
        self.badge = QLabel()
        top.addWidget(self.title)
        top.addWidget(self.badge)
        top.addStretch()
        self.view = QComboBox()
        self.view.setAccessibleName('결과 표시 방식')
        self.view.addItems(['지도와 그래프', '지도 크게', '그래프 크게'])
        self.view.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        self.view.setMinimumWidth(max(148,self.view.sizeHint().width()+24))
        self.view.setSizePolicy(QSizePolicy.Minimum,QSizePolicy.Fixed)
        top.addWidget(self.view)
        self.tools = QPushButton('도구 접기')
        top.addWidget(self.tools)
        lay.addLayout(top)
        self.items = QLabel()
        self.items.setTextFormat(Qt.TextFormat.PlainText)
        self.items.setWordWrap(True)
        self.items.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        lay.addWidget(self.items)

    def set(self, title, state, items):
        self.title.setText(title)
        self.badge.setText({'preview': '미리보기', 'computed': '계산 결과',
                            'saved': '저장된 실행', 'empty': '자료 없음'}[state])
        conditions = '  ·  '.join(f'{k} {v}'.strip() for k, v in items if v not in (None, ''))
        self.items.setText(conditions)
        self.items.setVisible(bool(conditions))


def section(title):
    label = QLabel(title); label.setProperty('studioRole', 'section')
    return label


def hint(text):
    label = QLabel(text); label.setWordWrap(True); label.setProperty('studioRole', 'hint')
    return label


def primary(text):
    b = QPushButton(text); b.setObjectName('primaryAction'); return b


def form_row(layout, text, widget):
    row = QHBoxLayout(); row.setSpacing(6)
    label = QLabel(text); label.setMinimumWidth(86); row.addWidget(label); row.addWidget(widget, 1)
    layout.addLayout(row); return widget


# ----------------------------------------------------------------------------
# Studio
# ----------------------------------------------------------------------------
class SpatialStudio(QWidget):
    function_changed = Signal(str)

    def _draw_chart(self):
        localize_figure(self.figure)
        self.chart.draw_idle()

    def __init__(self, w, window, parent=None):
        super().__init__(parent)
        self.w = w; self.window = window; self.setObjectName('v10SpatialStudio')
        self.grid = None; self.region = None; self.spacing = None; self.spacing_note = ''
        self.velocity = None; self.fn = 'skater'; self.loaded_record = None
        self.skater = None; self.moran = None; self.rank = None; self.cover = None
        self.selected_group = None; self.moran_ref = None; self._live_gen = 0; self._busy = {}
        self._radius_ticket = 0
        self._radius_request = None
        self._radius_input = None
        self._sync_lock = False; self._embedded = {}; self._live = None
        from satellite_studio_v4.platform.presentation import register_surface
        register_surface(self)
        self._build(); self._css = None; self.restyle()
        self.live_timer = QTimer(self); self.live_timer.setSingleShot(True); self.live_timer.setInterval(260)
        self.live_timer.timeout.connect(self._moran_live)
        for key in ('skater','rank','cover'):
            self.periods[key].changed.connect(lambda k=key:self.set_status('해석조건 변경 · 연산을 눌러 결과를 갱신하세요.') if self.fn==k and not getattr(self,'_binding_time',False) else None)
        self.periods['moran'].changed.connect(self._moran_settings_changed)
        self.periods['rank'].year.currentIndexChanged.connect(self._rank_preset)
        self.periods['skater'].year.currentIndexChanged.connect(
            lambda: self.sk_objective.setCurrentIndex(0) if not self.periods['skater'].updating else None)
        self.mo_restrict.toggled.connect(self._moran_settings_changed)
        self.mo_perm.valueChanged.connect(self._moran_settings_changed)
        for key,controls in {'skater':(self.sk_neighbors,self.sk_objective,self.sk_kmax),
                             'rank':(self.rk_direction,self.rk_summary),
                             'cover':(self.cv_target,self.cv_rsource,self.cv_radii,self.cv_limit)}.items():
            for control in controls:
                signal=(control.currentIndexChanged if isinstance(control,QComboBox) else
                        control.textChanged if isinstance(control,QLineEdit) else control.valueChanged)
                signal.connect(lambda _,k=key:self.set_status('해석조건 변경 · 연산을 눌러 결과를 갱신하세요.') if self.fn==k else None)
        self.show_function('skater')

    # ------------------------------------------------------------------ UI
    def _build(self):
        root = QHBoxLayout(self); root.setContentsMargins(8, 8, 8, 8); root.setSpacing(6)
        main = QWidget(); left = QVBoxLayout(main); left.setContentsMargins(0, 0, 0, 0); left.setSpacing(5)
        self.band = ConditionBand(); left.addWidget(self.band)
        self.centre = QStackedWidget(); left.addWidget(self.centre, 1)
        self.centre.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Expanding)
        # Empty page
        empty = QWidget(); el = QVBoxLayout(empty); el.addStretch(1)
        msg = QLabel('구역 팔레트에서 편집 저장을 누르면 공간분석에 적용됩니다.')
        msg.setWordWrap(True); msg.setAlignment(Qt.AlignmentFlag.AlignCenter); msg.setProperty('studioRole', 'title')
        el.addWidget(msg)
        row = QVBoxLayout(); row.setAlignment(Qt.AlignHCenter)
        self.empty_load = primary('현재 InSAR 불러오기'); self.empty_load.setMinimumHeight(38)
        self.empty_file = QPushButton('시계열 파일 열기…'); self.empty_file.setMinimumHeight(38)
        self.empty_saved = QPushButton('저장한 구역 선택'); self.empty_saved.setMinimumHeight(38)
        for b in (self.empty_load, self.empty_file, self.empty_saved):
            row.addWidget(b)
        el.addLayout(row); el.addStretch(2)
        self.centre.addWidget(empty)
        # Palette page (the region palette widget is mounted later)
        self.palette_page = QWidget(); QVBoxLayout(self.palette_page).setContentsMargins(0, 0, 0, 0)
        self.centre.addWidget(self.palette_page)
        # Map + figure page
        self.analysis_page = AnalysisSplitter(Qt.Orientation.Horizontal); self.analysis_page.setChildrenCollapsible(False)
        maps_box = QWidget(); ml = QVBoxLayout(maps_box); ml.setContentsMargins(0, 0, 0, 0); ml.setSpacing(4)
        self.maps_grid = QGridLayout(); self.maps_grid.setSpacing(6)
        self.maps = []; self.map_titles = []
        for i in range(4):
            holder = QWidget(); hl = QVBoxLayout(holder); hl.setContentsMargins(0, 0, 0, 0); hl.setSpacing(2)
            title = QLabel(); title.setWordWrap(True); title.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred); title.setProperty('studioRole', 'mapTitle'); title.hide()
            m = StudioMap(); hl.addWidget(title); hl.addWidget(m, 1)
            self.maps.append(m); self.map_titles.append(title)
            self.maps_grid.addWidget(holder, i // 2, i % 2); holder.setVisible(i == 0)
            m.cell_clicked.connect(self._cell_clicked)
            m.view_moved.connect(lambda m=m: self._sync_views(m))
        ml.addLayout(self.maps_grid, 1)
        self.legend = Legend(); ml.addWidget(self.legend)
        self.location = QLabel(); self.location.setProperty('studioRole', 'hint')
        ml.addWidget(self.location)
        self.maps[0].location.connect(self.location.setText)
        self.maps_box = maps_box
        self.analysis_page.addWidget(maps_box)
        fig_box = QWidget(); fl = QVBoxLayout(fig_box); fl.setContentsMargins(0, 0, 0, 0)
        self.figure = Figure(figsize=(5, 6), tight_layout=True)
        self.chart = FigureCanvasQTAgg(self.figure); self.chart.setMinimumWidth(120)
        try:
            from satellite_studio_v4.platform.presentation import theme_canvas
            theme_canvas(self.chart)
        except Exception:
            pass
        self.chart.mpl_connect('button_press_event', self._chart_clicked)
        fl.addWidget(self.chart, 1)
        self.chart_note = hint(''); fl.addWidget(self.chart_note)
        self.fig_box = fig_box
        self.analysis_page.addWidget(fig_box)
        self.analysis_page.setStretchFactor(0, 1); self.analysis_page.setStretchFactor(1, 1)
        self.centre.addWidget(self.analysis_page)
        self.band.view.currentIndexChanged.connect(self._view_mode)
        self.centre.currentChanged.connect(
            lambda _: self.band.view.setVisible(self.centre.currentWidget() is self.analysis_page))
        self.band.view.hide()
        # Embedded pages for slope and plate input
        self.slope_page = QWidget(); QVBoxLayout(self.slope_page).setContentsMargins(0, 0, 0, 0)
        self.plates_page = QWidget(); QVBoxLayout(self.plates_page).setContentsMargins(0, 0, 0, 0)
        self.centre.addWidget(self.slope_page); self.centre.addWidget(self.plates_page)
        from .plate_insar_comparison import PlateInsarComparison
        self.comparison_page = PlateInsarComparison(lambda: self.grid, self._settlement)
        self.centre.addWidget(self.comparison_page)
        # Collapse handle + right panel
        self.collapse = self.band.tools
        self.collapse.clicked.connect(self._toggle_panel)
        self.panel = FormScrollArea()
        self.panel.setFrameShape(QFrame.Shape.NoFrame)
        self.panel.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        body = QWidget(); body.setObjectName('studioPanel')
        self.panel.setWidget(body)
        pl = QVBoxLayout(body); pl.setContentsMargins(12, 10, 12, 12); pl.setSpacing(6)
        self.splitter = PanelSplitter(main, self.panel, 310, minimum=240, maximum=500)
        root.addWidget(self.splitter)
        self.function_choice = QComboBox()
        for key, title, description in FUNCTIONS:
            self.function_choice.addItem(title, key)
            self.function_choice.setItemData(self.function_choice.count()-1, description, Qt.ToolTipRole)
        form_row(pl, '분석 기능', self.function_choice)
        self.function_choice.activated.connect(lambda i: self.show_function(self.function_choice.itemData(i)))
        self._build_data(pl)
        self.map_tools = QWidget()
        map_layout = QVBoxLayout(self.map_tools)
        map_layout.setContentsMargins(0, 0, 0, 0)
        self._build_mapcontrols(map_layout)
        # Function settings come before optional map presentation controls.
        self.settings = CurrentSettings()
        self.settings.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Maximum)
        pl.addWidget(self.settings)
        self.settings_pages = {};self.periods={}
        for key, builder in (('skater', self._build_skater), ('moran', self._build_moran), ('rank', self._build_rank),
                             ('cover', self._build_cover), ('slope', self._build_slope), ('plates', self._build_plates),
                             ('comparison', self._build_comparison)):
            page = QWidget(); lay = QVBoxLayout(page); lay.setContentsMargins(0, 0, 0, 0); lay.setSpacing(6)
            if key in ('skater','moran','rank','cover'):
                lay.addWidget(section('해석조건값'))
                control=PeriodSettings(key);self.periods[key]=control;lay.addWidget(control)
                lay.addWidget(section('조건'))
            builder(lay); lay.setAlignment(Qt.AlignTop)
            self.settings.addWidget(page); self.settings_pages[key] = page
        pl.addWidget(self.map_tools)
        self.history_title=section('실행 기록');pl.addWidget(self.history_title)
        self.history_note=hint('두 번 눌러 저장된 격자·구역·조건으로 다시 엽니다.')
        pl.addWidget(self.history_note)
        self.history = QListWidget(); self.history.setObjectName('studioRunHistory'); self.history.setMinimumHeight(120)
        self.history.itemDoubleClicked.connect(self._open_record)
        pl.addWidget(self.history)
        pl.addStretch(1)
        self.status = QLabel(); self.status.setWordWrap(True); self.status.setProperty('studioRole', 'hint')
        pl.addWidget(self.status)

    def _build_data(self, pl):
        pl.addWidget(section('자료'))
        self.data_label = hint('불러온 자료 없음'); pl.addWidget(self.data_label)
        row = QHBoxLayout(); self.load_current = primary('현재 InSAR 불러오기'); self.load_file = QPushButton('파일…')
        row.addWidget(self.load_current, 1); row.addWidget(self.load_file); pl.addLayout(row)
        row = QHBoxLayout(); self.region_sets = QComboBox(); self.region_sets.setToolTip('프로젝트에 저장한 구역 경계')
        self.region_open = QPushButton('구역 불러오기'); row.addWidget(self.region_sets, 1); row.addWidget(self.region_open)
        pl.addLayout(row)
        self.region_open.clicked.connect(self._open_region_set)
        self.empty_saved.clicked.connect(self._pick_format)

    def _pick_format(self):
        self.refresh_region_sets()
        if self.region_sets.currentData() is None:
            self.show_palette()
        else:
            if self.panel.isHidden():self._toggle_panel()
            self.region_sets.setFocus()
            self.region_sets.showPopup()

    def _build_mapcontrols(self, pl):
        from .map_controls import ProviderControls
        pl.addWidget(section('배경지도'))
        self.provider = ProviderControls(self.maps[0]); pl.addWidget(self.provider)
        self.basemap_canvases = list(self.maps)
        self.basemap_checks = []
        self.maps[0].provider_changed.connect(self._share_provider)
        self.chk_basemap = FormCheckBox('배경지도'); self.chk_basemap.setChecked(True)
        self.chk_grid = FormCheckBox('격자'); self.chk_grid.setChecked(False)
        self.chk_blocks = FormCheckBox('블록 경계'); self.chk_blocks.setChecked(True)
        self.chk_plates = FormCheckBox('실측값 데이터 ▲'); self.chk_plates.setChecked(False)
        for first,second in ((self.chk_basemap,self.chk_grid),(self.chk_blocks,self.chk_plates)):
            row=QHBoxLayout()
            row.addWidget(first)
            row.addWidget(second)
            pl.addLayout(row)
        self.opacity = QSlider(Qt.Orientation.Horizontal); self.opacity.setRange(10, 100); self.opacity.setValue(72)
        form_row(pl, '자료 불투명도', self.opacity)
        self.basemap_checks.append(self.chk_basemap)
        self.chk_basemap.toggled.connect(self._share_basemap_visibility)
        self.chk_grid.toggled.connect(lambda v: [m.set_grid(v) for m in self.maps])
        self.opacity.valueChanged.connect(lambda v: [m.set_opacity(v) for m in self.maps])
        self.chk_blocks.toggled.connect(lambda *_: self.redraw())
        self.chk_plates.toggled.connect(lambda *_: self._draw_measured())
        for m in self.maps:
            m.set_opacity(self.opacity.value()); m.set_grid(False)

    # ---- SKATER settings ----
    def _build_skater(self, lay):
        lay.addWidget(section('구역 (블록)'))
        self.region_info = hint('구역이 없습니다. 자료를 불러온 뒤 구역 팔레트에서 닫힌 구역을 만드세요.')
        lay.addWidget(self.region_info)
        self.edit_regions = QPushButton('구역 팔레트 편집'); lay.addWidget(self.edit_regions)
        self.edit_regions.clicked.connect(self.show_palette)
        lay.addWidget(hint('구역 세트는 모든 기능이 공유합니다. Moran은 SKATER 없이 이 구역만으로 계산할 수 있습니다.'))
        lay.addWidget(section('SKATER 조건'))
        self.sk_neighbors=form_row(lay,'인접 조건',QComboBox())
        self.sk_neighbors.addItem('상하좌우 4방향','rook');self.sk_neighbors.addItem('대각선 포함 8방향','queen')
        self.sk_objective=QComboBox(self)
        self.sk_objective.hide()  # Preserve historical all/last objectives for saved runs and scripts.
        self.sk_objective.addItem('선택한 모든 시점','all');self.sk_objective.addItem('마지막 시점','last')
        self.sk_kmax = form_row(lay, '최대 그룹 수 k', QSpinBox()); self.sk_kmax.setRange(1, 15); self.sk_kmax.setValue(7)
        lay.addWidget(hint('구간식은 각 구간 시작일, 누적식은 선택 기간 시작일을 기준으로 합니다. '
                           '연결망 계산값으로 연결한 뒤, 분할 계산값의 SSE 감소가 가장 큰 간선부터 자릅니다.'))
        self.sk_run = primary('SKATER 연산'); lay.addWidget(section('연산')); lay.addWidget(self.sk_run); self.sk_run.clicked.connect(self.run_skater)
        lay.addWidget(section('결과 · 그룹 보기'))
        row = QHBoxLayout(); self.sk_k = QSlider(Qt.Orientation.Horizontal); self.sk_k.setRange(1, 7); self.sk_k.setValue(1)
        self.sk_k_label = QLabel('k = 1'); row.addWidget(self.sk_k, 1); row.addWidget(self.sk_k_label); lay.addLayout(row)
        self.sk_split = FormCheckBox('k를 바꿀 때 새로 갈라지는 경계 강조'); self.sk_split.setChecked(True); lay.addWidget(self.sk_split)
        self.block_k_controls = {}
        self.block_k_box = QWidget()
        self.block_k_form = QFormLayout(self.block_k_box)
        self.block_k_form.setContentsMargins(0, 0, 0, 0)
        self.block_k_form.setRowWrapPolicy(QFormLayout.WrapLongRows)
        self.block_k_title = section('블록별 k')
        lay.addWidget(self.block_k_title)
        lay.addWidget(self.block_k_box)
        self._clear_block_k()
        self.sk_group = hint('지도에서 셀을 누르면 그 그룹의 구성 시계열과 그룹 평균을 오른쪽 그래프에 그립니다.')
        lay.addWidget(self.sk_group)
        self.sk_k.valueChanged.connect(self._skater_k_changed)
        self.sk_split.toggled.connect(lambda *_: self.redraw())

    # ---- Moran settings ----
    def _build_moran(self, lay):
        lay.addWidget(section('자료 · 범위'))
        self.mo_source = form_row(lay, '자료', QComboBox())
        self.mo_source.addItem('InSAR 격자 (LOS)', 'insar'); self.mo_source.addItem('실측값 데이터', 'plates')
        self.mo_scope = form_row(lay, '범위', QComboBox())
        self.mo_scope.addItem('저장된 구역 전체', 'inside'); self.mo_scope.addItem('넓은 범위 (전체 유효 화소)', 'wide')
        self.mo_scope.addItem('선택 블록', 'blocks')
        self.mo_blocks = QListWidget(); self.mo_blocks.setMaximumHeight(90); lay.addWidget(self.mo_blocks)
        lay.addWidget(section('이웃 정의'))
        self.mo_shape = form_row(lay, '형태', QComboBox())
        self.mo_shape.addItem('원 (유클리드 거리)', 'circle'); self.mo_shape.addItem('정사각형 (체비셰프 거리)', 'square')
        self.mo_mode = form_row(lay, '방식', QComboBox())
        self.mo_mode.addItem('누적 (0 < d ≤ r)', 'cumulative'); self.mo_mode.addItem('구간 (r−폭 < d ≤ r)', 'band')
        self.mo_step = form_row(lay, '반경 증가 간격 (m)', QDoubleSpinBox()); self.mo_step.setRange(1, 1000); self.mo_step.setValue(20)
        self.mo_width = form_row(lay, '테두리 폭 (m)', QDoubleSpinBox())
        self.mo_width.setRange(1, 20000); self.mo_width.setValue(20); self.mo_width.setEnabled(False)
        self.mo_max = form_row(lay, '최대 반경 (m)', QDoubleSpinBox()); self.mo_max.setRange(1, 20000); self.mo_max.setValue(800)
        self.mo_thr = form_row(lay, '반감 기준 I', QDoubleSpinBox()); self.mo_thr.setRange(0, 1); self.mo_thr.setSingleStep(.05); self.mo_thr.setValue(.5)
        self.mo_perm = form_row(lay, '순열 수(실측값 데이터)', QSpinBox()); self.mo_perm.setRange(0, 9999); self.mo_perm.setValue(999)
        self.mo_restrict = FormCheckBox('실측값 데이터 순열을 블록 안으로 제한'); lay.addWidget(self.mo_restrict)
        self.mo_rule = hint(''); lay.addWidget(self.mo_rule)
        lay.addWidget(section('미리보기 반경'))
        row = QHBoxLayout(); self.mo_radius = QSlider(Qt.Orientation.Horizontal); self.mo_radius_label = QLabel()
        row.addWidget(self.mo_radius, 1); row.addWidget(self.mo_radius_label); lay.addLayout(row)
        lay.addWidget(hint('지도에서 셀을 누르면 기준점이 바뀝니다. 파란 칸 = 실제 계산에 쓰인 이웃, 회색 빗금 = 거리 범위 안이지만 '
                           '범위 밖·결측이라 제외된 칸. 조건을 바꾼 뒤 Moran 연산을 누르세요.'))
        self.mo_run = primary('Moran 연산'); lay.addWidget(section('연산')); lay.addWidget(self.mo_run); self.mo_run.clicked.connect(self.run_moran)
        for widget in (self.mo_shape, self.mo_mode, self.mo_scope, self.mo_source):
            widget.currentIndexChanged.connect(self._moran_settings_changed)
        for widget in (self.mo_step, self.mo_width, self.mo_max, self.mo_thr):
            widget.valueChanged.connect(self._moran_settings_changed)
        self.mo_blocks.itemChanged.connect(self._moran_settings_changed)
        self.mo_radius.valueChanged.connect(self._moran_radius_changed)

    # ---- Rank settings ----
    def _build_rank(self, lay):
        options=QPushButton('추가 순위 설정');options.setCheckable(True);lay.addWidget(options)
        advanced=QWidget();fields=QVBoxLayout(advanced);fields.setContentsMargins(0,0,0,0)
        lay.addWidget(advanced);advanced.hide();options.toggled.connect(advanced.setVisible)
        self.rk_direction=form_row(fields,'순위 방향',QComboBox())
        self.rk_direction.addItem('큰 값이 1위','descending');self.rk_direction.addItem('작은 값이 1위','ascending')
        self.rk_summary=form_row(fields,'구간 순위 요약',QComboBox())
        self.rk_summary.addItem('중앙값','median');self.rk_summary.addItem('평균','mean')
        lay.addWidget(hint('각 구간에서 위성에서 더 멀어진 셀이 블록 내 1위입니다. 셀마다 유효한 구간의 상대순위 중앙값을 표시합니다.'))
        self.rk_run=primary('순위 연산');lay.addWidget(section('연산'));lay.addWidget(self.rk_run)
        self.rk_run.clicked.connect(self.run_rank)
        lay.addWidget(section('결과'))
        self.rk_year=form_row(lay,'결과 구간',QComboBox());self.rk_view=form_row(lay,'보기',QComboBox())
        for text,key in [('집계 원값','raw'),('구간별 순위 P','year'),('요약 순위 S','median'),('원값 · 구간 순위 · 요약 순위','compare')]:self.rk_view.addItem(text,key)
        self.rk_view.setCurrentIndex(self.rk_view.findData('median'))
        self.rk_year.setEnabled(False)
        self.rk_view.currentIndexChanged.connect(lambda: self.rk_year.setEnabled(self.rk_view.currentData()!='median'))
        self.rk_overlay=FormCheckBox('SKATER 군집 경계 겹쳐 보기');self.rk_overlay.setChecked(False);lay.addWidget(self.rk_overlay)
        self.rk_boundary_note=hint('');lay.addWidget(self.rk_boundary_note)
        self.rk_load_boundary=QPushButton('저장된 SKATER 경계 선택…');lay.addWidget(self.rk_load_boundary)
        self.rk_load_boundary.clicked.connect(self._choose_rank_boundary)
        self.rk_year.currentIndexChanged.connect(lambda *_: self.redraw())
        self.rk_view.currentIndexChanged.connect(lambda *_: self.redraw())
        self.rk_overlay.toggled.connect(lambda *_: self.redraw())

    # ---- Coverage settings ----
    def _build_cover(self, lay):
        lay.addWidget(section('그룹 · 대표점'))
        self.cv_cluster = hint('그룹: 현재 SKATER 결과의 선택 k(블록별 k 포함)를 사용합니다.'); lay.addWidget(self.cv_cluster)
        self.cv_open_skater=QPushButton('SKATER 열기');lay.addWidget(self.cv_open_skater)
        self.cv_open_skater.clicked.connect(lambda:self.show_function('skater'))
        self.cv_year=self.periods['cover'].period
        self.cv_target=form_row(lay,'대표점 기준',QComboBox());self.cv_target.addItem('그룹 평균','mean');self.cv_target.addItem('그룹 중앙값','median')
        lay.addWidget(hint('대표점은 선택한 구간의 분석값이 선택한 대표점 기준에 가장 가까운 셀입니다. 동률이면 앞 번호 셀을 사용합니다.'))
        lay.addWidget(section('반경'))
        self.cv_rsource = form_row(lay, '반경 출처', QComboBox())
        self.cv_rsource.addItem('직접 입력', 'manual')
        self.cv_radii = form_row(lay, '반경 (m)', QLineEdit('80, 100, 140'))
        self.cv_radii.setToolTip('쉼표로 여러 반경을 넣으면 같은 화면에서 비교합니다.')
        self.cv_limit = form_row(lay, '그룹별 시간 제한(초)', QDoubleSpinBox()); self.cv_limit.setRange(1, 600); self.cv_limit.setValue(20)
        lay.addWidget(hint('피복 규칙: 셀의 네 모서리가 모두 같은 그룹 한 지점의 반경 안에 들어올 때만 피복. '
                           '대표점은 고정하고 보충점 수를 그룹별 MILP(HiGHS)로 줄입니다. 최적이 증명된 경우에만 "최소"로 표시합니다.'))

        self.cv_run = primary('대표점 · 피복 연산'); lay.addWidget(section('연산')); lay.addWidget(self.cv_run); self.cv_run.clicked.connect(self.run_cover)
        lay.addWidget(section('결과'))
        self.cv_state = form_row(lay, '상태', QComboBox())
        for text, key in (('대표점만', 'reps'), ('미피복 셀 표시', 'uncovered'), ('보충점 포함', 'full')):
            self.cv_state.addItem(text, key)
        self.cv_state.setCurrentIndex(2)
        self.cv_show = form_row(lay, '반경 보기', QComboBox())
        self.cv_rsource.currentIndexChanged.connect(self._cover_radius_source)
        self.cv_radii.textChanged.connect(self._update_cover_button)
        self._update_cover_button()
        self.cv_state.currentIndexChanged.connect(lambda *_: self.redraw())
        self.cv_show.currentIndexChanged.connect(lambda *_: self.redraw())

    def _build_slope(self, lay):
        lay.addWidget(section('기울기 분석'))


    def _build_comparison(self, lay):
        lay.addWidget(self.comparison_page.tools)
        lay.addWidget(hint('실측값 데이터 좌표가 포함된 격자를 자동 선택합니다. 연간속도는 양쪽 자료가 두 연도 경계를 모두 포함할 때 계산합니다.'))

    def _build_plates(self, lay):
        lay.addWidget(section('실측값 데이터 · 템플릿'))


    # ------------------------------------------------------------- mounting
    def _share_provider(self, provider):
        if getattr(self, '_changing_provider', False):
            return
        self._changing_provider = True
        try:
            for canvas in self.basemap_canvases:
                if canvas.provider != provider:
                    canvas.set_provider(provider)
        finally:
            self._changing_provider = False

    def _share_basemap_visibility(self, visible):
        for check in self.basemap_checks:
            if check.isChecked() != visible:
                previous = check.blockSignals(True)
                check.setChecked(visible)
                check.blockSignals(previous)
        for canvas in self.basemap_canvases:
            canvas.set_basemap(visible)

    def _attach_basemap(self, canvas, check):
        self.basemap_canvases.append(canvas)
        self.basemap_checks.append(check)
        if canvas.provider != self.maps[0].provider:
            canvas.set_provider(self.maps[0].provider)
        check.setChecked(self.chk_basemap.isChecked())
        canvas.provider_changed.connect(self._share_provider)
        check.toggled.connect(self._share_basemap_visibility)

    def mount(self, palette=None, slope=None, plates=None):
        for page, widget, key in ((self.palette_page, palette, 'palette'), (self.slope_page, slope, 'slope'),
                                  (self.plates_page, plates, 'plates')):
            if widget is not None and self._embedded.get(key) is not widget:
                if key == 'palette':
                    self._attach_basemap(widget.canvas, widget.osm)
                    controls = widget.drawer.takeWidget()
                    widget.toggle.setChecked(False)
                    widget.drawer.hide()
                    widget.toggle.hide()
                    widget.title.hide()
                    widget.source_status.hide()
                    for action in (widget.apply_button, widget.analysis_save_button, widget.results_apply_button):
                        controls.layout().addRow(action)
                    self.settings.addWidget(controls)
                    self.settings_pages['palette'] = controls
                    # The legacy toggle is also updated when changing languages.
                    widget.drawer.setMaximumWidth(0)
                    widget.drawer.setMinimumWidth(0)
                elif key == 'slope' and hasattr(widget, 'drawer'):
                    self._attach_basemap(widget.map.canvas, widget.map.basemap)
                    controls = widget.drawer.takeWidget()
                    widget.drawer.hide()
                    widget.drawer_toggle.hide()
                    setup_drawer = widget.setup.findChild(FormScrollArea)
                    setup_tools = setup_drawer.takeWidget()
                    setup_drawer.hide()
                    tools_layout = self.settings_pages[key].layout()
                    tools_layout.addWidget(setup_tools)
                    tools_layout.addWidget(controls)
                    def switch_slope_tools(index):
                        setup_tools.setVisible(index == 0)
                        controls.setVisible(index != 0)
                    widget.stack.currentChanged.connect(switch_slope_tools)
                    switch_slope_tools(widget.stack.currentIndex())
                elif key == 'plates' and hasattr(widget, 'body'):
                    widget.use_as_input()
                    target = self.settings_pages[key].layout()
                    source = widget.layout()
                    # Keep the result tables, plot and metrics in the central view.
                    for index in reversed(range(source.count())):
                        item = source.itemAt(index)
                        if item.layout() is None:
                            continue
                        row = source.takeAt(index).layout()
                        row.setParent(None)
                        column = QVBoxLayout()
                        while row.count():
                            field = row.takeAt(0).widget()
                            if field is not None:
                                column.addWidget(field)
                        target.insertLayout(0, column)
                    widget.title.hide()
                page.layout().addWidget(widget); widget.show(); self._embedded[key] = widget

    def restyle(self):
        """Re-apply theme colours (dark default, light option) to the studio surfaces."""
        css = tc(INK_BASE)
        if css != self._css:
            self._css = css; self.legend.update()
            if self.grid is not None and self.centre.currentWidget() is self.analysis_page:
                self.redraw()

    def showEvent(self, event):
        super().showEvent(event); self.restyle()

    def changeEvent(self, event):
        super().changeEvent(event)
        from PySide6.QtCore import QEvent
        if event.type() == QEvent.Type.PaletteChange and getattr(self, '_css', None) is not None:
            QTimer.singleShot(0, self.restyle)

    # ------------------------------------------------------------ navigation
    def _toggle_panel(self):
        visible = not self.panel.isVisible(); self.panel.setVisible(visible)
        self.collapse.setText('도구 접기' if visible else '도구 열기')

    def show_function(self, key):
        if key=='plates' and hasattr(self.w,'preparation'):
            self.w.v4_go('plate_compare');return
        if self.fn != key:
            self.band.view.setCurrentIndex(0)
        if self.fn=='skater' and key!='skater':
            self.figure.set_layout_engine('tight')
        self.fn = key
        self.analysis_page.side_by_side=key=='skater'
        self.analysis_page._arrange()
        self.function_choice.setCurrentIndex(self.function_choice.findData(key))
        self.map_tools.setVisible(key not in ('slope', 'plates', 'comparison'))
        self._select_settings(self.settings_pages[key])
        if key == 'slope':
            self.centre.setCurrentWidget(self.slope_page); self._band_simple('기울기 분석', '기존 기울기 분석 화면')
        elif key == 'comparison':
            self.centre.setCurrentWidget(self.comparison_page)
            self._band_simple('실측·InSAR 비교', '동일 위치 · 공통 기간')
        elif key == 'plates':
            self.centre.setCurrentWidget(self.plates_page); self._band_simple('실측값 데이터 · 템플릿', '실측값 데이터 입력')
        elif self.grid is None:
            self.centre.setCurrentIndex(0); self._band_simple(dict((k, t) for k, t, _ in FUNCTIONS)[key], None)
        else:
            self.centre.setCurrentWidget(self.analysis_page)
            if key == 'moran':
                self._moran_settings_changed()
            self.redraw()
        if key == 'cover':
            self._update_cover_button()
            self.cv_open_skater.setVisible(self.skater is None)
            self._refresh_radius_sources()
        self.refresh_history()
        self.function_changed.emit(key)

    def show_palette(self):
        if hasattr(self.w,'preparation'):
            self.w.v4_go('palette');return
        self.fn = 'skater'
        self.function_choice.setCurrentIndex(self.function_choice.findData('skater'))
        self.map_tools.hide()
        self._select_settings(self.settings_pages.get('palette', self.settings_pages['skater']))
        self.centre.setCurrentWidget(self.palette_page)
        self.band.set('구역 팔레트', 'preview', [])

    def _select_settings(self, page):
        self.settings.setCurrentWidget(page)
        self.settings.updateGeometry()
        FormScrollArea.fit_layout(page.layout(), max(220, self.panel.viewport().width()-24))
        self.panel.verticalScrollBar().setValue(0)
        self.panel.schedule_reflow()

    def current_index(self):
        """Index compatible with the previous spatial tab order."""
        if self.centre.currentWidget() is self.palette_page:
            return 0
        return {'skater': 1, 'moran': 2, 'plates': 3, 'slope': 4, 'comparison': 5}.get(self.fn, 1)

    def set_index(self, index):
        if index == 0:
            self.show_palette()
        else:
            self.show_function({1: 'skater', 2: 'moran', 3: 'plates', 4: 'slope', 5: 'comparison'}.get(int(index), 'skater'))

    def enter(self):
        """Sidebar entry: keep palette editing, otherwise the current function (SKATER first)."""
        if self.centre.currentWidget() is self.palette_page:
            return
        self.refresh_region_sets(); self.show_function(self.fn)

    # QTabWidget-compatible surface used by existing installers and QA.
    def addTab(self, widget, title):
        if '기울기' in title:
            self.mount(slope=widget); return 4
        widget.setParent(self); widget.hide(); return -1

    def setCurrentIndex(self, index):
        self.set_index(index)

    def currentIndex(self):
        return self.current_index()

    def count(self):
        return 6

    def _band_simple(self, title, text):
        self.band.set(title, 'empty' if self.grid is None and text is None else 'preview',
                      [('', text)] if text else [('', '저장 형식을 불러오세요')])

    # ----------------------------------------------------------------- data
    def set_status(self, text):
        self.status.setText(text)
        try:
            self.window.statusBar().showMessage(text, 8000)
        except Exception:
            pass

    def accept_grid(self, grid):
        """A newly loaded InSAR grid: no regions yet. Region work goes through the palette."""
        self._set_grid(grid, None)
        self.set_status('자료를 불러왔습니다. 구역 팔레트에서 블록(닫힌 구역)을 만드세요.')

    def accept_regions(self, payload, record_id=None, label=None):
        grid = payload['grid']; sectors = np.asarray(payload['sectors'])
        applied = PlateGrid(grid.values, grid.valid_mask, grid.transform, grid.crs, grid.dates, grid.unit,
                            sectors, grid.source, grid.distance_crs)
        names = {int(k): v for k, v in dict(payload.get('names') or {}).items()}
        region = dict(sectors=sectors.copy(), names=names, record=record_id,
                      label=label or f'현재 구역 ({len(names) or len(np.unique(sectors[sectors > 0]))}개)')
        self._set_grid(applied, region)
        self.skater = None; self.rank = None; self.cover = None
        self.set_status('구역을 적용했습니다. SKATER 계산을 누르세요.')
        self.show_function(self.fn)

    def design_grid_fingerprint(self):
        if self.grid is None:return None
        if getattr(self,'_fingerprinted_grid',None) is not self.grid:
            self._grid_digest=self.grid.fingerprint()
            self._fingerprinted_grid=self.grid
        return self._grid_digest

    def _set_grid(self, grid, region):
        self._reset_radius()
        self._fingerprinted_grid=None
        self._live_gen+=1
        self._binding_time=True
        self.grid = metric_grid(grid); self.region = region; self.loaded_record = None; self._live = None
        try:
            self.spacing = ld.cell_spacing(self.grid)
        except Exception as exc:
            self.spacing = None; self.set_status(f'거리 이웃을 쓸 수 없는 격자입니다: {exc}')
        self.spacing_note = self.spacing[2] if self.spacing else ''
        for m in self.maps:
            m.load(self.grid, reset=True)
        try:
            self.velocity, _ = ld.los_velocity(self.grid)
        except Exception:
            self.velocity = np.full(self.grid.shape, np.nan)
        for control in self.periods.values():control.bind(grid.dates)
        self.sk_objective.setCurrentIndex(0)
        self._rank_preset()
        self._time_field_cache=None
        self.skater = None; self.rank = None; self.cover = None; self.selected_group = None
        self._update_cover_button()
        self._clear_block_k()
        src = self.grid.source or {}
        self.data_label.setToolTip(str(src.get('path', '')))
        self.data_label.setText(f"{Path(src.get('path') or src.get('component') or 'InSAR 시계열').name} · {self.grid.shape[0]}×{self.grid.shape[1]} 셀 · "
                                f"관측 {len(self.grid.dates)}회 ({self.grid.dates[0]} – {self.grid.dates[-1]})")
        self._fill_blocks(); self._fill_years();self._binding_time=False
        n = 0 if region is None else len(np.unique(region['sectors'][region['sectors'] > 0]))
        self.region_info.setText('구역 없음 · 구역 팔레트에서 만드세요.' if not n else
                                 f"{region['label']} · 블록 {n}개: " + ', '.join(self._block_name(b) for b in self._blocks()))
        self.moran_ref = None; self.moran = None
        self._draw_measured()

    def _blocks(self):
        if self.region is None:
            return []
        s = self.region['sectors']; return [int(b) for b in np.unique(s[s > 0])]

    def _block_name(self, b):
        return str((self.region or {}).get('names', {}).get(int(b), f'블록 {b}'))

    def _fill_blocks(self):
        self.mo_blocks.blockSignals(True); self.mo_blocks.clear()
        for b in self._blocks():
            item = QListWidgetItem(self._block_name(b)); item.setData(Qt.ItemDataRole.UserRole, b)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable); item.setCheckState(Qt.CheckState.Checked)
            self.mo_blocks.addItem(item)
        self.mo_blocks.blockSignals(False)
        has = bool(self._blocks())
        # Landfill interior is the default scope once blocks exist.
        self.mo_scope.blockSignals(True)
        self.mo_scope.setCurrentIndex(self.mo_scope.findData('inside' if has else 'wide'))
        self.mo_scope.blockSignals(False)
        for key in ('inside', 'blocks'):
            set_choice_enabled(self.mo_scope,self.mo_scope.findData(key),has)

    def _fill_years(self):
        span = year_range(self.grid) if self.grid is not None else None
        years = self.rank['params']['years'] if self.rank is not None else list(range(span[0],span[1]+1)) if span else []
        for combo in (self.rk_year,):
            combo.blockSignals(True); combo.clear()
            for y in years:
                combo.addItem(str(y), y)
            combo.setCurrentIndex(len(years) - 1); combo.blockSignals(False)

    def _open_region_set(self):
        rid = self.region_sets.currentData()
        if not rid:
            self.refresh_region_sets(); return
        self.w.v4_spatial_workflow.load_format(rid)

    def refresh_region_sets(self):
        from .palette_preparation import format_entries,set_format_choices
        flow=getattr(self.w,'v4_spatial_workflow',None)
        entries=format_entries(flow.store) if flow else []
        set_format_choices(self.region_sets,entries or [('저장된 구역 없음',None)],getattr(self.w,'active_format_id',None))
        self.region_open.setEnabled(bool(entries))
        self.empty_saved.setText('저장한 구역 선택' if entries else '구역팔레트 열기')

    # ------------------------------------------------------------- workers
    def _background(self, key, work, done, text):
        from satellite_studio_v4.core.jobs import background
        if self._busy.get(key):
            self.set_status('이전 계산이 끝난 뒤 다시 시도하세요.'); return
        input_grid, input_region = self.grid, self.region
        workflow = getattr(self.w, 'v4_spatial_workflow', None)

        def current():
            return (self.grid is input_grid and self.region is input_region
                    and getattr(self.w, 'v4_spatial_workflow', None) is workflow)
        self._busy[key] = True; self.set_status(text)

        if key == 'cover':
            self._update_cover_button()

        def finished():
            self._busy[key] = False
            if key == 'cover':
                self._update_cover_button()

        def ok(value):
            finished()
            if key in ('moran', 'skater', 'rank', 'cover', 'record') and not current():
                return
            try:
                done(value)
            except Exception as exc:
                self.set_status(f'표시 실패 · {exc}')

        def bad(error):
            finished()
            if current():
                self.set_status(f'실패 · {error}')
        background(work, ok, bad)

    def _save_run(self, fn, title, payload):
        flow = getattr(self.w, 'v4_spatial_workflow', None)
        if flow is None:
            return None
        if hasattr(self,'format_measurements'):
            payload=dict(payload,settlement_state=self.format_measurements)
        rid = flow.enqueue(RUN_KINDS[fn], title, payload)
        QTimer.singleShot(1500, self.refresh_history)
        return rid

    def _region_snapshot(self):
        r = self.region or {}
        return dict(sectors=r.get('sectors'), names={str(k): v for k, v in r.get('names', {}).items()},
                    label=r.get('label', ''), record=r.get('record'))

    # --------------------------------------------------------------- history
    def refresh_history(self):
        self.history.clear()
        kind = RUN_KINDS.get(self.fn)
        for widget in (self.history,self.history_title,self.history_note):
            widget.setVisible(bool(kind))
        if not kind:
            return
        try:
            records = [r for r in self.w.v4_spatial_workflow.store.records() if r.get('kind') == kind]
        except Exception:
            records = []
        for r in records:
            item = QListWidgetItem(f"{r.get('created', '')[:16].replace('T', ' ')} · {r.get('title', '')}")
            item.setData(Qt.ItemDataRole.UserRole, r['id']); self.history.addItem(item)
        if not records:
            self.history.addItem('저장된 실행 없음')

    def _open_record(self, item):
        rid = item.data(Qt.ItemDataRole.UserRole)
        if not rid:
            return
        store = self.w.v4_spatial_workflow.store

        def done(result):
            header, payload = result
            self.restore_run(header, payload)
        self._background('record', lambda: store.load(rid), done, '저장된 실행을 여는 중…')

    def restore_run(self, header, payload):
        """Reopen a run with its own grid, regions and conditions; nothing is recomputed."""
        kind = header['kind']; fn = next(k for k, v in RUN_KINDS.items() if v == kind)
        reg = payload.get('region') or {}
        region = None
        if reg.get('sectors') is not None:
            region = dict(sectors=np.asarray(reg['sectors']), names={int(k): v for k, v in (reg.get('names') or {}).items()},
                          label=reg.get('label') or '저장된 구역', record=reg.get('record'))
        if hasattr(self.w,'preparation'):
            self.set_format_measurements(self.w.v4_spatial_workflow.project_measurements())
            self.w.active_format_id=(region or {}).get('record')
        self._set_grid(payload['grid'], region)
        self.loaded_record = dict(header, fn=fn)
        if fn in self.periods:self.periods[fn].restore(payload.get('params',{}).get('temporal'))
        if fn == 'skater':
            self.sk_neighbors.setCurrentIndex(max(0,self.sk_neighbors.findData(payload['params'].get('adjacency','rook'))))
            self.sk_objective.setCurrentIndex(max(0,self.sk_objective.findData(payload['params'].get('objective','all'))))
            self.skater = self._skater_from_payload(payload)
            self._skater_controls()
        elif fn == 'moran':
            self.moran = payload; self._apply_moran_params(payload['params']);self.moran['params']=self._applied_moran();self._sync_radius()
        elif fn == 'rank':
            self.rk_direction.setCurrentIndex(max(0,self.rk_direction.findData(payload['params'].get('direction','descending'))))
            self.rk_summary.setCurrentIndex(max(0,self.rk_summary.findData(payload['params'].get('summary','median'))))
            self.rank = payload;self._fill_years()
            self.rk_year.setEnabled(self.rk_view.currentData()!='median')
        elif fn == 'cover':
            self.cv_target.setCurrentIndex(max(0,self.cv_target.findData(payload['params'].get('target','mean'))))
            self.cover = payload; self._cover_controls()
        self.set_status(f"저장된 실행을 열었습니다 · {header.get('title', '')}")
        self.show_function(fn)

    # --------------------------------------------------------------- display
    def _view_mode(self, index):
        graph_available = self.fn != 'rank' or (self.rank is not None and
            self.rk_overlay.isChecked() and self._rank_boundary() is not None)
        self.band.view.setVisible(graph_available and self.centre.currentWidget() is self.analysis_page)
        key = (getattr(self, '_shown_maps', 1), index, graph_available)
        if key != getattr(self, '_view_layout_key', None):
            self._layout_results(*key)
            self._view_layout_key = key

    def _layout_results(self, count, mode, graph_available):
        show_maps = mode != 2 or not graph_available
        show_graph = mode != 1 and graph_available
        quadrant = count == 3 and show_maps and show_graph
        if quadrant and self.fig_box.parentWidget() is not self.maps_box:
            self.maps_grid.addWidget(self.fig_box, 1, 1)
        elif not quadrant and self.fig_box.parentWidget() is self.maps_box:
            self.maps_grid.removeWidget(self.fig_box)
            self.analysis_page.addWidget(self.fig_box)
        columns = 3 if count == 3 and not show_graph else 2
        if columns != getattr(self, '_map_columns', 2):
            for i, m in enumerate(self.maps):
                self.maps_grid.addWidget(m.parentWidget(), i // columns, i % columns)
            self._map_columns = columns
        for col in range(3):
            self.maps_grid.setColumnStretch(col, int(col < min(columns, count)))
        self.maps_grid.setRowStretch(0, 1)
        self.maps_grid.setRowStretch(1, int(count > columns))
        self.maps_box.setVisible(show_maps)
        self.fig_box.setVisible(show_graph)
        self.analysis_page.map_count = count
        self.analysis_page._arrange()

    def _visible_maps(self, n):
        graph_available = self.fn != 'rank' or (self.rank is not None and
            self.rk_overlay.isChecked() and self._rank_boundary() is not None)
        layout_key = (n, self.band.view.currentIndex(), graph_available, self.fig_box.parentWidget() is self.maps_box)
        if getattr(self, '_maps_layout_key', None) != layout_key:
            self._layout_results(n, self.band.view.currentIndex(), graph_available)
            self._maps_layout_key = layout_key
        for i in range(4):
            self.maps[i].parentWidget().setVisible(i < n)
            self.map_titles[i].setVisible(n > 1)
        for m in self.maps[:n]:
            if self.grid is not None:
                m.load(self.grid, reset=True)
        if n != getattr(self, '_shown_maps', 1) or getattr(self, '_fitted_grid', None) is not self.grid:
            self._fitted_grid = self.grid
            # Layout changed: refit the first map at its new size, then copy its view.
            QTimer.singleShot(60, lambda: (self.maps[0].fit(), self._sync_views(self.maps[0])))
        self._shown_maps = n

    def _sync_views(self, source):
        if self._sync_lock or not source.isVisible():
            return
        self._sync_lock = True
        try:
            centre = source.mapToScene(source.viewport().rect().center())
            for m in self.maps:
                if m is not source and m.isVisible() and m.plate_grid is source.plate_grid:
                    m.setTransform(source.transform()); m.centerOn(centre)
        finally:
            self._sync_lock = False

    def _state(self):
        if self.loaded_record is not None and self.loaded_record.get('fn') == self.fn:
            return 'saved'
        return 'computed' if {'skater': self.skater, 'moran': self.moran, 'rank': self.rank, 'cover': self.cover}.get(self.fn) else 'preview'

    def _common_items(self):
        g = self.grid
        items = [('자료', f"{len(g.dates)}회 관측 {g.dates[0]}–{g.dates[-1]}"),
                 ('격자', f"{g.shape[0]}×{g.shape[1]}" + (f" · {self.spacing[0]:.1f}×{self.spacing[1]:.1f} m" if self.spacing else '')),
                 ('구역', (self.region or {}).get('label') or '없음')]
        if self.loaded_record and self.loaded_record.get('fn') == self.fn:
            items.append(('실행', f"{self.loaded_record.get('title', '')} ({self.loaded_record.get('created', '')[:16].replace('T', ' ')})"))
        return items

    def redraw(self):
        if self.grid is None or self.fn in ('slope', 'plates') or self.centre.currentWidget() is not self.analysis_page:
            return
        try:
            self._view_mode(self.band.view.currentIndex())
            getattr(self, f'_draw_{self.fn}')()
        except Exception as exc:
            self.set_status(f'그리기 실패 · {exc}')
        self._draw_measured()

    def _draw_blocks(self, maps, width=2.6):
        for m in maps:
            if self.region is not None and self.chk_blocks.isChecked():
                m.label_edges('blocks', self.region['sectors'], BLOCK_EDGE, width, 13)
            else:
                m.clear('blocks')

    def _clear_layers(self, maps, keep=()):
        for m in maps:
            for key in ('clusters', 'rank_outline', 'split', 'neigh_used', 'neigh_out', 'shape', 'reps', 'sup', 'uncovered', 'focus',
                        'scope_dim', 'plates_moran', 'focus_edge'):
                if key not in keep:
                    m.clear(key)

    def _draw_measured(self):
        data = self._settlement()
        items = []
        if self.chk_plates.isChecked() and data:
            for p in data.get('plates', []):
                try:
                    lon, lat = float(p['lon']), float(p['lat'])
                except (KeyError, TypeError, ValueError):
                    continue
                items.append((lon, lat, 'tri', PLATE_COLOR, 13, f"실측값 데이터 {p.get('id', '')} {p.get('name', '')}", str(p.get('id', ''))))
        for m in self.maps:
            if m.plate_grid is not None:
                m.lonlat_markers('measured', items)

    # ---- SKATER display ----
    def _labels_for(self, sk, k=None):
        k = self.sk_k.value() if k is None else k
        overrides = {block: spin.value() for block, spin in self.block_k_controls.items()
                     if spin.value() >= sk['sweep'].get('k_min', 1)}
        return ld.compose_labels(sk['sweep'], k, overrides), overrides

    def _draw_skater(self):
        self._visible_maps(1); m = self.maps[0]; self._clear_layers([m])
        g = self.grid; valid = g.valid_mask
        if self.skater is None:
            lo, hi = symmetric_range(self.velocity * 1000, valid)
            m.paint(colorize(self.velocity * 1000, valid, 'RdBu', lo, hi), (lo, hi))
            self.legend.continuous('RdBu', lo, hi, 'LOS 속도 (mm/년, MintPy 부호)', f'{lo:.1f} 멀어짐', f'가까워짐 {hi:.1f}')
            self._draw_blocks([m])
            items = self._common_items() + [('표시', '장기 LOS 속도 · 블록 경계'), ('SKATER', '아직 계산 안 함')]
            self.band.set('SKATER 그룹화', self._state(), items)
            self._figure_message('SKATER 계산 후 T(k) 곡선과 그룹 시계열이 표시됩니다.\n'
                                 + ('먼저 구역 팔레트에서 블록을 만드세요.' if self.region is None else '오른쪽 패널에서 "SKATER 연산"을 누르세요.'))
            return
        sk = self.skater; k = self.sk_k.value()
        labels, overrides = self._labels_for(sk)
        m.paint(categorical(labels), (0, 1))
        m.label_edges('clusters', labels, CLUSTER_EDGE, 1.3, 12.5)
        self._draw_blocks([m], 3.0)
        if self.sk_split.isChecked() and k > sk['sweep'].get('k_min', 1):
            prev, _ = self._labels_for(sk, k - 1)
            h1, v1 = edge_masks(labels); h0, v0 = edge_masks(prev)
            m.edges('split', h1 & ~h0, v1 & ~v0, SPLIT_EDGE, 3.2, 13.5)
        if self.selected_group is not None and np.any(labels == self.selected_group):
            focus = labels == self.selected_group
            m.cells('focus', focus, QBrush(QColor(255, 210, 31, 70)), 12.8)
            m.label_edges('focus_edge', focus.astype(int), '#ffd21f', 3.0, 14.5)
        else:
            m.clear('focus_edge')
        ngroups = len(np.unique(labels[labels > 0]))
        self.legend.symbols(f'SKATER 그룹 {ngroups}개', [('line', BLOCK_EDGE, '블록 경계'), ('line', '#9aa7bb', '그룹 경계(흰 선)'),
                                                         ('line', SPLIT_EDGE, f'k={k}에서 새로 갈라진 경계'), ('fill', '#ffd21f', '선택 그룹')])
        current_sse = ld.selected_sse(sk['sweep'], k, overrides)
        sse_unit='(m/년)²' if sk['params'].get('temporal',{}).get('quantity') in ('ols','rate') else 'm²'
        items = self._common_items() + [('특성', f"{QUANTITIES[sk['params'].get('temporal',{}).get('quantity','stored')]} · {len(sk['params']['feature_dates'])}시점"),
                                         ('k', f'{k}' + (f" (블록별 {', '.join(f'{self._block_name(b)}={v}' for b, v in overrides.items())})" if overrides else '')),
                                         ('그룹', f'{ngroups}개'), ('인접', sk['params'].get('adjacency','rook')), ('현재 SSE' if overrides else 'T(k)', f"{current_sse:.5g} {sse_unit}" if current_sse is not None else '—')]
        cut=sk['params'].get('temporal',{}).get('cut')
        if cut:items.append(('분할','구간식' if cut=='change' else '누적식'))
        self.band.set('SKATER 그룹화', self._state(), items)
        self._skater_figure(labels)

    def _skater_figure(self, labels):
        from matplotlib.dates import AutoDateLocator,ConciseDateFormatter
        from matplotlib.ticker import MaxNLocator
        sk = self.skater; T = sk['sweep']['T']; k = self.sk_k.value()
        fig = self.figure; fig.clear()
        # Both plots share the right-hand column. Reserve space for the survey
        # axis without letting long dates or a large legend squeeze the data.
        fig.set_layout_engine('none')
        fig.subplots_adjust(left=.16,right=.97,top=.94,bottom=.09,hspace=.43)
        ax = fig.add_subplot(2, 1, 1)
        first_k = sk['sweep'].get('k_min', 1)
        ks = np.arange(first_k, len(T) + 1)
        ax.plot(ks, T[first_k-1:], '-o', color=ACCENT, ms=4)
        overrides = any(spin.value() >= first_k for spin in self.block_k_controls.values())
        if not overrides:
            ax.plot([k], [T[k - 1]], 'o', ms=10, mfc='none', mec=SPLIT_EDGE, mew=2)
        sq_unit='(m/년)²' if sk['params'].get('temporal',{}).get('quantity') in ('ols','rate') else 'm²'
        ax.set_xlabel('블록당 그룹 수 k', **plt_font); ax.set_ylabel(f'T(k) = Σ SSE ({sq_unit})', **plt_font)
        ax.set_title('T(k) · 공통 k' if overrides else 'T(k)', fontsize=10, **plt_font)
        ax.grid(alpha=.3)
        if len(ks)<=5:ax.set_xticks(ks)
        else:ax.xaxis.set_major_locator(MaxNLocator(nbins=4,integer=True))
        ax2 = fig.add_subplot(2, 1, 2)
        feats = sk['features']; dates = sk['params']['feature_dates']
        x = [datetime.fromisoformat(f"{str(d).replace('-', '')[:4]}-{str(d).replace('-', '')[4:6]}-{str(d).replace('-', '')[6:8]}") for d in dates]
        g = self.selected_group
        if g is None or not np.any(labels == g):
            ids = [int(i) for i in np.unique(labels[labels > 0])]
            g = ids[0] if ids else None
        if g is not None:
            mask = labels == g; members = feats[:, mask] * 1000.
            show = members if members.shape[1] <= 400 else members[:, np.linspace(0, members.shape[1] - 1, 400).astype(int)]
            ax2.plot(x, show, color='#9aa7bb', lw=.6, alpha=.45)
            ax2.plot(x, np.nanmean(members, axis=1), color=label_color(label_order(labels)[g]).name(), lw=3, marker='o', ms=3, label='InSAR 그룹 평균')
            ax2.plot(x, np.nanmean(members, axis=1), color=INK, lw=1, ls='--')
            ax2.set_title(f'그룹 {g % 1000} ({mask.sum()}셀)', fontsize=10, **plt_font)
            from .plate_insar_comparison import mapped_plates, observed_plate
            data = self._settlement()
            temporal=sk['params'].get('temporal')
            intervals=windows(self.grid.dates,temporal) if temporal else ()
            periods_by_date={str(interval[2]):interval for interval in intervals}
            plotted_plates=0
            for plate, row, col in mapped_plates(self.grid, data) if data.get('plates') else ():
                if labels[row, col] != g:
                    continue
                days, values = observed_plate(plate, data)
                if not len(days) or len(set(days))!=len(days):
                    continue
                # observed_plate normalizes the input to down-positive mm.
                survey=Series(days,-values)
                if temporal and temporal['quantity']!='stored':
                    intervals=[periods_by_date.get(str(day(d))) for d in dates]
                    y=np.array([survey.evaluate(v,temporal) if v else np.nan for v in intervals])
                    px=x
                else:
                    lo,hi=(day(temporal['start']),day(temporal['end'])) if temporal else (day(f'{x[0].year}-01-01'),day(f'{x[-1].year}-12-31'))
                    inside=(days>=lo)&(days<=hi)
                    px,y=days[inside],-values[inside]
                if np.isfinite(y).any():
                    plotted_plates+=1
                    ax2.plot(px,y,'.--',lw=1.2,ms=5,label=f"실측 {plate['id']} (상향 +)")
            handles, names = ax2.get_legend_handles_labels()
            self.chart_note.setToolTip('\n'.join(names))
            if self.chart.width()<420 and len(names)>2:
                # All measured series share the same marker and line style.
                handles=[handles[0],handles[1]]
                names=[names[0],f'실측값 ({len(names)-1})']
            ax2.legend(handles,names,prop=dict(plt_font,size=7),loc='upper left',framealpha=.65)
        q=sk['params'].get('temporal',{}).get('quantity','stored')
        ax2.set_ylabel(f'{unit_label(q)}', **plt_font); ax2.grid(alpha=.3)
        locator=AutoDateLocator(minticks=2,maxticks=4)
        ax2.xaxis.set_major_locator(locator)
        ax2.xaxis.set_major_formatter(ConciseDateFormatter(locator))
        ax.tick_params(labelsize=8)
        ax2.tick_params(labelsize=8)
        if len(fig.axes)>2:fig.axes[-1].tick_params(labelsize=8)
        self._draw_chart()
        self.chart_note.setText('위  분할 SSE  ·  아래  InSAR 그룹 평균과 실측 (침하 시 음수, LOS는 위성 접근 +)'
                                + ('  ·  이 조건에 겹치는 실측값 없음' if g is not None and not plotted_plates else ''))

    def _skater_controls(self):
        sk = self.skater
        first = sk['sweep'].get('k_min', 1)
        self.sk_k.blockSignals(True)
        self.sk_k.setRange(first, sk['sweep']['k_max'])
        self.sk_k.setValue(int(sk.get('k', min(3, sk['sweep']['k_max']))))
        self.sk_k_label.setText(f'k = {self.sk_k.value()}'); self.sk_k.blockSignals(False)
        self._clear_block_k()
        self._update_cover_button()
        for block in sk['sweep']['blocks']:
            block = int(block)
            spin = QSpinBox()
            # The sentinel below the first feasible k means use the common slider.
            spin.setRange(first - 1, sk['sweep']['k_max'])
            spin.setSpecialValueText('공통 k')
            spin.setValue(int(sk.get('k_by_block', {}).get(block, 0)))
            self.block_k_form.addRow(self._block_name(block), spin)
            self.block_k_controls[block] = spin
            spin.valueChanged.connect(lambda *_: self.redraw())
        self.block_k_box.setVisible(bool(self.block_k_controls))
        self.block_k_title.setVisible(bool(self.block_k_controls))

    def _clear_block_k(self):
        self.block_k_controls.clear()
        while self.block_k_form.rowCount():
            self.block_k_form.removeRow(0)
        self.block_k_box.hide()
        self.block_k_title.hide()

    def _skater_k_changed(self, value):
        self.sk_k_label.setText(f'k = {value}'); self.redraw()

    def _skater_from_payload(self, payload):
        stack = np.asarray(payload['labels'])
        first = int(payload.get('k_min', 1))
        sweep = dict(labels={k + first: stack[k] for k in range(stack.shape[0])}, T=list(payload['T']),
                     k_min=first,
                     blocks=[int(b) for b in payload['blocks']], k_max=int(stack.shape[0] + first - 1),
                     sse_by_block={int(b): v for b, v in payload.get('sse_by_block', [])})
        return dict(sweep=sweep, features=np.asarray(payload['features']), params=payload['params'],
                    k=int(payload.get('k', 1)), k_by_block={int(k): int(v) for k, v in (payload.get('k_by_block') or {}).items()})

    def run_skater(self):
        if self.grid is None or self.region is None:
            self.set_status('구역이 필요합니다. 구역 팔레트에서 블록을 만들고 적용하세요.'); self.show_palette(); return
        grid=self.grid; cfg=self.periods['skater'].config();kmax=self.sk_kmax.value()
        start,end=int(cfg['start'][:4]),int(cfg['end'][:4]);objective=self.sk_objective.currentData();adj=self.sk_neighbors.currentData()
        sectors = self.region['sectors']

        def work():
            feats,meta=grid_features(grid,cfg)
            cuts=feats
            if cfg['cut']!=cfg['quantity']:
                intervals=windows(grid.dates,cfg)
                if cfg['quantity']=='stored':
                    ends=[interval[2] for interval in intervals]
                    intervals=[(label,a,b) for (label,_,b),a in zip(intervals,[day(cfg['start']),*ends[:-1]])]
                cuts,_=grid_features(grid,dict(cfg,quantity=cfg['cut']),intervals)
            sweep=ld.skater_sweep(feats,sectors,kmax,adjacency_mode=adj,
                                  cut_features=cuts[-1:] if objective=='last' else cuts)
            sweep['definition']='SSE ('+('(m/year)²' if cfg['quantity'] in ('rate','ols') else 'm²')+')'
            return feats, meta, sweep

        def done(result):
            feats, meta, sweep = result
            first, last = sweep['k_min'], sweep['k_max']
            k = max(first, min(3, last))
            params = dict(temporal=cfg, objective=objective, start_year=start, end_year=end, k_max=last,
                          method_version='v11-skater-sse-1', grid_fingerprint=self.design_grid_fingerprint(),
                          feature_dates=[str(d) for d in meta['feature_dates']],
                          reference=str(meta.get('reference')), adjacency=adj, distance='Euclidean',
                          definition=sweep.get('definition'))
            self.skater = dict(sweep=sweep, features=feats, params=params, k=k, k_by_block={})
            self.loaded_record = None; self.selected_group = None
            self._skater_controls(); self.redraw()
            payload = dict(grid=grid, region=self._region_snapshot(), params=params,
                           labels=np.stack([sweep['labels'][i] for i in range(first, last + 1)]), T=sweep['T'],
                           k_min=first,
                           blocks=sweep['blocks'], sse_by_block=[[int(b), v] for b, v in sweep['sse_by_block'].items()],
                           features=feats, k=k, k_by_block={})
            title = f'SKATER k={first}…{last} · {start}–{end}'
            self._save_run('skater', title, payload)
            self.set_status(f'SKATER 계산 완료 · 블록 {len(sweep["blocks"])}개, k = {first}…{last}. 실행으로 저장했습니다.')
        self._background('skater', work, done, 'SKATER 계산 중… (블록별 MST · 절단)')

    # ---- Moran ----
    def _moran_params(self):
        step = self.mo_step.value(); mx = max(self.mo_max.value(), step)
        return dict(temporal=self.periods['moran'].config(),source=self.mo_source.currentData(), scope=self.mo_scope.currentData(),
                    blocks=[self.mo_blocks.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.mo_blocks.count())
                            if self.mo_blocks.item(i).checkState() == Qt.CheckState.Checked],
                    shape='circle' if self.mo_source.currentData() == 'plates' else self.mo_shape.currentData(), mode=self.mo_mode.currentData(), width=self.mo_width.value(), step=step, maximum=mx,
                    threshold=self.mo_thr.value(), permutations=self.mo_perm.value(), restricted=self.mo_restrict.isChecked() and self.mo_scope.currentData() != 'wide')

    def _apply_moran_params(self, p):
        widgets = (self.mo_source, self.mo_scope, self.mo_shape, self.mo_mode, self.mo_step, self.mo_width, self.mo_max, self.mo_thr)
        for wdg in widgets:
            wdg.blockSignals(True)
        for combo, key in ((self.mo_source, 'source'), (self.mo_scope, 'scope'), (self.mo_shape, 'shape'), (self.mo_mode, 'mode')):
            i = combo.findData(p.get(key))
            if i >= 0:
                combo.setCurrentIndex(i)
        if p.get('source') == 'plates' and 'width' not in p:
            legacy_band = p.get('mode') == 'band'
            p = dict(p, step=50 if legacy_band else 40, maximum=450 if legacy_band else 440)
        self.mo_width.setValue(float(p.get('width', p.get('step',20))))
        self.mo_perm.setValue(p.get('permutations',999)); self.mo_restrict.setChecked(p.get('restricted',False))
        self.mo_step.setValue(float(p.get('step', 20))); self.mo_max.setValue(float(p.get('maximum', 800)))
        self.mo_thr.setValue(float(p.get('threshold', .5)))
        for i in range(self.mo_blocks.count()):
            item = self.mo_blocks.item(i)
            item.setCheckState(Qt.CheckState.Checked if item.data(Qt.ItemDataRole.UserRole) in p.get('blocks', []) else Qt.CheckState.Unchecked)
        for wdg in widgets:
            wdg.blockSignals(False)

    def _moran_field(self,p):
        cfg=p['temporal']
        if cfg['unit']=='total' and cfg['quantity']=='ols' and cfg['minimum']==3 and cfg['start']==str(day(self.grid.dates[0])) and cfg['end']==str(day(self.grid.dates[-1])):
            return self.velocity
        key=(id(self.grid),tuple(cfg.items()))
        cache=getattr(self,'_time_field_cache',None)
        if cache and cache[0]==key:return cache[1]
        items=[w for w in windows(self.grid.dates,cfg) if w[0]==cfg['selected']]
        values=(grid_features(self.grid,cfg,items)[0][0] if items else np.full(self.grid.shape,np.nan))
        self._time_field_cache=(key,values)
        return values

    def _moran_domain(self, p):
        if self.moran is not None and self.moran.get('domain') is not None and self.moran['params'] == p:
            return np.asarray(self.moran['domain'], bool)
        valid = self.grid.valid_mask & np.isfinite(self._moran_field(p))
        sectors = self.region['sectors'] if self.region is not None else np.zeros(self.grid.shape, int)
        if p['scope'] == 'inside':
            return valid & (sectors > 0)
        if p['scope'] == 'blocks':
            return valid & np.isin(sectors, p['blocks'])
        return valid

    def _moran_radii(self, p):
        try:
            return ld.radii(p['step'], p['maximum'])
        except Exception:
            return [p['step']]

    def _moran_settings_changed(self, *_):
        self.mo_width.setEnabled(self.mo_mode.currentData() == 'band')
        if self.grid is None or getattr(self,'_binding_time',False):
            return
        p = self._moran_params()
        self.mo_blocks.setVisible(p['scope'] == 'blocks')
        plates = p['source'] == 'plates'
        if plates and self.mo_shape.currentData() != 'circle':
            with QSignalBlocker(self.mo_shape):
                self.mo_shape.setCurrentIndex(self.mo_shape.findData('circle'))
        self.mo_shape.setEnabled(not plates)
        self.mo_perm.setEnabled(plates); self.mo_restrict.setEnabled(plates and p['scope']!='wide')
        if plates:
            self.mo_rule.setText('실측점 간 직선거리로 계산합니다. 구역 범위에서는 좌표가 같은 구역에 있는 지점끼리, 넓은 범위에서는 전체 지점을 비교합니다.')
        else:
            self.mo_rule.setText(f"InSAR: 가중치 w = 1/q (행 표준화). 이웃이 없는 기준점은 제외하고 참여점으로 평균을 다시 계산. "
                                 f"거리 {self.spacing_note}.")
        if self.fn=='moran' and self.moran and self._applied_moran()!=p:
            self.set_status('해석조건 변경 · 연산을 눌러 결과를 갱신하세요.')
        return

    def _applied_moran(self):
        # Older records predate the temporal and distance-band controls.
        params = dict(self._moran_params(), **self.moran['params'])
        if params['source'] == 'plates':
            params['shape'] = 'circle'
        return params

    def _sync_radius(self):
        p=self._applied_moran()
        radii=self._moran_radii(p)
        self.mo_radius.blockSignals(True); old = self.mo_radius.value()
        if not getattr(self, '_radius_touched', False):
            # First view: a radius of about 120 m shows the neighbourhood clearly.
            old = int(np.argmin(np.abs(np.asarray(radii) - 120.)))
        self.mo_radius.setRange(0, max(0, len(radii) - 1)); self.mo_radius.setValue(min(old, len(radii) - 1))
        self.mo_radius.blockSignals(False)
        self.mo_radius_label.setText(f'{self._current_radius(p):g} m')

    def _plate_distances(self, p):
        return self._moran_radii(p)

    def _current_radius(self, p=None):
        p = p or self._applied_moran()
        radii = self._plate_distances(p) if p['source'] == 'plates' else self._moran_radii(p)
        return radii[min(self.mo_radius.value(), len(radii) - 1)]

    def _moran_radius_changed(self, _):
        if self.grid is None or self.moran is None:
            return
        if self.sender() is self.mo_radius:
            self._radius_touched = True
        self.mo_radius_label.setText(f'{self._current_radius():g} m')
        if self.fn == 'moran' and self.centre.currentWidget() is self.analysis_page:
            self._draw_moran(); self.live_timer.start()

    def _draw_moran(self, *, update_chart=True):
        self._visible_maps(1); m = self.maps[0]
        if self.moran is None:
            self._clear_layers([m])
            lo,hi=symmetric_range(self.velocity*1000,self.grid.valid_mask)
            m.paint(colorize(self.velocity*1000,self.grid.valid_mask,'RdBu',lo,hi),(lo,hi))
            self._draw_blocks([m])
            self.legend.continuous('RdBu',lo,hi,'LOS 속도 (mm/년)')
            self.band.set("Moran's I",'preview',self._common_items())
            self._figure_message('조건을 선택하고 Moran 연산을 누르세요.')
            return
        p = self._applied_moran(); r = self._current_radius(p)
        valid = self.grid.valid_mask
        field=self._moran_field(p) if p["source"]=="insar" else self.velocity
        if getattr(m, "_velocity_layer", None) is not field:
            lo, hi = symmetric_range(field * 1000, valid)
            self._clear_layers([m])
            m.paint(colorize(field * 1000, valid, 'RdBu', lo, hi), (lo, hi))
            m._velocity_layer = field
        self._draw_blocks([m])
        for key in ("scope_dim","neigh_used","neigh_out","shape","plates_moran"):
            m.clear(key)
        if p['source'] == 'plates':
            self._draw_moran_plates(m, p, r, update_chart=update_chart); return
        domain = self._moran_domain(p)
        if not domain.any() or self.spacing is None:
            self.band.set("Moran's I", 'preview', self._common_items() + [('범위', '분석 범위에 유효 셀이 없습니다')]); return
        if self.moran_ref is None or not domain.ravel()[self.moran_ref]:
            rows, cols = np.nonzero(domain); cr, cc = rows.mean(), cols.mean()
            i = int(np.argmin((rows - cr) ** 2 + (cols - cc) ** 2)); self.moran_ref = int(rows[i] * domain.shape[1] + cols[i])
        inner = max(0., r - p['width']) if p['mode'] == 'band' else 0.
        used, out = ld.neighbour_cells(domain, self.spacing, self.moran_ref, r, shape=p['shape'], mode=p['mode'], step=p['step'], width=p['width'])
        m.cells('scope_dim', valid & ~domain, QBrush(QColor(30, 40, 60, 110)), 9.2)
        pen = QPen(QColor(8, 102, 255, 200), .6); pen.setCosmetic(True)
        m.cells('neigh_used', used, QBrush(QColor(8, 102, 255, 120)), 10.5, pen)
        pen2 = QPen(QColor(110, 120, 140, 200), .6); pen2.setCosmetic(True)
        m.cells('neigh_out', out, QBrush(QColor(110, 120, 140, 190), Qt.BrushStyle.BDiagPattern), 10.6, pen2)
        m.neighbourhood('shape', self.moran_ref, r, inner, p['shape'], self.spacing)
        self.legend.symbols('이웃', [('fill', '#5d9bff', f'사용 {int(used.sum())}칸'), ('hatch', '#6e788c', f'제외 {int(out.sum())}칸'),
                                     ('star', '#ffd21f', '기준점'), ('fill', '#2a3346', '범위 밖')])
        self._moran_band(p, r, int(used.sum()))
        if update_chart:
            self._moran_figure()

    def _moran_band(self, p, r, used=None):
        shape = '원(유클리드)' if p['shape'] == 'circle' else '정사각형(체비셰프)'
        mode = '누적 0<d≤r' if p['mode'] == 'cumulative' else f"구간 {max(r - p['width'], 0):g}<d≤{r:g}"
        scope = {'inside': '저장된 구역 전체', 'wide': '넓은 범위', 'blocks': '선택 블록 ' + ', '.join(self._block_name(b) for b in p['blocks'])}[p['scope']]
        if p['source']=='plates':shape='원(유클리드)'
        items = self._common_items() + [('값', QUANTITIES[p['temporal']['quantity']]+' ('+unit_label(p['temporal']['quantity'])+')'), ('집계 구간', str(p['temporal']['selected'])),
                                         ('범위', scope), ('이웃', f'{shape} · {mode}'),
                                         ('간격/최대', f"{p['step']:g} / {p['maximum']:g} m"),
                                         ('미리보기 반경', f'{r:g} m' + (f' · 이웃 {used}칸' if used is not None else ''))]
        if self.moran is not None:
            mp = self.moran['params']
            same = self._moran_params() == p
            cr = self.moran.get('crossing_m')
            items.append(('곡선', ('현재 조건과 같음' if same else '다른 조건으로 계산됨(그래프 제목 참조)')
                          + (f" · {crossing_label(mp['threshold'])} {cr:g} m" if cr else '')))
        self.band.set("Moran's I · 공간자기상관", self._state(), items)

    def _moran_live(self):
        if self.grid is None or self.fn != 'moran' or self.spacing is None:
            return
        if self.moran is None:return
        p = self._applied_moran()
        if p['source'] != 'insar':
            return
        r = self._current_radius(p); domain = self._moran_domain(p); values = self._moran_field(p).copy()
        self._live_gen += 1; gen = self._live_gen; spacing = self.spacing
        if not domain.any():
            return
        if getattr(self, '_live_running', False):
            # One preview job at a time; the latest request runs when it finishes.
            self._live_pending = True; return
        from satellite_studio_v4.core.jobs import background

        def work():
            return ld.moran_at(values, domain, spacing, r, shape=p['shape'], mode=p['mode'], step=p['step'], width=p['width'])

        def finish():
            self._live_running = False
            if getattr(self, '_live_pending', False):
                self._live_pending = False; self.live_timer.start()

        def done(res):
            finish()
            if gen != self._live_gen or self.fn != 'moran':
                return
            self._live = dict(res, params=p); self._moran_figure()

        def failed(error):
            finish(); self.set_status(f'미리보기 계산 실패 · {error}')
        self._live_running = True; self._live_pending = False
        self.chart_note.setText(f'반경 {r:g} m에서 Global Moran\'s I와 산점도를 계산 중…')
        background(work, done, failed)

    def _moran_figure(self):
        fig = self.figure; fig.clear(); p = self._applied_moran()
        ax = fig.add_subplot(2, 1, 1); r = self._current_radius(p)
        res = self.moran
        if res is not None:
            rows = res['rows']; key = 'radius_m' if res['params']['source'] == 'insar' else 'distance_m'
            d = [row[key] for row in rows]; I = [np.nan if row['I'] is None else row['I'] for row in rows]
            ax.plot(d, I, '-o', color=ACCENT, ms=3.5, picker=5)
            if res['params']['source'] == 'plates':
                for x, i, row in zip(d, I, rows):
                    if row.get('p') is not None:
                        ax.plot([x], [i], 'o', ms=7, mfc=SPLIT_EDGE if row['p'] < .05 else 'white', mec=SPLIT_EDGE)
            ax.axhline(res['params']['threshold'], color=MUTED, ls='--', lw=1)
            if res.get('crossing_m'):
                ax.axvline(res['crossing_m'], color=SPLIT_EDGE, lw=1.2)
                ax.annotate(f"{crossing_label(res['params']['threshold'])} {res['crossing_m']:g} m", (res['crossing_m'], res['params']['threshold']),
                            textcoords='offset points', xytext=(6, 8), color=SPLIT_EDGE, fontsize=9, **plt_font)
            ax.axvline(r, color='#ffb000', lw=2, alpha=.7)
            mp = res['params']
            ax.set_title(f"거리별 Moran's I · {'원' if mp['shape'] == 'circle' else '정사각형'} · "
                         f"{'누적' if mp['mode'] == 'cumulative' else '구간'} · 간격 {mp['step']:g} m", fontsize=10, **plt_font)
        else:
            ax.text(.5, .5, '"거리별 Moran 계산"을 누르면\n거리–I 곡선이 그려집니다.\n(곡선의 점을 누르면 그 반경으로 이동)',
                    ha='center', va='center', transform=ax.transAxes, **plt_font)
        ax.set_xlabel('거리 r (m)', **plt_font); ax.set_ylabel("Global Moran's I", **plt_font); ax.grid(alpha=.3)
        ax2 = fig.add_subplot(2, 1, 2)
        live = getattr(self, '_live', None)
        if p['source'] == 'insar' and live is not None and live.get('I') is not None and np.isfinite(live['I']) and live['params'] == p and abs(live['radius_m'] - r) < 1e-9:
            z = np.asarray(live.get('z', [])); lag = np.asarray(live.get('lag', []))
            part = np.asarray(live.get('participants', []), int)
            zz = z.ravel()[part] if z.size != part.size else z; ll = lag.ravel()[part] if lag.size != part.size else lag
            if zz.size > 6000:
                pick = np.random.default_rng(0).choice(zz.size, 6000, replace=False); zs, ls = zz[pick], ll[pick]
            else:
                zs, ls = zz, ll
            ax2.scatter(zs, ls, s=5, alpha=.35, color=ACCENT, edgecolors='none')
            lim = max(np.nanmax(np.abs(zs)) if zs.size else 1, np.nanmax(np.abs(ls)) if ls.size else 1)
            xs = np.array([-lim, lim]); ax2.plot(xs, live['I'] * xs, color=SPLIT_EDGE, lw=2)
            ax2.axhline(0, color='#9aa7bb', lw=.8); ax2.axvline(0, color='#9aa7bb', lw=.8)
            ax2.set_title(f"Moran 산점도 · r = {r:g} m\nGlobal I = {live['I']:.3f} · 참여 {live['n']} · 제외 {live['excluded']}",
                          fontsize=10, **plt_font)
            self.chart_note.setText('산점도 기울기 = Global Moran\'s I. 가로: 표준화 값 z, 세로: 이웃 평균(공간지연) Wz.')
        elif p['source'] == 'plates':
            self.chart_note.clear()
            ax2.text(.5, .5, '실측값 데이터 Moran은 계산 결과 곡선(위)과 p값(빨간 점 = p<0.05)으로 표시합니다.',
                     ha='center', va='center', transform=ax2.transAxes, wrap=True, **plt_font)
        elif live and not np.isfinite(live.get('I', np.nan)):
            self.chart_note.clear()
            ax2.text(.5, .5, '산점도 자료가 없습니다.', ha='center', va='center', transform=ax2.transAxes, **plt_font)
        else:
            ax2.text(.5, .5, f'반경 {r:g} m 산점도 계산 중…', ha='center', va='center', transform=ax2.transAxes, **plt_font)
        ax2.set_xlabel('표준화 값 z', **plt_font); ax2.set_ylabel('공간지연 Wz', **plt_font); ax2.grid(alpha=.3)
        self._draw_chart()

    def _chart_clicked(self, event):
        if self.fn != 'moran' or self.moran is None or event.inaxes is None or event.xdata is None:
            return
        if event.inaxes is not self.figure.axes[0]:
            return
        p = self._applied_moran()
        radii = self._plate_distances(p) if p['source'] == 'plates' else self._moran_radii(p)
        i = int(np.argmin(np.abs(np.asarray(radii) - event.xdata)))
        self.mo_radius.setValue(i)

    def _measured_rates(self,p):
        sectors=self.region['sectors'] if self.region is not None and p['scope']!='wide' else None
        cfg=p['temporal'];matches=[w for w in windows(self.grid.dates,cfg) if w[0]==cfg['selected']]
        if not matches:return []
        return plate_rates(self._settlement(),grid=self.grid,sectors=sectors,temporal=(cfg,matches[0]),
                           blocks=p['blocks'] if p['scope']=='blocks' else None)

    def _draw_moran_plates(self, m, p, r, *, update_chart=True):
        rates = (self.moran.get('plates') or {}).get('rates') if self.moran else None
        if rates is None:
            rates = self._measured_rates(p)
        items = [(q['lon'], q['lat'], 'tri', PLATE_COLOR, 13, f"{q['id']} · {q['rate']:.1f} {unit_label(p['temporal']['quantity'])}", q['id']) for q in rates]
        m.lonlat_markers('plates_moran', items)
        self.legend.symbols('실측값 데이터', [('tri', PLATE_COLOR, f'실측값 데이터 {len(rates)}개 (기록 2회 이상)')])
        self._moran_band(p, r)
        if update_chart:
            self._moran_figure()

    def set_format_measurements(self,state):
        self.format_measurements=state
        has_points=bool(state.get('data',{}).get('plates'))
        self.chk_plates.setChecked(has_points and state.get('visible',{}).get('plates',True))

    def _settlement(self):
        if hasattr(self,'format_measurements'):
            return self.format_measurements.get('data',{})
        if hasattr(self.w,'preparation'):
            return {}
        try:
            return self.w.v4_palette.settlement_state.get('data') or {}
        except Exception:
            return {}

    def run_moran(self):
        if self.grid is None or getattr(self,'_binding_time',False):
            return
        p = self._moran_params(); grid = self.grid
        if p['source'] == 'plates':
            rates = self._measured_rates(p)
            if len(rates) < 3:
                self.set_status('좌표와 2회 이상 기록이 있는 실측값 데이터가 3개 이상 필요합니다.'); return
            crs = grid.metric_crs()
            tr = Transformer.from_crs(4326, crs, always_xy=True)
            xy = np.array([tr.transform(q['lon'], q['lat']) for q in rates]); vals = np.array([q['rate'] for q in rates])
            blocks = np.array([q['block'] for q in rates]); dists = self._plate_distances(p)

            def work():
                return ld.plate_moran(xy, vals, blocks, dists, mode=p['mode'], width=p['width'] if p['mode'] == 'band' else None,
                                      permutations=p['permutations'], restricted=p['restricted'])

            def done(res):
                self.moran = dict(rows=res['rows'], crossing_m=next((row['distance_m'] for row in res['rows'] if row['I'] is not None and row['I'] < p['threshold']), None),
                                  params=p, seed=res['seed'], p_definition=res['p_definition'],
                                  plates=dict(rates=rates, ids=[q['id'] for q in rates], xy=xy, values=vals, blocks=[str(b) for b in blocks]))
                self._sync_radius(); self._live_gen+=1; self._live=None
                self.loaded_record = None; self.redraw()
                self._save_run('moran', f"실측값 데이터 Moran · {'누적' if p['mode'] == 'cumulative' else '구간'}",
                               dict(self.moran, grid=grid, region=self._region_snapshot()))
                self.set_status('실측값 데이터 Moran 계산 완료 · 실행으로 저장했습니다.')
                self._refresh_radius_sources()
            self._background('moran', work, done, f"실측값 데이터 Moran 계산 중… (순열 {p['permutations']}회)")
            return
        spacing=self.spacing
        sectors=self.region['sectors'] if self.region is not None else None
        velocity=self.velocity
        if spacing is None:
            self.set_status('분석 범위에 유효 셀이 없습니다.'); return

        def work():
            cfg=p['temporal']
            if cfg['unit']=='total' and cfg['quantity']=='ols' and cfg['minimum']==3 and cfg['start']==str(day(grid.dates[0])) and cfg['end']==str(day(grid.dates[-1])):
                field=velocity
            else:
                intervals=[w for w in windows(grid.dates,cfg) if w[0]==cfg['selected']]
                field=grid_features(grid,cfg,intervals)[0][0]
            domain=grid.valid_mask & np.isfinite(field)
            if p['scope']!='wide':
                if sectors is None:domain[:]=False
                elif p['scope']=='blocks':domain &= np.isin(sectors,p['blocks'])
                else:domain &= sectors>0
            if not domain.any():raise ValueError('분석 범위에 유효 셀이 없습니다.')
            return field,domain,ld.distance_moran(field, domain, spacing, shape=p['shape'], mode=p['mode'], step=p['step'],
                                     maximum=p['maximum'], width=p['width'], threshold=p['threshold'])

        def done(result):
            values,domain,res=result
            self._time_field_cache=((id(grid),tuple(p['temporal'].items())),values)
            self.moran = dict(rows=res['rows'], crossing_m=res['crossing_m'], params=p, values=values, domain=domain,
                              spacing=list(spacing[:2]), spacing_note=spacing[2])
            self._sync_radius();self._live_gen+=1;self._live=None
            if self.fn=='moran':self.live_timer.start()
            self.loaded_record = None; self.redraw()
            shape_title = '원' if p['shape'] == 'circle' else '정사각형'
            mode_title = '누적' if p['mode'] == 'cumulative' else '구간'
            title = f"Moran {shape_title} {mode_title} {p['step']:g}/{p['maximum']:g} m"
            if res['crossing_m']:
                title += f" · {crossing_label(p['threshold'])} {res['crossing_m']:g} m"
            self._save_run('moran', title, dict(self.moran, grid=grid, region=self._region_snapshot()))
            self.set_status('거리별 Moran 계산 완료 · ' + (f"{crossing_label(p['threshold'])} {res['crossing_m']:g} m" if res['crossing_m'] else '기준값 아래로 내려가지 않음'))
            self._refresh_radius_sources()
        self._background('moran', work, done, '거리별 Moran\'s I 계산 중…')

    # ---- Rank ----
    def _rank_preset(self):
        if self.periods['rank'].updating:
            return
        self.rk_direction.setCurrentIndex(0)
        self.rk_summary.setCurrentIndex(0)
        self.rk_view.setCurrentIndex(self.rk_view.findData('median'))

    def _choose_rank_boundary(self):
        from PySide6.QtWidgets import QInputDialog
        if self.rank is None:
            self.set_status('먼저 순위를 계산하거나 저장된 순위 결과를 여세요.')
            return
        store = self.w.v4_spatial_workflow.store
        records = [record for record in store.records() if record.get('kind') == RUN_KINDS['skater']]
        if not records:
            self.set_status('저장된 SKATER 실행이 없습니다.')
            return
        titles = [f"{i+1}. {record.get('title', '')} · {record.get('created', '')[:16]}" for i, record in enumerate(records)]
        title, ok = QInputDialog.getItem(self, 'SKATER 경계 선택', '저장된 실행', titles, 0, False)
        if not ok:
            return
        def apply(result):
            _, data = result
            grid = data['grid']
            if self.rank is not target:
                return
            if (grid.crs != self.grid.crs or tuple(grid.transform) != tuple(self.grid.transform)
                    or grid.shape != self.grid.shape or not np.array_equal(
                        data['region']['sectors'], target['region']['sectors'])):
                self.set_status('격자 좌표 또는 관리구역이 현재 순위 결과와 다릅니다.')
                return
            sk = self._skater_from_payload(data)
            target['overlay_labels'] = ld.compose_labels(sk['sweep'], sk['k'], sk['k_by_block'])
            target['overlay_source'] = title
            self.rk_overlay.setChecked(True)
            self.redraw()
        target = self.rank
        self._background('rank_boundary', lambda: store.load(records[titles.index(title)]['id']), apply,
                         '저장된 SKATER 경계를 여는 중…')

    def _rank_boundary(self):
        if self.rank is not None and self.rank.get('overlay_source'):
            return self.rank.get('overlay_labels')
        current = self._current_cluster_labels()
        if current is not None:
            return current
        return self.rank.get('overlay_labels') if self.rank is not None else None

    def _draw_rank(self):
        boundary = self._rank_boundary()
        self.rk_boundary_note.setText(('경계: ' + ((self.rank or {}).get('overlay_source') or 'SKATER 결과'))
                                     if boundary is not None else '현재 격자의 SKATER 결과가 필요합니다.')
        if self.rank is None:
            self._visible_maps(1); m = self.maps[0]; self._clear_layers([m])
            lo, hi = symmetric_range(self.velocity * 1000, self.grid.valid_mask)
            m.paint(colorize(self.velocity * 1000, self.grid.valid_mask, 'RdBu', lo, hi), (lo, hi)); self._draw_blocks([m])
            self.legend.continuous('RdBu', lo, hi, 'LOS 속도 (mm/년)')
            self.band.set('순위 변환', 'preview', self._common_items() + [('순위', '아직 계산 안 함 · 블록 구역이 필요합니다')])
            self._figure_message('"순위 연산"을 누르면 구간별 블록 내 순위와 요약 순위를 계산합니다.'); return
        rk = self.rank;q=rk['params'].get('temporal',{}).get('quantity','change'); years = list(rk['params']['years']); year = self.rk_year.currentData()
        t = years.index(year) if year in years else len(years) - 1
        view = self.rk_view.currentData(); sectors = self.region['sectors'] if self.region else rk['region']['sectors']
        mask = (np.asarray(sectors) > 0) & self.grid.valid_mask
        annual = np.asarray(rk['annual'])[t] * 1000; P = np.asarray(rk['P'])[t]; S = np.asarray(rk['S'])
        lo, hi = symmetric_range(annual, mask)
        summary_name='중앙값' if rk['params'].get('summary','median')=='median' else '평균'
        unit_name={'annual':'연도별','monthly':'월별'}.get(rk['params'].get('temporal',{}).get('unit','annual'),'구간별')
        summary_title=f'{unit_name} 순위 {summary_name}'
        with QSignalBlocker(self.rk_view):
            self.rk_view.setItemText(self.rk_view.findData('median'),summary_title)
        layers = {'raw': (colorize(annual, mask, 'RdBu_r', lo, hi), (lo, hi), f'{years[t]} · {QUANTITIES[q]} ({unit_label(q)}, 멀어짐 +)'),
                  'year': (colorize(P, mask, 'viridis', 0, 100), (0, 100), f'{years[t]} · 블록 내 순위 P'),
                  'median': (colorize(S, mask, 'viridis', 0, 100), (0, 100), f"{years[0]}–{years[-1]} {summary_title}")}
        keys = ['raw', 'year', 'median'] if view == 'compare' else [view]
        self._visible_maps(len(keys))
        labels = boundary if self.rk_overlay.isChecked() else None
        for m, key, title in zip(self.maps, keys, self.map_titles):
            self._clear_layers([m]); m.paint(*layers[key][:2]); title.setText(layers[key][2])
            self._draw_blocks([m])
            if labels is not None:
                m.label_edges('rank_outline', labels, '#171717', 3.6, 13.4)
                m.label_edges('clusters', labels, CLUSTER_EDGE, 1.5, 13.5)
            else:
                m.clear('clusters');m.clear('rank_outline')
        if view in ('year', 'median') or view == 'compare':
            self.legend.continuous('viridis', 0, 100, '순위 P·S (블록 내)', '상위 순위', '하위 순위')
        else:
            self.legend.continuous('RdBu_r', lo, hi, f'{QUANTITIES[q]} ({unit_label(q)})', f'{lo:.1f}', f'멀어짐 + {hi:.1f}')
        items = self._common_items() + [('구간', f'{years[t]}' if view != 'median' else f'{years[0]}–{years[-1]}'),
                                         ('보기', self.rk_view.currentText()), ('순위 방향', '작은 값이 1위' if rk['params'].get('direction')=='ascending' else '큰 값이 1위'),
                                         ('동순위', '평균순위'), ('부호', '위성에서 멀어지는 방향 +'),
                                         ('그룹 겹침', 'SKATER 경계' if labels is not None else '')]
        counts = rk.get('valid_counts')
        if counts is None:
            counts = np.isfinite(rk['P']).sum(axis=0)
        chosen_counts = counts[sectors > 0]
        if chosen_counts.size and chosen_counts.min() != len(years):
            items.append(('유효 구간 수', f'{chosen_counts.min()}–{chosen_counts.max()} / {len(years)}'))
        self.band.set('순위 변환', self._state(), items)
        self._rank_figure(labels, S, sectors)

    def _rank_figure(self, labels, S, sectors):
        fig = self.figure; fig.clear(); ax = fig.add_subplot(1, 1, 1)
        if labels is None:
            ax.text(.5, .5, '"SKATER 그룹 경계 겹쳐 보기"를 켜면\n블록별 그룹 내부/경계 쌍의\n요약 순위 차이를 비교합니다.',
                    ha='center', va='center', transform=ax.transAxes, **plt_font)
            self.chart_note.clear()
            ax.set_axis_off(); self._draw_chart(); return
        diff = ld.pair_rank_differences(S, labels, sectors)
        blocks = sorted(diff); x = np.arange(len(blocks))
        inner = [diff[b]['interior']['mean'] or 0 for b in blocks]; bound = [diff[b]['boundary']['mean'] or 0 for b in blocks]
        ax.bar(x - .2, inner, .4, color=ACCENT, label='그룹 내부 쌍')
        ax.bar(x + .2, bound, .4, color=SPLIT_EDGE, label='그룹 경계 쌍')
        ax.set_xticks(x); ax.set_xticklabels([self._block_name(b) for b in blocks], **plt_font)
        ax.set_ylabel('인접 쌍의 |ΔS| 평균 (순위 %p)', **plt_font)
        ax.set_title('블록별 rook 인접 쌍의 요약 순위 차이', fontsize=10, **plt_font)
        ax.legend(prop=plt_font); ax.grid(alpha=.3, axis='y')
        self._draw_chart()
        self.chart_note.setText('경계 쌍의 차이가 내부 쌍보다 크면 SKATER 경계가 순위 변화와 맞는다는 뜻입니다.')

    def _current_cluster_labels(self):
        if self.skater is None:
            return None
        labels, _ = self._labels_for(self.skater)
        return labels if labels.shape == self.grid.shape else None

    def run_rank(self):
        if self.grid is None or self.region is None:
            self.set_status('블록 구역이 필요합니다.'); return
        grid=self.grid;sectors=self.region['sectors'];cfg=self.periods['rank'].config();direction=self.rk_direction.currentData();summary=self.rk_summary.currentData()

        def work():
            annual,meta=grid_features(grid,cfg,away=True)
            P, S = ld.block_ranks(annual,sectors,ascending=direction=='ascending',summary=summary)
            return annual, meta, P, S

        def done(res):
            annual, meta, P, S = res
            params = dict(temporal=cfg,years=list(meta['years']), sign=meta.get('sign'), ties='average', direction=direction,
                          formula='P = r / N × 100', summary=summary)
            self.rank = dict(annual=annual, P=P, S=S, valid_counts=np.isfinite(P).sum(axis=0), params=params, region=self._region_snapshot())
            labels = self._current_cluster_labels()
            if labels is not None:
                self.rank['overlay_labels'] = labels.copy()
            self.loaded_record = None; self._fill_years(); self.redraw()
            self._save_run('rank', f"순위 {params['years'][0]}–{params['years'][-1]}", dict(self.rank, grid=grid))
            self.set_status('순위 계산 완료 · 실행으로 저장했습니다.')
        self._background('rank', work, done, '선택 구간의 분석값과 블록 내 순위 계산 중…')

    # ---- Coverage ----
    def _refresh_radius_sources(self):
        current = self.cv_rsource.currentData()
        self.cv_rsource.blockSignals(True); self.cv_rsource.clear(); self.cv_rsource.addItem('직접 입력', 'manual')
        try:
            records = [r for r in self.w.v4_spatial_workflow.store.records() if r.get('kind') == 'studio_moran']
        except Exception:
            records = []
        for r in records:
            self.cv_rsource.addItem(f"Moran 실행 · {r.get('title', '')}", r['id'])
        i = self.cv_rsource.findData(current); self.cv_rsource.setCurrentIndex(max(i, 0)); self.cv_rsource.blockSignals(False)

        if current != self.cv_rsource.currentData():
            self._reset_radius()
        self._update_cover_button()

    def _reset_radius(self):
        self._radius_ticket += 1
        self._radius_request = None
        if self._radius_input is not None or self.cv_rsource.currentData() != 'manual' or self._busy.get('radius'):
            self.cv_radii.clear()
        self._radius_input = None
        with QSignalBlocker(self.cv_rsource):
            self.cv_rsource.setCurrentIndex(0)
        self.cv_radii.setEnabled(True)
        self._update_cover_button()

    def _radius_values(self):
        values = sorted({float(v) for v in self.cv_radii.text().replace(';', ',').split(',') if v.strip()})
        if not values or any(not np.isfinite(v) or v <= 0 for v in values):
            raise ValueError('반경은 0보다 커야 합니다.')
        rid = self.cv_rsource.currentData()
        if rid != 'manual':
            source = self._radius_input
            if (not source or source['id'] != rid or source['ticket'] != self._radius_ticket
                    or values != [source['radius_m']] or source['store'] is not self.w.v4_spatial_workflow.store
                    or source['grid'] is not self.grid or source['region'] is not self.region):
                raise ValueError('Moran 반경을 다시 선택하세요.')
        return values

    def _update_cover_button(self, *_):
        enabled = self.skater is not None and not self._busy.get('radius') and not self._busy.get('cover')
        if enabled:
            try:
                self._radius_values()
            except ValueError:
                enabled = False
        self.cv_run.setEnabled(bool(enabled))

    def _cover_radius_source(self, *_):
        rid = self.cv_rsource.currentData()
        if rid in (None, 'manual'):
            self._reset_radius()
            return
        self._radius_ticket += 1
        self._radius_input = None
        self.cv_radii.clear()
        self.cv_radii.setEnabled(False)
        self.cv_run.setEnabled(False)
        self._radius_request = dict(id=rid, ticket=self._radius_ticket, store=self.w.v4_spatial_workflow.store,
                                    grid=self.grid, region=self.region)
        self._read_latest_radius()

    def _read_latest_radius(self):
        # Coalesce rapid A -> B -> C changes. A can finish, but only C applies.
        if self._busy.get('radius') or not self._radius_request:
            return
        from satellite_studio_v4.core.jobs import background
        request, self._radius_request = self._radius_request, None
        rid = request['id']
        self._busy['radius'] = True
        self.set_status('Moran 실행의 반경을 읽는 중…')

        def work():
            header, payload = request['store'].load(rid)
            if header.get('id') != rid or header.get('kind') != RUN_KINDS['moran']:
                raise ValueError('Moran 기록이 일치하지 않습니다.')
            cr = payload.get('crossing_m')
            if cr is None or not math.isfinite(float(cr)) or float(cr) <= 0:
                raise ValueError('기준 통과 거리가 없습니다.')
            grid, other = request['grid'], payload.get('grid')
            # A saved region can be a separate mask over the original source.
            # Compare actual grid values and the effective mask independently.
            if (grid is None or other is None or grid.crs != other.crs
                    or tuple(grid.transform) != tuple(other.transform) or tuple(grid.dates) != tuple(other.dates)
                    or grid.metric_crs() != other.metric_crs()
                    or not np.array_equal(grid.valid_mask, other.valid_mask)
                    or not np.array_equal(grid.values, other.values, equal_nan=True)):
                raise ValueError('Moran 격자가 일치하지 않습니다.')
            saved = (payload.get('region') or {}).get('sectors')
            current = (request['region'] or {}).get('sectors')
            params = payload.get('params') or {}
            if params.get('scope') != 'wide' and not np.array_equal(saved, current):
                raise ValueError('Moran 구역이 일치하지 않습니다.')
            return dict(radius_m=float(cr), title=str(header.get('title', '')), params=params,
                        grid_fingerprint=other.fingerprint())

        def finish(result=None, error=None):
            self._busy['radius'] = False
            try:
                if (self._radius_ticket != request['ticket'] or rid != self.cv_rsource.currentData()
                        or self.grid is not request['grid'] or self.region is not request['region']
                        or request['store'] is not self.w.v4_spatial_workflow.store):
                    return
                if error is not None:
                    self._reset_radius()
                    self.set_status(f'{error} 직접 입력하세요.')
                    return
                self._radius_input = dict(request, **result)
                cr = result['radius_m']
                self.cv_radii.setText(str(int(cr)) if cr.is_integer() else str(cr))
                self.set_status(f"반경 {cr:g} m ← {result['title']}")
            finally:
                self._read_latest_radius()
                self._update_cover_button()

        background(work, finish, lambda error: finish(error=error))

    def _cover_controls(self):
        cv = self.cover; self.cv_show.blockSignals(True); self.cv_show.clear()
        for lay in cv['layouts']:
            self.cv_show.addItem(f"{lay['radius_m']:g} m", lay['radius_m'])
        if len(cv['layouts']) > 1:
            self.cv_show.addItem('반경 비교 (나란히)', 'compare')
        self.cv_show.blockSignals(False)

    def _draw_cover(self):
        if self.cover is None:
            self._visible_maps(1); m = self.maps[0]; self._clear_layers([m])
            labels = self._current_cluster_labels()
            if labels is not None:
                m.paint(categorical(labels, 150)); m.label_edges('clusters', labels, CLUSTER_EDGE, 1.1, 12.5)
                self.legend.symbols('그룹', [('line', BLOCK_EDGE, '블록 경계')])
            else:
                lo, hi = symmetric_range(self.velocity * 1000, self.grid.valid_mask)
                m.paint(colorize(self.velocity * 1000, self.grid.valid_mask, 'RdBu', lo, hi), (lo, hi))
                self.legend.continuous('RdBu', lo, hi, 'LOS 속도 (mm/년)')
            self._draw_blocks([m])
            self.band.set('대표점 · 피복', 'preview', self._common_items() +
                          [('그룹', '현재 SKATER 결과 사용' if labels is not None else 'SKATER를 먼저 계산하세요')])
            self._figure_message('대표점과 반경별 보충점 수가 여기에 표시됩니다.'); return
        cv = self.cover; labels = np.asarray(cv['labels']); state = self.cv_state.currentData()
        choice = self.cv_show.currentData(); layouts = cv['layouts']
        shown = layouts if choice == 'compare' else [next((l for l in layouts if l['radius_m'] == choice), layouts[0])]
        self._visible_maps(len(shown))
        w = labels.shape[1]
        reps = [int(c) for c in cv['representatives']]
        for m, lay, title in zip(self.maps, shown, self.map_titles):
            self._clear_layers([m]); m.paint(categorical(labels, 140)); title.setText(f"반경 {lay['radius_m']:g} m")
            m.label_edges('clusters', labels, CLUSTER_EDGE, 1.0, 12.5); self._draw_blocks([m])
            m.markers('reps', [(c // w, c % w, 'dot', REP_COLOR, 11, f'대표점 · 셀 {c}') for c in reps], 19)
            covered = np.asarray(lay['initially_covered'] if state != 'full' else lay['covered'], bool)
            if state in ('uncovered', 'full'):
                pen = QPen(QColor(224, 70, 58, 220), .7); pen.setCosmetic(True)
                m.cells('uncovered', (labels > 0) & ~covered, QBrush(QColor(224, 70, 58, 170), Qt.BrushStyle.BDiagPattern), 11, pen)
            if state == 'full':
                m.markers('sup', [(c // w, c % w, 'cross', SUP_COLOR, 11, f"보충점 · 셀 {c}") for c in lay['supplementary']], 18.5)
        items_leg = [('dot', REP_COLOR, f'대표점 {len(reps)}개')]
        if state in ('uncovered', 'full'):
            items_leg.append(('hatch', SUP_COLOR, '미피복 셀'))
        if state == 'full':
            items_leg.append(('cross', SUP_COLOR, '보충점'))
        items_leg.append(('tri', PLATE_COLOR, '실측값 데이터(켜면)'))
        self.legend.symbols('배치', items_leg)
        lay = shown[0]
        cnt = ', '.join(f"{l['radius_m']:g} m {len(l['supplementary'])}개{'(최소 증명)' if l['minimum_proven'] else '(최소 미증명)'}" for l in shown)
        items = self._common_items() + [('그룹', f"{len(np.unique(labels[labels > 0]))}개 · {cv['params'].get('cluster', '')}"),
                                         ('대표 구간', str(cv['params']['year'])), ('대표점', f'{len(reps)}개'),
                                         ('보충점', cnt), ('상태', self.cv_state.currentText()),
                                         ('피복', f"{lay['covered_count'] if state == 'full' else lay['initially_covered_count']}/{lay['cells']} 셀"),
                                         ('규칙', '네 모서리 모두 같은 그룹 한 지점 반경 안')]
        if cv['params'].get('radius_source'):
            items.append(('반경 출처', cv['params']['radius_source']))
        self.band.set('대표점 · 피복', self._state(), items)
        self._cover_figure()

    def _cover_figure(self):
        cv = self.cover; fig = self.figure; fig.clear(); ax = fig.add_subplot(1, 1, 1)
        r = [l['radius_m'] for l in cv['layouts']]; n = [len(l['supplementary']) for l in cv['layouts']]
        reps = len(cv['representatives'])
        x = np.arange(len(r))
        ax.bar(x, [reps] * len(r), color=REP_COLOR, label='대표점')
        ax.bar(x, n, bottom=[reps] * len(r), color=SUP_COLOR, label='보충점')
        for i, l in enumerate(cv['layouts']):
            ax.text(i, reps + n[i], f"{n[i]}{'' if l['minimum_proven'] else '*'}", ha='center', va='bottom', fontsize=10, **plt_font)
        ax.set_xticks(x); ax.set_xticklabels([f'{v:g} m' for v in r])
        ax.set_ylabel('지점 수', **plt_font); ax.set_title('반경별 대표점 + 보충점', fontsize=10, **plt_font)
        ax.legend(prop=plt_font); ax.grid(alpha=.3, axis='y')
        self._draw_chart()
        proven = all(l['minimum_proven'] for l in cv['layouts'])
        self.chart_note.setText(('모든 반경에서 그룹별 최적(최소)이 증명되었습니다.' if proven else
                                 '* 표시: 시간 제한 안에 최소가 증명되지 않은 반경(최소라고 부르지 않습니다).'))

    def run_cover(self):
        labels, overrides = self._labels_for(self.skater) if self.skater else (None, {})
        if self.grid is None or labels is None or labels.shape != self.grid.shape:
            self.set_status('SKATER 결과(그룹)가 필요합니다. SKATER를 먼저 계산하거나 저장된 실행을 여세요.'); return
        if self._busy.get('radius') or self._busy.get('cover'):
            self.set_status('이전 계산이 끝난 뒤 다시 시도하세요.')
            return
        try:
            radii = self._radius_values()
        except ValueError as exc:
            self.set_status(str(exc))
            return
        from copy import deepcopy
        source = self._radius_input or {}
        region_snapshot = deepcopy(self._region_snapshot())
        cluster_params = deepcopy(self.skater['params'])
        source_details = dict(radius_source_id=source.get('id', 'manual'),
                              radius_source_title=source.get('title', ''),
                              radius_source=(f"Moran 실행 · {source['title']}" if source else self.cv_rsource.currentText()),
                              radius_source_params=deepcopy(source.get('params')),
                              radius_source_grid=source.get('grid_fingerprint'),
                              grid_fingerprint=self.design_grid_fingerprint(),
                              region_record=region_snapshot.get('record'),
                              cluster_params=cluster_params, k=self.sk_k.value(),
                              k_by_block=overrides)
        year = self.cv_year.currentData(); grid = self.grid; limit = self.cv_limit.value()
        cfg=self.periods['cover'].config();target=self.cv_target.currentData()
        periods=[v for v in windows(grid.dates,cfg) if v[0]==year]
        if not periods:self.set_status('계산할 구간을 선택하세요.');return
        k_text = f"k={self.sk_k.value()}" + (' (블록별 k 포함)' if overrides else '')

        def work():
            vals,meta=grid_features(grid,cfg,periods,away=True)
            reps=ld.representatives(labels,vals[0],target=target)
            layouts = []
            for r in radii:
                res = ld.coverage_layout(grid, labels, reps, r, time_limit_s=limit)
                groups = [{k: v for k, v in g.items() if isinstance(v, (int, float, str, bool, type(None)))} for g in res['groups']]
                layouts.append(dict(res, groups=groups))
            return reps, layouts

        def done(result):
            reps, layouts = result
            params = dict(temporal=cfg,target=target,year=year, radii=radii, cluster=k_text, rule='four corners within one same-group radius',
                          representative=f'closest to group {target} of selected quantity; ties → smaller cell index',
                          time_limit_s=limit, **source_details)
            self.cover = dict(labels=labels, representatives=[int(r['cell']) for r in reps.values()],
                              rep_detail=[dict(group=int(g), **r) for g, r in reps.items()], layouts=layouts, params=params)
            self.loaded_record = None; self._cover_controls(); self.redraw()
            self._save_run('cover', f"대표점·피복 {year} · " + ', '.join(f'{r:g}' for r in radii) + ' m',
                           dict(self.cover, grid=grid, region=region_snapshot))
            self.set_status('대표점 · 피복 계산 완료 · ' + ', '.join(f"{l['radius_m']:g} m 보충 {len(l['supplementary'])}개" for l in layouts))
        self._background('cover', work, done, '대표점 선택과 피복 배치 계산 중… (그룹별 MILP)')

    # ---- generic ----
    def _figure_message(self, text):
        fig = self.figure; fig.clear(); ax = fig.add_subplot(1, 1, 1); ax.set_axis_off()
        ax.text(.5, .5, text, ha='center', va='center', transform=ax.transAxes, wrap=True, **plt_font)
        self._draw_chart(); self.chart_note.setText('')

    def _cell_clicked(self, row, col):
        if self.grid is None:
            return
        idx = row * self.grid.shape[1] + col
        if self.fn == 'moran':
            self.moran_ref = idx
            # Changing the reference cell only changes the neighbourhood overlay.
            self._draw_moran(update_chart=False)
        elif self.fn == 'skater' and self.skater is not None:
            labels, _ = self._labels_for(self.skater)
            g = int(labels[row, col])
            if g > 0:
                self.selected_group = g
                self.sk_group.setText(f'{self._block_name(g // 1000)} · 그룹 {g % 1000} · {int((labels == g).sum())}셀 선택')
                self.redraw()


def connect(studio, w):
    """Bind the studio to the project's SpatialWorkflow (loading, regions, saving)."""
    flow = w.v4_spatial_workflow
    for button in (studio.load_current,studio.empty_load,studio.load_file,studio.empty_file):
        button.hide()
    studio.edit_regions.setText('구역팔레트 열기')
    w.v4_palette.applied.connect(lambda payload: studio.accept_regions(payload))
    studio.refresh_region_sets()
    return studio
