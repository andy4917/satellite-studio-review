import os,time,json
os.environ.setdefault('QT_QPA_PLATFORM','windows')
from pathlib import Path
from types import SimpleNamespace
import numpy as np
import h5py
import pytest
from PySide6.QtWidgets import QApplication,QMessageBox
from satellite_studio_v4.platform.project import Project
from satellite_studio_v4.app.slope_data import prepare_input,load_selection
from satellite_studio_v4.app.slope_panel import SlopePanel


@pytest.fixture(scope='module')
def app():return QApplication.instance() or QApplication([])


def wait(app,predicate,timeout=30):
    stop=time.monotonic()+timeout
    while not predicate():
        app.processEvents();time.sleep(.005)
        if time.monotonic()>stop:raise AssertionError('Slope UI wait timed out')
    for _ in range(4):app.processEvents()


def source_file(path,component='up',mask=False):
    path=Path(path);a=np.zeros((3,8,10),dtype='f4');a[1]=np.arange(80).reshape(8,10)*-.001;a[2]=a[1]*2
    with h5py.File(path,'w') as h:
        h.create_dataset('timeseries',data=a);h.create_dataset('date',data=np.array(['20200101','20200113','20200125'],dtype='S8'))
        h.attrs.update(FILE_TYPE='timeseries',UNIT='m',V3_COMPONENT=component,X_FIRST=289000,Y_FIRST=4162000,X_STEP=20,Y_STEP=-20,EPSG='32652')
    return a


@pytest.fixture
def panel(app,tmp_path,monkeypatch):
    from satellite_studio_v4.app.map_canvas import ProviderGeoRasterCanvas
    monkeypatch.setattr(ProviderGeoRasterCanvas,'pump',lambda self:None)
    monkeypatch.setattr(QMessageBox,'question',lambda *args:QMessageBox.Yes)
    project=Project.create(tmp_path/'project','Slope UI QA')
    w=SimpleNamespace(project=project,viewer=SimpleNamespace(info=None),v3_results=SimpleNamespace(key='current'),v3_multi=SimpleNamespace(result=None))
    p=SlopePanel(w,SimpleNamespace());p.resize(1400,900);p.show();p.map.basemap.setChecked(False)
    yield p
    wait(app,lambda:not p.busy());p.shutdown();p.close();p.deleteLater();app.processEvents()


def load(p,app,path):
    p.load_file(str(path));wait(app,lambda:not p.busy());assert p.data is not None,p.status.text()


def test_no_vtk_until_actual_range_analysis_and_exact_pair_motion(panel,app,tmp_path):
    p=panel;path=tmp_path/'timeseries.h5';a=source_file(path)
    assert p.view is None
    load(p,app,path);assert p.view is None
    p.set_selection_mode('pair');p.pick_cell(1,1);p.pick_cell(1,6);p.execute();wait(app,lambda:not p.busy())
    assert p.geometry is not None,p.status.text()
    assert p.geometry.mode=='pair' and p.stack.currentWidget() is p.result
    metric=p.geometry.metrics(2);assert metric['initial_distance_m']==pytest.approx(100,rel=.001)
    np.testing.assert_allclose(metric['displacement_a_m'][2],a[2,1,1],rtol=1e-6)
    np.testing.assert_allclose(metric['displacement_b_m'][2],a[2,1,6],rtol=1e-6)
    before=p.view.ax.get_xlim();p.slider.setValue(2);wait(app,lambda:p.date_label.text()=='20200125')
    assert p.view.ax.get_xlim()==before


def test_los_requires_explicit_assumption_and_incidence(panel,app,tmp_path):
    p=panel;path=tmp_path/'timeseries.h5';source_file(path,'LOS');load(p,app,path)
    p.set_selection_mode('pair');p.pick_cell(1,1);p.pick_cell(1,4);p.execute()
    assert p.geometry is None and '가정' in p.status.text()
    p.assume.setChecked(True);p.incidence_mode.setCurrentIndex(1);p.incidence.setValue(60)
    p.execute();wait(app,lambda:not p.busy());assert p.geometry is not None,p.status.text()
    assert p.source.provenance['vertical_assumption'] is True
    assert p.source.up[2,0,0]==pytest.approx(-.044,rel=1e-6)


