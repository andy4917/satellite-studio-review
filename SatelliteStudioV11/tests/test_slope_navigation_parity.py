"""Compare the new slope viewport with the actual MintPy camera event path."""
import os
os.environ.setdefault('QT_QPA_PLATFORM','windows')

import numpy as np
import pytest
from PySide6.QtCore import Qt,QPoint,QPointF,QEvent
from PySide6.QtGui import QMouseEvent,QWheelEvent,QFocusEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from vtkmodules.util.numpy_support import vtk_to_numpy

from satellite_studio_v4.core.terrain_navigation import CameraNavigation,TerrainInteractor
from satellite_studio_v4.core.terrain_view import TerrainView,polydata,lattice
from satellite_studio_v4.platform.smooth_viewer import SmoothTerrainView
from satellite_studio_v4.analysis.slope_model import SlopeSource,build_range
from satellite_studio_v4.app.slope_view import SlopeView3D


@pytest.fixture(scope='module')
def app():return QApplication.instance() or QApplication([])


def camera(view):
    c=view.renderer.GetActiveCamera()
    return np.array([*c.GetPosition(),*c.GetFocalPoint(),*c.GetViewUp(),
                     c.GetParallelScale(),c.GetParallelProjection(),c.GetViewAngle(),view.navigation.zoom])


def mouse_move(widget,point,button=Qt.LeftButton,modifiers=Qt.NoModifier):
    event=QMouseEvent(QEvent.MouseMove,QPointF(point),QPointF(widget.mapToGlobal(point)),
                      Qt.NoButton,button,modifiers)
    QApplication.sendEvent(widget,event)


def drag(view,button=Qt.LeftButton,modifiers=Qt.NoModifier,delta=QPoint(80,45)):
    widget=view.vtk;start=QPoint(400,280)
    QTest.mousePress(widget,button,modifiers,start)
    for step in range(1,9):
        mouse_move(widget,start+QPoint(round(delta.x()*step/8),round(delta.y()*step/8)),button,modifiers)
    QTest.mouseRelease(widget,button,modifiers,start+delta)


def wheel(view,amount=120):
    widget=view.vtk;p=QPoint(400,280)
    event=QWheelEvent(QPointF(p),QPointF(widget.mapToGlobal(p)),QPoint(),QPoint(0,amount),
                      Qt.NoButton,Qt.NoModifier,Qt.NoScrollPhase,False)
    QApplication.sendEvent(widget,event)


@pytest.fixture
def views(app):
    # A 200 m by 40 m strip matches the user's narrow two-strip example.
    up=np.zeros((3,11,2));up[1]=-.1;up[2]=-.3
    mask=np.ones_like(up,dtype=bool);mask[2,5,0]=False
    source=SlopeSource(up,('20200101','20200113','20200125'),
        (20,0,290000,0,-20,4163000),'EPSG:32652',valid_mask=mask)
    geometry=build_range(source,(0,11,0,2),'rows',.25)
    slope=SlopeView3D();mint=SmoothTerrainView()
    for view in (mint,slope):
        view.resize(1000,750);view.sidebar.hide();view.vtk.setFixedSize(900,650);view.show()
    app.processEvents();slope.set_geometry(geometry)
    bounds=slope.actor.GetBounds()
    xx,yy=np.meshgrid(np.linspace(bounds[0],bounds[1],11),np.linspace(bounds[2],bounds[3],3))
    zz=(bounds[1]-xx)*.25
    rows,cols=np.indices(xx.shape)
    payload=dict(xyz=np.stack((xx,yy,zz),axis=-1),values=np.zeros_like(xx),rows=rows,cols=cols,
        source='synthetic-mintpy-navigation',dem='synthetic-known-height',step=1,frame='local metric',
        origin=(0,0),shape=xx.shape,height_unit='m',datum='synthetic',unit='m',dataset='timeseries',
        index=0,grid_spacing_m=(20,20))
    mesh=polydata(payload);mint.install(payload,mesh,mesh,lattice(payload),lattice(payload,True))
    for view in (mint,slope):
        view.navigation.preset('Isometric',bounds);view.navigation_changed()
    app.processEvents()
    np.testing.assert_allclose(camera(mint),camera(slope),rtol=0,atol=1e-9)
    try:yield mint,slope,geometry
    finally:
        for view in (mint,slope):view.shutdown();view.close();view.deleteLater()
        app.processEvents()


