"""Native Qt slippy map with OSM tiles and source-raster outlines."""
import math
import os
from pathlib import Path
from PySide6.QtCore import Qt, QPointF, QRectF, QTimer, QUrl, Signal, QStandardPaths
from PySide6.QtGui import QPen, QColor, QPolygonF, QPixmap, QPainter
from PySide6.QtWidgets import (QDialog,QVBoxLayout,QHBoxLayout,QLabel,QPushButton,QGraphicsView,QGraphicsScene,QDialogButtonBox,QButtonGroup)
from PySide6.QtNetwork import QNetworkAccessManager,QNetworkRequest,QNetworkDiskCache,QNetworkReply
from rasterio.warp import transform, transform_bounds
from .area import plan_area

M=20037508.342789244


def map_point(x,y): return QPointF((x+M)/(2*M)*256,(M-y)/(2*M)*256)


def outline(bounds,crs):
    l,b,r,t=bounds
    points=[]
    for start,end in [((l,t),(r,t)),((r,t),(r,b)),((r,b),(l,b)),((l,b),(l,t))]:
        for i in range(17):
            q=i/16;points.append((start[0]+(end[0]-start[0])*q,start[1]+(end[1]-start[1])*q))
    xs,ys=transform(crs,'EPSG:3857',[p[0] for p in points],[p[1] for p in points])
    if not all(math.isfinite(v) for v in [*xs,*ys]) or any(abs(y)>M for y in ys):
        raise ValueError('This dataset is outside the supported Web Mercator map extent.')
    if max(xs)-min(xs)>M: raise ValueError('Antimeridian-spanning datasets are not supported by this area map.')
    return QPolygonF([map_point(x,y) for x,y in zip(xs,ys)])


def pen(color,width=1.5):
    p=QPen(QColor(color));p.setWidthF(width);p.setCosmetic(True);return p


