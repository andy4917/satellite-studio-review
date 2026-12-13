"""Run native Qt/VTK lifecycle checks in a child process (fatal faults cannot escape)."""
import os
from pathlib import Path
import subprocess
import sys

import pytest


@pytest.mark.parametrize('scenario',['switch_restore','queued_close'])
def test_native_slope_lifecycle(scenario,tmp_path):
    root=Path(__file__).resolve().parents[1]
    env=os.environ.copy();env['QT_QPA_PLATFORM']='windows' if sys.platform=='win32' else 'offscreen'
    env['PYTHONPATH']=os.pathsep.join((str(root),str(root/'vendor'),env.get('PYTHONPATH','')))
    result=subprocess.run([sys.executable,'-X','faulthandler',str(Path(__file__).resolve()),scenario,str(tmp_path)],
                          cwd=root,env=env,capture_output=True,text=True,encoding='utf-8',errors='replace',timeout=120)
    output=result.stdout+'\n'+result.stderr
    assert result.returncode==0,output
    assert 'LIFECYCLE PASS '+scenario in output,output
    for failure in ('Windows fatal exception','failed to get valid pixel format','Failed to initialize OpenGL functions'):
        assert failure not in output,output


def native_probe(scenario,folder):
    import hashlib
    import time
    from types import SimpleNamespace
    import h5py
    import numpy as np
    from PySide6.QtCore import QCoreApplication,QEvent
    from PySide6.QtWidgets import QApplication
    from satellite_studio_v4.app.map_canvas import ProviderGeoRasterCanvas
    from satellite_studio_v4.app.slope_panel import SlopePanel
    from satellite_studio_v4.app.slope_view import PairView,SlopeView3D
    from satellite_studio_v4.platform.project import Project

    app=QApplication([]);ProviderGeoRasterCanvas.pump=lambda self:None

    def events():
        app.processEvents();QCoreApplication.sendPostedEvents(None,QEvent.DeferredDelete);app.processEvents()

    if scenario=='queued_close':
        for _ in range(8):
            view=SlopeView3D();view.resize(900,600);view.show()
            assert view._show_render.isActive()
            # Close before the initial render callback has had an event turn.
            view.vtk.wheel_timer.start(150)
            view.shutdown();view.shutdown()
            assert not view._show_render.isActive() and not view.vtk.wheel_timer.isActive()
            assert not view.initialized and view._closed
            view.resize(950,620);view.update();view.close();view.deleteLater();events()
        print('LIFECYCLE PASS '+scenario,flush=True);return

    source=folder/'timeseries.h5'
    with h5py.File(source,'w') as f:
        f.create_dataset('timeseries',data=np.arange(240,dtype='f4').reshape(3,8,10)*-.001)
        f.create_dataset('date',data=np.array(['20200101','20200113','20200125'],dtype='S8'))
        f.attrs.update(FILE_TYPE='timeseries',UNIT='m',V3_COMPONENT='up',X_FIRST=289000,Y_FIRST=4162000,X_STEP=20,Y_STEP=-20,EPSG='32652')
    digest=hashlib.sha256(source.read_bytes()).digest()
    project=Project.create(folder/'project','Native slope lifecycle')

    def panel():
        owner=SimpleNamespace(project=project,viewer=SimpleNamespace(info=None),
            v3_results=SimpleNamespace(key='current'),v3_multi=SimpleNamespace(result=None))
        p=SlopePanel(owner,SimpleNamespace());p.resize(1280,850);p.show();p.map.basemap.setChecked(False)
        return p

    def wait(p,predicate=None):
        stop=time.monotonic()+20
        while p.busy() or p._date_pending or (predicate is not None and not predicate()):
            events();time.sleep(.005)
            assert time.monotonic()<stop,p.status.text()
        for _ in range(5):events();time.sleep(.01)

    def analyze(p,mode):
        p.show_setup();p.set_selection_mode(mode)
        if mode=='pair':p.pick_cell(1,1);p.pick_cell(1,6)
        else:p.select_bounds((1,1),(6,5))
        p.execute();wait(p)
        assert p.geometry is not None and p.geometry.mode==mode,p.status.text()
        p.drawer_toggle.setChecked(True);events()

    def close(p):
        p.shutdown();p.shutdown();p.close();p.deleteLater();events()

    p=panel();p.load_file(str(source));wait(p)
    analyze(p,'pair');pair=p.view
    assert isinstance(pair,PairView) and SlopeView3D not in p._result_views
    analyze(p,'range');terrain=p.view
    assert isinstance(terrain,SlopeView3D)
    for n in range(10):
        print('switch',n,flush=True)
        terrain.set_mode('rotate');terrain.navigation.orbit(10,10);terrain.navigation_changed()
        p.slider.setValue(2);wait(p)
        analyze(p,'pair')
        assert p.view is pair and not terrain._closed and not terrain.isVisible()
        assert terrain.parent() is p.view_host and pair.parent() is p.view_host
        assert not p.camera_controls.isVisible()
        p.edit_mode.setChecked(False);terrain.mode_changed.emit('pick')
        assert not p.edit_mode.isChecked(), 'Hidden 3D changed the active 2D tools'
        old_gain=terrain.motion_gain.value();p.motion.setValue(7)
        assert terrain.motion_gain.value()==old_gain,'Hidden 3D was redrawn by 2D controls'
        terrain.motion_gain.setValue(11)
        assert p.motion.value()==7,'Hidden 3D changed active 2D scale'
        p.slider.setValue(1);wait(p)
        assert all(w is p or not w.isVisible() for w in QApplication.topLevelWidgets())
        analyze(p,'range')
        assert p.view is terrain and not terrain._closed and not pair.isVisible()
        assert terrain.motion_gain.value()==p.motion.value()
        assert p.camera_controls.isVisible()
    analyze(p,'pair');p.slider.setValue(2);wait(p);p.capture();project.save();close(p)
    assert terrain._closed
    # Restore the saved 2D project in a fresh panel, then revisit both renderers.
    p=panel();wait(p,lambda:p.geometry is not None)
    assert isinstance(p.view,PairView) and p.geometry.mode=='pair' and p.slider.value()==2
    analyze(p,'range');analyze(p,'pair');close(p)
    assert hashlib.sha256(source.read_bytes()).digest()==digest
    print('LIFECYCLE PASS '+scenario,flush=True)


if __name__=='__main__':
    native_probe(sys.argv[1],Path(sys.argv[2]))
