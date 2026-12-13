"""Saved Moran maps share the free native map without changing scientific data."""
import os
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
from types import SimpleNamespace
import numpy as np
import pytest
from affine import Affine
from matplotlib.figure import Figure
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFileDialog

from satellite_studio_v4.app.spatial_results import SpatialResultView
from satellite_studio_v4.platform.spatial.figures import map_figure


@pytest.fixture(scope='module')
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def view(app,monkeypatch):
    widget=SpatialResultView()
    monkeypatch.setattr(widget.canvas,'pump',lambda:None)
    widget.resize(1000,760);widget.show();app.processEvents()
    yield widget
    widget.canvas.clear_data();widget.close();widget.deleteLater();app.processEvents()


def record(cluster=False,geographic=True):
    values=np.linspace(-2,1,80).reshape(8,10)
    valid=np.ones(values.shape,bool);valid[1,2]=False
    scope=np.ones(values.shape,bool);scope[3,4]=False
    eligible=valid.copy();eligible[5,6]=False
    layer=dict(values=values,valid=valid,intrinsic=valid,unit='m',
        extras=dict(analysis_scope=scope,spatial_eligibility=eligible),
        report=dict(dataset='timeseries',date='20260213'),
        grid=dict(shape=list(values.shape),crs='EPSG:32652' if geographic else None,
            transform=[288000.,4163000.,20.,-20.] if geographic else None,
            metric=geographic,coordinate_unit='m' if geographic else 'pixel'))
    arrays={}
    if cluster:arrays['map_cluster']=(np.arange(80).reshape(8,10)%5).astype(float)
    result=dict(arrays=arrays,report=dict(method_id='S013' if cluster else 'S008',method='Moran',I=.51),
                map_units={'map_cluster':'class ID'})
    return dict(kind='moran',title='Saved Moran',created='2026-11-02'),dict(
        layer=layer,result=result,palette_state=dict(display=dict(osm=False,grid=True)))


def choose(view,key):
    view.layer.setCurrentIndex(view.layer.findData(key))


def test_default_map_uses_full_free_canvas_and_charts_remain_available(view):
    header,payload=record()
    view.show_record(header,payload)
    assert view.layer.currentData()=='__input__'
    assert view.stack.currentWidget() is view.canvas
    assert view.provider_controls.isVisible() and view.fit.isVisible()
    assert view.lines.isVisible() and not view.boundaries.isVisible()
    assert view.moran_legend.isVisible() and 'm' in view.moran_legend.text()
    assert view.canvas.mode=='pan'
    choose(view,'__graph__')
    assert view.stack.currentIndex()==1 and len(view.figure.axes)==1
    assert not view.provider_controls.isVisible() and not view.moran_legend.isVisible()
    choose(view,'__summary__')
    assert view.stack.currentIndex()==1
    choose(view,'__input__')
    assert view.stack.currentWidget() is view.canvas


@pytest.mark.parametrize('cluster',[False,True])
def test_saved_masks_colours_and_class_zero_match_scientific_figure(view,cluster):
    header,payload=record(cluster)
    original=payload['layer']['values'].copy()
    view.show_record(header,payload)
    key='map_cluster' if cluster else None
    expected=Figure();axes,bar,valid,_=map_figure(expected,SimpleNamespace(**payload['layer']),payload['result'],key)
    artist=axes.images[0];shown=np.ma.asarray(artist.get_array())
    actual=view.canvas.source_payload
    np.testing.assert_allclose(actual['values'],shown.astype(float).filled(np.nan),equal_nan=True)
    np.testing.assert_array_equal(actual['rendered_rgba'],artist.to_rgba(shown,bytes=True))
    np.testing.assert_equal(actual['color_range'],artist.get_clim())
    np.testing.assert_array_equal(payload['layer']['values'],original)
    assert actual['rendered_rgba'][1,2,3]==0 and actual['rendered_rgba'][3,4,3]==0
    if cluster:
        assert actual['rendered_rgba'][5,6,3]==0
        assert actual['values'][0,0]==0 and actual['rendered_rgba'][0,0,3]==255
        assert 'HH' in view.moran_legend.text() and 'HL' in view.moran_legend.text()


def test_native_cell_centres_provider_switch_and_viewport_persist(view,monkeypatch,app):
    from satellite_studio_v4.app import map_keys
    monkeypatch.setattr(map_keys,'_vworld_key','test-key')
    view.show_record(*record(True));app.processEvents()
    source=view.canvas.source_payload
    assert source['transform']==Affine(20.,0,288000.,0,-20.,4163000.)
    point=view.canvas.source_point(4,7)
    assert view.canvas.source_cell(point)==(4,7)
    view.canvas.scale(1.8,1.8);scale=view.canvas.transform().m11()
    choose(view,'__input__')
    assert view.canvas.transform().m11()==pytest.approx(scale)
    assert view.canvas.source_point(4,7)==point
    view.provider_controls.combo.setCurrentIndex(view.provider_controls.combo.findData('vworld'))
    assert view.canvas.provider=='vworld' and '브이월드' in view.attribution.text()
    assert view.canvas.source_point(4,7)==point
    assert view.canvas.transform().m11()==pytest.approx(scale)


def test_actual_mouse_drag_and_wheel_move_saved_map(view,app):
    view.show_record(*record());app.processEvents()
    canvas=view.canvas;viewport=canvas.viewport();center=viewport.rect().center()
    before=canvas.mapToScene(center);scale=canvas.transform().m11()
    QTest.mousePress(viewport,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,center)
    QTest.mouseMove(viewport,center+QPoint(65,40),20)
    QTest.mouseRelease(viewport,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,center+QPoint(65,40))
    app.processEvents()
    assert canvas.mapToScene(center)!=before
    event=QWheelEvent(QPointF(center),QPointF(viewport.mapToGlobal(center)),QPoint(),QPoint(0,120),
                     Qt.MouseButton.NoButton,Qt.KeyboardModifier.NoModifier,Qt.ScrollPhase.NoScrollPhase,False)
    QApplication.sendEvent(viewport,event)
    assert canvas.transform().m11()>scale


def test_masked_points_and_numeric_points_keep_native_values(view):
    view.show_record(*record(True))
    view.canvas.point.emit(0,0)
    assert '0 class ID' in view.detail.text()
    view.canvas.point.emit(1,2)
    assert '제외' in view.detail.text()
    view.canvas.point.emit(2,4)
    assert '4 class ID' in view.detail.text()


def test_map_png_exports_free_view_but_graph_uses_figure(view,monkeypatch,tmp_path):
    view.show_record(*record())
    path=tmp_path/'map.png'
    monkeypatch.setattr(QFileDialog,'getSaveFileName',lambda *args,**kwargs:(str(path),''))
    calls=[]
    monkeypatch.setattr(view.figure,'savefig',lambda *args,**kwargs:calls.append(args))
    view.save_png()
    assert path.is_file() and path.stat().st_size>100 and not calls
    choose(view,'__graph__');view.save_png()
    assert len(calls)==1


def test_missing_crs_retains_free_pixel_navigation_without_guessing_location(view):
    view.show_record(*record(geographic=False))
    assert view.stack.currentWidget() is view.canvas
    assert view.canvas.geo is None
    assert view.canvas.source_payload['transform'] is None
    assert view.canvas.source_payload['values'].shape==(8,10)