def test_range_shared_surface_groups_and_camera_stability(panel,app,tmp_path):
    p=panel;path=tmp_path/'timeseries.h5';source_file(path);load(p,app,path)
    p.set_selection_mode('range');p.select_bounds((1,1),(6,5));p.execute();wait(app,lambda:not p.busy())
    assert p.geometry is not None,p.status.text()
    assert p.geometry.strip_count==5 and p.view is not None
    camera=p.view.renderer.GetActiveCamera();camera.Azimuth(23);camera.Elevation(13);position=camera.GetPosition()
    p.slider.setValue(2);wait(app,lambda:p.date_label.text()=='20200125');assert camera.GetPosition()==position
    p.drawer_toggle.setChecked(True);app.processEvents();assert camera.GetPosition()==position
    p.strip_selected(0);p.strip_selected(1,True);assert p.selected=={0,1};p.create_group();wait(app,lambda:not p.busy())
    assert len(p.groups)==1 and p.groups[0]['strips']==[0,1]
    p.apply_group(p.groups[0],0,4,20,10);wait(app,lambda:not p.busy())
    metrics=p.geometry.metrics(0)['per_strip'];assert metrics[0]['initial_angle_deg']==pytest.approx(np.degrees(np.arctan(.25)),rel=1e-6)
    assert metrics[2]['initial_angle_deg']==pytest.approx(np.degrees(np.arctan(.5)),rel=1e-6)
    assert camera.GetPosition()==position
    assert p.w.project.data['slope_analysis']['groups'][0]['ratio']==.25


def test_mask_and_cropped_coordinates_preserved(tmp_path):
    path=tmp_path/'timeseries.h5';a=source_file(path)
    from satellite_studio_v4.core import raster
    info=raster.inspect(str(path));info.view_mask=np.ones((8,10),bool);info.view_mask[2,3]=False;info.mask_label='QA mask'
    data=prepare_input(view_info=info);source=load_selection(data,(1,5,2,8))
    assert source.up.shape==(3,4,6);assert np.isnan(source.up[:,1,1]).all()
    assert source.transform[2]==289040 and source.transform[5]==4161980
    assert source.provenance['quality_mask']=='QA mask'
    with h5py.File(path) as f:np.testing.assert_array_equal(f['timeseries'][...],a)


def test_saved_mask_group_and_selection_restore(panel,app,tmp_path):
    p=panel;path=tmp_path/'timeseries.h5';source_file(path)
    from satellite_studio_v4.core import raster
    info=raster.inspect(str(path));info.view_mask=np.ones((8,10),bool);info.view_mask[3,3]=False;info.mask_label='QA saved mask'
    p.w.viewer.info=info;p.load_current();wait(app,lambda:not p.busy())
    p.set_selection_mode('pair');p.pick_cell(1,1);p.pick_cell(1,7);p.execute();wait(app,lambda:not p.busy())
    p.slider.setValue(2);wait(app,lambda:p.date_label.text()=='20200125');saved=p.capture();p.w.project.save()
    assert saved['mask_snapshot']
    q=SlopePanel(p.w,SimpleNamespace());q.resize(1200,800);q.show();q.map.basemap.setChecked(False)
    wait(app,lambda:q.geometry is not None and not q.busy())
    assert q.cells==[(1,1),(1,7)] and not q.data.info.view_mask[3,3]
    assert q.slider.value()==2
    q.shutdown();q.close();q.deleteLater()


def test_executed_los_angle_is_saved_not_unexecuted_form_edits(panel,app,tmp_path):
    p=panel;path=tmp_path/'timeseries.h5';source_file(path,'LOS');load(p,app,path)
    p.set_selection_mode('pair');p.pick_cell(1,1);p.pick_cell(1,4);p.assume.setChecked(True)
    p.incidence_mode.setCurrentIndex(1);p.incidence.setValue(40);p.execute();wait(app,lambda:not p.busy())
    p.show_setup();p.incidence.setValue(50);p.assume.setChecked(False)
    saved=p.capture();assert saved['incidence']==40 and saved['assume_vertical'] is True


def test_velocity_uses_explicit_corrected_timeseries_and_spatial_incidence(tmp_path):
    raw=tmp_path/'timeseries.h5';source_file(raw,'LOS')
    corrected=tmp_path/'timeseries_tropHgt_demErr.h5';source_file(corrected,'LOS')
    with h5py.File(corrected,'r+') as h:h.attrs['INCIDENCE_ANGLE']=40
    velocity=tmp_path/'velocity.h5'
    with h5py.File(velocity,'w') as h:
        h.create_dataset('velocity',data=np.zeros((8,10)));h.attrs.update(FILE_TYPE='velocity',UNIT='m/year',FILE_PATH=str(corrected),X_FIRST=289000,Y_FIRST=4162000,X_STEP=20,Y_STEP=-20,EPSG='32652')
    (tmp_path/'inputs').mkdir()
    with h5py.File(tmp_path/'inputs/geometryGeo.h5','w') as h:
        h.create_dataset('incidenceAngle',data=np.full((8,10),60));h.attrs.update(X_FIRST=289000,Y_FIRST=4162000,X_STEP=20,Y_STEP=-20,EPSG='32652')
    data=prepare_input(path=velocity);assert Path(data.info.path)==corrected
    assert np.all(data.incidence==60) and data.incidence_origin['kind']=='geometry'


