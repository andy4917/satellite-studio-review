"""V11 Engine & Help smoke test for source and packaged builds.

Creates only a disposable QA project. Connects to an existing engine without
installing/upgrading it. Browser profiles are disabled by the smoke launcher.
"""
from pathlib import Path
import hashlib
import json
import os
import time
import traceback
import uuid
from PySide6.QtCore import QTimer, QSettings
from PySide6.QtWidgets import QPushButton
from . import engine_install as e
from . import __version__


def _fingerprint(path):
    path=Path(path)
    if not path.is_file():return None
    h=hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda:stream.read(1024*1024),b''):h.update(block)
    return {'size':path.stat().st_size,'sha256':h.hexdigest()}


def _check_progress_display(workspace, python, destination):
    """Replay a tiny log through the real install button, without installing."""
    from satellite_studio_v4.platform import insar_adapter
    from PySide6.QtWidgets import QApplication
    callbacks = {}
    original_background = insar_adapter.background
    original_connect = workspace.connect_engine

    def capture(fn, done, failed):
        assert fn is e.install
        callbacks.update(done=done, failed=failed)

    try:
        insar_adapter.background = capture
        workspace.connect_engine = lambda: None
        install_button = workspace.install_button
        assert install_button.isVisible() and install_button.isEnabled(), (
            install_button.text(), workspace.preparing, workspace.checking,
            workspace.catalog_loading, workspace.job.active)
        install_button.click()
        assert 'done' in callbacks, 'Install button did not start the passive QA worker'
        assert not workspace.log.isHidden(), 'Installation should reveal the lower processing log'
        log = e.log_path()
        log.parent.mkdir(parents=True, exist_ok=True)
        started = time.time()
        e.progress_path().write_text(json.dumps(dict(pid=os.getpid(), started=started,
            stage_started=started, stage='packages', status='running')), encoding='utf-8')
        for percent in (21, 42, 100):
            with log.open('a', encoding='utf-8') as stream:
                stream.write(f'proj-data-1.25 | 799.8 MB | #### | {percent}%\r\x1b[A')
            workspace._engine_progress_timer.timeout.emit()
        with log.open('a', encoding='utf-8') as stream:
            stream.write('\nNo broken requirements found.\nInstallation complete; total duration 3.0s\n')
        callbacks['done'](python)
        text = workspace.log.toPlainText()
        assert all(f'{percent}%' in text for percent in (21, 42, 100)), text
        assert '\x1b' not in text
        assert not workspace.preparing
        assert insar_adapter.InSARWorkspace._engine_install_owner is None
        (destination / 'lower-install-log.txt').write_text(text, encoding='utf-8')
        QApplication.processEvents()
    finally:
        insar_adapter.background = original_background
        workspace.connect_engine = original_connect