class AreaMap(QGraphicsView):
    area_drawn=Signal(object)
    map_status=Signal(str)
    def __init__(self,parent=None,tiles=True):
        super().__init__(parent)
        self.setScene(QGraphicsScene(self));self.scene().setSceneRect(0,0,256,256)
        self.setBackgroundBrush(QColor('#e8edf2'))
        self.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setDragMode(QGraphicsView.DragMode.NoDrag)
        self.selecting=True;self.origin=None;self.draft=None;self.tile_items={};self.pending={};self.failed=set()
        self.tiles_enabled=tiles;self.closed=False
        self.manager=QNetworkAccessManager(self)
        cache=QNetworkDiskCache(self)
        cache.setCacheDirectory(str(Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.CacheLocation))/'map-tiles'))
        cache.setMaximumCacheSize(150*1024*1024);self.manager.setCache(cache)
        self.timer=QTimer(self);self.timer.setSingleShot(True);self.timer.timeout.connect(self.refresh_tiles)
        self.horizontalScrollBar().valueChanged.connect(self.schedule)
        self.verticalScrollBar().valueChanged.connect(self.schedule)
        self.tile_template=os.environ.get('SATELLITE_STUDIO_TILE_URL','https://tile.openstreetmap.org/{z}/{x}/{y}.png')

    def schedule(self,*args):
        if not self.closed:self.timer.start(180)

    def set_selecting(self,enabled):
        self.selecting=enabled
        self.setDragMode(QGraphicsView.DragMode.NoDrag if enabled else QGraphicsView.DragMode.ScrollHandDrag)
        self.setCursor(Qt.CursorShape.CrossCursor if enabled else Qt.CursorShape.OpenHandCursor)

    def wheelEvent(self,event):
        factor=1.3 if event.angleDelta().y()>0 else 1/1.3
        scale=self.transform().m11()*factor
        if 1<=scale<=2**19:self.scale(factor,factor)
        self.schedule();event.accept()

    def resizeEvent(self,event):
        super().resizeEvent(event);self.schedule()

    def mousePressEvent(self,event):
        if self.selecting and event.button()==Qt.MouseButton.LeftButton:
            self.origin=self.mapToScene(event.position().toPoint())
            if self.draft:self.scene().removeItem(self.draft)
            self.draft=self.scene().addRect(QRectF(self.origin,self.origin),pen('#f59e0b',2));self.draft.setZValue(30)
            event.accept();return
        super().mousePressEvent(event)

    def mouseMoveEvent(self,event):
        if self.origin is not None:
            self.draft.setRect(QRectF(self.origin,self.mapToScene(event.position().toPoint())).normalized());event.accept();return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self,event):
        if self.origin is not None:
            rect=QRectF(self.origin,self.mapToScene(event.position().toPoint())).normalized()
            self.origin=None
            if self.draft:self.scene().removeItem(self.draft);self.draft=None
            self.area_drawn.emit(rect);event.accept();return
        super().mouseReleaseEvent(event)

    def refresh_tiles(self):
        if not self.tiles_enabled or self.closed:return
        z=max(0,min(19,int(math.ceil(math.log2(max(1,self.transform().m11()*self.devicePixelRatioF()))))))
        rect=self.mapToScene(self.viewport().rect()).boundingRect().intersected(QRectF(0,0,256,256))
        while True:
            size=256/(2**z)
            needed={(z,x,y) for x in range(max(0,int(rect.left()/size)),min(2**z-1,int(rect.right()/size))+1)
                    for y in range(max(0,int(rect.top()/size)),min(2**z-1,int(rect.bottom()/size))+1)}
            if len(needed)<=120 or z==0:break
            z-=1
        self.needed=needed
        for key,item in list(self.tile_items.items()):
            if key not in needed:self.scene().removeItem(item);del self.tile_items[key]
        for key,reply in list(self.pending.items()):
            if key not in needed:reply.abort()
        for key in sorted(needed):
            if key in self.tile_items or key in self.pending or key in self.failed:continue
            z,x,y=key
            request=QNetworkRequest(QUrl(self.tile_template.format(z=z,x=x,y=y)))
            request.setRawHeader(b'User-Agent',b'SatelliteStudio/0.1 AOIMap (native desktop)')
            request.setTransferTimeout(15000)
            request.setAttribute(QNetworkRequest.Attribute.CacheLoadControlAttribute,QNetworkRequest.CacheLoadControl.PreferCache)
            reply=self.manager.get(request);self.pending[key]=reply
            reply.finished.connect(lambda k=key,r=reply:self.received(k,r))
        if self.pending:self.map_status.emit('Loading OpenStreetMap…')

    def received(self,key,reply):
        self.pending.pop(key,None)
        if self.closed:reply.deleteLater();return
        if key not in getattr(self,'needed',set()):reply.deleteLater();return
        if reply.error()==QNetworkReply.NetworkError.NoError:
            pixmap=QPixmap()
            if pixmap.loadFromData(bytes(reply.readAll())):
                z,x,y=key;size=256/(2**z)
                item=self.scene().addPixmap(pixmap);item.setTransformationMode(Qt.TransformationMode.SmoothTransformation);item.setScale(size/pixmap.width());item.setPos(x*size,y*size);item.setZValue(-10)
                self.tile_items[key]=item
                self.map_status.emit('OpenStreetMap loaded')
        elif reply.error()!=QNetworkReply.NetworkError.OperationCanceledError:
            self.failed.add(key);self.map_status.emit('Map tiles unavailable. Check internet; raster outlines remain usable.')
        if not self.pending and self.failed.intersection(getattr(self,'needed',set())):
            self.map_status.emit('Some map tiles unavailable. Check internet; raster outlines remain usable.')
        reply.deleteLater()

    def shutdown(self):
        self.closed=True;self.timer.stop()
        for reply in list(self.pending.values()):reply.abort()


