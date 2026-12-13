"""Shared native-coordinate OSM canvas for region painting and plate planning."""
from __future__ import annotations
import math
import numpy as np
from affine import Affine
from matplotlib import colormaps
from pyproj import Transformer, Geod
from PySide6.QtCore import Qt, Signal, QPointF, QTimer
from PySide6.QtGui import QColor, QPen, QPainterPath, QPolygonF, QFont
from PySide6.QtWidgets import QGraphicsItem, QGraphicsSimpleTextItem, QGraphicsView
from shiboken6 import isValid
from .map_canvas import ProviderGeoRasterCanvas
from .region_model import brush_cells


# Solid categorical colours: adjacent IDs alternate hue and brightness instead
# of the near-identical light/dark pairs in tab20. Green is reserved for the
# editable boundary wherever possible. These affect display only.
LABEL_COLORS = ('#2584ee', '#ff961f', '#bd58db', '#ffe34a', '#12bfd0',
                '#f04f55', '#6572e9', '#ed62b4', '#b4ce36', '#864324',
                '#4cb0fa', '#dfad1f', '#924bda', '#f6b3c6', '#007e96',
                '#ee7442', '#5560a6', '#d34393', '#c9dd82', '#a38461')


def label_color(index):
    """Stable, opaque display colour for a positive categorical label."""
    return QColor(LABEL_COLORS[(int(index)-1) % len(LABEL_COLORS)])


def stroke_segment(start, end):
    """Cells crossed between cell centres, including both sides of a corner.

    The enclosure detector follows eight-connected free cells. A one-cell
    diagonal stroke therefore needs explicit side cells at corner crossings;
    otherwise an apparently closed painted curve leaks through every corner.
    """
    row, col = start; end_row, end_col = end
    rows, cols = abs(end_row-row), abs(end_col-col)
    dr = 1 if end_row > row else -1; dc = 1 if end_col > col else -1
    ir = ic = 0; cells = [(row, col)]
    while ir < rows or ic < cols:
        decision = (1+2*ic)*rows - (1+2*ir)*cols
        if decision == 0:
            cells.extend(((row, col+dc), (row+dr, col)))
            row += dr; col += dc; ir += 1; ic += 1
        elif decision < 0:
            col += dc; ic += 1
        else:
            row += dr; ir += 1
        cells.append((row, col))
    return cells


