import os,time,hashlib,csv
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
from pathlib import Path
import numpy as np
import h5py
import pytest
from PySide6.QtWidgets import QApplication,QWidget,QFileDialog
from satellite_studio_v4.platform.project import Project
from satellite_studio_v4.platform.spatial.acceptance import write_h5
from satellite_studio_v4.input.workspace import Workspace
from satellite_studio_v4.app.nisar_results import install_results


@pytest.fixture(scope='module')
def app():return QApplication.instance() or QApplication([])


def wait(app,predicate):
    until=time.monotonic()+20
    while not predicate():
        app.processEvents();time.sleep(.005)
        if time.monotonic()>until:raise AssertionError('Timed out loading result')
    for _ in range(3):app.processEvents()


@pytest.fixture
def workspace(app,tmp_path,monkeypatch):
    from satellite_studio_v4.core.area_dialog import AreaMap
    monkeypatch.setattr(AreaMap,'refresh_tiles',lambda self:None)
    p=Project.create(tmp_path/'project','NISAR results QA');p.data['module']='nisar';p.save()
    w=Workspace(p);window=QWidget();errors=[]
    window.set_focus_view=lambda value:None;window.error=errors.append;window.open_cloud_result=lambda *args:None
    w.v4_go=lambda key:None
    page=install_results(w,window);page.resize(1400,900);page.show()
    w.viewer.v2_map.basemap.setChecked(False);w.native.map.basemap.setChecked(False)
    w.viewer.v2_map.canvas.pump=lambda:None
    w._test_window=window;w._test_errors=errors
    yield w
    wait(app,lambda:not w.busy() and w.viewer.v2_pending==0)
    page.close();w.viewer.terrain.shutdown();w.v3_multi.shutdown();app.processEvents()


def open_series(w,app,tmp_path,soil=False):
    values=np.arange(3*8*10,dtype=float).reshape(3,8,10)/1000
    dates=['20260903','20260915','20260927'];path=tmp_path/('soil_moisture.h5' if soil else 'timeseries.h5')
    write_h5(path,values,'soilMoisture' if soil else 'timeseries','m^3/m^3' if soil else 'm',dates)
    if soil:
        with h5py.File(path,'r+') as h:
            h.attrs.update(FILE_TYPE='soilMoisture',SOURCE='NISAR SME2')
            del h['date'];h.create_dataset('date',data=np.array(['2026-09-03T10:26:07Z','2026-09-15T10:26:07Z','2026-09-27T10:26:07Z'],dtype='S20'))
    w.viewer.set_result_files([path],path.parent,selected=path);w.viewer.open_file(str(path))
    wait(app,lambda:w.viewer.info is not None and Path(w.viewer.info.path)==path and w.viewer.v2_pending==0
         and w.viewer.v2_map.payload is not None and w.viewer.slider.value()==2)
    assert not w._test_errors
    return path,values


def test_shared_result_layout_uses_large_map_drawer_and_last_epoch(workspace,app,tmp_path):
    w=workspace;path,values=open_series(w,app,tmp_path)
    r=w.v3_results;ui=w.v4_result_ui
    assert w.result_tabs.currentIndex()==1 and r.modes.currentIndex()==0
    assert w.viewer.v2_map.canvas.isVisible() and w.viewer.v2_map.canvas.viewport().height()>500
    assert ui.drawer.isHidden() and not ui.actions['combined'].isVisible()
    assert r.sources.count()==1 and r.sources.currentData()=='current'
    ui.toggle.setChecked(True);app.processEvents();assert ui.drawer.isVisible()
    ui.toggle.setChecked(False);app.processEvents();assert ui.drawer.isHidden()
    np.testing.assert_allclose(w.viewer.v2_map.payload['values'],values[-1],rtol=1e-6)


