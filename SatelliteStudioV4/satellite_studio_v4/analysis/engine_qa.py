"""Isolated packaged Engine & Help check; writes only into a supplied QA folder."""
from pathlib import Path
import json,time,traceback,uuid
from PySide6.QtCore import QTimer,QSettings,QThreadPool
from . import engine_install as e


def start(app,window,destination,python):
    out=Path(destination).resolve(); out.mkdir(parents=True,exist_ok=True)
    state={'phase':0,'deadline':time.monotonic()+180,'done':False}; checks=[]
    timer=QTimer(window); timer.setInterval(100); window._engine_qa_timer=timer
    def finish(error=None):
        if state['done']:return
        state['done']=True; timer.stop()
        report={'status':'failed' if error else 'passed','checks':checks,'errors':[error] if error else [],
                'user_results_modified':False,'engine':str(python)}
        (out/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
        app.setProperty('qaFailure',bool(error)); app.quit()
    def step():
        try:
            if time.monotonic()>state['deadline']: raise TimeoutError('Engine QA timed out')
            if state['phase']==0:
                window.resize(1440,960)
                window.create_project('Engine QA '+uuid.uuid4().hex[:8],str(out/'projects'),'insar')
                w=window.insar; assert hasattr(w,'v3_go')
                # The legacy settings setter is global; replace its backing store
                # before making the QA connection so no real user's settings change.
                w._prototype_settings=QSettings(str(out/'insar.ini'),QSettings.Format.IniFormat)
                w.python_path.setText(str(python)); w.v3_go('help')
                assert e._applied
                from satellite_studio_v4.core import engine
                from satellite_studio_v4.platform import engine_setup
                assert engine.engine_env is e.engine_env and engine_setup.install is e.install
                from satellite_studio_v4.input.engine import engine_env
                assert engine_env is e.engine_env
                env=e.engine_env(python)
                assert Path(env['GDAL_DATA'],'gdalvrt.xsd').is_file()
                assert Path(env['PROJ_DATA'],'proj.db').is_file()
                checks.append('V3 patch active in legacy catalog, installer and NISAR subprocess environment')
                w.connect_engine(); state['phase']=1
            elif state['phase']==1:
                w=window.insar
                if w.catalog_loading:return
                assert w.python is not None and Path(w.python)==Path(python)
                assert '70' in w.engine_status.text(),w.engine_status.text()
                checks.append('Real MintPy engine connects and enumerates 70 tools from Engine & Help')
                text=w.details.toPlainText()
                assert 'GDAL' in text and 'PROJ' in text
                assert 'LocalAppData/SatelliteStudioPrototype' not in text
                assert 'SatelliteStudioV3' in text
                checks.append('Help shows corrected V3 engine location and persistent installation log')
                window.grab().save(str(out/'engine-help.png')); finish()
        except Exception:finish(traceback.format_exc())
    window.error=lambda text:finish(str(text))
    timer.timeout.connect(step);timer.start()