class SpatialCanvas(ProviderGeoRasterCanvas):
    cell_clicked = Signal(int, int)
    painted = Signal(object, bool, int)  # atomic stroke centres, erase, brush size
    overlay_warning = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.plate_grid = None; self.mode = 'pan'; self.brush_size = 1; self.language = 'ko'
        self._overlays = []; self._preview_item = None; self._stroke = None
        self._layer_items = {}; self._layer_state = {}; self._station_items = {}
        self._stroke_cells = set(); self._stroke_path = QPainterPath()
        self._stroke_brush_size = self.brush_size
        self._station_projection = None
        self._measured_state = {}
        self.insar_visible = True
        self._corners = None; self.valid_cells = None
        self._pending_fit_labels=None
        self._shift_pan_position = None; self._pointer_position = None
        self._left_pointer_down = False
        self.point.connect(self._clicked)

    def set_language(self, code):
        self.language = 'en' if code == 'en' else 'ko'

    def _clear_overlays(self):
        for item in self._overlays:
            if isValid(item) and item.scene() is self.scene(): self.scene().removeItem(item)
        self._overlays = []
        self._layer_items = {}; self._layer_state = {}; self._station_items = {}
        if self._preview_item is not None and isValid(self._preview_item):
            if self._preview_item.scene() is self.scene(): self.scene().removeItem(self._preview_item)
        self._preview_item = None

    def _remove_items(self, items):
        removed = set(items)
        for item in items:
            if isValid(item) and item.scene() is self.scene(): self.scene().removeItem(item)
        self._overlays = [item for item in self._overlays if item not in removed]

    def _replace_layer(self, key, draw):
        """Replace only this display layer, keeping other scene items intact."""
        self._remove_items(self._layer_items.pop(key, []))
        start = len(self._overlays)
        draw()
        self._layer_items[key] = self._overlays[start:]

    def _array_layer(self, key, values, draw):
        # A content snapshot also detects in-place edits. Array identity alone
        # is unsafe because palette boundaries are edited in place.
        previous = self._layer_state.get(key)
        if previous is None or not np.array_equal(previous, values):
            self._replace_layer(key, draw)
            self._layer_state[key] = values.copy()

    def clear_data(self):
        if hasattr(self, '_overlays'): self._clear_overlays()
        self.plate_grid = None; self._stroke = None; self._corners = None; self.valid_cells = None
        self._station_projection = None
        self._end_shift_pan()
        super().clear_data()

    def set_plate_grid(self, grid, reset=True):
        self._clear_overlays(); self._stroke = None
        self._station_projection = None
        self._end_shift_pan()
        self.plate_grid = grid
        self.valid_cells = grid.valid_mask & np.any(np.isfinite(grid.values), axis=0)
        values = grid.values[-1]
        finite = values[self.valid_cells]
        lo, hi = np.percentile(finite, [2, 98]) if finite.size else (0., 1.)
        if hi <= lo: hi = lo + max(abs(lo)*.01, 1e-9)
        rgba = colormaps['viridis'](np.clip(np.nan_to_num((values-lo)/(hi-lo)), 0, 1), bytes=True)
        rgba[~self.valid_cells | ~np.isfinite(values), 3] = 0
        self.color_limits = (None, None)
        result = self.set_data(dict(values=values, transform=Affine(*grid.transform), crs=grid.crs,
                                   stride=1, row_offset=0, col_offset=0,
                                   rendered_rgba=np.ascontiguousarray(rgba), color_range=(float(lo), float(hi))), reset=reset)
        rows, cols = np.indices((grid.shape[0]+1, grid.shape[1]+1))
        a, b, c, d, e, f = grid.transform
        x, y = self.to_merc.transform(a*cols+b*rows+c, d*cols+e*rows+f)
        if not np.all(np.isfinite(x)) or not np.all(np.isfinite(y)): raise ValueError('Invalid projected map coordinates')
        self._corners = np.stack((x, -y), axis=-1)
        # Keep the optional native tile grid visible above solid class fills.
        if self.grid is not None: self.grid.setZValue(8.6)
        self.set_insar_visible(self.insar_visible)
        self.show_measured_plates(self._measured_state)
        return result

    def set_insar_visible(self, visible):
        """Hide only the source colour image, keeping independent map overlays."""
        self.insar_visible = bool(visible)
        if self.item is not None: self.item.setVisible(self.insar_visible)

    def show_measured_plates(self, state):
        """Measured coordinates are independent of SKATER station centres.

        A geodesic circle uses ground metres, not distorted Mercator metres.
        Neither grid values, boundaries nor placement stations are modified.
        """
        from copy import deepcopy
        self._measured_state = deepcopy(state or {})
        if self.plate_grid is None: return
        state = self._measured_state
        visible = state.get('visible', {})
        radii = state.get('radii', {})
        plates = state.get('data', {}).get('plates', [])
        transform = Transformer.from_crs(4326, 3857, always_xy=True)
        geod = Geod(ellps='WGS84')
        def draw():
            for plate in plates:
                try:
                    lon, lat = float(plate['lon']), float(plate['lat'])
                except (KeyError, TypeError, ValueError):
                    continue  # Measurements without a coordinate stay in input.
                x, y = transform.transform(lon, lat)
                if not np.isfinite([x, y]).all() or abs(lat) > 85.05112878: continue
                radius = float(radii.get(plate['id'], 30.0))
                if not math.isfinite(radius) or radius < 0: continue
                color = QColor('#ff6fba')
                tooltip = f"{plate['id']} · {plate.get('name', '')}\n{lon:.6f}, {lat:.6f}\n{radius:g} m\n{plate.get('note', '')}"
                if visible.get('radii', True) and radius > 0:
                    azimuth = np.linspace(0, 360, 97)
                    cx, cy, _ = geod.fwd(np.full(97, lon), np.full(97, lat), azimuth, np.full(97, radius))
                    px, py = transform.transform(cx, cy)
                    if np.isfinite(px).all() and np.isfinite(py).all():
                        path = QPainterPath()
                        path.addPolygon(QPolygonF([QPointF(float(a), float(-b)) for a, b in zip(px, py)])); path.closeSubpath()
                        pen = QPen(color, 1.4); pen.setCosmetic(True)
                        item = self._add_path(path, QColor(255, 111, 186, 25), 15, pen)
                        item.setToolTip(tooltip)
                if visible.get('plates', True):
                    marker = self.scene().addEllipse(-5, -5, 10, 10, QPen(QColor('#202030'), 1), color)
                    marker.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIgnoresTransformations)
                    marker.setPos(QPointF(float(x), float(-y))); marker.setZValue(16); marker.setToolTip(tooltip)
                    self._overlays.append(marker)
                    label = self._add_text(plate['id'], QPointF(float(x), float(-y)), color, 17)
                    label.setToolTip(tooltip)
        self._replace_layer('measured_plates', draw)

    def _path(self, cells):
        path = QPainterPath(); path.setFillRule(Qt.FillRule.WindingFill)
        for row, col in cells:
            points = self._corners[(row, row, row+1, row+1), (col, col+1, col+1, col)]
            path.addPolygon(QPolygonF([QPointF(float(x), float(y)) for x, y in points]))
            path.closeSubpath()
        return path

    def _add_path(self, path, color, z, pen=None):
        item = self.scene().addPath(path, pen or QPen(Qt.PenStyle.NoPen), color)
        item.setZValue(z); self._overlays.append(item); return item

    def _label_contours(self, labels):
        """Only categorical borders, not a heavy outline around every cell."""
        padded = np.pad(labels, 1)
        horizontal = padded[:-1, 1:-1] != padded[1:, 1:-1]
        vertical = padded[1:-1, :-1] != padded[1:-1, 1:]
        path = QPainterPath()
        for row, col in np.argwhere(horizontal):
            a, b = self._corners[row, col], self._corners[row, col+1]
            path.moveTo(QPointF(*a)); path.lineTo(QPointF(*b))
        for row, col in np.argwhere(vertical):
            a, b = self._corners[row, col], self._corners[row+1, col]
            path.moveTo(QPointF(*a)); path.lineTo(QPointF(*b))
        return path

    def show_layers(self, labels=None, boundary=None, names=None, stations=None, *, sector_labels=None):
        """Display copies of overlays; grid_index is native row * width + col.

        names map label IDs by default; pass sector_labels=grid.sector_ids when
        SKATER group colors and original sector names have different IDs.
        Metric circles are built in grid.metric_crs(), then projected for display.
        """
        if self.plate_grid is None: return
        grid = self.plate_grid; shape = grid.shape
        labels = np.zeros(shape, np.int64) if labels is None else np.asarray(labels)
        boundary = np.zeros(shape, bool) if boundary is None else np.asarray(boundary, bool)
        sectors = labels if sector_labels is None else np.asarray(sector_labels)
        if labels.shape != shape or boundary.shape != shape or sectors.shape != shape: raise ValueError('Overlay shape must match native grid')
        # Coverage belongs to the caller's current plan, not to the class
        # overlay. Hide a previous plan until show_coverage explicitly restores
        # it; retaining its path avoids reconstructing unchanged hatching.
        for item in self._layer_items.get('coverage', []): item.setVisible(False)
        visible_labels = np.where(self.valid_cells & ~boundary & (labels > 0), labels, 0)
        def draw_labels():
            for index in (int(i) for i in np.unique(visible_labels) if i > 0):
                self._add_path(self._path(np.argwhere(visible_labels == index)), label_color(index), 8.5)
            if np.any(visible_labels > 0):
                pen = QPen(QColor('#203049'), 1.7); pen.setCosmetic(True)
                self._add_path(self._label_contours(visible_labels), QColor(0, 0, 0, 0), 8.8, pen)
        self._array_layer('labels', visible_labels, draw_labels)
        self._array_layer('boundary', boundary, lambda: self._add_path(
            self._path(np.argwhere(boundary)), QColor(35, 208, 93, 255), 9) if np.any(boundary) else None)
        names = dict(names or {})
        named_sectors = np.where(self.valid_cells & ~boundary, sectors, 0)
        previous = self._layer_state.get('names')
        if previous is None or previous[0] != names or not np.array_equal(previous[1], named_sectors):
            def draw_names():
                for index, name in names.items():
                    cells = np.argwhere(named_sectors == int(index))
                    if not len(cells): continue
                    centre = cells.mean(axis=0); row, col = cells[np.argmin(np.sum((cells-centre)**2, axis=1))]
                    text = str(index) if str(name) == str(index) else f'{index} · {name}'
                    self._add_text(text, self.source_point(int(row), int(col)), QColor('#f3fff7'), 12)
            self._replace_layer('names', draw_names)
            self._layer_state['names'] = (names, named_sectors.copy())
        self.station_errors = []
        retained = {}; occurrences = {}
        for station in stations or []:
            # Display fields only: changes to coverage statistics cannot move a
            # plate, whereas a radius, position, source or tooltip change can.
            signature = tuple(repr(station.get(key)) for key in ('grid_index', 'radius_m', 'source', 'name'))
            ordinal = occurrences.get(signature, 0); occurrences[signature] = ordinal + 1
            key = signature, ordinal
            if key in self._station_items:
                retained[key] = self._station_items[key]; continue
            start = len(self._overlays)
            try:
                self._add_station(station)
                retained[key] = self._overlays[start:]
            except (ValueError, TypeError, KeyError) as exc:
                self._remove_items(self._overlays[start:]); self.station_errors.append(str(exc))
        for key, items in self._station_items.items():
            if key not in retained: self._remove_items(items)
        self._station_items = retained
        # Reusing most plates while replacing one must preserve the original
        # input-order stacking of overlapping translucent circles and markers.
        previous_at_z = {}
        for items in retained.values():
            for item in items:
                previous = previous_at_z.get(item.zValue())
                if previous is not None: previous.stackBefore(item)
                previous_at_z[item.zValue()] = item
        if self.station_errors:
            self.overlay_warning.emit(('일부 실측값 데이터 반경 표시 실패: ' if self.language == 'ko' else 'Some plate radius overlays could not be drawn: ') + self.station_errors[0])

    def _add_text(self, text, point, color, z):
        item = QGraphicsSimpleTextItem(text)
        item.setFont(QFont('Arial', 10, QFont.Weight.Bold))
        pen = QPen(QColor('#172431'), .8); pen.setCosmetic(True); item.setPen(pen)
        item.setBrush(color); item.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIgnoresTransformations)
        item.setPos(point); item.setZValue(z)
        self.scene().addItem(item)
        self._overlays.append(item); return item

    def _add_station(self, station):
        grid = self.plate_grid; index = int(station['grid_index'])
        if index < 0 or index >= int(np.prod(grid.shape)): raise ValueError('grid_index outside raster')
        row, col = divmod(index, grid.shape[1])
        if not self.valid_cells[row, col]: raise ValueError('Station is outside valid source cells')
        radius = float(station.get('radius_m', 0))
        if not math.isfinite(radius) or radius < 0: raise ValueError('radius_m must be finite and nonnegative')
        color = QColor('#ffbc62' if station.get('source') == 'manual' else '#77dcff')
        if radius:
            if self._station_projection is None:
                metric = grid.metric_crs()
                self._station_projection = (Transformer.from_crs(grid.crs, metric, always_xy=True),
                    Transformer.from_crs(metric, 3857, always_xy=True))
            source_to_metric, transformer = self._station_projection
            native = grid.centres([index], projected=False)[0]
            centre = source_to_metric.transform(*native)
            angles = np.linspace(0, 2*math.pi, 97)
            x, y = transformer.transform(centre[0]+radius*np.cos(angles), centre[1]+radius*np.sin(angles))
            if not np.all(np.isfinite(x)) or not np.all(np.isfinite(y)): raise ValueError('Invalid metric circle projection')
            path = QPainterPath(); path.addPolygon(QPolygonF([QPointF(float(a), float(-b)) for a, b in zip(x, y)])); path.closeSubpath()
            pen = QPen(color, 1.6); pen.setCosmetic(True)
            self._add_path(path, QColor(color.red(), color.green(), color.blue(), 25), 13, pen)
        point = self.source_point(row, col)
        marker = self.scene().addEllipse(-4, -4, 8, 8, QPen(QColor('#172431'), 1), color)
        marker.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIgnoresTransformations); marker.setPos(point); marker.setZValue(14)
        self._overlays.append(marker)
        marker.setToolTip(f"{station.get('name', index)} · {radius:g} m · [{row}, {col}]")

    def fit_labels(self, labels):
        # A measured-plate result may intentionally have no painted regions.
        # Do not cancel the raster's deferred fit for that valid empty mask.
        if not np.any(np.asarray(labels)>0):
            self._pending_fit_labels=None;self.fit();return
        self.fit_pending=False
        if not self.isVisible():self._pending_fit_labels=np.asarray(labels).copy();return
        self._pending_fit_labels=None
        cells=np.argwhere(np.asarray(labels)>0)
        if not len(cells):return
        r0,c0=cells.min(axis=0);r1,c1=cells.max(axis=0)
        from PySide6.QtCore import QRectF
        rect=QRectF(self.source_point(int(r0)-2,int(c0)-2),self.source_point(int(r1)+2,int(c1)+2)).normalized()
        self.fitInView(rect,Qt.AspectRatioMode.KeepAspectRatio);self.schedule()

    def showEvent(self,event):
        pending=self._pending_fit_labels
        if pending is not None:self.fit_pending=False
        super().showEvent(event)
        if pending is not None:QTimer.singleShot(0,lambda:self.fit_labels(pending))

    def show_coverage(self, covered, support):
        """Mark uncovered valid targets without changing group or data arrays."""
        covered=np.asarray(covered,bool);support=np.asarray(support,bool)
        if covered.shape!=self.plate_grid.shape or support.shape!=covered.shape:raise ValueError('Coverage shape differs.')
        uncovered = support & ~covered
        def draw():
            cells = np.argwhere(uncovered)
            if len(cells):
                from PySide6.QtGui import QBrush
                brush=QBrush(QColor(255,95,65,160),Qt.BrushStyle.BDiagPattern)
                pen=QPen(QColor(255,110,75,210),.7);pen.setCosmetic(True)
                self._add_path(self._path(cells),brush,10,pen)
        self._array_layer('coverage', uncovered, draw)
        for item in self._layer_items.get('coverage', []): item.setVisible(True)

    def set_mode(self, mode):
        if mode not in ('pan', 'inspect', 'paint', 'erase'): raise ValueError('Unknown map mode')
        self._discard_stroke(); self.mode = mode
        if self._shift_pan_position is not None: return
        self._apply_mode_cursor()

    def _apply_mode_cursor(self):
        mode = self.mode
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag if mode == 'pan' else QGraphicsView.DragMode.NoDrag)
        self.setCursor(Qt.CursorShape.OpenHandCursor if mode == 'pan' else Qt.CursorShape.CrossCursor)

    def set_brush_size(self, size):
        if not 1 <= int(size) <= 31: raise ValueError('Brush size must be 1–31 cells')
        self.brush_size = int(size)

    def _clicked(self, row, col):
        if self._shift_pan_position is None and self.plate_grid is not None and self.mode in ('pan', 'inspect') and 0 <= row < self.plate_grid.shape[0] and 0 <= col < self.plate_grid.shape[1]:
            self.cell_clicked.emit(row, col)

    def paint_stroke(self, cells, erase=False, brush_size=None):
        """Programmatic atomic stroke, same signal contract as a pointer drag."""
        self.painted.emit(list(cells), bool(erase), self.brush_size if brush_size is None else int(brush_size))

    def _extend_stroke(self, row, col):
        if self._stroke is None: return
        # Keep off-grid pointer coordinates bounded before rasterizing a drag.
        row = max(-1, min(int(row), self.plate_grid.shape[0]))
        col = max(-1, min(int(col), self.plate_grid.shape[1]))
        if self._stroke:
            segment = stroke_segment(self._stroke[-1], (row, col))[1:]
            self._stroke.extend(segment)
        else:
            segment = [(row, col)]; self._stroke.append((row, col))
            self._stroke_cells = set(); self._stroke_path = QPainterPath()
            self._stroke_path.setFillRule(Qt.FillRule.WindingFill)
            self._stroke_brush_size = self.brush_size
        if self._stroke_brush_size != self.brush_size:
            # A programmatic/keyboard brush change during a drag applies to
            # the whole committed stroke, so rebuild this exceptional preview.
            segment = self._stroke
            self._stroke_cells = set(); self._stroke_path = QPainterPath()
            self._stroke_path.setFillRule(Qt.FillRule.WindingFill)
            self._stroke_brush_size = self.brush_size
        cells = set(brush_cells(segment, self.plate_grid.shape, self.brush_size)) - self._stroke_cells
        if not cells: return
        self._stroke_cells.update(cells)
        self._stroke_path.addPath(self._path(sorted(cells)))
        if self._preview_item is None:
            self._preview_item = self.scene().addPath(QPainterPath(), QPen(Qt.PenStyle.NoPen), QColor(255, 184, 105, 190) if self.mode == 'erase' else QColor(54, 255, 112, 210))
            self._preview_item.setZValue(18)
        self._preview_item.setPath(self._stroke_path)

    def _discard_stroke(self):
        self._stroke = None
        self._stroke_cells = set(); self._stroke_path = QPainterPath()
        if self._preview_item is not None and isValid(self._preview_item):
            if self._preview_item.scene() is self.scene(): self.scene().removeItem(self._preview_item)
        self._preview_item = None

    def _finish_stroke(self):
        cells = self._stroke
        self._discard_stroke()
        if cells: self.paint_stroke(cells, self.mode == 'erase')

    def _begin_shift_pan(self, position):
        # Commit only the already drawn segment. Latch navigation until release
        # even if Shift is released early, avoiding a connecting paint streak.
        self._finish_stroke()
        self._shift_pan_position = position.toPoint()
        self.press = None
        self.setDragMode(QGraphicsView.DragMode.NoDrag)
        self.setCursor(Qt.CursorShape.ClosedHandCursor)

    def _move_shift_pan(self, position):
        point = position.toPoint(); delta = point-self._shift_pan_position
        self._shift_pan_position = point
        self.horizontalScrollBar().setValue(self.horizontalScrollBar().value()-delta.x())
        self.verticalScrollBar().setValue(self.verticalScrollBar().value()-delta.y())
        self.schedule()

    def _end_shift_pan(self):
        self._shift_pan_position = None; self._pointer_position = None
        self._left_pointer_down = False; self.press = None
        if hasattr(self, 'mode'): self._apply_mode_cursor()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Shift and self._left_pointer_down and self._shift_pan_position is None and self._pointer_position is not None:
            self._begin_shift_pan(self._pointer_position)
            event.accept(); return
        super().keyPressEvent(event)

    def keyReleaseEvent(self, event):
        if event.key() == Qt.Key.Key_Shift and self._shift_pan_position is not None:
            event.accept(); return
        super().keyReleaseEvent(event)

    def focusOutEvent(self, event):
        self._finish_stroke(); self._end_shift_pan()
        super().focusOutEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._left_pointer_down = True; self._pointer_position = event.position()
            if event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
                self._begin_shift_pan(event.position()); event.accept(); return
        if self.plate_grid is not None and self.mode in ('paint', 'erase') and event.button() == Qt.MouseButton.LeftButton:
            self._stroke = []; self._extend_stroke(*self.source_cell(self.mapToScene(event.position().toPoint())))
            event.accept(); return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._shift_pan_position is None and self._left_pointer_down and event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
            self._begin_shift_pan(self._pointer_position or event.position())
        self._pointer_position = event.position()
        if self._shift_pan_position is not None:
            self._move_shift_pan(event.position()); event.accept(); return
        if self._stroke is not None:
            self._extend_stroke(*self.source_cell(self.mapToScene(event.position().toPoint())))
            event.accept(); return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._left_pointer_down = False
            if self._shift_pan_position is not None:
                self._move_shift_pan(event.position()); self._end_shift_pan()
                event.accept(); return
        if self._stroke is not None and event.button() == Qt.MouseButton.LeftButton:
            self._extend_stroke(*self.source_cell(self.mapToScene(event.position().toPoint())))
            self._finish_stroke()
            event.accept(); return
        super().mouseReleaseEvent(event)
