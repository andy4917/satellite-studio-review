import os
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
from types import SimpleNamespace
import numpy as np
import pytest
from matplotlib.figure import Figure
from matplotlib.backend_bases import MouseEvent
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg,NavigationToolbar2QT
from PySide6.QtCore import Qt,QPoint,QPointF
from PySide6.QtGui import QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication,QWidget,QVBoxLayout,QTableWidget,QTableWidgetItem
from satellite_studio_v4.platform.plot_navigation import install
from satellite_studio_v4.platform.table_navigation import TableNavigation
from satellite_studio_v4.platform.spatial.workspace import SpatialWorkspace
from satellite_studio_v4.app.spatial_results import SpatialResultView


@pytest.fixture(scope='module')
def app():return QApplication.instance() or QApplication([])


def data():
    z=np.linspace(-2,2,80);lag=.7*z+np.sin(z)*.12
    layer=SimpleNamespace(values=z.reshape(8,10),valid=np.ones((8,10),bool),intrinsic=np.ones((8,10),bool),
        unit='m',extras={},report=dict(dataset='timeseries',date='20260213'),
        grid=dict(shape=[8,10],crs='EPSG:32652',transform=[288000.,4163000.,20.,-20.],metric=True,coordinate_unit='m'))
    slope=float(z@lag/(z@z))
    result=dict(arrays=dict(z=z,lag=lag),report=dict(method_id='S008',method='Global Moran',I=slope,
        expected_I=-1/79,permutations=0,p_two_sided=None,
        weights=dict(S0=80,kind='rook',normalization='binary',islands=0)))
    return layer,result


def point(canvas,axis,fx=.53,fy=.43):
    bbox=axis.bbox;ratio=canvas.device_pixel_ratio
    return QPoint(round((bbox.x0+bbox.width*fx)/ratio),round(canvas.height()-(bbox.y0+bbox.height*fy)/ratio))


def wheel(canvas,pos,amount=120,modifiers=Qt.NoModifier):
    event=QWheelEvent(QPointF(pos),QPointF(canvas.mapToGlobal(pos)),QPoint(),QPoint(0,amount),Qt.NoButton,modifiers,Qt.NoScrollPhase,False)
    QApplication.sendEvent(canvas,event)


def drag(canvas,pos,dx=75,dy=35,button=Qt.LeftButton):
    QTest.mousePress(canvas,button,Qt.NoModifier,pos)
    QTest.mouseMove(canvas,pos+QPoint(dx,dy),10)
    QTest.mouseRelease(canvas,button,Qt.NoModifier,pos+QPoint(dx,dy))
    QApplication.processEvents()


def test_workbench_drag_wheel_home_preserve_every_moran_observation(app):
    w=SpatialWorkspace(SimpleNamespace(viewer=None));w.resize(1400,900);w.show()
    layer,result=data();original={k:v.copy() for k,v in result['arrays'].items()};w.layer=layer;w.result=result
    w.render_result();w.detail.setCurrentIndex(1);app.processEvents();canvas=w.graph_canvas;canvas.draw();ax=w.graph.axes[0]
    limits=np.array([ax.get_xlim(),ax.get_ylim()]);pos=point(canvas,ax)
    drag(canvas,pos)
    assert not np.allclose(limits,[ax.get_xlim(),ax.get_ylim()])
    pos=point(canvas,ax);ratio=canvas.device_pixel_ratio
    px=(pos.x()*ratio,(canvas.height()-pos.y())*ratio);anchor=ax.transData.inverted().transform(px)
    before=np.array([ax.get_xlim(),ax.get_ylim()]);wheel(canvas,pos)
    np.testing.assert_allclose(ax.transData.transform(anchor),px,atol=1e-7)
    assert np.ptp(ax.get_xlim())<np.ptp(before[0]);w.graph_navigation.finish()
    w.graph_toolbar.home();np.testing.assert_allclose([ax.get_xlim(),ax.get_ylim()],limits)
    points=np.asarray(ax.collections[0].get_offsets());np.testing.assert_array_equal(points[:,0],original['z'])
    np.testing.assert_array_equal(points[:,1],original['lag'])
    for key,value in original.items():np.testing.assert_array_equal(result['arrays'][key],value)
    assert len(points)==80
    w.close();w.deleteLater();app.processEvents()


