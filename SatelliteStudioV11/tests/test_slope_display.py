import os,time
os.environ.setdefault('QT_QPA_PLATFORM','windows')
from types import SimpleNamespace
import h5py
import numpy as np
import pytest
from matplotlib import colormaps
from PySide6.QtWidgets import QApplication,QMessageBox
from vtkmodules.util.numpy_support import vtk_to_numpy
from satellite_studio_v4.analysis.slope_model import SlopeSource,build_range
from satellite_studio_v4.app.slope_view import SlopeView3D


@pytest.fixture(scope='module')
def app():return QApplication.instance() or QApplication([])


def settle(app,predicate=lambda:True,timeout=20):
    deadline=time.monotonic()+timeout
    while not predicate():
        app.processEvents();time.sleep(.005)
        if time.monotonic()>deadline:raise AssertionError('Slope display wait timed out')
    for _ in range(4):app.processEvents()


@pytest.fixture
def scene(app):
    values=np.zeros((3,6,4),dtype=float)
    values[1]=-.01*np.arange(24).reshape(6,4);values[2]=values[1]*2
    mask=np.ones_like(values,dtype=bool);mask[:,2,2]=False
    source=SlopeSource(values,('20200101','20200113','20200125'),(20,0,289000,0,-20,4162000),'EPSG:32652',valid_mask=mask)
    geometry=build_range(source,(0,6,0,4),'rows',.25)
    view=SlopeView3D();view.resize(1100,700);view.show();settle(app)
    view.set_geometry(geometry);view.set_date(2);settle(app)
    yield view,geometry,source
    view.shutdown();view.close();view.deleteLater();settle(app)


def point_rgb(view):return vtk_to_numpy(view.mesh.GetPointData().GetScalars()).copy()


def test_default_grid_is_native_rectangular_lines_without_triangle_edges(scene):
    view,geometry,_=scene
    assert view.grid.isChecked() and not view.edges.isChecked()
    assert not view.actor.GetProperty().GetEdgeVisibility()
    along,nodes=geometry.metadata['vertex_grid_shape']
    a,b=view._segments.T;ra,ca=np.divmod(a,nodes);rb,cb=np.divmod(b,nodes)
    assert np.all((ra==rb)|(ca==cb)), 'No displayed grid segment may be a triangle diagonal'
    longitudinal=ra!=rb
    assert np.all(ca[longitudinal]%2==0), 'Interpolated strip centrelines are not extra grid boundaries'
    assert np.all(np.abs(ca[~longitudinal]-cb[~longitudinal])==1)
    valid=geometry.valid[2]
    assert view.grid_mesh.GetNumberOfLines()==np.count_nonzero(valid[view._segments].all(axis=1))
    assert view.mesh.GetNumberOfPolys()==np.count_nonzero(geometry.face_valid(2))


def test_height_scale_applies_to_every_actor_but_preserves_model_and_metrics(scene):
    view,geometry,source=scene
    before_up=source.up.copy();before_points=vtk_to_numpy(view.points.GetData()).copy()
    before_metrics=geometry.metrics(2);before_colors=point_rgb(view)
    view.set_selected({1});assert view.selected_mesh.GetNumberOfPolys()>0
    view.baseline.setChecked(True);view.vertical.setValue(3.5)
    actors=(view.actor,view.grid_actor,view.initial_actor,view.selected_actor,*view.end_actors)
    assert all(actor.GetScale()==(1.,1.,3.5) for actor in actors)
    np.testing.assert_array_equal(vtk_to_numpy(view.points.GetData()),before_points)
    np.testing.assert_array_equal(source.up,before_up)
    np.testing.assert_array_equal(point_rgb(view),before_colors)
    assert geometry.metrics(2)==before_metrics


def test_colormap_manual_limits_and_brightness_use_point_colors(scene):
    view,geometry,_=scene;before=point_rgb(view)
    view.slope_cmap.setCurrentText('viridis');assert not np.array_equal(before,point_rgb(view))
    view.slope_auto_range.setChecked(False);view.slope_vmin.setValue(-.6);view.slope_vmax.setValue(.2)
    view.brightness.setValue(100)
    values=geometry.displacement[2,:,2];good=np.isfinite(values)
    expected=(colormaps['viridis'](np.clip((values[good]+.6)/.8,0,1))[:,:3]*255).astype('uint8')
    np.testing.assert_array_equal(point_rgb(view)[good],expected)
    assert view.actor.GetMapper().GetScalarModeAsString()=='UsePointData'
    assert point_rgb(view).shape==(len(geometry.baseline),3)
    assert view.lut.GetRange()==pytest.approx((-.6,.2))
    view.brightness.setValue(180)
    assert not np.array_equal(point_rgb(view)[good],expected)
    assert view.scalarbar.GetVisibility()
    saved=point_rgb(view);view.slope_vmin.setValue(.3)
    assert '최솟값' in view.slope_color_status.text()
    np.testing.assert_array_equal(point_rgb(view),saved)