def test_qt_mouse_rotation_wheel_and_strip_click(panel,app,tmp_path):
    from PySide6.QtTest import QTest
    from PySide6.QtCore import Qt,QPoint,QPointF
    from PySide6.QtGui import QWheelEvent
    p=panel;path=tmp_path/'timeseries.h5';source_file(path);load(p,app,path)
    p.set_selection_mode('range');p.select_bounds((1,1),(6,5));p.execute();wait(app,lambda:not p.busy())
    p.drawer_toggle.setChecked(True);p.edit_mode.setChecked(True);app.processEvents()
    view=p.view;view.vtk.GetRenderWindow().Render()
    center=np.mean(p.geometry.baseline[p.geometry.faces[len(p.geometry.faces)//2]],axis=0)
    view.renderer.SetWorldPoint(*center,1);view.renderer.WorldToDisplay();x,y,_=view.renderer.GetDisplayPoint()
    rw,rh=view.vtk.GetRenderWindow().GetSize();pos=QPoint(round(x*view.vtk.width()/rw),round(view.vtk.height()-y*view.vtk.height()/rh))
    QTest.mouseClick(view.vtk,Qt.LeftButton,Qt.NoModifier,pos);app.processEvents()
    assert p.selected,'A click on the actual rendered surface must select a strip'
    camera=view.renderer.GetActiveCamera();before=camera.GetPosition()
    middle=view.vtk.rect().center();QTest.mousePress(view.vtk,Qt.LeftButton,Qt.NoModifier,middle)
    QTest.mouseMove(view.vtk,middle+QPoint(75,35),20);QTest.mouseRelease(view.vtk,Qt.LeftButton,Qt.NoModifier,middle+QPoint(75,35));app.processEvents()
    assert camera.GetPosition()==before,'Dragging to select must not rotate the scene'
    view.set_mode('rotate');assert not p.edit_mode.isChecked()
    QTest.mousePress(view.vtk,Qt.LeftButton,Qt.NoModifier,middle)
    QTest.mouseMove(view.vtk,middle+QPoint(75,35),20);QTest.mouseRelease(view.vtk,Qt.LeftButton,Qt.NoModifier,middle+QPoint(75,35));app.processEvents()
    assert camera.GetPosition()!=before
    distance=camera.GetDistance()
    wheel=QWheelEvent(QPointF(middle),QPointF(view.vtk.mapToGlobal(middle)),QPoint(),QPoint(0,120),Qt.NoButton,Qt.NoModifier,Qt.NoScrollPhase,False)
    QApplication.sendEvent(view.vtk,wheel);app.processEvents();assert camera.GetDistance()!=distance
    # Windows native VTK windows must be read back into the exported Qt image.
    from PIL import Image
    exported=tmp_path/'slope-result.png';assert p.result_image().save(str(exported))
    rgb=np.array(Image.open(exported).convert('RGB'))
    assert np.count_nonzero((rgb[:,:,0]>160)&(rgb[:,:,1]<100)&(rgb[:,:,2]<120))>100
    assert not view.actor.GetProperty().GetEdgeVisibility(),'Rendering diagonals are not native grid lines'


def test_changed_source_restore_preserves_saved_state_until_new_analysis(panel,app,tmp_path):
    p=panel;path=tmp_path/'timeseries.h5';source_file(path);load(p,app,path)
    p.set_selection_mode('pair');p.pick_cell(1,1);p.pick_cell(1,7);p.execute();wait(app,lambda:not p.busy())
    old=p.capture()
    with h5py.File(path,'r+') as h:h['timeseries'][2,1,1]=-.8
    q=SlopePanel(p.w,SimpleNamespace());q.resize(1200,800);q.show();q.map.basemap.setChecked(False)
    wait(app,lambda:q.data is not None and not q.busy())
    assert q.geometry is None and not q._restoring and '변경' in q.status.text()
    assert q.capture()==old
    q.set_selection_mode('pair');q.pick_cell(2,2);q.pick_cell(2,7);q.execute();wait(app,lambda:not q.busy())
    assert q.geometry is not None,q.status.text()
    assert q.capture()['cells']==[[2,2],[2,7]] and q.capture()['source_stat']!=old['source_stat']
    q.shutdown();q.close();q.deleteLater()