def test_native_product_view_retains_readers_and_collapsible_controls(workspace,app):
    w=workspace
    w.result_mode.setCurrentIndex(0);app.processEvents()
    assert w.result_tabs.currentIndex()==0 and w.native.isVisible()
    assert w.native.map.canvas.viewport().height()>500
    w.native.v6_tools.setChecked(True);app.processEvents();assert w.native.v6_drawer.isVisible()
    assert w.native.files.isVisible() and w.native.layers.isVisible()
    assert w.native.quality.isVisible() and w.native.map.provider_controls.isVisible()
    w.native.v6_tools.setChecked(False);w.result_mode.setCurrentIndex(1);app.processEvents()
    assert w.v3_results.isVisible()


@pytest.mark.parametrize('soil',[False,True])
def test_point_series_export_keeps_original_values_units_and_component(workspace,app,tmp_path,monkeypatch,soil):
    w=workspace;path,values=open_series(w,app,tmp_path,soil)
    digest=hashlib.sha256(path.read_bytes()).hexdigest()
    w.v3_results.los_pick(3,4)
    wait(app,lambda:w.v3_results.series is not None)
    np.testing.assert_allclose(w.v3_results.series[2],values[:,3,4],rtol=1e-6)
    out=tmp_path/'series.csv';monkeypatch.setattr(QFileDialog,'getSaveFileName',lambda *args,**kwargs:(str(out),'CSV'))
    w.v4_result_ui.save_series()
    rows=list(csv.DictReader(out.open(encoding='utf-8-sig')))
    assert [row['date'] for row in rows]==(['2026-09-03T10:26:07Z','2026-09-15T10:26:07Z','2026-09-27T10:26:07Z'] if soil else ['20260903','20260915','20260927'])
    assert {row['component'] for row in rows}==({'soilMoisture'} if soil else {'LOS'})
    assert {row['unit'] for row in rows}==({'m^3/m^3'} if soil else {'m'})
    assert hashlib.sha256(path.read_bytes()).hexdigest()==digest
    assert not hasattr(w.v4_result_ui, 'compare_button')
    if soil:
        assert not w.v4_result_ui.skater.isEnabled()
        assert not w.v3_results.modes.isTabEnabled(1)


def test_product_browser_mask_argument_is_supported(workspace,app,tmp_path):
    w=workspace;path,values=open_series(w,app,tmp_path)
    mask=np.ones(values.shape[-2:],dtype=np.uint8);mask[2,3]=0
    write_h5(path.parent/'maskTempCoh.h5',mask,'mask','1')
    w.v4_result_ui.products.open_path(path,'temporal')
    wait(app,lambda:w.viewer.info is not None and w.viewer.info.mask_mode=='temporal'
         and w.viewer.v2_pending==0 and w.viewer.v2_map.payload is not None
         and getattr(w.viewer,'v2_identity',('', '', ''))[2]==w.viewer.info.mask_label)
    assert np.isnan(w.viewer.v2_map.payload['values'][2,3])


def test_displacement_and_soil_navigation_restore_separate_results(workspace,app,tmp_path):
    w=workspace
    soil=tmp_path/'soil';soil.mkdir();soil_path,_=open_series(w,app,soil,True)
    los=tmp_path/'los';los.mkdir();los_path,_=open_series(w,app,los)
    w.project.data['nisar']={'last_mintpy':w.project.location(los),'last_sme2':w.project.location(soil)}
    w.v6_show_result_kind('displacement');assert w.viewer.info.path==str(los_path)
    w.v6_show_result_kind('soil')
    wait(app,lambda:w.viewer.info is not None and Path(w.viewer.info.path)==soil_path and w.viewer.v2_pending==0)
    assert w.result_tabs.isVisible() and '토양수분' in w.v6_result_caption.text()
    w.result_mode.setCurrentIndex(0);app.processEvents()
    assert w.v6_results_empty.isVisible() and not w.result_tabs.isVisible()
    assert 'SME2' in w.v6_results_empty.text()
    w.v6_show_result_kind('displacement')
    wait(app,lambda:w.viewer.info is not None and Path(w.viewer.info.path)==los_path and w.viewer.v2_pending==0)
    assert w.result_mode.currentIndex()==1 and w.result_tabs.isVisible()
    w.v6_show_result_kind('soil')
    wait(app,lambda:w.viewer.info is not None and Path(w.viewer.info.path)==soil_path and w.viewer.v2_pending==0)
    assert w.result_mode.currentIndex()==0 and w.v6_results_empty.isVisible()
    assert w._v6_opening_kind=='soil'


