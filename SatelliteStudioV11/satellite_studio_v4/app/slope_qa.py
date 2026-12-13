"""Offline, isolated GUI smoke test, also runnable from a packaged executable.

Use ``--slope-smoke OUTPUT_DIRECTORY [--slope-source TIMESERIES_H5]``.
The optional real source is opened read-only. Otherwise a synthetic source
with known vertical motion is created inside the isolated QA directory.
"""
from pathlib import Path
import hashlib
import json
import sys
import time
import traceback
import uuid

import h5py
import numpy as np
from PySide6.QtCore import QPoint, QPointF, QTimer, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QComboBox, QDoubleSpinBox, QMessageBox, QPushButton


def start(app, window, out):
    out = Path(out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()
    checks, errors = [], []
    state = dict(step=0, since=started, entered=False, done=False, frames=[])
    previous_hook = sys.excepthook
    sys.excepthook = lambda *args: errors.append(''.join(traceback.format_exception(*args)))
    window.error = errors.append

    # Patch only this isolated QA process, before a workspace can request tiles.
    from satellite_studio_v4.core.area_dialog import AreaMap
    from satellite_studio_v4.app.map_canvas import ProviderGeoRasterCanvas
    AreaMap.refresh_tiles = lambda self: None
    ProviderGeoRasterCanvas.pump = lambda self: None
    from satellite_studio_v4.platform.project import Project

    def progress(label):
        checks.append(label)
        (out/'progress.json').write_text(json.dumps(checks, indent=2), encoding='utf-8')

    def advance(label=None):
        if label:
            progress(label)
        state['step'] += 1
        state['since'] = time.monotonic()

    def digest(path):
        with Path(path).open('rb') as stream:
            return hashlib.file_digest(stream, 'sha256').hexdigest()

    def verify_frame(rgb, mode):
        rgb = np.asarray(rgb).reshape(-1, rgb.shape[-1])[:, :3]
        white = np.count_nonzero(np.all(rgb >= 247, axis=1)) / len(rgb)
        painted = int(np.count_nonzero(np.ptp(rgb, axis=1) > 30))
        frame = dict(mode=mode, pixels=len(rgb), white_fraction=round(white, 4), color_pixels=painted)
        state['frames'].append(frame)
        assert white < .985 and painted > 100, frame
        assert QApplication.activeModalWidget() is None, 'An unexpected modal window is open'

    def verify_2d(view):
        view.canvas.draw()
        verify_frame(np.asarray(view.canvas.buffer_rgba()), '2D')

    def verify_3d(view):
        from vtkmodules.util.numpy_support import vtk_to_numpy
        from vtkmodules.vtkRenderingCore import vtkWindowToImageFilter
        render_window = view.vtk.GetRenderWindow()
        render_window.Render()
        image = vtkWindowToImageFilter()
        image.SetInput(render_window)
        image.SetInputBufferTypeToRGB()
        image.ReadFrontBufferOff()
        image.Update()
        verify_frame(vtk_to_numpy(image.GetOutput().GetPointData().GetScalars()), '3D')
        return image

    def snapshot(name):
        assert window.grab().save(str(out/name))

    def camera_state(panel):
        camera = panel.view.renderer.GetActiveCamera()
        return tuple(camera.GetPosition()) + tuple(camera.GetFocalPoint()) + tuple(camera.GetViewUp()) + (camera.GetParallelScale(),)

    def wheel(widget, pos):
        event = QWheelEvent(QPointF(pos), QPointF(widget.mapToGlobal(pos)), QPoint(), QPoint(0,120),
                            Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False)
        QApplication.sendEvent(widget, event)

    def drag(widget, start_pos, end_pos):
        QTest.mousePress(widget, Qt.LeftButton, Qt.NoModifier, start_pos)
        QTest.mouseMove(widget, end_pos, 20)
        QTest.mouseRelease(widget, Qt.LeftButton, Qt.NoModifier, end_pos)

    def map_position(panel, row, col):
        canvas = panel.map.canvas
        result = canvas.mapFromScene(canvas.source_point(row,col))
        assert canvas.viewport().rect().contains(result), ('Map point outside viewport', row, col, result)
        return result

    def finish(passed, error=None):
        if state['done']:
            return
        state['done']=True
        timer.stop()
        if not passed:
            try:snapshot('failed.png')
            except Exception:pass
        report=dict(status='passed' if passed else 'failed', checks=checks,
                    elapsed_seconds=round(time.monotonic()-started,3), output=str(out),
                    step=state['step'], errors=errors, network='disabled for all QA map canvases',
                    source=str(state.get('path','')), source_sha256=state.get('hash'),
                    source_info=state.get('source_info',{}), frames=state['frames'])
        if error:report['error']=error
        if 'project_path' in state:report['project']=str(state['project_path'])
        (out/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
        print(json.dumps(report,ensure_ascii=False),flush=True)
        sys.excepthook=previous_hook
        if not passed:app.setProperty('qaFailure',True)
        # All asynchronous test work has completed before the success path exits.
        if getattr(window,'insar',None):window.close_project()
        QTimer.singleShot(150,lambda:app.exit(0 if passed else 1))

    def tick():
        if state['entered'] or state['done']:
            return
        state['entered']=True
        try:
            if errors:raise AssertionError('\n'.join(errors))
            if time.monotonic()-state['since']>60:
                panel=state.get('panel')
                raise TimeoutError(f"Slope smoke step {state['step']}: {panel.status.text() if panel else ''}")
            step=state['step']
            if step==0:
                project=Project.create(out/('project-'+uuid.uuid4().hex[:8]),'Slope UI smoke','insar')
                window.bind(project);window.resize(1620,1050);window.language.set_language('ko')
                workspace=window.insar;workspace.error=errors.append;workspace.v4_go('slope')
                panel=workspace.v6_slope;panel.map.basemap.setChecked(False)
                state.update(project_path=project.path,panel=panel)
                assert panel.view is None, 'Opening the slope tab must not construct a VTK viewer'
                if '--slope-source' in sys.argv:
                    path=Path(sys.argv[sys.argv.index('--slope-source')+1]).resolve(strict=True)
                else:
                    path=out/'slope-synthetic.h5'
                    values=np.zeros((3,20,24),dtype=np.float32)
                    values[1]=np.arange(480,dtype=np.float32).reshape(20,24)*-.001
                    values[2]=values[1]*2
                    with h5py.File(path,'w') as f:
                        f.create_dataset('timeseries',data=values)
                        f.create_dataset('date',data=np.array(['20200101','20200113','20200125'],dtype='S8'))
                        f.attrs.update(FILE_TYPE='timeseries',UNIT='m',V3_COMPONENT='up',
                                       X_FIRST=289000,Y_FIRST=4162000,X_STEP=20,Y_STEP=-20,EPSG='32652')
                state.update(path=path,hash=digest(path))
                panel.load_file(str(path));advance('isolated_project_and_lazy_3d')
            elif step==1:
                panel=state['panel']
                if panel.busy() or panel.data is None:return
                assert panel.view is None
                data=panel.data
                assert len(data.dates)>=3 and data.shape[0]>=13 and data.shape[1]>=10
                with h5py.File(state['path'],'r') as f:
                    src=f['timeseries']
                    expected=np.asarray(src[2,4,[4,9]]-src[0,4,[4,9]],dtype=float)
                expected *= {'m':1.,'cm':.01,'mm':.001}[data.info.dataset_units.get('timeseries',data.info.attrs.get('UNIT',''))]
                if data.component=='los':
                    assert data.incidence is not None, 'Read-only LOS QA needs georeferenced incidence angles'
                    angles=data.incidence if np.ndim(data.incidence)==0 else data.incidence[4,[4,9]]
                    expected/=np.cos(np.deg2rad(np.asarray(angles,dtype=float)))
                    panel.assume.setChecked(True)
                assert np.all(np.isfinite(expected)), 'Expected finite values at selected QA cells'
                state.update(expected=expected,source_info=dict(component=data.component,grid_shape=data.shape,
                             dates=len(data.dates),first=data.dates[0],last=data.dates[-1],
                             incidence=data.incidence_origin))
                panel.selector_buttons['pair'].click()
                canvas=panel.map.canvas
                QTest.mouseClick(canvas.viewport(),Qt.LeftButton,Qt.NoModifier,map_position(panel,4,4))
                QTest.mouseClick(canvas.viewport(),Qt.LeftButton,Qt.NoModifier,map_position(panel,4,9))
                assert panel.cells==[(4,4),(4,9)],panel.cells
                panel.run.click();advance('map_mouse_selects_exact_source_cells')
            elif step==2:
                panel=state['panel']
                if panel.busy() or panel.geometry is None or panel._date_pending:return
                assert panel.geometry.mode=='pair'
                metric=panel.geometry.metrics(2)
                assert abs(metric['initial_distance_m']-5*abs(panel.data.transform.a))<.1
                np.testing.assert_allclose([metric['displacement_a_m'][2],metric['displacement_b_m'][2]],
                                           state['expected'],rtol=1e-6,atol=1e-8)
                axes=panel.view.ax;state['pair_xlim']=axes.get_xlim()
                QTest.mouseClick(panel.slider,Qt.LeftButton,Qt.NoModifier,QPoint(panel.slider.width()-3,panel.slider.height()//2))
                advance('pair_geometry_uses_known_native_displacements')
            elif step==3:
                panel=state['panel']
                if panel._date_pending or panel.date_label.text()!=panel.data.dates[-1]:return
                assert panel.view.ax.get_xlim()==state['pair_xlim']
                verify_2d(panel.view)
                snapshot('01-pair-result.png')
                state['pair_view']=panel.view
                # Plot interaction goes through the real Matplotlib Qt canvas.
                canvas=panel.view.canvas;middle=canvas.rect().center()
                before=panel.view.ax.get_xlim();drag(canvas,middle,middle+QPoint(35,15))
                assert panel.view.ax.get_xlim()!=before
                before=panel.view.ax.get_xlim();wheel(canvas,middle)
                assert panel.view.ax.get_xlim()!=before
                panel.show_setup();panel.selector_buttons['range'].click()
                advance('pair_timeline_preserves_axes_and_mouse_pan_wheel_zoom')
            elif step==4:
                panel=state['panel'];canvas=panel.map.canvas
                drag(canvas.viewport(),map_position(panel,3,4),map_position(panel,3,8))
                assert panel.bounds is None,'The first drag must only define the upper line'
                assert panel.selector.phase=='drawing','Release must not lock the upper line'
                QTest.mouseClick(canvas.viewport(),Qt.LeftButton,Qt.NoModifier,map_position(panel,3,8))
                assert panel.selector.phase=='width'
                QTest.mouseClick(canvas.viewport(),Qt.LeftButton,Qt.NoModifier,map_position(panel,12,8))
                assert panel.bounds==(3,13,4,9),panel.bounds
                panel.run.click();advance('map_drag_selects_native_grid_rectangle')
            elif step==5:
                panel=state['panel']
                if panel.busy() or panel.geometry is None or panel.geometry.mode!='range' or panel._date_pending:return
                assert panel.geometry.strip_count==5
                panel.drawer_toggle.click();panel.edit_mode.setChecked(True)
                advance()
            elif step==6:
                panel=state['panel'];view=panel.view
                camera=view.renderer.GetActiveCamera();before=camera.GetPosition()
                middle=view.vtk.rect().center();drag(view.vtk,middle,middle+QPoint(65,30))
                assert camera.GetPosition()==before,'Selection drag must not rotate the camera'
                view.set_mode('rotate');drag(view.vtk,middle,middle+QPoint(65,30))
                assert camera.GetPosition()!=before,'Mouse drag did not rotate the 3D camera'
                before=camera.GetDistance();wheel(view.vtk,middle)
                assert camera.GetDistance()!=before,'Mouse wheel did not zoom the 3D camera'
                state['camera']=camera_state(panel)
                panel.slider.setValue(0);panel.drawer_toggle.click();panel.drawer_toggle.click()
                advance('vtk_mouse_rotate_and_wheel_zoom')
            elif step==7:
                panel=state['panel']
                if panel._date_pending:return
                assert camera_state(panel)==state['camera']
                assert panel.date_label.text()==panel.data.dates[0]
                assert panel.view.mesh.GetNumberOfPoints()>0 and panel.view.mesh.GetNumberOfCells()>0
                assert panel.view.mesh.GetCellData().GetScalars() is not None
                panel.slider.setValue(panel.slider.maximum())
                advance('timeline_and_drawer_preserve_camera_and_native_surface')
            elif step==8:
                panel=state['panel']
                if panel._date_pending:return
                assert panel.date_label.text()==panel.data.dates[-1]
                assert camera_state(panel)==state['camera']
                snapshot('02-range-result.png')
                from vtkmodules.vtkIOImage import vtkPNGWriter
                image=verify_3d(panel.view)
                writer=vtkPNGWriter();writer.SetFileName(str(out/'03-native-3d.png'));writer.SetInputConnection(image.GetOutputPort());writer.Write()
                assert (out/'03-native-3d.png').stat().st_size>2000
                panel.save_state()
                assert digest(state['path'])==state['hash']
                state.update(range_view=panel.view,switch_cycles=0)
                advance('native_3d_png_and_unchanged_source_file')
            elif step==9:
                panel=state['panel'];panel.show_setup();panel.selector_buttons['pair'].click()
                canvas=panel.map.canvas
                QTest.mouseClick(canvas.viewport(),Qt.LeftButton,Qt.NoModifier,map_position(panel,4,4))
                QTest.mouseClick(canvas.viewport(),Qt.LeftButton,Qt.NoModifier,map_position(panel,4,9))
                panel.run.click();advance()
            elif step==10:
                panel=state['panel']
                if panel.busy() or panel.geometry.mode!='pair' or panel._date_pending:return
                assert panel.view is state['pair_view'],'2D view must be reused after 3D'
                assert not state['range_view'].isVisible()
                verify_2d(panel.view)
                panel.slider.setValue(1)
                snapshot('04-pair-after-3d.png')
                panel.show_setup();panel.selector_buttons['range'].click()
                panel.select_bounds((3,4),(12,8));panel.run.click();advance()
            elif step==11:
                panel=state['panel']
                if panel.busy() or panel.geometry.mode!='range' or panel._date_pending:return
                assert panel.view is state['range_view'],'3D window must remain alive across 2D switches'
                assert not state['pair_view'].isVisible()
                verify_3d(panel.view)
                panel.view.set_mode('rotate')
                middle=panel.view.vtk.rect().center()
                drag(panel.view.vtk,middle,middle+QPoint(30,10))
                wheel(panel.view.vtk,middle)
                state['switch_cycles']+=1
                if state['switch_cycles']<3:
                    state['step']=9;state['since']=time.monotonic()
                else:
                    assert digest(state['path'])==state['hash']
                    advance('three_3d_2d_3d_cycles_reuse_native_views_and_preserve_interaction')
            elif step==12:
                window.close_project();advance()
            elif step==13:
                if getattr(window,'_v4_closing_workspaces',{}):return
                finish(True)
        except Exception:
            finish(False,traceback.format_exc())
        finally:
            state['entered']=False

    timer=QTimer(window);timer.setInterval(100);timer.timeout.connect(tick)
    window._slope_smoke_timer=timer
    timer.start()
