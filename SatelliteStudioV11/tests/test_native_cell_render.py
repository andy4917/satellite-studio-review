import os
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
import numpy as np
import pytest
from affine import Affine
from pyproj import Transformer
from PySide6.QtCore import Qt,QRectF
from PySide6.QtGui import QImage,QPainter
from PySide6.QtWidgets import QApplication
from satellite_studio_v4.app.map_canvas import ProviderGeoRasterCanvas


@pytest.fixture(scope='module')
def app():return QApplication.instance() or QApplication([])


def test_magnified_cell_fill_matches_native_boundaries(app):
    rows,cols=np.indices((171,158))
    rgba=np.zeros((171,158,4),dtype=np.uint8)
    rgba[:,:,:3]=np.stack((40+(rows%2)*160,30+(cols%2)*170,70+((rows+cols)%2)*130),axis=-1)
    rgba[:,:,3]=255
    canvas=ProviderGeoRasterCanvas();canvas.set_basemap(False)
    transform=Affine(20,0,288000,0,-20,4160000)
    data=dict(values=rows.astype(float),rendered_rgba=rgba,color_range=(0.,170.),
              transform=transform,crs='EPSG:32652',stride=1,row_offset=0,col_offset=0)
    canvas.set_data(data);canvas.set_grid(False);canvas.outline.hide()
    # Magnify eight cells. A fixed 800-pixel Mercator preview gives jagged,
    # misplaced edges here even though every cell centre may look correct.
    a=canvas.source_point(79.5,69.5);b=canvas.source_point(87.5,77.5)
    rect=QRectF(a,b).normalized();size=800
    image=QImage(size,size,QImage.Format.Format_RGBA8888);image.fill(Qt.GlobalColor.transparent)
    painter=QPainter(image);canvas.scene().render(painter,QRectF(0,0,size,size),rect,Qt.AspectRatioMode.IgnoreAspectRatio);painter.end()
    actual=np.frombuffer(image.constBits(),np.uint8).reshape(size,image.bytesPerLine())[:,:size*4].reshape(size,size,4)
    yy,xx=np.indices((size,size))
    mx=rect.x()+(xx+.5)*rect.width()/size;my=-(rect.y()+(yy+.5)*rect.height()/size)
    x,y=Transformer.from_crs(3857,32652,always_xy=True).transform(mx,my)
    inv=~transform;c=inv.a*x+inv.b*y+inv.c;r=inv.d*x+inv.e*y+inv.f
    rr=np.floor(r).astype(int);cc=np.floor(c).astype(int)
    # Permit one output pixel for the rasterizer's coverage decision.
    keep=(r%1>.012)&(r%1<.988)&(c%1>.012)&(c%1<.988)
    assert np.count_nonzero(np.any(actual[keep]!=rgba[rr[keep],cc[keep]],axis=-1))==0
    assert canvas.item.path_builds==1
    np.testing.assert_array_equal(data['values'],rows)
    canvas.clear_data();canvas.close()


def test_decimated_image_outline_uses_sample_centres(app):
    canvas=ProviderGeoRasterCanvas();canvas.set_basemap(False)
    transform=Affine(20,0,288000,0,-20,4160000)
    canvas.set_data(dict(values=np.ones((10,12)),transform=transform,crs='EPSG:32652',stride=3,row_offset=5,col_offset=7))
    first=canvas.outline.path().elementAt(0)
    expected=canvas.source_point(5-1.5,7-1.5)
    assert first.x==pytest.approx(expected.x()) and first.y==pytest.approx(expected.y())
    canvas.clear_data();canvas.close()


