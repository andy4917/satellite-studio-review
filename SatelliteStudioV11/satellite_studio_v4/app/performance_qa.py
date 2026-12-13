"""Isolated full-shell responsiveness smoke test; never opens user projects."""
from pathlib import Path
import json,os,time,traceback,statistics
from PySide6.QtCore import QTimer,QPoint,Qt
from PySide6.QtWidgets import QWidget,QMenu,QMessageBox


def start(app,window,out):
    out=Path(out);out.mkdir(parents=True,exist_ok=True)
    checks=[];timings={};errors=[];heartbeat=[];last=[time.perf_counter()]
    timer=QTimer(window);timer.setInterval(20)
    def beat():
        now=time.perf_counter();heartbeat.append((now-last[0])*1000);last[0]=now
    timer.timeout.connect(beat)
    def settle(seconds=.12):
        deadline=time.perf_counter()+seconds
        while time.perf_counter()<deadline:app.processEvents();time.sleep(.002)
    def measure(action,n=5):
        values=[]
        for _ in range(n):
            start=time.perf_counter();action();values.append((time.perf_counter()-start)*1000)
        return {'median_ms':statistics.median(values),'max_ms':max(values),'samples_ms':values}
    original_hook=__import__('sys').excepthook
    __import__('sys').excepthook=lambda kind,value,tb:errors.append(''.join(traceback.format_exception(kind,value,tb)))
    window.error=errors.append
    try:
        from satellite_studio_v4.platform.project import Project
        window.resize(1600,1000)
        root=out/('Project-'+str(os.getpid()))
        project=Project.create(root,'Whole application performance QA','insar')
        begin=time.perf_counter();window.bind(project);timings['project_bind_ms']=(time.perf_counter()-begin)*1000
        w=window.insar;settle(.8)
        from PySide6.QtGui import QAction
        removed=[a for a in window.findChildren(QAction) if a.property('v4RemovedSave')]
        assert removed and all(not a.isVisible() and a.shortcut().isEmpty() for a in removed)
        assert not window.project_files.save_action.isVisible()
        assert not hasattr(window,'v4_autosave') and not hasattr(window,'v4_external_sync')
        assert not hasattr(window,'v4_save_as')
        assert not w.v4_spatial_workflow.draft_timer.isActive()
        checks.append('Project Save/Save As shortcuts and menus removed; no autosave or external-copy controller')
        # Every destination and spatial subpage is exercised with its actual
        # legacy adapters, rather than measuring a standalone replacement UI.
        routes=['input','research','cloud','palette','plates','moran','plate_compare','results','help']
        timings['navigation']={}
        for route in routes:
            begin=time.perf_counter();w.v4_go(route);app.processEvents()
            timings['navigation'][route]=(time.perf_counter()-begin)*1000
            settle(.15)
            assert w.pages.currentWidget().isVisible(),route
            assert w.v4_sidebar.width()==window.state.value('v82/sidebar_width',210,type=int),route
            if route in ('input','palette','plates','moran','plate_compare','results'):
                page=w.pages.currentWidget();r=page.rect().translated(page.mapTo(window,QPoint()))
                assert window.rect().contains(r),f'{route} extends outside the window: {r}'
        checks.append('All nine destinations open inside the final window; navigation retains its selected width')
        for language in ('en','ko'):
            window.language.actions[language].trigger();settle(.1)
            assert w.v4_palette.language==language
            assert w.v3_plates._language==language
        checks.append('Both language actions update palette and SKATER after navigation')
        w.v4_go('input');settle(.3)
        from satellite_studio_v4.input.language import native
        for language in ('en','ko','en'):
            window.language.actions[language].trigger()
            w.checking=True
            for count in range(1,41):
                w.scan_status.setText(f'Checking pair {count} of 405: input_{count}.tif')
                w.log.appendPlainText(f'Checking pair {count} of 405: input_{count}.tif')
                w.refresh_buttons()
                assert native(w.v4_input.check_status.title,'text')==('Checking data' if language=='en' else '데이터 검사 중')
                assert native(w.v4_input.check_status.progress_label,'text')==f'{count} / 405 '+('checked' if language=='en' else '확인')
                settle(.005)
        w.checking=False;w.scan_status.setText('');w.refresh_buttons();window.language.actions['ko'].trigger()
        # Language changes and closing the progress area post Qt layout events.
        # Drain this deliberate transition before measuring idle stability.
        settle(.8)
        checks.append('120 input/log progress updates retain the selected language before and after translation timers')
        callback=getattr(window.v4_localization,'refresh_visible',window.language.apply)
        timings['periodic_localization']=measure(callback,9)
        timings['widget_count']=len(window.findChildren(QWidget))
        geometry_before=[w.v4_sidebar.geometry().getRect(),w.pages.geometry().getRect()]
        last[0]=time.perf_counter();timer.start();settle(2.2);timer.stop()
        geometry_after=[w.v4_sidebar.geometry().getRect(),w.pages.geometry().getRect()]
        assert geometry_before==geometry_after,(geometry_before,geometry_after)
        timings['idle_heartbeat_ms']={'samples':len(heartbeat),'median':statistics.median(heartbeat),'max':max(heartbeat)}
        checks.append('Final sidebar/page geometry stays stable across idle refreshes')
        window.grab().save(str(out/'whole-window.png'))
        cloud=w.v4_cloud
        if hasattr(cloud,'delete_selected_project'):
            # Only a project made here under the isolated QA root can enter
            # the real Windows recycle operation. User libraries are excluded.
            import uuid
            from PySide6.QtTest import QTest
            assert cloud.root.resolve().is_relative_to(out.resolve())
            disposable=Project.create(cloud.root/('Delete-QA-'+uuid.uuid4().hex),
                                      'Temporary deletion test - 삭제 검수','insar')
            external=out/'External-preserved.txt';external.write_text('Preserve external fixture',encoding='utf-8')
            w.v4_go('cloud')
            deadline=time.perf_counter()+20
            while cloud._scan is not None:
                settle(.03)
                assert time.perf_counter()<deadline,'Cloud scan did not finish'
            cloud.refresh()
            while cloud._scan is not None:
                settle(.03)
                assert time.perf_counter()<deadline,'Cloud scan did not finish'
            item=next(cloud.list.item(i) for i in range(cloud.list.count())
                      if cloud.list.item(i).data(Qt.UserRole).project_path.resolve()==disposable.path.resolve())
            cloud.list.setCurrentItem(item);settle(.1)
            confirmations=[]
            def choose_menu():
                popup=app.activePopupWidget()
                if not isinstance(popup,QMenu):errors.append('Deletion context menu did not open');return
                assert '삭제' in popup.actions()[0].text()
                popup.setActiveAction(popup.actions()[0]);QTest.keyClick(popup,Qt.Key_Return)
            def confirm():
                dialog=app.activeModalWidget()
                if not isinstance(dialog,QMessageBox):errors.append('Deletion confirmation did not open');return
                confirmations.append(dialog.text())
                dialog.grab().save(str(out/'delete-confirmation.png'))
                # Clicking Yes is permitted only for this fresh fixture.
                if str(disposable.root) not in dialog.text():
                    dialog.button(QMessageBox.No).click();errors.append('Unexpected delete target');return
                dialog.button(QMessageBox.Yes).click()
            QTimer.singleShot(30,choose_menu);QTimer.singleShot(100,confirm)
            cloud.context_menu(cloud.list.visualItemRect(item).center())
            deadline=time.perf_counter()+30
            while cloud._delete_job is not None or cloud._scan is not None:
                settle(.03)
                assert not errors,errors
                assert time.perf_counter()<deadline,'Project recycle did not finish'
            assert confirmations and not disposable.root.exists()
            assert external.read_text(encoding='utf-8')=='Preserve external fixture'
            assert project.path.is_file() and not window._v4_deleting_projects
            assert all(cloud.list.item(i).data(Qt.UserRole).project_path!=disposable.path for i in range(cloud.list.count()))
            checks.append('Cloud context menu confirms exact path and recycles only the generated project; external file and open project survive')
            window.grab().save(str(out/'cloud-after-delete.png'))
            # Repeat from inside the selected open project's own Cloud page.
            disposable=Project.create(cloud.root/('Open-Delete-QA-'+uuid.uuid4().hex),'Open project deletion QA','insar')
            window.bind(disposable);opened=window.insar;opened.v4_go('cloud');cloud=opened.v4_cloud
            deadline=time.perf_counter()+30
            while cloud._scan is not None or opened.busy():
                settle(.03);assert time.perf_counter()<deadline
            cloud.refresh()
            while cloud._scan is not None:settle(.03);assert time.perf_counter()<deadline
            item=next(cloud.list.item(i) for i in range(cloud.list.count())
                      if cloud.list.item(i).data(Qt.UserRole).project_path.resolve()==disposable.path.resolve())
            cloud.list.setCurrentItem(item);settle(.1)
            assert not hasattr(window,'v4_save_as') and not hasattr(window,'v4_autosave')
            assert not hasattr(window,'v4_external_sync')
            QTimer.singleShot(100,confirm)
            cloud.delete_selected_project()
            deadline=time.perf_counter()+30
            while disposable.root.exists() or window._v4_deleting_projects:
                settle(.03);assert time.perf_counter()<deadline,'Open project deletion stalled'
            settle(.5)
            assert all(p.path!=disposable.path for p,_ in window.sessions.values())
            assert project.path.is_file() and window.insar is w and external.exists()
            checks.append('Open project deletion succeeds; autosave, Save As and external synchronization are not installed')
        assert not errors,errors
        result={'status':'passed','checks':checks,'timings':timings,'qt_platform':os.environ.get('QT_QPA_PLATFORM','')}
    except Exception:
        result={'status':'failed','checks':checks,'timings':timings,'error':traceback.format_exc(),'events':errors}
    finally:
        timer.stop();__import__('sys').excepthook=original_hook
    (out/'report.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(result,ensure_ascii=True),flush=True)
    app.setProperty('qaFailure',result['status']!='passed');app.exit(0 if result['status']=='passed' else 1)