def test_unanalysed_soil_navigation_never_shows_displacement(workspace,app,tmp_path):
    w=workspace;open_series(w,app,tmp_path)
    w.v6_show_result_kind('displacement');w.v6_show_result_kind('soil');app.processEvents()
    assert w.viewer.info is None and w.viewer.v2_map.payload is None
    assert w.v6_results_empty.isVisible() and '분석 결과가 없습니다' in w.v6_results_empty.text()
    assert not w.result_tabs.isVisible()


def test_generic_change_filename_does_not_override_displacement_units(workspace,app,tmp_path):
    import rasterio
    from rasterio.transform import from_origin
    path=tmp_path/'change_last_minus_first.tif'
    with rasterio.open(path,'w',driver='GTiff',height=8,width=10,count=1,dtype='float32',
        crs='EPSG:32652',transform=from_origin(300000,4100000,20,20)) as ds:
        ds.write(np.ones((8,10),dtype=np.float32),1);ds.set_band_unit(1,'m')
    workspace.viewer.open_file(str(path))
    assert workspace._v6_opening_kind=='displacement'
    wait(app,lambda:workspace.viewer.info is not None and workspace.viewer.v2_pending==0)


def test_async_loaded_kind_syncs_only_when_results_page_is_active(workspace,app,tmp_path,monkeypatch):
    w=workspace;path,_=open_series(w,app,tmp_path,True)
    los=tmp_path/'los';los.mkdir();los_path,_=open_series(w,app,los)
    w.v6_show_result_kind('soil')
    wait(app,lambda:w.viewer.info is not None and Path(w.viewer.info.path)==path and not w.viewer.v2_pending)
    routed=[]
    def go(key):
        routed.append(key);w.v6_show_result_kind('soil' if key=='soil_results' else 'displacement')
    w.v4_go=go
    monkeypatch.setattr(w.pages,'currentWidget',lambda:w.v6_result_page)
    w.viewer.open_file(str(los_path))
    wait(app,lambda:w.viewer.info is not None and Path(w.viewer.info.path)==los_path and not w.viewer.v2_pending)
    assert routed==['results'] and w._v6_result_kind=='displacement'
    routed.clear();other=QWidget();monkeypatch.setattr(w.pages,'currentWidget',lambda:other)
    w.viewer.open_file(str(path))
    wait(app,lambda:w.viewer.info is not None and Path(w.viewer.info.path)==path and not w.viewer.v2_pending)
    assert not routed


def test_explicit_new_result_does_not_inherit_prior_run_display_mask(workspace,app,tmp_path):
    w=workspace;old_dir=tmp_path/'old';old_dir.mkdir();path,values=open_series(w,app,old_dir)
    write_h5(old_dir/'maskTempCoh.h5',np.ones(values.shape[-2:]),'mask','1')
    w.v4_result_ui.products.open_path(path,'temporal')
    wait(app,lambda:w.viewer.info is not None and w.viewer.info.mask_mode=='temporal' and not w.viewer.v2_pending)
    w.v6_show_result_kind('displacement');w.v6_show_result_kind('soil')
    new_dir=tmp_path/'new';new_dir.mkdir();new_path=write_h5(new_dir/'timeseries.h5',values,'timeseries','m',['20260903','20260915','20260927'])
    errors=[];w.viewer.error=errors.append
    w.viewer.open_file(str(new_path));w.v6_show_result_kind('displacement')
    wait(app,lambda:bool(errors) or w.viewer.info is not None and Path(w.viewer.info.path)==new_path and not w.viewer.v2_pending)
    assert not errors
    assert w.viewer.info.mask_mode=='' and w._v6_results_by_kind['displacement']['mask_mode']==''
