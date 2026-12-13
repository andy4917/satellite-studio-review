"""Close the real shell during an actual cancellable QThread operation."""
from pathlib import Path
import json,time,traceback,sys
from PySide6.QtCore import QTimer


def check_event_filters(app, window, show_error):
    from PySide6.QtCore import QEvent
    from PySide6.QtWidgets import QMessageBox, QWidgetItem
    from .spatial_controls import install

    item = QWidgetItem(window)
    guard = install(app)
    for event_filter in (guard, window.language):
        assert event_filter.eventFilter(window, item) is False
        assert event_filter.eventFilter(window, QEvent(QEvent.Type.User)) is False
    observed = []
    def dismiss():
        dialog = app.activeModalWidget()
        if isinstance(dialog, QMessageBox):
            observed.append((dialog.windowTitle(), dialog.text()))
            dialog.accept()
    QTimer.singleShot(0, dismiss)
    show_error(RuntimeError('V11 dialog test'))
    assert observed == [('Satellite Studio V11', 'V11 dialog test')], observed
    return ['Ignored QWidgetItem in spatial and language event filters',
            'Accepted ordinary Qt event delivery', 'Verified Satellite Studio V11 error dialog']


def start(app,window,out,show_error):
    out=Path(out);out.mkdir(parents=True,exist_ok=True)
    from satellite_studio_v4.platform.project import Project
    from satellite_studio_v4.analysis.plates import Cancelled
    try:
        event_checks = check_event_filters(app, window, show_error)
        project=Project.create(out/'Project','Close during work QA','insar');window.bind(project)
        w=window.insar
        from PySide6.QtCore import QPointF
        from PySide6.QtGui import QColor
        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import QWidgetItem
        from satellite_studio_v4.core.form_scroll import FormScrollArea
        layout_item = QWidgetItem(w)
        form = w.v4_input.findChild(FormScrollArea)
        assert form.eventFilter(form.widget(), layout_item) is False
        for selector in w.v4_result_ui.selectors:
            assert selector.eventFilter(selector.canvas.viewport(), layout_item) is False
        event_checks.append('Ignored QWidgetItem in data-check forms and result-map selection')
        canvas = w.v3_plates.map
        period = w.v10_studio.periods['rank']
        def draw_labels():
            for i in range(5):
                item = canvas._add_text(str(i), QPointF(i, i), QColor('white'), 17)
                assert item.text() == str(i) and item.scene() is canvas.scene()
        for i in range(60):
            period.bind(('20200101', '20210101' if i % 2 else '20220101'))
            canvas._replace_layer('measured_plates', draw_labels)
        event_checks.append('Rebuilt year choices and redrew five map labels 60 times')
        for key in ('research', 'input', 'results', 'spatial', 'research', 'input'):
            w.v4_go(key)
            assert w.pages.currentWidget() is w.v4_pages[key], key
            if key == 'input':
                w.v4_inputs.setCurrentIndex(1)
                w.v4_inputs.setCurrentIndex(0)
            responded = []
            QTimer.singleShot(0, lambda: responded.append(True))
            QTest.qWait(60)
            assert responded and window.isEnabled() and app.activeModalWidget() is None, key
        event_checks.append('Navigated search, data check, results and spatial screens with a responsive event loop')
        def launch():
            import numpy as np
            from satellite_studio_v4.analysis.plates import PlateGrid
            rng=np.random.default_rng(403)
            grid=PlateGrid(rng.normal(size=(3,55,65)),np.ones((55,65),bool),
                (20,0,520000,0,-20,3800000),'EPSG:32653',('20200101','20200701','20210101'),'m')
            if '--save-close' in sys.argv:
                flow=w.v4_spatial_workflow
                original_save=flow.store.save
                calls=[]
                def delayed_save(*args):
                    calls.append(args[1])
                    if len(calls)==1:time.sleep(9)
                    return original_save(*args)
                flow.store.save=delayed_save
                payload=dict(grid=grid,sectors=grid.sector_ids,boundary=np.zeros(grid.shape,bool),names={1:'Saved area'})
                started=time.monotonic()
                first=flow.enqueue('regions','Close save 1',payload)
                second=flow.enqueue('regions','Close save 2',payload)
                assert flow.writer is not None and len(flow.queue)==1
                def saved_on_close():
                    try:
                        from satellite_studio_v4.app.spatial_store import SpatialStore
                        store=SpatialStore(project.root)
                        headers=store.records()
                        assert {h['id'] for h in headers}=={first,second}
                        for identifier in (first,second):
                            _,loaded=store.load(identifier)
                            assert loaded['grid'].fingerprint()==grid.fingerprint()
                            assert np.array_equal(loaded['boundary'],payload['boundary'])
                        elapsed=time.monotonic()-started
                        assert elapsed>=9 and flow.writer is None and not flow.queue
                        assert calls==['Close save 1','Close save 2'] and not window.isVisible()
                        report=dict(status='passed',seconds=elapsed,saved_records=len(headers),
                            checks=event_checks + ['Two explicit saves remain queued while application closes',
                                    'A save exceeding the eight-second exit timeout completes',
                                    'Both snapshots reopen from disk after the save queue drains'])
                    except Exception:
                        report=dict(status='failed',error=traceback.format_exc())
                    (out/'report.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
                    app.setProperty('qaFailure',report['status']!='passed')
                app.aboutToQuit.connect(saved_on_close)
                window.close()
                return
            w.v3_plates.set_grid_object(grid)
            w.v3_plates._start('groups',dict(grid=grid,default_k=20,start_year=2020,end_year=2020))
            assert w.v3_plates.worker is not None and window.can_switch()
            other=Project.create(out/'Other','Switch during work QA','insar')
            window.bind(other)
            assert window.project is other and w.v3_plates.worker is not None
            window.close_project()
            assert window.insar is None and window.can_switch()
            started=time.monotonic()
            def observed():
                passed=w.v3_plates.worker is None and not window.isVisible()
                report=dict(status='passed' if passed else 'failed',seconds=time.monotonic()-started,
                    checks=event_checks + ['Project switching succeeds while another project computes',
                            'Project close returns to launcher immediately',
                            'Application close cancels a real SKATER worker and exits without a blocking dialog'])
                (out/'report.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
                app.setProperty('qaFailure',not passed)
            app.aboutToQuit.connect(observed)
            window.close()
        QTimer.singleShot(600,launch)
    except Exception:
        (out/'report.json').write_text(json.dumps(dict(status='failed',error=traceback.format_exc())),encoding='utf-8')
        app.setProperty('qaFailure',True);app.quit()
