"""Display native cell colours on the same projected corners as their outlines.

An overview bitmap is useful below cell resolution. It must not become the
geometry of a cell when zooming in: its fixed Mercator pixels have stair-step
edges. Cache native colour paths for small grids / the visible part of large
grids, without changing the scientific array or resampling its values.
"""
import math
import numpy as np
from PySide6.QtCore import Qt, QPointF, QRectF
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPolygonF
from PySide6.QtWidgets import QGraphicsPixmapItem, QGraphicsItem, QWidget
from pyproj import Transformer


class ProjectedCellImage(QGraphicsPixmapItem):
    def __init__(self, pixmap, rgba, source_transform, source_crs, target_transform):
        super().__init__(pixmap)
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemUsesExtendedStyleOption)
        # The view enables a device cache only while the complete image fits
        # its pixel budget. A deeply zoomed item must never allocate a huge
        # full-extent pixmap before paint() can cull invisible source cells.
        self.rgba = rgba
        self.source_transform = source_transform
        self.target_transform = target_transform
        self.inverse_projection = Transformer.from_crs(3857, source_crs, always_xy=True)
        height, width = rgba.shape[:2]
        rows, cols = np.indices((height+1, width+1), dtype=float)
        a = source_transform
        x, y = Transformer.from_crs(source_crs, 3857, always_xy=True).transform(
            a.a*cols+a.b*rows+a.c, a.d*cols+a.e*rows+a.f)
        inverse = ~target_transform
        self.corners = np.stack((inverse.a*x+inverse.b*y+inverse.c,
                                 inverse.d*x+inverse.e*y+inverse.f), axis=-1)
        if not np.isfinite(self.corners).all():
            raise ValueError('Invalid projected cell corners')
        self.cached_extent = None
        self.paths = []
        self.path_builds = 0

    def _visible_extent(self, rect):
        height, width = self.rgba.shape[:2]
        if height*width <= 120000:
            return (0, 0, height, width)
        points = np.array([(p.x(), p.y()) for p in
                           (rect.topLeft(), rect.topRight(), rect.bottomRight(), rect.bottomLeft())])
        a = self.target_transform
        x, y = self.inverse_projection.transform(a.a*points[:,0]+a.c, a.e*points[:,1]+a.f)
        inv = ~self.source_transform
        cols = inv.a*x+inv.b*y+inv.c; rows = inv.d*x+inv.e*y+inv.f
        return (max(0, math.floor(min(rows))-2), max(0, math.floor(min(cols))-2),
                min(height, math.ceil(max(rows))+2), min(width, math.ceil(max(cols))+2))

    def _build_paths(self, extent):
        r0,c0,r1,c1 = extent
        # A little native-cell margin reuses paths during ordinary pans.
        height,width = self.rgba.shape[:2]
        extent = (max(0,r0-8),max(0,c0-8),min(height,r1+8),min(width,c1+8))
        r0,c0,r1,c1 = extent
        rgba = self.rgba[r0:r1,c0:c1]
        packed = np.ascontiguousarray(rgba).view(np.uint32).reshape(rgba.shape[:2])
        paths = []
        for code in np.unique(packed[rgba[:,:,3]>0]):
            rows,cols = np.nonzero(packed==code)
            path = QPainterPath(); path.setFillRule(Qt.FillRule.WindingFill)
            color = QColor(*map(int,rgba[rows[0],cols[0]]))
            for row,col in zip(rows+r0,cols+c0):
                corners = self.corners[(row,row,row+1,row+1),(col,col+1,col+1,col)]
                path.addPolygon(QPolygonF([QPointF(float(x),float(y)) for x,y in corners]))
                path.closeSubpath()
            paths.append((color,path))
        self.paths = paths; self.cached_extent = extent; self.path_builds += 1

    def paint(self, painter, option, widget=None):
        height,width = self.rgba.shape[:2]
        # Large previews retain a bounded overview until cells are resolvable.
        if height*width > 120000:
            row,col = height//2,width//2
            cell = self.corners[row:row+2,col:col+2]
            spacing = min(np.linalg.norm(cell[0,1]-cell[0,0]), np.linalg.norm(cell[1,0]-cell[0,0]))
            scale = math.sqrt(abs(painter.worldTransform().determinant()))
            if spacing*scale < 3:
                return super().paint(painter,option,widget)
        inverse,ok = painter.deviceTransform().inverted()
        exposed = option.exposedRect
        if ok:
            device = painter.device()
            ratio = device.devicePixelRatioF() if isinstance(device, QWidget) else 1.
            device_rect = QRectF(0, 0, device.width()*ratio, device.height()*ratio)
            exposed = exposed.intersected(inverse.mapRect(device_rect))
        if painter.hasClipping():exposed=exposed.intersected(painter.clipBoundingRect())
        extent = self._visible_extent(exposed)
        if extent[2]<=extent[0] or extent[3]<=extent[1]:return
        old = self.cached_extent
        if old is None or not (old[0]<=extent[0] and old[1]<=extent[1] and old[2]>=extent[2] and old[3]>=extent[3]):
            self._build_paths(extent)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        painter.setPen(Qt.PenStyle.NoPen)
        for color,path in self.paths:
            painter.setBrush(color); painter.drawPath(path)
        painter.restore()
