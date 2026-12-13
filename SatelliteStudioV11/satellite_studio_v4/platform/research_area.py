"""Draw a WGS84 catalog search geometry on a Studio basemap."""
from affine import Affine
from pyproj import CRS, Transformer
from shapely import wkt
from PySide6.QtCore import Qt, QPointF, QRectF, Signal
from PySide6.QtGui import QColor, QPolygonF
from PySide6.QtWidgets import (QButtonGroup, QWidget, QGraphicsItem, QGraphicsView, QHBoxLayout,
                               QLabel, QPushButton, QSizePolicy, QVBoxLayout)

from satellite_studio_v4.app.map_canvas import ProviderGeoRasterCanvas
from satellite_studio_v4.app.map_controls import ProviderControls
from satellite_studio_v4.core.area_dialog import M, pen
from .asf_provider import area_wkt


class SearchAreaMap(ProviderGeoRasterCanvas):
    area_drawn = Signal(object)

    def __init__(self, parent=None, *, tiles=True):
        super().__init__(parent)
        # This canvas navigates projected coordinates without a raster layer.
        self.geo = (Affine.identity(), CRS.from_epsg(3857))
        self.to_lonlat = Transformer.from_crs(3857, 4326, always_xy=True)
        self.setSceneRect(-M, -M, 2*M, 2*M)
        self.basemap = tiles
        self.anchor = None
        self.draft = None
        self.set_selecting(True)

    def set_selecting(self, selecting):
        self.selecting = selecting
        self.setDragMode(QGraphicsView.NoDrag if selecting else QGraphicsView.ScrollHandDrag)
        self.setCursor(Qt.CrossCursor if selecting else Qt.OpenHandCursor)

    def mousePressEvent(self, event):
        if self.selecting and event.button() == Qt.LeftButton:
            self.anchor = self.mapToScene(event.position().toPoint())
            self.draft = self.scene().addRect(QRectF(self.anchor, self.anchor), pen('#ed911b', 2))
            self.draft.setZValue(30)
            event.accept()
        else:
            QGraphicsView.mousePressEvent(self, event)

    def mouseMoveEvent(self, event):
        if self.anchor is not None:
            self.draft.setRect(QRectF(self.anchor, self.mapToScene(event.position().toPoint())).normalized())
            event.accept()
        else:
            QGraphicsView.mouseMoveEvent(self, event)

    def mouseReleaseEvent(self, event):
        if self.anchor is not None and event.button() == Qt.LeftButton:
            extent = QRectF(self.anchor, self.mapToScene(event.position().toPoint())).normalized()
            self.anchor = None
            self.scene().removeItem(self.draft)
            self.draft = None
            event.accept()
            self.area_drawn.emit(extent)
        else:
            QGraphicsView.mouseReleaseEvent(self, event)
            self.schedule()

    def pause(self, reset=False):
        self.basemap = False
        if self.draft is not None:
            self.scene().removeItem(self.draft)
            self.draft = None
        self.anchor = None
        if reset:
            self._drop_tiles()
            return
        self.timer.stop()
        self.generation += 1
        self.queue = []
        self.wanted = set()
        replies = list(self.pending.values())
        self.pending.clear()
        for reply in replies:
            reply.abort()
        self.failed.clear()


