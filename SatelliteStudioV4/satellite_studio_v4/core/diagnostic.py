"""Opt-in packaged-app smoke test; writes only into the specified output folder."""
import json
from pathlib import Path
from types import SimpleNamespace
from PySide6.QtCore import QTimer
from .engine import RunRequest


def start(app, window, output: str, request_path=None):
    root = Path(output).resolve()
    root.mkdir(parents=True, exist_ok=True)
    state = {'phase': 0, 'errors': []}
    original_results = window.settings.value('results', '')
    request = RunRequest(**json.loads(Path(request_path).read_text(encoding='utf-8'))) if request_path else None
    window.error = state['errors'].append
    window.viewer.error = state['errors'].append
    timer = QTimer(window)
    def end(ok, message):
        timer.stop()
        window.settings.setValue('results', original_results)
        (root/'diagnostic.json').write_text(json.dumps({'ok': ok, 'message': message,
            'tools': len(window.tools.tools), 'gpu':state.get('gpu'), 'deformation':state.get('deformation'), 'errors': state['errors']}, ensure_ascii=False, indent=2), encoding='utf-8')
        window.viewer.terrain.shutdown()
        app.exit(0 if ok else 1)
    def tick():
        if state['errors']:
            end(False, 'GUI error')
            return
        if state['phase'] == 0 and window.python and request and window.viewer.data is None:
            state['phase'] = 2
        elif state['phase'] == 0 and window.python and window.viewer.data is not None:
            window.nav.setCurrentRow(2)
            window.viewer.tabs.setCurrentIndex(0)
            window.grab().save(str(root/'installed-map.png'))
            if window.viewer.slider.maximum() > 0:
                window.viewer.clicked(SimpleNamespace(inaxes=window.viewer.ax, button=1, xdata=60., ydata=80.))
                state['phase'] = 1
            else:
                state['phase'] = 2
        elif state['phase'] == 1 and window.viewer.series is not None:
            window.grab().save(str(root/'installed-timeseries.png'))
            state['phase'] = 2
        elif state['phase'] == 2:
            if request:
                state['phase']=5
            else:
                window.viewer.tabs.setCurrentIndex(2)
                state['phase']=4
        elif state['phase'] == 4 and not window.viewer.terrain.busy:
            terrain=window.viewer.terrain
            if terrain.payload is None:
                end(False,terrain.note.text());return
            # Exercise camera-only navigation in the frozen application too.
            terrain.preset_view('Top (+Z)');terrain.ortho.setChecked(True);terrain.set_zoom(150)
            terrain.save_png(str(root/'installed-top-orthographic.png'))
            terrain.reset_camera();terrain.set_mode('rotate')
            terrain.save_png(str(root/'installed-terrain.png'))
            state['gpu']=terrain.window.ReportCapabilities()
            if window.viewer.slider.maximum()>0:
                window.viewer.slider.setValue(window.viewer.slider.maximum());state['phase']=6
            else:state['phase']=5
        elif state['phase']==6 and not window.viewer.terrain.busy and window.viewer.terrain.payload['index']==window.viewer.slider.maximum():
            terrain=window.viewer.terrain
            if not terrain.payload.get('deformed'):
                end(False,'Expected a vertical estimate from the time-series fixture.');return
            import numpy as np
            from vtkmodules.util.numpy_support import vtk_to_numpy
            p=terrain.payload;good=np.isfinite(p['xyz']).all(axis=2)
            actual=vtk_to_numpy(terrain.mesh.GetPoints().GetData()).reshape(p['xyz'].shape)
            if not good.any() or not np.allclose(actual[:,:,2][good]-p['base_xyz'][:,:,2][good],p['delta_up'][good],atol=1e-9):
                end(False,'Rendered height does not match the unexaggerated vertical estimate.');return
            state['deformation']={'reference':p['reference_date'],'date':p['current_date'],'grid_m':p['grid_spacing_m'],'height_check':'PASS','vertical_range_m':[float(np.nanmin(p['delta_up'])),float(np.nanmax(p['delta_up']))]}
            terrain.save_png(str(root/'installed-deformation-1x.png'))
            terrain.motion_gain.setValue(100);state['phase']=7
        elif state['phase']==7 and not window.viewer.terrain.busy and window.viewer.terrain.payload.get('display_gain')==100:
            terrain=window.viewer.terrain;terrain.fit_view();terrain.save_png(str(root/'installed-deformation-100x.png'))
            terrain.motion_gain.setValue(1);state['phase']=8
        elif state['phase']==8 and not window.viewer.terrain.busy and window.viewer.terrain.payload.get('display_gain')==1:
            window.viewer.terrain.reset_camera();state['phase']=5
        elif state['phase'] == 5:
            state['phase'] = 3
            window.run(request or RunRequest('info.py', [window.viewer.info.path], str(root/'job')))
        elif state['phase'] == 3 and not window.job.active:
            statuses = sorted(((Path(request.cwd) if request else root/'job')/'.satellite-studio').glob('*.status.json'))
            success = bool(statuses) and json.loads(statuses[-1].read_text())['state'] == 'success'
            end(success, 'Packaged GUI + real data + external MintPy info.py')
    timer.timeout.connect(tick)
    timer.start(250)
    QTimer.singleShot(180_000, lambda: end(False, 'Timeout'))