def test_solid_mode_hides_scalarbar_and_uses_requested_rgb(scene):
    view,geometry,_=scene
    view.brightness.setValue(100);view.solid_rgb=(12,34,56)
    view.slope_color_source.setCurrentIndex(view.slope_color_source.findData('solid'))
    good=geometry.valid[2]
    np.testing.assert_array_equal(point_rgb(view)[good],np.tile((12,34,56),(np.count_nonzero(good),1)))
    assert not view.scalarbar.GetVisibility()
    assert not view.slope_vmin.isEnabled() and view.slope_solid.isEnabled()


def test_solid_mode_does_not_depend_on_an_invalid_scalar_range(scene):
    view,geometry,_=scene
    view.slope_auto_range.setChecked(False);view.slope_vmin.setValue(10);view.slope_vmax.setValue(1)
    view.brightness.setValue(100);view.solid_rgb=(13,35,57)
    view.slope_color_source.setCurrentIndex(view.slope_color_source.findData('solid'))
    assert not view.scalarbar.GetVisibility()
    good=geometry.valid[2]
    np.testing.assert_array_equal(point_rgb(view)[good],np.tile((13,35,57),(np.count_nonzero(good),1)))


def test_height_color_values_ignore_display_exaggeration(scene):
    view,geometry,_=scene
    view.slope_color_source.setCurrentIndex(view.slope_color_source.findData('height'))
    physical_colors=point_rgb(view);physical_range=view.lut.GetRange()
    view.set_date(2,scale=100);view.vertical.setValue(5)
    np.testing.assert_array_equal(point_rgb(view),physical_colors)
    assert view.lut.GetRange()==physical_range
    np.testing.assert_allclose(vtk_to_numpy(view.points.GetData()),np.nan_to_num(geometry.points(2,scale=100)))


def test_manual_display_settings_restore_exact_limits_and_toggles(scene,app):
    view,geometry,_=scene
    saved=dict(height_scale=4.5,brightness=180,color_source='height',cmap='terrain',auto_range=False,
        vmin=-.123456,vmax=.987654,solid_rgb=[123,45,67],grid=False,triangles=False,baseline=True,axes=False)
    view.restore_display(saved);assert view.display_settings()==saved
    other=SlopeView3D();other.resize(900,650);other.show();settle(app)
    other.set_geometry(geometry);other.set_date(2);other.restore_display(view.display_settings())
    assert other.display_settings()==saved
    assert other.lut.GetRange()==pytest.approx((-.123456,.987654))
    assert other.actor.GetScale()==(1.,1.,4.5)
    assert not other.grid_actor.GetVisibility() and other.initial_actor.GetVisibility()
    other.shutdown();other.close();other.deleteLater();settle(app)


def test_panel_motion_control_updates_mesh_and_capture_without_changing_metrics(app,tmp_path,monkeypatch):
    from satellite_studio_v4.app.slope_panel import SlopePanel
    from satellite_studio_v4.app.map_canvas import ProviderGeoRasterCanvas
    from satellite_studio_v4.platform.project import Project
    monkeypatch.setattr(ProviderGeoRasterCanvas,'pump',lambda self:None)
    monkeypatch.setattr(QMessageBox,'question',lambda *a:QMessageBox.Yes)
    path=tmp_path/'timeseries.h5';values=np.zeros((3,8,10),dtype='float32')
    values[1]=-.001*np.arange(80).reshape(8,10);values[2]=2*values[1]
    with h5py.File(path,'w') as h:
        h.create_dataset('timeseries',data=values);h.create_dataset('date',data=np.array(['20200101','20200113','20200125'],dtype='S8'))
        h.attrs.update(FILE_TYPE='timeseries',UNIT='m',V3_COMPONENT='up',X_FIRST=289000,Y_FIRST=4162000,X_STEP=20,Y_STEP=-20,EPSG='32652')
    project=Project.create(tmp_path/'project','Display QA')
    workspace=SimpleNamespace(project=project,viewer=SimpleNamespace(info=None),v3_results=SimpleNamespace(key='current'),v3_multi=SimpleNamespace(result=None))
    panel=SlopePanel(workspace,SimpleNamespace());panel.resize(1400,900);panel.show();panel.map.basemap.setChecked(False)
    panel.load_file(str(path));settle(app,lambda:not panel.busy());assert panel.data is not None
    panel.set_selection_mode('range');panel.select_bounds((1,1),(6,5));panel.execute()
    settle(app,lambda:not panel.busy() and panel.geometry is not None and not panel._date_pending)
    panel.slider.setValue(2);settle(app,lambda:not panel._date_pending)
    metrics=panel.geometry.metrics(2);source=panel.source.up.copy()
    panel.view.motion_gain.setValue(25);settle(app,lambda:not panel._date_pending)
    assert panel.motion.value()==25 and panel.view.motion_scale==25
    np.testing.assert_allclose(vtk_to_numpy(panel.view.points.GetData()),np.nan_to_num(panel.geometry.points(2,scale=25)))
    assert panel.geometry.metrics(2)==metrics
    np.testing.assert_array_equal(panel.source.up,source)
    panel.view.vertical.setValue(3);panel.view.slope_cmap.setCurrentText('coolwarm')
    saved=panel.capture();assert saved['motion_scale']==25 and saved['display3d']['height_scale']==3 and saved['display3d']['cmap']=='coolwarm'
    with h5py.File(path) as h:np.testing.assert_array_equal(h['timeseries'][...],values)
    panel.shutdown();panel.close();panel.deleteLater();settle(app)