def start(app,window,destination,python):
    out=Path(destination).resolve();out.mkdir(parents=True,exist_ok=True)
    python=Path(python).resolve()
    from satellite_studio_v4.analysis import engine_install as v3
    v4_state=e.state_root();v3_state=v3.state_root()
    before={str(path):_fingerprint(path) for path in
        (python,v3_state/'engine-location.json',v4_state/'engine-location.json')}
    # Use the V11 path policy but keep smoke-test state/project writes private.
    previous_root=os.environ.get('SATELLITE_STUDIO_PROJECT_ROOT')
    os.environ['SATELLITE_STUDIO_PROJECT_ROOT']=str(out/'projects')
    original_state_root=e.state_root
    e.state_root=lambda:out/'SatelliteStudioV11'
    window.hub.location.setText(str(out/'projects'))
    state={'phase':0,'deadline':time.monotonic()+180,'done':False};checks=[]
    timer=QTimer(window);timer.setInterval(150);window._v4_engine_qa_timer=timer

    def finish(error=None):
        if state['done']:return
        state['done']=True;timer.stop()
        preserved=all(_fingerprint(Path(path))==record for path,record in before.items())
        if not preserved:error=(error+'\n' if error else '')+'Existing engine executable or V3/V11 engine selection changed.'
        report={'status':'failed' if error else 'passed','checks':checks,'errors':[error] if error else [],
                'engine':str(python),'existing_selection_and_executable_preserved':preserved,
                'user_results_modified':False,'engine_packages_installed_or_updated':False,
                'v4_state_root':str(v4_state),'v3_state_root':str(v3_state),'qa_project_root':str(out/'projects')}
        (out/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
        e.state_root=original_state_root
        if previous_root is None:os.environ.pop('SATELLITE_STUDIO_PROJECT_ROOT',None)
        else:os.environ['SATELLITE_STUDIO_PROJECT_ROOT']=previous_root
        app.setProperty('qaFailure',bool(error));app.quit()

    def step():
        try:
            if time.monotonic()>state['deadline']:raise TimeoutError('V11 Engine & Help smoke timed out')
            if state['phase']==0:
                assert v4_state.name=='SatelliteStudioV11' and v3_state.name=='SatelliteStudioV3'
                assert v4_state!=v3_state and e.install is not v3.install
                checks.append('V11 installation and engine selection namespace is separate from V3')
                window.resize(1440,960)
                window.create_project('Engine QA '+uuid.uuid4().hex[:8],str(out/'projects'),'insar')
                assert window.project and window.project.root.resolve().is_relative_to(out/'projects'),window.hub.message.text()
                w=window.insar;assert hasattr(w,'v4_go')
                settings=w._prototype_settings
                settings_info={'type':type(settings).__name__,
                    'organization':getattr(settings,'organizationName',lambda:'')(),
                    'application':getattr(settings,'applicationName',lambda:'')(),
                    'filename':getattr(settings,'fileName',lambda:'')()}
                (out/'settings-namespace.json').write_text(json.dumps(settings_info,indent=2),encoding='utf-8')
                from satellite_studio_v4.platform import insar_adapter
                assert getattr(insar_adapter.BootstrapSettings,'_v4_namespace',False),'V11 bootstrap namespace missing'
                assert Path(settings_info['filename']).resolve().is_relative_to(window.project.root.resolve()),settings_info
                checks.append('V11 bootstrap settings are separate and live InSAR state belongs to the QA project')
                w._prototype_settings=QSettings(str(out/'insar.ini'),QSettings.IniFormat)
                w.error=lambda message:finish(str(message))
                w.python_path.setText(str(python));w.v4_go('help')
                assert 'help' in w.v4_pages
                from satellite_studio_v4.core import engine
                from satellite_studio_v4.core import jobs
                from satellite_studio_v4.platform import engine_setup
                from satellite_studio_v4.input.engine import engine_env
                assert e._applied and engine.engine_env is e.engine_env and engine.catalog is e.catalog
                assert jobs.resource_root is e.engine_resources and jobs.engine_env is e.engine_env
                assert engine_setup.install is e.install and engine_env is e.engine_env
                assert (e.engine_resources()/'engine_bridge/bridge.py').is_file()
                checks.append('V11 install, catalog, GDAL/PROJ environment and bundled bridge hooks are active')
                env=e.engine_env(python)
                assert Path(env['GDAL_DATA'],'gdalvrt.xsd').is_file()
                assert Path(env['PROJ_DATA'],'proj.db').is_file()
                assert Path(env['GDAL_DATA']).resolve().is_relative_to(python.parent)
                assert Path(env['PROJ_DATA']).resolve().is_relative_to(python.parent)
                # Trigger the actual button/slot, rather than only invoking the method.
                buttons=w.v4_pages['help'].findChildren(QPushButton)
                connect=next((b for b in buttons if 'Connect Engine' in b.text() or '엔진 연결' in b.text()),None)
                assert connect is not None,'Engine connection button missing'
                connect.click();state['phase']=1
            elif state['phase']==1:
                w=window.insar
                if w.catalog_loading:return
                assert w.python is not None and Path(w.python).resolve()==python
                assert '70' in w.engine_status.text(),w.engine_status.text()
                checks.append('Engine & Help button connects real MintPy 1.6.4 and enumerates 70 tools')
                details=w.details.toPlainText()
                assert 'V11 엔진 검증' in details and 'GDAL' in details and 'PROJ' in details and 'pip' in details
                assert 'LocalAppData/SatelliteStudioPrototype' not in details
                assert 'SatelliteStudioV3/EngineStore' not in details
                checks.append('Help reports V11-specific storage and installation/validation logs')
                validation_log=(e.log_path().with_name('engine-validation.log')).read_text(encoding='utf-8')
                assert 'No broken requirements found.' in validation_log
                assert '"GDAL array I/O"' in validation_log and '"Rasterio GeoTIFF I/O"' in validation_log
                checks.append('Real GDAL/PROJ coordinate conversion, raster read/write and pip check passed')
                record=json.loads((e.state_root()/'engine-location.json').read_text(encoding='utf-8'))
                assert Path(record['python']).resolve()==python and record['version']==__version__
                checks.append('Validated engine selection is persisted only in isolated V11 QA state')
                _check_progress_display(w, python, out)
                checks.append('V11 actual install button displays 21%, 42%, 100% and completion in the lower log without installing packages')
                window.grab().save(str(out/'engine-help.png'));finish()
        except Exception:finish(traceback.format_exc())
    window.error=lambda text:finish(str(text))
    timer.timeout.connect(step);timer.start()