def test_exact_mintpy_navigation_and_camera_controls_are_reused(views):
    mint,slope,_=views
    assert isinstance(slope,TerrainView)
    assert type(slope.vtk) is type(mint.vtk) is TerrainInteractor
    assert type(slope.navigation) is type(mint.navigation) is CameraNavigation
    assert set(slope.mode_actions)==set(mint.mode_actions)=={'rotate','move','scale','pick'}
    assert slope.zoom.minimum()==mint.zoom.minimum() and slope.zoom.maximum()==mint.zoom.maximum()
    assert slope.ortho.text()==mint.ortho.text()


@pytest.mark.parametrize('mode,button,modifier',[
    ('rotate',Qt.LeftButton,Qt.NoModifier),
    ('move',Qt.LeftButton,Qt.NoModifier),
    ('scale',Qt.LeftButton,Qt.NoModifier),
    ('rotate',Qt.MiddleButton,Qt.NoModifier),
    ('rotate',Qt.MiddleButton,Qt.ShiftModifier),
    ('rotate',Qt.MiddleButton,Qt.ControlModifier),
    ('rotate',Qt.RightButton,Qt.NoModifier),
])
def test_identical_mouse_gestures_produce_identical_cameras(views,mode,button,modifier):
    mint,slope,_=views;before=camera(mint)
    for view in (mint,slope):view.set_mode(mode);drag(view,button,modifier)
    assert not np.allclose(camera(mint),before)
    np.testing.assert_allclose(camera(slope),camera(mint),rtol=0,atol=1e-9)


def test_wheel_and_projection_use_identical_mintpy_scale(views):
    mint,slope,_=views
    for parallel in (False,True):
        for view in (mint,slope):view.ortho.setChecked(parallel);wheel(view,240);wheel(view,-120)
        np.testing.assert_allclose(camera(slope),camera(mint),rtol=0,atol=1e-9)


def test_long_orbits_preserve_world_up_without_trackball_roll(views):
    mint,slope,_=views
    for delta in (QPoint(620,2200),QPoint(-470,-4500),QPoint(380,400),QPoint(-510,120)):
        for view in (mint,slope):view.set_mode('rotate');drag(view,delta=delta)
        np.testing.assert_allclose(camera(slope),camera(mint),rtol=0,atol=1e-8)
        c=slope.renderer.GetActiveCamera();direction=np.asarray(c.GetDirectionOfProjection())
        right=np.cross(direction,c.GetViewUp());right/=np.linalg.norm(right)
        assert abs(right[2])<1e-10,'World Z must stay vertical; trackball roll is prohibited'
        offset=np.asarray(c.GetPosition())-np.asarray(c.GetFocalPoint())
        pitch=np.degrees(np.arcsin(offset[2]/np.linalg.norm(offset)))
        assert abs(pitch)<=89.5+1e-8


def test_presets_reset_and_keyboard_modes_match_mintpy(views):
    mint,slope,_=views
    # Both actors use the same bounds; Fit / Reset must not use axes-label bounds.
    np.testing.assert_allclose(slope.actor.GetBounds(),mint.actor.GetBounds(),atol=1e-8)
    for name in ('Top (+Z)','Front (-Y)','Right (+X)','Bottom (-Z)','Back (+Y)','Left (-X)','Isometric'):
        for view in (mint,slope):view.preset_view(name)
        np.testing.assert_allclose(camera(slope),camera(mint),rtol=0,atol=1e-8)
    for key in (Qt.Key_G,Qt.Key_R,Qt.Key_S,Qt.Key_5,Qt.Key_7,Qt.Key_1,Qt.Key_3,Qt.Key_F):
        for view in (mint,slope):QTest.keyClick(view.vtk,key)
        assert slope.mode==mint.mode
        np.testing.assert_allclose(camera(slope),camera(mint),rtol=0,atol=1e-8)
    for view in (mint,slope):view.reset_camera()
    np.testing.assert_allclose(camera(slope),camera(mint),rtol=0,atol=1e-8)


