"""Display-only Web Mercator basemap. Source arrays and pixel queries stay native."""
import math
from pathlib import Path
import numpy as np
from affine import Affine
from pyproj import Transformer, CRS
from PySide6.QtCore import Qt,QTimer,QUrl,QRectF,QPointF,QStandardPaths,Signal
from PySide6.QtGui import QImage,QPixmap,QTransform,QPen,QColor,QPainterPath
from PySide6.QtNetwork import QNetworkAccessManager,QNetworkRequest,QNetworkDiskCache,QNetworkReply
from .maps import RasterCanvas

M=20037508.342789244

def georeference(payload):
    layer=payload.get('layer')
    transform=layer.transform if layer is not None else payload.get('transform')
    crs=layer.epsg if layer is not None else payload.get('crs')
    if transform is None or not crs:return None
    crs=CRS.from_user_input(crs)
    return transform,crs

def preview_transform(payload,transform):
    step=payload['stride']
    # Keep decimated samples at their original cell centres.
    return transform*Affine.translation(payload['col_offset']+.5-step/2,
        payload['row_offset']+.5-step/2)*Affine.scale(step)

def project_rgba(rgba,payload,transform,crs):
    from rasterio.warp import calculate_default_transform,reproject,Resampling
    from rasterio.transform import array_bounds
    h,w=rgba.shape[:2];src=preview_transform(payload,transform)
    dst,width,height=calculate_default_transform(crs,'EPSG:3857',w,h,*array_bounds(h,w,src))
    # Render coarse cells with enough screen pixels to keep their geographic
    # edges aligned with the grid. This is nearest colour replication only.
    step=max(width,height)/min(1600,max(800,max(width,height)))
    width=max(1,math.ceil(width/step));height=max(1,math.ceil(height/step));dst=dst*Affine.scale(step)
    out=np.zeros((4,height,width),dtype=np.uint8)
    reproject(np.moveaxis(rgba,2,0),out,src_transform=src,src_crs=crs,
        dst_transform=dst,dst_crs='EPSG:3857',resampling=Resampling.nearest)
    return np.ascontiguousarray(np.moveaxis(out,0,2)),dst