class AreaDialog(QDialog):
    def __init__(self,report,selection=None,parent=None,tiles=True):
        super().__init__(parent)
        self.setWindowTitle('Select Analysis Area');self.resize(1220,850)
        self.report=report;self.selection=None;self.selected_item=None
        self.crs=report['grid']['reference']['crs']
        layout=QVBoxLayout(self)
        title=QLabel('Blue: each interferogram raster extent · Green: common coverage · Orange: selected source-pixel area')
        title.setWordWrap(True);layout.addWidget(title)
        controls=QHBoxLayout()
        draw=QPushButton('Draw Area');pan=QPushButton('Pan Map');fit=QPushButton('Fit All');common=QPushButton('Use Common Area')
        modes=QButtonGroup(self);modes.setExclusive(True)
        for button in (draw,pan):button.setCheckable(True);modes.addButton(button)
        draw.setChecked(True)
        for button in (draw,pan,fit,common):controls.addWidget(button)
        layout.addLayout(controls)
        self.map=AreaMap(self,tiles);layout.addWidget(self.map,1)
        self.extents=[]
        pair_paths=set(report['pairs'])
        for raster in report['rasters']:
            if raster['path'] not in pair_paths:continue
            polygon=outline(raster['bounds'],raster['crs']);self.extents.append(polygon.boundingRect())
            item=self.map.scene().addPolygon(polygon,pen('#2563eb',1.3));item.setZValue(10)
            item.setToolTip(Path(raster['path']).name)
        common_item=self.map.scene().addPolygon(outline(report['grid']['common_bounds'],self.crs),pen('#10a34a',3));common_item.setZValue(15)
        self.info=QLabel('Drag to draw an area. Scroll to zoom. Use Pan Map to move the map. Raster extents include NoData margins.')
        self.info.setWordWrap(True);layout.addWidget(self.info)
        self.map_info=QLabel('Map requires internet; no source raster data is uploaded.');layout.addWidget(self.map_info)
        self.map.map_status.connect(self.map_info.setText)
        attribution=QLabel('Map: © <a href="https://www.openstreetmap.org/copyright">OpenStreetMap contributors</a> · <a href="https://www.openstreetmap.org/fixthemap">Report a map issue</a>')
        attribution.setOpenExternalLinks(True);layout.addWidget(attribution)
        buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Save|QDialogButtonBox.StandardButton.Cancel)
        self.save=buttons.button(QDialogButtonBox.StandardButton.Save);self.save.setText('Save Area — Recheck Required');self.save.setEnabled(False)
        buttons.accepted.connect(self.accept);buttons.rejected.connect(self.reject);layout.addWidget(buttons)
        draw.clicked.connect(lambda:self.map.set_selecting(True));pan.clicked.connect(lambda:self.map.set_selecting(False))
        fit.clicked.connect(self.fit_all);common.clicked.connect(lambda:self.set_bounds(report['grid']['common_bounds']))
        self.map.area_drawn.connect(self.drawn);self.map.set_selecting(True)
        self.finished.connect(lambda _:self.map.shutdown())
        if selection and selection.get('crs')==self.crs:self.set_bounds(selection['bounds'])
        QTimer.singleShot(0,self.fit_all)

    def fit_all(self):
        if not self.extents:return
        rect=QRectF(self.extents[0])
        for other in self.extents[1:]:rect=rect.united(other)
        dx=rect.width()*.08;dy=rect.height()*.08
        self.map.fitInView(rect.adjusted(-dx,-dy,dx,dy),Qt.AspectRatioMode.KeepAspectRatio);self.map.schedule()

    def drawn(self,rect):
        left=rect.left()/256*(2*M)-M;right=rect.right()/256*(2*M)-M
        top=M-rect.top()/256*(2*M);bottom=M-rect.bottom()/256*(2*M)
        try:self.set_bounds(transform_bounds('EPSG:3857',self.crs,left,bottom,right,top,densify_pts=21))
        except Exception as exc:self.invalid(str(exc))

    def invalid(self,message):
        self.selection=None;self.save.setEnabled(False);self.info.setText(message)
        if self.selected_item:self.map.scene().removeItem(self.selected_item);self.selected_item=None

    def set_bounds(self,bounds):
        try:
            area=plan_area(self.report,bounds)
            polygon=outline(area['bounds'],area['crs'])
            if self.selected_item:self.map.scene().removeItem(self.selected_item)
            self.selected_item=self.map.scene().addPolygon(polygon,pen('#f59e0b',3));self.selected_item.setZValue(25)
            self.selection=area;self.save.setEnabled(True)
            self.info.setText(f"Selected: {area['width']:,} × {area['height']:,} source pixels. Orange outline is the exact saved crop after conversion to the source grid. Save, then run Check Data.")
        except Exception as exc:self.invalid(str(exc))
