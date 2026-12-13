from pathlib import Path
import os,sys,logging
ROOT=Path(__file__).resolve().parent
if not getattr(sys,'frozen',False):
    sys.path.insert(0,str(ROOT/'vendor'))
    sys.path.insert(0,str(ROOT))

def show_unhandled_error(error):
    from PySide6.QtWidgets import QApplication, QMessageBox
    QMessageBox.critical(None, QApplication.applicationDisplayName(), str(error))


def main():
    if len(sys.argv) > 2 and sys.argv[1] in ('--studio-mcp', '--studio-tool'):
        from satellite_studio_v4.app.project_mcp import main as run_transport
        return run_transport(sys.argv[1:])
    from satellite_studio_v4.app import __version__
    # Test the shipped installer on a clean Windows VM without installing a
    # development interpreter. This calls the same installer as the UI button.
    if '--verify-engine-install' in sys.argv:
        import json, time, traceback
        from satellite_studio_v4.app import engine_install
        output = Path(sys.argv[sys.argv.index('--verify-engine-install') + 1]).resolve()
        output.mkdir(parents=True, exist_ok=True)
        started = time.monotonic()
        report = {'frozen': bool(getattr(sys, 'frozen', False)),
                  'version': __version__, 'status': 'running'}
        try:
            python = engine_install.install()
            report.update(status='passed', python=str(python))
        except Exception:
            report.update(status='failed', error=traceback.format_exc())
        report['elapsed_seconds'] = round(time.monotonic() - started, 3)
        report['install_log'] = str(engine_install.log_path())
        (output / 'install-report.json').write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
        return 0 if report['status'] == 'passed' else 1
    chat_qa = next((flag for flag in ('--desktop-sync-smoke', '--chat-ui-smoke') if flag in sys.argv), None)
    if chat_qa:
        from satellite_studio_v4.app.chat_smoke import isolate
        isolate(Path(sys.argv[sys.argv.index(chat_qa) + 1]).resolve())
    from satellite_studio_v4.app.startup_cache import configure_matplotlib_cache
    configure_matplotlib_cache()
    qa_flag=next((flag for flag in ('--desktop-sync-smoke','--chat-ui-smoke','--selector-smoke','--slope-smoke','--plate-performance-smoke','--mintpy-controls-smoke','--v5-smoke','--locale-smoke','--repair-smoke','--results-smoke','--shutdown-smoke','--engine-smoke','--v4-smoke','--pipeline-smoke','--spatial-smoke','--performance-smoke','--persistence-smoke','--launch-smoke') if flag in sys.argv),None)
    if (qa_flag and not chat_qa) or '--qa' in sys.argv:
        os.environ['SATELLITE_STUDIO_AGENT_CONTROL_DISABLED'] = '1'
    logs=(Path(sys.argv[sys.argv.index(qa_flag)+1]).resolve()/'logs') if qa_flag else Path(os.environ.get('LOCALAPPDATA',str(Path.home())))/'SatelliteStudioV11/logs'
    logs.mkdir(parents=True,exist_ok=True)
    # Keep this handle alive until process exit, including native Qt failures.
    import faulthandler
    fault_stream=(logs/f'fault-{os.getpid()}.log').open('a',encoding='utf-8',buffering=1)
    # Windows also delivers first-chance COM events to the Python handler.
    # Avoid traversing other threads' live Shiboken frames from this callback.
    faulthandler.enable(fault_stream,all_threads=(sys.platform != 'win32'))
    if sys.stdout is None or sys.stderr is None:
        stream=(logs/'runtime.log').open('a',encoding='utf-8',buffering=1)
        if sys.stdout is None:sys.stdout=stream
        if sys.stderr is None:sys.stderr=stream
    from PySide6.QtCore import QCoreApplication,Qt,QSettings,QTimer,QThreadPool
    QCoreApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)
    QCoreApplication.setAttribute(Qt.ApplicationAttribute.AA_DontUseNativeDialogs, False)
    # Use Windows' TLS backend before geospatial libraries load their own
    # OpenSSL DLLs. Otherwise Qt can block in a Windows DLL loader error dialog.
    if sys.platform=='win32':
        from PySide6.QtNetwork import QSslSocket
        if not QSslSocket.setActiveBackend('schannel'):raise RuntimeError('Windows TLS backend is unavailable.')
    from PySide6.QtWebEngineCore import QWebEngineProfile
    from PySide6.QtWidgets import QApplication,QLabel
    app=QApplication(sys.argv);app.setStyle('Fusion');app.setApplicationName('Satellite Studio V11');app.setOrganizationName('SatelliteStudioV11');app.setApplicationVersion(__version__)
    app.setApplicationDisplayName(f"Satellite Studio V{__version__.split('.')[0]}")
    from satellite_studio_v4.app.spatial_controls import install as install_wheel_guard
    install_wheel_guard(app)
    from PySide6.QtGui import QIcon
    app.setWindowIcon(QIcon(str(ROOT / 'assets' / 'studio-v11.ico')))
    from satellite_studio_v4.core.appearance import configure_fonts
    configure_fonts(app)
    logging.basicConfig(filename=logs/'desktop.log',level=logging.INFO,encoding='utf-8')
    def exception_hook(kind,value,tb):
        logging.error('Unhandled exception',exc_info=(kind,value,tb))
        if qa_flag:
            import json,traceback
            out=Path(sys.argv[sys.argv.index(qa_flag)+1]);out.mkdir(parents=True,exist_ok=True)
            (out/'report.json').write_text(json.dumps(dict(status='failed',error=''.join(traceback.format_exception(kind,value,tb)))),encoding='utf-8')
            app.setProperty('qaFailure',True);app.exit(1)
        elif '--qa' in sys.argv:
            import json
            config=json.loads(Path(sys.argv[sys.argv.index('--qa')+1]).read_text(encoding='utf-8'));report=Path(config['output'])/'report.json';report.parent.mkdir(parents=True,exist_ok=True)
            report.write_text(json.dumps(dict(status='failed',error=str(value))),encoding='utf-8');app.setProperty('qaFailure',True)
            print('QA_EXCEPTION',str(value));app.exit(1)
        else:show_unhandled_error(value)
    sys.excepthook=exception_hook
    from satellite_studio_v4.platform import persistence
    app.aboutToQuit.connect(persistence.flush)
    from satellite_studio_v4.app.window import Window
    if qa_flag:
        from satellite_studio_v4.core.main_window import MainWindow
        MainWindow.auto_connect=lambda self:None
        from satellite_studio_v4.platform.data_research import DataResearch
        DataResearch.ensure_profile=lambda self:None
        qa_output=Path(sys.argv[sys.argv.index(qa_flag)+1]).resolve();qa_output.mkdir(parents=True,exist_ok=True)
        state=QSettings(str(qa_output/'ui.ini'),QSettings.Format.IniFormat)
    else:state=QSettings(str(Path(sys.argv[sys.argv.index('--qa')+1]).resolve().parent/'ui.ini'),QSettings.Format.IniFormat) if '--qa' in sys.argv else None
    window=Window(state)
    if chat_qa:
        from satellite_studio_v4.app.chat_smoke import isolate_bootstrap_settings
        isolate_bootstrap_settings(qa_output)
    version_label=window.hub.findChild(QLabel,'hubVersion')
    if version_label:version_label.setText(f'Version {__version__}')
    window.show()
    if qa_flag == '--desktop-sync-smoke':
        from satellite_studio_v4.app.desktop_sync_smoke import start
        QTimer.singleShot(150, lambda: start(app, window, qa_output))
    elif chat_qa:
        from satellite_studio_v4.app.chat_smoke import start
        QTimer.singleShot(150, lambda: start(app, window, qa_output))
    elif '--selector-smoke' in sys.argv:
        from satellite_studio_v4.app.selector_qa import start
        QTimer.singleShot(100,lambda:start(app,window,qa_output))
    elif '--slope-smoke' in sys.argv:
        from satellite_studio_v4.app.slope_qa import start
        QTimer.singleShot(100,lambda:start(app,window,qa_output))
    elif '--plate-performance-smoke' in sys.argv:
        from satellite_studio_v4.app.plate_performance_qa import start
        QTimer.singleShot(100,lambda:start(app,window,qa_output))
    elif '--mintpy-controls-smoke' in sys.argv:
        from satellite_studio_v4.app.mintpy_controls_qa import start
        QTimer.singleShot(100,lambda:start(app,window,qa_output))
    elif '--v5-smoke' in sys.argv:
        from satellite_studio_v4.app.v5_qa import start
        QTimer.singleShot(100,lambda:start(app,window,qa_output))
    elif '--locale-smoke' in sys.argv:
        from satellite_studio_v4.app.localization_qa import start
        QTimer.singleShot(100,lambda:start(app,window,qa_output))
    elif '--repair-smoke' in sys.argv:
        from satellite_studio_v4.app.repair_qa import start
        QTimer.singleShot(100,lambda:start(app,window,qa_output))
    elif '--results-smoke' in sys.argv:
        from satellite_studio_v4.app.results_qa import start
        QTimer.singleShot(100,lambda:start(app,window,qa_output))
    elif '--shutdown-smoke' in sys.argv:
        from satellite_studio_v4.app.shutdown_qa import start
        QTimer.singleShot(100,lambda:start(app,window,qa_output,show_unhandled_error))
    elif '--performance-smoke' in sys.argv:
        from satellite_studio_v4.app.performance_qa import start
        QTimer.singleShot(100,lambda:start(app,window,qa_output))
    elif '--persistence-smoke' in sys.argv:
        from satellite_studio_v4.app.persistence_qa import start
        QTimer.singleShot(100,lambda:start(app,window,qa_output))
    elif '--spatial-smoke' in sys.argv:
        from satellite_studio_v4.app.spatial_qa import start
        QTimer.singleShot(100,lambda:start(app,window,qa_output))
    elif '--pipeline-smoke' in sys.argv:
        from satellite_studio_v4.app.pipeline_qa import start
        python=Path(sys.argv[sys.argv.index('--engine-python')+1])
        input_path=Path(sys.argv[sys.argv.index('--pipeline-input')+1])
        QTimer.singleShot(100,lambda:start(app,window,qa_output,input_path,python))
    elif '--engine-smoke' in sys.argv:
        from satellite_studio_v4.app.engine_qa import start
        python=Path(sys.argv[sys.argv.index('--engine-python')+1])
        QTimer.singleShot(100,lambda:start(app,window,qa_output,python))
    elif '--v4-smoke' in sys.argv:
        from satellite_studio_v4.app.qa import start
        QTimer.singleShot(100,lambda:start(app,window,qa_output))
    elif '--qa' in sys.argv:
        from satellite_studio_v4.input.qa import start
        QTimer.singleShot(100,lambda:start(app,window,sys.argv[sys.argv.index('--qa')+1]))
    elif '--project' in sys.argv:
        def open_project():
            window.load_project(sys.argv[sys.argv.index('--project')+1])
            if '--result' not in sys.argv:
                def restore_saved_work():
                    if getattr(window,'_importing_project',False):
                        QTimer.singleShot(200,restore_saved_work);return
                    if not window.project:return
                    flow=getattr(window.insar,'v4_spatial_workflow',None)
                    if flow and flow.busy():
                        QTimer.singleShot(200,restore_saved_work);return
                    ident=window.project.data.get('v4_last_spatial_record','workspace')
                    path=window.project.root/'spatial_v4'/(str(ident)+'.npz')
                    if path.is_file():window.open_cloud_result(str(window.project.path),str(path))
                QTimer.singleShot(200,restore_saved_work)
            if '--result' in sys.argv and window.project:
                path=Path(sys.argv[sys.argv.index('--result')+1]).resolve()
                if not path.is_file():raise FileNotFoundError(path)
                def open_result():
                    window.open_cloud_result(str(window.project.path),str(path))
                    if '--soil-moisture' in sys.argv:
                        window.insar.result_tabs.setTabText(1,'표층수분 분석 결과')
                        window.insar.result_choice.hide()
                        window.insar.viewer.v2_map.cmap.setCurrentText('YlGnBu')
                    logging.info('Requested result view: %s',path)
                    checks=[0]
                    def report_ready():
                        viewer=window.insar.viewer;checks[0]+=1
                        info=getattr(viewer,'info',None)
                        if info is not None and Path(info.path).resolve()==path and not getattr(viewer,'v2_pending',0):
                            logging.info('Result view ready: %s; tab=%s',path,viewer.tabs.tabText(viewer.tabs.currentIndex()))
                            if '--view-report' in sys.argv:
                                import json
                                destination=Path(sys.argv[sys.argv.index('--view-report')+1]);destination.parent.mkdir(parents=True,exist_ok=True)
                                canvas=viewer.v2_map.canvas;attempts=[0]
                                def map_ready():
                                    attempts[0]+=1
                                    ready=bool(canvas.geo and canvas.wanted and canvas.wanted.issubset(canvas.tiles))
                                    if not ready and attempts[0]<80:QTimer.singleShot(500,map_ready);return
                                    window.grab().save(str(destination.with_suffix('.png')))
                                    destination.write_text(json.dumps(dict(status='passed' if ready else 'failed',file=str(path),
                                        crs=str(canvas.geo[1]) if canvas.geo else None,tiles=len(canvas.tiles),
                                        dataset=viewer.dataset.currentText(),tab=viewer.tabs.tabText(viewer.tabs.currentIndex()),
                                        map_status=viewer.v2_map.map_status.text()),ensure_ascii=False,indent=2),encoding='utf-8')
                                    logging.info('Basemap result view %s: %s','ready' if ready else 'failed',path)
                                    if '--quit-after-report' in sys.argv:QTimer.singleShot(0,app.quit)
                                QTimer.singleShot(500,map_ready)
                        elif checks[0]<60:QTimer.singleShot(500,report_ready)
                        else:logging.error('Result view did not finish loading: %s',path)
                    QTimer.singleShot(500,report_ready)
                QTimer.singleShot(0,open_result)
        QTimer.singleShot(100,open_project)
        if '--launch-smoke' in sys.argv:
            from satellite_studio_v4.app.persistence_qa import observe_launch
            QTimer.singleShot(100,lambda:observe_launch(app,window,qa_output))
    code=app.exec()
    # Keep QObject signal owners alive until outstanding file reads have ended.
    # This also covers V1 background tasks while closing the last project.
    logging.info('Qt event loop finished: code=%s; background workers=%s',code,QThreadPool.globalInstance().activeThreadCount())
    if not QThreadPool.globalInstance().waitForDone(3000 if getattr(window,'_v4_close_request',None) else -1):
        from satellite_studio_v4.app.shutdown import terminate_owned_process
        terminate_owned_process()
    logging.info('Background workers finished; application exiting')
    return 1 if app.property('qaFailure') else code

if __name__=='__main__':
    import multiprocessing
    multiprocessing.freeze_support()
    raise SystemExit(main())