class ResearchAreaView(QWidget):
    area_selected = Signal(str)

    def __init__(self, current_text, parent=None):
        super().__init__(parent)
        from .native_research import ui_text
        self._text = ui_text
        self._overlays = []
        self._current_text = None
        self._to_map = Transformer.from_crs(4326, 3857, always_xy=True)
        self._to_wgs84 = Transformer.from_crs(3857, 4326, always_xy=True)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        controls = QHBoxLayout()
        self.map = SearchAreaMap(self)
        self.providers = ProviderControls(self.map, self)
        combo = self.providers.combo
        blocked = combo.blockSignals(True)
        for index in reversed(range(combo.count())):
            if combo.itemData(index) not in ('osm', 'vworld'):
                combo.removeItem(index)
        combo.blockSignals(blocked)
        self.providers.sync('osm')
        controls.addWidget(self.providers, 1)
        self.fit = QPushButton(ui_text('Fit area', '입력 영역으로'))
        controls.addWidget(self.fit)
        layout.addLayout(controls)
        controls = QHBoxLayout()
        self.modes = QButtonGroup(self)
        self.modes.setExclusive(True)
        for mode, english, korean in [('pan', 'Pan', '지도 이동'), ('area', 'Draw area', '영역 드래그'),
                                      ('point', 'Select point', '지점 클릭')]:
            button = QPushButton(ui_text(english, korean))
            button.setObjectName('asfMap_' + mode)
            button.setProperty('mode', mode)
            button.setCheckable(True)
            self.modes.addButton(button)
            controls.addWidget(button)
            if mode == 'area':
                button.setChecked(True)
        controls.addStretch()
        layout.addLayout(controls)
        layout.addWidget(self.map, 1)
        self.instruction = ui_text('Select an area or point, then press Search ASF.',
                                   '영역을 드래그하거나 지점을 선택한 뒤 검색을 누르세요.')
        self.hint = QLabel(self.instruction)
        self.hint.setWordWrap(True)
        layout.addWidget(self.hint)
        footer = QHBoxLayout()
        self.tile_status = QLabel()
        footer.addWidget(self.tile_status, 1)
        attribution = QLabel(self.map.attribution())
        attribution.setOpenExternalLinks(True)
        self.tile_status.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        attribution.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        footer.addWidget(attribution)
        def show_attribution(message):
            attribution.setText(message.split('</a>')[0] + '</a>')
            attribution.setToolTip(message)
        self.map.attribution_changed.connect(show_attribution)
        layout.addLayout(footer)
        self.map.area_drawn.connect(self.selected_area)
        self.map.map_status.connect(self._tile_status)
        self.modes.buttonClicked.connect(lambda button: self.map.set_selecting(button.property('mode') != 'pan'))
        self.fit.clicked.connect(self.fit_area)
        self._initial_extent = None
        self.set_area(current_text)

    def _tile_status(self, message):
        # The common result canvas calls the orange outline the result raster.
        # On this page the outline shows the user's search geometry.
        self.tile_status.setText(message.split(' · 주황선:')[0])
        self.tile_status.setToolTip(self.tile_status.text())

    def set_area(self, text):
        if self._current_text == text:
            return
        self._current_text = text
        for item in self._overlays:
            self.map.scene().removeItem(item)
        self._overlays.clear()
        self._initial_extent = None
        self.hint.setText(self.instruction)
        if text.strip():
            try:
                self._draw_current(wkt.loads(area_wkt(text)))
            except Exception as exc:
                self.hint.setText(self._text('Check the search area. ', '검색 영역을 확인하세요. ') + str(exc))
        self.fit.setEnabled(self._initial_extent is not None)

    def _scene_point(self, longitude, latitude):
        x, y = self._to_map.transform(longitude, latitude)
        return QPointF(x, -y)

    def _lonlat(self, point):
        return self._to_wgs84.transform(point.x(), -point.y())

    def _draw_current(self, geometry):
        west, south, east, north = geometry.bounds
        if south < -85.05112878 or north > 85.05112878:
            self.hint.setText(self._text('The current area extends beyond the Web Mercator map.',
                                         '현재 입력 영역 일부가 배경지도의 표시 위도 범위를 벗어납니다.'))
            return
        upper = self._scene_point(west, north)
        if geometry.geom_type == 'Point':
            symbol = self.map.scene().addEllipse(-4, -4, 8, 8, pen('#ffffff'), QColor('#dc6a12'))
            symbol.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIgnoresTransformations)
            symbol.setPos(upper)
            symbol.setZValue(12)
            self._overlays.append(symbol)
            self._initial_extent = QRectF(upper.x()-3000, upper.y()-3000, 6000, 6000)
        else:
            polygons = geometry.geoms if geometry.geom_type == 'MultiPolygon' else (geometry,)
            for polygon in polygons:
                ring = QPolygonF([self._scene_point(xy[0], xy[1]) for xy in polygon.exterior.coords])
                border = self.map.scene().addPolygon(ring, pen('#eb7a15', 2))
                border.setZValue(12)
                self._overlays.append(border)
            self._initial_extent = QRectF(upper, self._scene_point(east, south)).normalized()

    def fit_area(self):
        rect = self._initial_extent
        if rect is None:
            rect = QRectF(self._scene_point(124, 39), self._scene_point(132, 33)).normalized()
        pad_x = max(rect.width()*.15, 1e-5)
        pad_y = max(rect.height()*.15, 1e-5)
        self.map.fitInView(rect.adjusted(-pad_x, -pad_y, pad_x, pad_y), Qt.KeepAspectRatio)
        max_scale = (2**19)*256 / (2*M)
        if self.map.transform().m11() > max_scale:
            factor = max_scale / self.map.transform().m11()
            self.map.scale(factor, factor)
            self.map.centerOn(rect.center())
        self.map.schedule()

    def selected_area(self, rect):
        rect = rect.normalized()
        top, bottom = rect.topLeft(), rect.bottomRight()
        if not (self.map.sceneRect().contains(top) and self.map.sceneRect().contains(bottom)):
            self.hint.setText(self._text('Select inside the map.', '지도 안에서 선택하세요.'))
            return
        pixels = self.map.mapFromScene(rect).boundingRect()
        mode = self.modes.checkedButton().property('mode')
        if mode == 'area':
            if pixels.width() < 4 or pixels.height() < 4:
                self.hint.setText(self._text('Drag a rectangle, or choose Select point.', '사각형을 드래그하거나 지점 클릭을 선택하세요.'))
                return
            west, north = self._lonlat(top)
            east, south = self._lonlat(bottom)
            coords = (west, south, east, north)
        elif mode == 'point' and max(pixels.width(), pixels.height()) <= 5:
            coords = self._lonlat(rect.center())
        else:
            return
        try:
            selection = area_wkt(','.join(map(str, coords)))
        except ValueError as exc:
            self.hint.setText(str(exc))
            return
        self.area_selected.emit(selection)