@pytest.mark.parametrize('cancel',('focus','escape'))
def test_focus_loss_and_escape_stop_drag_without_continued_rotation(views,cancel):
    for view in views[:2]:
        view.set_mode('rotate');QTest.mousePress(view.vtk,Qt.LeftButton,Qt.NoModifier,QPoint(300,200))
        mouse_move(view.vtk,QPoint(330,220))
        if cancel=='focus':QApplication.sendEvent(view.vtk,QFocusEvent(QEvent.FocusOut))
        else:QTest.keyClick(view.vtk,Qt.Key_Escape)
        assert view.vtk.drag is None
        before=camera(view);mouse_move(view.vtk,QPoint(600,400))
        np.testing.assert_array_equal(camera(view),before)
        QTest.mouseRelease(view.vtk,Qt.LeftButton,Qt.NoModifier,QPoint(600,400))
        wheel(view);assert view.vtk.wheel_timer.isActive()
        if cancel=='focus':QApplication.sendEvent(view.vtk,QFocusEvent(QEvent.FocusOut))
        else:QTest.keyClick(view.vtk,Qt.Key_Escape)
        assert not view.vtk.wheel_timer.isActive()


def test_ctrl_pick_drag_and_shift_multiselect_do_not_rotate(views,app):
    mint,slope,geometry=views
    for view in (mint,slope):
        before=camera(view);drag(view,Qt.LeftButton,Qt.ControlModifier)
        np.testing.assert_array_equal(camera(view),before)
        view.set_mode('pick');drag(view,Qt.LeftButton,Qt.ShiftModifier)
        np.testing.assert_array_equal(camera(view),before)
    selected=[];slope.strip_picked.connect(lambda strip,shift:selected.append((strip,shift)))
    face=geometry.faces[len(geometry.faces)//2];center=geometry.baseline[face].mean(axis=0)
    slope.renderer.SetWorldPoint(*center,1);slope.renderer.WorldToDisplay();x,y,_=slope.renderer.GetDisplayPoint()
    width,height=slope.vtk.GetRenderWindow().GetSize()
    point=QPoint(round(x*slope.vtk.width()/width),round(slope.vtk.height()-1-y*slope.vtk.height()/height))
    before=camera(slope)
    QTest.mouseClick(slope.vtk,Qt.LeftButton,Qt.ShiftModifier,point);app.processEvents()
    assert selected and selected[-1][1] is True
    np.testing.assert_array_equal(camera(slope),before)


def test_date_controls_and_navigation_preserve_scientific_geometry(views,app):
    mint,slope,geometry=views
    baseline=geometry.baseline.copy();motion=geometry.displacement.copy();valid=geometry.valid.copy()
    drag(slope);wheel(slope);slope.vtk.cancel_drag();before=camera(slope)
    slope.sidebar.show();app.processEvents();slope.sidebar.hide();app.processEvents()
    np.testing.assert_array_equal(camera(slope),before)
    for epoch in (1,2,0):
        slope.set_date(epoch)
        np.testing.assert_array_equal(camera(slope),before)
        shown=vtk_to_numpy(slope.mesh.GetPoints().GetData());expected=geometry.points(epoch)
        np.testing.assert_allclose(shown[np.isfinite(expected).all(axis=1)],expected[np.isfinite(expected).all(axis=1)],rtol=0,atol=1e-9)
        faces=vtk_to_numpy(slope.mesh.GetPolys().GetConnectivityArray()).reshape(-1,3)
        assert np.isfinite(expected[faces]).all(),'Rendering must not bridge masked observations'
    np.testing.assert_array_equal(geometry.baseline,baseline)
    np.testing.assert_array_equal(geometry.displacement,motion)
    np.testing.assert_array_equal(geometry.valid,valid)
