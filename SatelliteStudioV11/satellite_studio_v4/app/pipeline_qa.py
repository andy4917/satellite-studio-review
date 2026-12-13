"""Opt-in GUI pipeline verification using actual controls and default analysis settings.

Runs in a fresh output/projects directory and only reads the supplied input and
existing engine. This is not an engine installation test.
"""
from pathlib import Path
import os,sys,json,time,traceback,hashlib
from datetime import datetime


def start(app,window,destination,input_path,python):
    OUT=Path(destination).resolve();OUT.mkdir(parents=True,exist_ok=True)
    check_only = '--check-only' in sys.argv
    PROJECTS=OUT/'projects'
    INPUT=Path(input_path).resolve();PYTHON=Path(python).resolve()
    SOURCE=Path(sys._MEIPASS) if getattr(sys,'frozen',False) else Path(__file__).resolve().parents[2]
    os.environ['SATELLITE_STUDIO_PROJECT_ROOT']=str(PROJECTS)
    os.environ['PYTHONUTF8']='1'
    def save(name,value):
        (OUT/name).write_text(json.dumps(value,ensure_ascii=False,indent=2,default=str),encoding='utf-8')
    def fingerprint(path):
        return hashlib.sha256(path.read_bytes()).hexdigest()
    assert INPUT.is_dir() and PYTHON.is_file()
    input_before={str(p.relative_to(INPUT)):fingerprint(p) for p in INPUT.rglob('*') if p.is_file()}
    save('input-before.json',input_before)
    engine_before=fingerprint(PYTHON)

    from PySide6.QtCore import Qt,QTimer
    from PySide6.QtWidgets import QPushButton,QDialog,QMessageBox
    from . import engine_install as engine
    engine.state_root=lambda:OUT/'engine-state'
    window.hub.location.setText(str(PROJECTS))
    window.resize(1440,960);window.show()
    state={'phase':'create','started':time.monotonic(),'deadline':time.monotonic()+600,
           'finished':False,'job_events':[],'stages':[],'last_pulse':0,'dialogs':[], 'navigation_events':[]}
    timer=QTimer(window);timer.setInterval(200)

    def ui_state():
        w=window.insar
        if not w:return {'project':None,'hub_message':window.hub.message.text()}
        return {'project':str(window.project.path),'python':str(w.python),'engine_status':w.engine_status.text(),
            'checking':w.checking,'preparing':w.preparing,'job_active':w.job.active,'validation_pending':w.validation_pending,
            'scan_status':w.scan_status.text(),'ready':w.v4_input.ready.text(),
            'check_enabled':w.check.isEnabled(),'validate_enabled':w.validate_button.isEnabled(),'start_enabled':w.start.isEnabled(),
            'page':next((key for key,page in w.v4_pages.items() if w.pages.currentWidget() is page),None),
            'nav':w.v4_navigation.currentRow(),'track':w.v3_tracks.active,'orbit':w.v4_input.orbit,
            'track_status':w.v3_tracks.caption.text(),'result_key':w.v3_results.key,
            'viewer_file':str(getattr(getattr(w.viewer,'info',None),'path',''))}

    def stage(label,**extra):
        record={'stage':label,'elapsed_seconds':round(time.monotonic()-state['started'],2),'ui':ui_state(),**extra}
        state['stages'].append(record);save('status.json',state)
        print(json.dumps(record,ensure_ascii=True,default=str),flush=True)
        window.grab().save(str(OUT/(str(len(state['stages'])).zfill(2)+'-'+label+'.png')))

    def defaults():
        w=window.insar
        return {'reference':w.reference_date.currentData(),'endstep':w.endstep.currentData(),
            'memory':w.memory.value(),
            'extra':w.extra_cfg.toPlainText(),'area':w.saved_area()}

    def finish(error=None):
        if state['finished']:return
        state['finished']=True;timer.stop()
        w=window.insar
        if w:
            (OUT/'gui-log.txt').write_text(w.log.toPlainText(),encoding='utf-8')
            save('project-final.json',window.project.data)
            save('final-ui.json',ui_state())
            if w.job.active:
                try:w.job.cancel()
                except Exception:pass
        input_after={str(p.relative_to(INPUT)):fingerprint(p) for p in INPUT.rglob('*') if p.is_file()}
        preserved=input_after==input_before
        engine_preserved=PYTHON.is_file() and fingerprint(PYTHON)==engine_before
        if not preserved or not engine_preserved:error=(error or '')+'\nRead-only input/engine preservation check failed.'
        report={'status':'failed' if error else 'passed','error':error,'elapsed_seconds':round(time.monotonic()-state['started'],2),
            'source':str(SOURCE),'frozen':bool(getattr(sys,'frozen',False)),'project_root':str(PROJECTS),'input':str(INPUT),'input_files':len(input_before),
            'input_preserved':preserved,'engine_executable':str(PYTHON),'engine_preserved':engine_preserved,
            'engine_installation_tested':False,'existing_engine_connection_tested':True,
            'automatic_reference_requested':True,'reference_or_quality_settings_modified':False,
            'stages':state['stages'],'job_events':state['job_events'],'dialogs':state['dialogs'],
            'navigation_events':state['navigation_events']}
        save('report.json',report);save('status.json',state)
        print(json.dumps({'status':report['status'],'report':str(OUT/'report.json'),'error':error},ensure_ascii=True),flush=True)
        if w:
            try:w.viewer.animation.stop();w.viewer.play.setChecked(False)
            except Exception:pass
        app.setProperty('qaFailure',bool(error));app.exit(1 if error else 0)

    window.error=lambda message:finish('Window error: '+str(message))
    sys.excepthook=lambda typ,value,tb:finish(''.join(traceback.format_exception(typ,value,tb)))

    def job_finished(code,cancelled):
        state['job_events'].append({'phase':state['phase'],'exit_code':code,'cancelled':cancelled,
                                    'elapsed_seconds':round(time.monotonic()-state['started'],2)})
        if code or cancelled:finish('Engine process failed: code='+str(code)+', cancelled='+str(cancelled))

    def dismiss_report():
        # Only the explicitly requested read-only report dialog is closed here.
        dialogs=[d for d in app.topLevelWidgets() if isinstance(d,QDialog) and d.isVisible()]
        for dialog in dialogs:
            info={'phase':state['phase'],'class':type(dialog).__name__,'title':dialog.windowTitle()}
            if isinstance(dialog,QMessageBox):info.update(text=dialog.text(),details=dialog.detailedText())
            state['dialogs'].append(info)
            if state['phase']=='check-report' and type(dialog).__name__=='DataCheckDialog':
                dialog.grab().save(str(OUT/'data-check-report.png'));dialog.accept();state['report_dialog_seen']=True
            else:finish('Unexpected modal dialog: '+json.dumps(info,ensure_ascii=False));dialog.reject()

    dialog_timer=QTimer(window);dialog_timer.setInterval(350);dialog_timer.timeout.connect(dismiss_report);dialog_timer.start()

    def step():
        if state['finished']:return
        try:
            now=time.monotonic()
            if now>state['deadline']:raise TimeoutError('Full GUI flow exceeded 10-minute watchdog: '+json.dumps(ui_state(),ensure_ascii=False))
            if now-state['last_pulse']>15:
                state['last_pulse']=now;save('status.json',state)
                print(json.dumps({'pulse':state['phase'],'elapsed':round(now-state['started'],1),'ui':ui_state()},ensure_ascii=True),flush=True)
            phase=state['phase']
            if phase=='create':
                window.hub.name.setText('V4 Full Flow '+datetime.now().strftime('%Y%m%d_%H%M%S'))
                assert window.hub.create.isEnabled(),window.hub.message.text()
                window.hub.create.click()
                assert window.project and window.project.root.resolve().is_relative_to(PROJECTS.resolve())
                w=window.insar;w.error=lambda message:finish('Workspace error: '+str(message))
                w.job.finished.connect(job_finished)
                w.pages.currentChanged.connect(lambda index:state['navigation_events'].append({
                    'elapsed':round(time.monotonic()-state['started'],2),'phase':state['phase'],'index':index,
                    'nav':w.v4_navigation.currentRow(),'page':next((key for key,page in w.v4_pages.items() if w.pages.currentWidget() is page),None),
                    'caller':traceback.format_stack(limit=6)}))
                state['defaults']=defaults();save('defaults.json',state['defaults'])
                assert str(state['defaults']['reference']).lower()=='auto',state['defaults']
                stage('project-created',settings=state['defaults'])
                w.v4_navigation.setCurrentRow(5);w.python_path.setText(str(PYTHON))
                buttons=w.v4_pages['help'].findChildren(QPushButton)
                connect=next(b for b in buttons if 'Connect Engine' in b.text() or '엔진 연결' in b.text())
                assert connect.isEnabled();connect.click();state['phase']='engine'
            elif phase=='engine':
                w=window.insar
                if w.catalog_loading:return
                assert w.python and Path(w.python).resolve()==PYTHON.resolve(),w.engine_status.text()
                assert '70' in w.engine_status.text(),w.engine_status.text()
                stage('engine-connected')
                w.v4_navigation.setCurrentRow(1);w.input_path.setText(str(INPUT))
                assert w.check.isEnabled();w.check.click();state['phase']='check'
            elif phase=='check':
                w=window.insar
                if w.checking:return
                assert w.report and w.report.get('status')=='READY',w.report or w.scan_status.text()
                save('data-check.json',w.report)
                dates = len(w.report.get('dates', []))
                pairs = w.report.get('count', len(w.report.get('pairs', [])))
                if check_only:
                    assert pairs == int(sys.argv[sys.argv.index('--check-only') + 1]), pairs
                    assert dates >= 2, dates
                else:
                    assert dates == 210 and pairs == 405, (dates, pairs)
                    assert w.v4_input.orbit == 'ASC', w.v4_input.orbit
                stage('data-check-ready',pair_count=pairs,date_count=dates)
                state['phase']='check-report';assert w.check_details.isEnabled();w.check_details.click()
            elif phase=='check-report':
                if not state.get('report_dialog_seen'):return
                if check_only:
                    finish();return
                w=window.insar
                assert w.validate_button.isEnabled(),ui_state()
                stage('full-report-opened');state['preflight_events']=len(state['job_events'])
                w.validate_button.click();state['phase']='validate';state['validate_clicked']=now
            elif phase=='validate':
                w=window.insar
                if w.preparing or w.job.active or w.validation_pending:return
                if now-state['validate_clicked']<1:return
                assert len(state['job_events'])>state['preflight_events'],'Validation did not run an engine job'
                assert w.start.isEnabled(),ui_state()
                assert defaults()==state['defaults'],{'before':state['defaults'],'after':defaults()}
                stage('mintpy-validated');state['analysis_events']=len(state['job_events'])
                w.start.click();state['phase']='analysis';state['analysis_clicked']=now
            elif phase=='analysis':
                w=window.insar
                if w.preparing or w.job.active:return
                if now-state['analysis_clicked']<1:return
                if len(state['job_events'])<=state['analysis_events']:return
                folder=w.v3_tracks.state.get('ASC',{}).get('last_run')
                assert folder,'Success callback did not attach a completed ASC run'
                state['run']=str(folder);run=Path(folder)
                assert run.is_relative_to(window.project.root)
                assert (run/'velocity.h5').is_file() and (run/'timeseries.h5').is_file()
                stage('analysis-finished',run=str(run));state['phase']='auto-results';state['result_wait']=now
            elif phase=='auto-results':
                w=window.insar
                if now-state['result_wait']<2:return
                if not getattr(w.viewer,'info',None) or getattr(w.viewer,'v2_pending',0):return
                assert w.pages.currentWidget() is w.v4_pages['results'],ui_state()
                result=Path(w.viewer.info.path)
                assert result.parent.resolve()==Path(state['run']).resolve(),str(result)
                stage('automatic-results',result=str(result))
                import h5py,numpy as np
                stats={}
                for name,dataset in [('timeseries.h5','timeseries'),('timeseries_demErr.h5','timeseries'),('velocity.h5','velocity'),('temporalCoherence.h5','temporalCoherence'),('maskTempCoh.h5','mask'),('maskConnComp.h5','mask')]:
                    path=Path(state['run'])/name
                    if not path.is_file():continue
                    with h5py.File(path,'r') as h:
                        a=h[dataset][:];stats[name]={'shape':list(a.shape),'finite':int(np.isfinite(a).sum()),'nonzero':int(np.count_nonzero(a)),'total':a.size,
                            'min':float(np.nanmin(a)),'max':float(np.nanmax(a)),
                            'reference':{k:str(v) for k,v in h.attrs.items() if k.startswith('REF_')}}
                save('output-quality.json',stats)
                configs={p.name:p.read_text(encoding='utf-8',errors='replace') for p in Path(state['run']).glob('*.cfg')}
                save('run-configs.json',configs)
                w.v4_navigation.setCurrentRow(2);state['phase']='cloud'
            elif phase=='cloud':
                w=window.insar;cloud=w.v4_cloud
                if cloud._scan is not None:return
                rows=[];match=None
                for i in range(cloud.list.count()):
                    entry=cloud.list.item(i).data(Qt.UserRole)
                    rows.append({'row':i,'ready':entry.ready,'project':str(entry.project_path),'result':str(entry.result_path),'run':entry.run_name})
                    if entry.ready and entry.result_path and Path(entry.result_path).parent.resolve()==Path(state['run']).resolve():match=i
                save('cloud-entries.json',rows)
                assert match is not None,'New completed run missing from Cloud: '+str(rows)
                cloud.list.setCurrentRow(match);stage('cloud-new-run-selected',entry=rows[match]);state['phase']='cloud-open';state['cloud_result']=str(cloud.current_entry.result_path)
            elif phase=='cloud-open':
                w=window.insar;assert w.v4_cloud.open_button.isEnabled()
                w.v4_cloud.open_button.click();state['phase']='cloud-result';state['cloud_clicked']=now
            elif phase=='cloud-result':
                w=window.insar
                if now-state['cloud_clicked']<1 or not getattr(w.viewer,'info',None) or getattr(w.viewer,'v2_pending',0):return
                assert w.pages.currentWidget() is w.v4_pages['results'],ui_state()
                assert Path(w.viewer.info.path).resolve()==Path(state['cloud_result']).resolve(),ui_state()
                stage('cloud-result-opened',result=str(w.viewer.info.path));finish()
        except Exception:finish(traceback.format_exc())

    timer.timeout.connect(step);timer.start()
    print(json.dumps({'out':str(OUT),'input_files':len(input_before),'engine':str(PYTHON)},ensure_ascii=True),flush=True)
    return state