def test_saved_moran_graph_has_the_same_direct_navigation(app,monkeypatch):
    w=SpatialResultView();monkeypatch.setattr(w.canvas,'pump',lambda:None);w.resize(1100,800);w.show()
    layer,result=data();w.show_record(dict(kind='moran',title='Moran',created='2026-11-03'),dict(layer=vars(layer),result=result,palette_state=dict(display=dict(osm=False))))
    w.layer.setCurrentIndex(w.layer.findData('__graph__'));app.processEvents();w.plot.draw();ax=w.figure.axes[0]
    old=np.array([ax.get_xlim(),ax.get_ylim()]);drag(w.plot,point(w.plot,ax))
    assert not np.allclose(old,[ax.get_xlim(),ax.get_ylim()])
    before=np.ptp(ax.get_xlim());wheel(w.plot,point(w.plot,ax));assert np.ptp(ax.get_xlim())<before
    w.plot_navigation.finish();w.canvas.clear_data();w.close();w.deleteLater();app.processEvents()


@pytest.fixture
def plot(app):
    w=QWidget();layout=QVBoxLayout(w);figure=Figure(layout='constrained');canvas=FigureCanvasQTAgg(figure)
    toolbar=NavigationToolbar2QT(canvas,w);layout.addWidget(toolbar);layout.addWidget(canvas)
    ax=figure.add_subplot(111);ax.plot([1,10,100],[2,20,200]);nav=install(canvas,toolbar)
    w.resize(900,650);w.show();app.processEvents();canvas.draw()
    yield canvas,toolbar,ax,nav
    nav.finish();w.close();w.deleteLater();app.processEvents()


def test_explicit_toolbar_pan_and_frame_editing_keep_their_gestures(plot):
    canvas,toolbar,ax,nav=plot;toolbar.pan();old=np.array([ax.get_xlim(),ax.get_ylim()])
    drag(canvas,point(canvas,ax));assert nav.drag is None
    assert not np.allclose(old,[ax.get_xlim(),ax.get_ylim()])
    before=np.ptp(ax.get_xlim());wheel(canvas,point(canvas,ax));assert np.ptp(ax.get_xlim())<before
    nav.finish();toolbar.pan()
    canvas._studio_frame=SimpleNamespace(active=True)
    before=np.array([ax.get_xlim(),ax.get_ylim()]);drag(canvas,point(canvas,ax));wheel(canvas,point(canvas,ax))
    np.testing.assert_allclose([ax.get_xlim(),ax.get_ylim()],before)


def test_log_and_inverted_axis_wheel_anchor(plot):
    canvas,toolbar,ax,nav=plot;ax.set_xscale('log');ax.set_yscale('log');ax.set_ylim(300,1);canvas.draw()
    pos=point(canvas,ax,.3,.6);ratio=canvas.device_pixel_ratio;pixel=(pos.x()*ratio,(canvas.height()-pos.y())*ratio)
    anchor=ax.transData.inverted().transform(pixel);wheel(canvas,pos)
    np.testing.assert_allclose(ax.transData.transform(anchor),pixel,atol=1e-7)
    assert ax.get_ylim()[0]>ax.get_ylim()[1] and min(ax.get_xlim())>0


def test_mouse_burst_coalesces_draws_and_restores_layout(plot,monkeypatch):
    canvas,toolbar,ax,nav=plot;draws=[];monkeypatch.setattr(canvas,'draw_idle',lambda:draws.append(True))
    pixel=ax.transData.transform((10,20));engine=canvas.figure.get_layout_engine()
    nav.press(MouseEvent('button_press_event',canvas,*pixel,button=1))
    for i in range(80):nav.motion(MouseEvent('motion_notify_event',canvas,pixel[0]+i,pixel[1]+i/2,button=1))
    assert nav.frame.isActive() and not draws
    assert canvas.figure.get_layout_engine() is None
    nav.frame.timeout.emit();assert len(draws)==1
    nav.release(MouseEvent('button_release_event',canvas,pixel[0]+80,pixel[1]+40,button=1))
    assert canvas.figure.get_layout_engine() is engine and nav.drag is None


def test_table_pixel_wheel_ctrl_zoom_and_middle_drag_preserve_values(app):
    table=QTableWidget(250,8);nav=TableNavigation(table)
    for r in range(250):
        for c in range(8):table.setItem(r,c,QTableWidgetItem(f'{r}.{c}'))
    table.resize(430,300);table.show();app.processEvents();viewport=table.viewport();pos=viewport.rect().center()
    before=table.font().pointSizeF();wheel(viewport,pos,120,Qt.ControlModifier)
    assert table.font().pointSizeF()>before
    wheel(viewport,pos,-120);app.processEvents();assert table.verticalScrollBar().value()>0
    table.horizontalScrollBar().setValue(100);table.verticalScrollBar().setValue(500)
    drag(viewport,pos,dx=-60,dy=-45,button=Qt.MiddleButton)
    assert table.horizontalScrollBar().value()>100 and table.verticalScrollBar().value()>500
    x=table.horizontalScrollBar().value();wheel(viewport,pos,120,Qt.ShiftModifier);assert table.horizontalScrollBar().value()<x
    assert table.item(249,7).text()=='249.7' and table.rowCount()==250
    table.close();table.deleteLater();app.processEvents()