class GeoRasterCanvas(RasterCanvas):
    location=Signal(str)
    map_status=Signal(str)
    def __init__(self,parent=None):
        super().__init__(parent)
        self.geo=None;self.tiles={};self.pending={};self.queue=[];self.wanted=set();self.failed=set()
        self.basemap=True;self.opacity=.62;self.grid_visible=True;self.outline=None;self.grid=None
        self.fit_pending=False
        self.network=QNetworkAccessManager(self)
        cache=QNetworkDiskCache(self)
        cache.setCacheDirectory(str(Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.CacheLocation))/'osm-tiles'))
        cache.setMaximumCacheSize(150*1024*1024);self.network.setCache(cache)
        self.timer=QTimer(self);self.timer.setSingleShot(True);self.timer.setInterval(160);self.timer.timeout.connect(self.refresh_tiles)
        self.horizontalScrollBar().valueChanged.connect(self.schedule)
        self.verticalScrollBar().valueChanged.connect(self.schedule)

    def schedule(self,*_):
        if self.geo and self.basemap and self.isVisible():self.timer.start()

    def paintEvent(self,event):
        from PySide6.QtWidgets import QGraphicsItem
        if self.grid is not None:
            # Cosmetic grid strokes are expensive on every drag frame. Qt
            # reuses their device-space rendering at the current zoom; bound
            # the full-extent cache (including display scaling) before zooming.
            rect=self.viewportTransform().mapRect(self.grid.sceneBoundingRect())
            pixels=rect.width()*rect.height()*self.viewport().devicePixelRatioF()**2
            mode=(QGraphicsItem.CacheMode.DeviceCoordinateCache if pixels<=2000000
                  else QGraphicsItem.CacheMode.NoCache)
            if self.grid.cacheMode()!=mode:self.grid.setCacheMode(mode)
        if self.item is not None and hasattr(self.item,'cached_extent'):
            rect=self.viewportTransform().mapRect(self.item.sceneBoundingRect())
            small=self.item.rgba.shape[0]*self.item.rgba.shape[1]<=120000
            mode=(QGraphicsItem.CacheMode.DeviceCoordinateCache if self.grid_visible and small and rect.width()*rect.height()<=2000000
                  else QGraphicsItem.CacheMode.NoCache)
            if self.item.cacheMode()!=mode:self.item.setCacheMode(mode)
        super().paintEvent(event)

    def clear_data(self):
        self.geo=None;self.timer.stop();self.queue=[];self.wanted=set();self.tiles={}
        self.scene().clear();self.item=self.marker=self.outline=self.grid=None

    def set_data(self,payload,cmap='viridis',reset=True):
        previous=self.geo
        self.geo=georeference(payload)
        # Reuse the exact source-array colour mapping, then transform only its image.
        limits=super().set_data(payload,cmap,False)
        for name in ('grid','outline'):
            item=getattr(self,name)
            if item is not None:self.scene().removeItem(item);setattr(self,name,None)
        if self.geo:
            transform,crs=self.geo
            self.to_merc=Transformer.from_crs(crs,3857,always_xy=True)
            self.from_merc=Transformer.from_crs(3857,crs,always_xy=True)
            self.to_lonlat=Transformer.from_crs(3857,4326,always_xy=True)
            source=self.item.pixmap().toImage().convertToFormat(QImage.Format.Format_RGBA8888)
            rgba=np.frombuffer(source.constBits(),dtype=np.uint8).reshape(source.height(),source.bytesPerLine())[:,:source.width()*4].reshape(source.height(),source.width(),4).copy()
            warped,dst=project_rgba(rgba,payload,transform,crs)
            img=QImage(warped.data,warped.shape[1],warped.shape[0],warped.strides[0],QImage.Format.Format_RGBA8888).copy()
            from .cell_image import ProjectedCellImage
            self.scene().removeItem(self.item)
            self.item=ProjectedCellImage(QPixmap.fromImage(img),rgba,preview_transform(payload,transform),crs,dst)
            self.scene().addItem(self.item)
            self.item.setTransform(QTransform(dst.a,0,0,-dst.e,0,0));self.item.setPos(dst.c,-dst.f)
            self.item.setZValue(5);self.item.setOpacity(self.opacity if self.basemap else 1)
            self.setSceneRect(-M,-M,2*M,2*M)
            self.draw_bounds()
            if reset or previous is None:self.fit()
            self.map_status.emit('OpenStreetMap 불러오는 중…' if self.basemap else '배경지도 꺼짐')
            self.schedule()
        else:
            self.setSceneRect(-1e7,-1e7,2e7,2e7)
            for item in self.tiles.values():item.hide()
            if reset or previous is not None:self.fit()
            self.map_status.emit('좌표계 정보 없음 · 배경지도에 위치를 추정하지 않습니다.')
        return limits

    def source_point(self,row,col):
        x,y=self.geo[0]*(col+.5,row+.5);x,y=self.to_merc.transform(x,y)
        return QPointF(x,-y)

    def source_cell(self,point):
        x,y=self.from_merc.transform(point.x(),-point.y());col,row=~self.geo[0]*(x,y)
        return math.floor(row),math.floor(col)

    def draw_bounds(self):
        p=self.payload;h,w=p['values'].shape;step=p['stride']
        r=p['row_offset']+.5-step/2;c=p['col_offset']+.5-step/2
        def path(points):
            out=QPainterPath()
            for i,(row,col) in enumerate(points):
                point=self.source_point(row-.5,col-.5)
                out.moveTo(point) if i==0 else out.lineTo(point)
            return out
        # Label this as data extent, never an official landfill boundary.
        edges=[]
        for a,b in [((r,c),(r,c+w*step)),((r,c+w*step),(r+h*step,c+w*step)),
                    ((r+h*step,c+w*step),(r+h*step,c)),((r+h*step,c),(r,c))]:
            edges.extend(zip(np.linspace(a[0],b[0],17),np.linspace(a[1],b[1],17)))
        pen=QPen(QColor('#ef8e21'),2);pen.setCosmetic(True)
        self.outline=self.scene().addPath(path(edges),pen);self.outline.setZValue(8)
        if step==1 and h+w<=600:
            grid=QPainterPath()
            for row in range(h+1):grid.addPath(path(zip(np.full(17,r+row),np.linspace(c,c+w,17))))
            for col in range(w+1):grid.addPath(path(zip(np.linspace(r,r+h,17),np.full(17,c+col))))
            pen=QPen(QColor(20,40,60,120),.7);pen.setCosmetic(True)
            self.grid=self.scene().addPath(grid,pen);self.grid.setZValue(7);self.grid.setVisible(self.grid_visible)

    def fit(self):
        if not self.isVisible():self.fit_pending=True;return
        self.fit_pending=False
        if self.item:
            rect=self.item.sceneBoundingRect();pad=.28 if self.geo else .02
            self.fitInView(rect.adjusted(-rect.width()*pad,-rect.height()*pad,rect.width()*pad,rect.height()*pad),Qt.AspectRatioMode.KeepAspectRatio)
            self.schedule()

    def set_basemap(self,enabled):
        self.basemap=enabled
        if self.item:self.item.setOpacity(self.opacity if enabled and self.geo else 1)
        for item in self.tiles.values():item.setVisible(enabled and self.geo is not None)
        if enabled:self.failed.clear();self.schedule()
        else:
            self.queue=[]
            self.map_status.emit('배경지도 꺼짐')
    def set_opacity(self,value):
        self.opacity=value/100
        if self.item:self.item.setOpacity(self.opacity if self.basemap and self.geo else 1)
    def set_grid(self,enabled):
        self.grid_visible=enabled
        if self.grid:self.grid.setVisible(enabled)
        self.viewport().update()

    def refresh_tiles(self):
        if not self.geo or not self.basemap or not self.isVisible():return
        scale=abs(self.transform().m11())
        z=max(0,min(19,round(math.log2(max(1e-12,scale*2*M/256)))))
        rect=self.mapToScene(self.viewport().rect()).boundingRect();n=2**z;span=2*M/n
        def indices():
            x0=max(0,int((rect.left()+M)//span));x1=min(n-1,int((rect.right()+M)//span))
            y0=max(0,int((rect.top()+M)//span));y1=min(n-1,int((rect.bottom()+M)//span))
            return [(z,x,y) for x in range(x0,x1+1) for y in range(y0,y1+1)]
        keys=indices()
        if len(keys)>100:return
        self.wanted=set(keys)
        for key in list(self.tiles):
            if key not in self.wanted:self.scene().removeItem(self.tiles.pop(key))
        self.queue=[k for k in keys if k not in self.tiles and k not in self.pending and k not in self.failed]
        self.pump()

    def pump(self):
        while self.queue and len(self.pending)<4 and self.basemap and self.isVisible():
            key=self.queue.pop(0);z,x,y=key
            request=QNetworkRequest(QUrl(f'https://tile.openstreetmap.org/{z}/{x}/{y}.png'))
            request.setRawHeader(b'User-Agent',b'SatelliteStudio/2.0 (desktop geographic result viewer)')
            request.setTransferTimeout(15000)
            reply=self.network.get(request);self.pending[key]=reply
            reply.finished.connect(lambda k=key,r=reply:self.received(k,r))
        if self.wanted and self.wanted.issubset(self.tiles):self.map_status.emit('© OpenStreetMap contributors · 주황선: 데이터 범위')

    def received(self,key,reply):
        self.pending.pop(key,None)
        pix=QPixmap();ok=reply.error()==QNetworkReply.NetworkError.NoError and pix.loadFromData(reply.readAll())
        if ok and key in self.wanted and self.geo and self.basemap:
            z,x,y=key;span=2*M/2**z
            item=self.scene().addPixmap(pix);item.setScale(span/256);item.setPos(-M+x*span,-M+y*span);item.setZValue(-10)
            item.setTransformationMode(Qt.TransformationMode.SmoothTransformation)
            self.tiles[key]=item
        elif not ok:
            self.failed.add(key);self.map_status.emit('배경지도 연결 실패 · 데이터는 유지됩니다. 배경을 다시 켜면 재시도합니다.')
        reply.deleteLater();self.pump()

    def wheelEvent(self,event):
        if not self.geo:return super().wheelEvent(event)
        factor=1.25**(event.angleDelta().y()/120)
        if 1e-7<self.transform().m11()*factor<100:self.scale(factor,factor)
        self.schedule();event.accept()
    def resizeEvent(self,event):
        super().resizeEvent(event);self.schedule()
        if self.fit_pending and self.isVisible():QTimer.singleShot(0,self.fit)
    def showEvent(self,event):
        super().showEvent(event);self.schedule()
        if self.fit_pending:QTimer.singleShot(0,self.fit)
    def mouseReleaseEvent(self,event):
        if not self.geo:return super().mouseReleaseEvent(event)
        if self.press is not None and (event.position()-self.press).manhattanLength()<5:
            self.point.emit(*self.source_cell(self.mapToScene(event.position().toPoint())))
        self.press=None;super().mouseReleaseEvent(event);self.schedule()
    def mouseMoveEvent(self,event):
        if not self.geo:return super().mouseMoveEvent(event)
        p=self.mapToScene(event.position().toPoint());row,col=self.source_cell(p)
        lon,lat=self.to_lonlat.transform(p.x(),-p.y())
        self.location.emit(f'위도 {lat:.6f}° · 경도 {lon:.6f}° · 행 {row}, 열 {col}')
        # Bypass the base class's scene-pixel interpretation.
        from PySide6.QtWidgets import QGraphicsView
        QGraphicsView.mouseMoveEvent(self,event);self.hover.emit(row,col)
    def mark(self,row,col):
        super().mark(row,col)
        if self.geo:self.marker.setPos(self.source_point(row,col))
    def drawForeground(self,painter,rect):
        super().drawForeground(painter,rect)
        if not self.geo:return
        center=self.mapToScene(self.viewport().rect().center());_,lat=self.to_lonlat.transform(center.x(),-center.y())
        mpp=max(1e-12,math.cos(math.radians(lat))/self.transform().m11())
        target=mpp*110;power=10**math.floor(math.log10(target));length=max(v for v in (1,2,5,10) if v*power<=target)*power
        painter.save();painter.resetTransform()
        painter.fillRect(12,self.viewport().height()-50,165,40,QColor(255,255,255,225))
        painter.setPen(QPen(QColor('#162e49'),2));y=self.viewport().height()-20
        painter.drawLine(QPointF(23,y),QPointF(23+length/mpp,y));painter.drawText(23,y-8,f'{length/1000:g} km' if length>=1000 else f'{length:g} m')
        painter.drawText(self.viewport().width()-45,25,'N ↑');painter.restore()
