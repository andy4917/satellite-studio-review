"""Small vector-drawn camera icons, independent of font glyph availability."""
from PySide6.QtCore import Qt, QPointF
from PySide6.QtGui import QIcon, QPixmap, QPainter, QPen, QColor, QPolygonF


def camera_icon(name):
    pixmap=QPixmap(48,48);pixmap.fill(Qt.GlobalColor.transparent)
    painter=QPainter(pixmap);painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.scale(2,2);painter.setPen(QPen(QColor('#244a78'),1.7))
    if name=='rotate':
        painter.drawArc(4,4,16,16,35*16,285*16)
        painter.drawPolyline(QPolygonF([QPointF(15,3),QPointF(20,5),QPointF(19,10)]))
    elif name=='move':
        painter.drawLine(3,12,21,12);painter.drawLine(12,3,12,21)
        for points in [[(6,9),(3,12),(6,15)],[(18,9),(21,12),(18,15)],[(9,6),(12,3),(15,6)],[(9,18),(12,21),(15,18)]]:
            painter.drawPolyline(QPolygonF([QPointF(*p) for p in points]))
    elif name=='scale':
        painter.drawEllipse(3,3,13,13);painter.drawLine(15,15,21,21)
        painter.drawLine(6,9,13,9);painter.drawLine(9,6,9,13)
    elif name=='pick':
        painter.drawEllipse(6,6,12,12)
        for line in [(12,2,12,8),(12,16,12,22),(2,12,8,12),(16,12,22,12)]:painter.drawLine(*line)
    elif name=='fit':
        for points in [[(3,9),(3,3),(9,3)],[(15,3),(21,3),(21,9)],[(3,15),(3,21),(9,21)],[(15,21),(21,21),(21,15)]]:
            painter.drawPolyline(QPolygonF([QPointF(*p) for p in points]))
    elif name=='reset':
        painter.drawPolyline(QPolygonF([QPointF(3,11),QPointF(12,3),QPointF(21,11)]))
        painter.drawPolyline(QPolygonF([QPointF(6,10),QPointF(6,21),QPointF(18,21),QPointF(18,10)]))
    else:
        painter.drawEllipse(3,3,18,18);painter.drawLine(12,10,12,17);painter.drawPoint(12,7)
    painter.end();pixmap.setDevicePixelRatio(2)
    return QIcon(pixmap)