def test_large_grid_builds_only_visible_geometry_after_zoom(app):
    canvas=ProviderGeoRasterCanvas();canvas.set_basemap(False)
    rows,cols=np.indices((600,600))
    canvas.set_data(dict(values=((rows+cols)%2).astype(float),transform=Affine(20,0,288000,0,-20,4160000),
                         crs='EPSG:32652',stride=1,row_offset=0,col_offset=0))
    canvas.outline.hide()
    image=QImage(600,600,QImage.Format.Format_RGBA8888)
    for radius in (200,8):
        rect=QRectF(canvas.source_point(300-radius,300-radius),canvas.source_point(300+radius,300+radius)).normalized()
        painter=QPainter(image);canvas.scene().render(painter,QRectF(0,0,600,600),rect,Qt.AspectRatioMode.IgnoreAspectRatio);painter.end()
        if radius==200:assert canvas.item.cached_extent is None
        else:
            r0,c0,r1,c1=canvas.item.cached_extent
            assert (r1-r0)*(c1-c0)<2500
            assert canvas.item.path_builds==1
    canvas.clear_data();canvas.close()


@pytest.mark.parametrize('visible', [True, False])
def test_cached_grid_pan_keeps_native_fill_and_picking_aligned(app, visible):
    from PySide6.QtWidgets import QGraphicsItem
    rows,cols=np.indices((40,45))
    rgba=np.zeros((40,45,4),dtype=np.uint8)
    rgba[:,:,:3]=np.stack((40+rows%2*160,30+cols%2*170,70+(rows+cols)%2*130),axis=-1)
    rgba[:,:,3]=255
    canvas=ProviderGeoRasterCanvas();canvas.resize(800,600);canvas.set_basemap(False);canvas.show()
    transform=Affine(20,0,288000,0,-20,4160000)
    data=dict(values=rows.astype(float),rendered_rgba=rgba,color_range=(0.,40.),transform=transform,
              crs='EPSG:32652',stride=1,row_offset=0,col_offset=0)
    canvas.set_data(data);canvas.set_grid(visible);app.processEvents();canvas.fit();canvas.scale(1.5,1.5)
    original_path=canvas.grid.path()
    for row,col in ((20,22),(21.3,23.7)):
        canvas.centerOn(canvas.source_point(row,col));app.processEvents()
        image=canvas.viewport().grab().toImage().convertToFormat(QImage.Format.Format_RGBA8888)
        assert canvas.grid.cacheMode()==QGraphicsItem.CacheMode.DeviceCoordinateCache
        assert canvas.grid.path()==original_path
        height,width=image.height(),image.width()
        actual=np.frombuffer(image.constBits(),np.uint8).reshape(height,image.bytesPerLine())[:,:width*4].reshape(height,width,4)
        yy,xx=np.indices((height,width),dtype=float);dpr=image.devicePixelRatio()
        inverse,ok=canvas.viewportTransform().inverted();assert ok
        mx=inverse.m11()*(xx+.5)/dpr+inverse.dx();my=inverse.m22()*(yy+.5)/dpr+inverse.dy()
        x,y=Transformer.from_crs(3857,32652,always_xy=True).transform(mx,-my)
        inv=~transform;c=inv.a*x+inv.b*y+inv.c;r=inv.d*x+inv.e*y+inv.f
        # Stay clear of cosmetic strokes and the foreground scale indicator.
        keep=(r>=0)&(r<40)&(c>=0)&(c<45)&(r%1>.2)&(r%1<.8)&(c%1>.2)&(c%1<.8)
        keep &= ~((xx<200*dpr)&(yy>height-80*dpr))
        rr=np.floor(r[keep]).astype(int);cc=np.floor(c[keep]).astype(int)
        assert keep.sum()>10000
        np.testing.assert_array_equal(actual[keep],rgba[rr,cc])
        for r0,c0 in ((0,0),(20,22),(39,44)):
            assert canvas.source_cell(canvas.source_point(r0,c0))==(r0,c0)
    canvas.scale(100,100);app.processEvents();canvas.viewport().repaint()
    assert canvas.grid.cacheMode()==QGraphicsItem.CacheMode.NoCache
    np.testing.assert_array_equal(data['values'],rows)
    canvas.clear_data();canvas.close()
