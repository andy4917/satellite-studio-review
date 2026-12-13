"""Cache drawn footprints; preserve every distinct source extent and AOI math."""
from contextlib import contextmanager
from PySide6.QtCore import QTimer, QVariantAnimation, QEasingCurve
from PySide6.QtGui import QPainterPath, QPainter
from PySide6.QtWidgets import QGraphicsItem, QGraphicsView
from satellite_studio_v4.core import area_dialog as original

class SmoothAreaMap(original.AreaMap):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.setViewportUpdateMode(QGraphicsView.ViewportUpdateMode.BoundingRectViewportUpdate)
        self.zoom_motion = QVariantAnimation(self)
        self.zoom_motion.setDuration(140)
        self.zoom_motion.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.zoom_motion.valueChanged.connect(self.zoom_frame)
        self.zoom_target = None

    def zoom_frame(self, value):
        factor = float(value)/self.transform().m11()
        self.scale(factor, factor)
        self.schedule()

    def fitInView(self,*args):
        self.zoom_motion.stop();self.zoom_target=None
        super().fitInView(*args)

    def wheelEvent(self, event):
        if not event.angleDelta().y():
            return super().wheelEvent(event)
        target = (self.zoom_target or self.transform().m11()) * (1.3 ** (event.angleDelta().y()/120))
        target = max(1.,min(2**19,target))
        self.zoom_motion.stop()
        self.zoom_motion.setStartValue(self.transform().m11())
        self.zoom_motion.setEndValue(target)
        self.zoom_target = target
        self.zoom_motion.start()
        event.accept()

    def mousePressEvent(self, event):
        self.zoom_motion.stop(); self.zoom_target = None
        self.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, False)
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        super().mouseReleaseEvent(event)
        self.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        self.schedule()

    def shutdown(self):
        self.zoom_motion.stop()
        super().shutdown()

class SmoothAreaDialog(original.AreaDialog):
    def __init__(self, *args, **kwargs):
        # The legacy constructor's only factory substitution is scoped to construction.
        factory = original.AreaMap
        original.AreaMap = SmoothAreaMap
        try:
            super().__init__(*args, **kwargs)
        finally:
            original.AreaMap = factory
        scene = self.map.scene()
        items = [item for item in scene.items() if item.zValue()==10 and hasattr(item,'polygon')]
        combined = QPainterPath(); unique = set()
        for item in items:
            polygon = item.polygon()
            key = tuple((point.x(),point.y()) for point in polygon)
            if key not in unique:
                combined.addPolygon(polygon);unique.add(key)
            scene.removeItem(item)
        self.footprint_count = len(items)
        self.unique_footprints = len(unique)
        if unique:
            item = scene.addPath(combined, original.pen('#2563eb',1.3))
            item.setZValue(10)
            item.setCacheMode(QGraphicsItem.CacheMode.DeviceCoordinateCache)
            item.setToolTip(f'{len(items)} input footprints, {len(unique)} distinct outlines. Identical outlines overlap exactly.')
            self.outline_item = item
