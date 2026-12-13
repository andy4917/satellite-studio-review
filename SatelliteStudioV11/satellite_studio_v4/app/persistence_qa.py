"""Executable regression for explicit, immutable spatial result history."""
from pathlib import Path
from collections import Counter
import hashlib
import json
import os
import sys
import time
import traceback
import numpy as np
from PySide6.QtCore import QEventLoop, QTimer, Qt
from PySide6.QtWidgets import QComboBox, QFileDialog, QMessageBox


def observe_launch(app, window, out):
    """Observe the ordinary --project entry point in a separate process."""
    out = Path(out); timer = QTimer(window); timer.setInterval(100)
    window._launch_probe = timer; deadline = time.monotonic() + 90
    def check():
        w = window.insar
        ready = bool(w and hasattr(w, 'v4_result_catalog') and
                     not w.v4_spatial_workflow.busy() and not w.v4_result_catalog.pending_reads)
        if not ready and time.monotonic() < deadline: return
        timer.stop(); error = None if ready else 'Project did not become ready.'
        result = dict(status='failed' if error else 'passed', error=error,
                      project=str(window.project.path) if window.project else None)
        if ready:
            result['saved_records'] = len(w.v4_spatial_workflow.store.records())
            window.grab().save(str(out/'shortcut-opened.png')); w.shutdown()
        (out/'report.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
        app.setProperty('qaFailure', bool(error)); window.close(); app.quit()
    timer.timeout.connect(check); timer.start()


def start(app, window, out):
    out = Path(out); out.mkdir(parents=True, exist_ok=True)
    checks = []; errors = []; w = None
    stage = sys.argv[sys.argv.index('--persistence-stage')+1] if '--persistence-stage' in sys.argv else ('manage' if '--manager-check' in sys.argv else 'save')
    previous_hook = sys.excepthook
    sys.excepthook = lambda *args: errors.append(''.join(traceback.format_exception(*args)))
    window.error = lambda message: errors.append(str(message))
    def checkpoint(name, **details):
        checks.append(dict(check=name, **details)); print(name, details, flush=True)
        (out/'progress.json').write_text(json.dumps(checks, ensure_ascii=False, indent=2), encoding='utf-8')
    def pump(ms=5):
        loop = QEventLoop(); QTimer.singleShot(ms, loop.quit); loop.exec()
        if errors: raise AssertionError(errors[-1])
    def wait(predicate, timeout=90):
        deadline = time.monotonic()+timeout
        while not predicate():
            pump()
            if time.monotonic()>deadline: raise TimeoutError(checks[-1] if checks else stage)
        pump()
    def idle():
        return not flow.busy() and panel.worker is None and not s.running and cat.pending_reads == 0
    def ids(kind=None):
        return {h['id'] for h in flow.store.records() if kind is None or h['kind']==kind}
    def saved(button, kind, mutate=None):
        before = ids(); assert button.isEnabled(), (kind, button.text())
        button.click()
        if mutate: mutate()
        wait(idle)
        added = ids()-before
        assert len(added)==1, (kind, added)
        ident = added.pop(); header, payload = flow.store.load(ident)
        assert header['kind']==kind, header
        assert cat.choice.currentData()==ident and cat._loaded[0]['id']==ident
        return ident, payload
    def digest(path): return hashlib.sha256(Path(path).read_bytes()).hexdigest()
    def display_all(records, export=False):
        cat.refresh(); wait(lambda:cat.pending_reads==0)
        visible={cat.choice.itemData(index) for index in range(cat.choice.count()) if cat.choice.itemData(index)}
        assert visible=={row['id'] for row in records}, (visible, records)
        for header in records:
            ident = header['id']; index = cat.choice.findData(ident); assert index>=0
            cat.choice.setCurrentIndex(index); wait(lambda:cat.pending_reads==0)
            assert cat._loaded and cat._loaded[0]['id']==ident, cat.status.text()
            view = cat.spatial
            for number in range(view.layer.count()):
                view.layer.setCurrentIndex(number); pump(); view.plot.draw()
            if export and header['kind'] in ('comparison','skater'):
                csv_path=out/(ident+'.csv'); png_path=out/(ident+'.png')
                original=QFileDialog.getSaveFileName
                try:
                    QFileDialog.getSaveFileName=lambda *args,**kwargs:(str(csv_path),'')
                    view.save_csv(); assert csv_path.is_file() and csv_path.stat().st_size>30
                    QFileDialog.getSaveFileName=lambda *args,**kwargs:(str(png_path),'')
                    view.save_png(); assert png_path.is_file() and png_path.stat().st_size>1000
                finally: QFileDialog.getSaveFileName=original
        checkpoint('every_saved_record_selects_and_renders', records=len(records), exports=export)
    def manager_ids():
        return {cat.manager_list.item(i).data(Qt.UserRole) for i in range(cat.manager_list.count())}
    def select_manager(selected_ids):
        selected_ids=list(selected_ids)
        first=next(cat.manager_list.item(i) for i in range(cat.manager_list.count())
                   if cat.manager_list.item(i).data(Qt.UserRole)==selected_ids[0])
        cat.manager_list.setCurrentItem(first)
        cat.manager_list.clearSelection()
        for i in range(cat.manager_list.count()):
            item=cat.manager_list.item(i); item.setSelected(item.data(Qt.UserRole) in selected_ids)
        pump()
        assert {item.data(Qt.UserRole) for item in cat.manager_list.selectedItems()}==set(selected_ids)
    def relative_hashes(paths):
        return {str(path.relative_to(out)):digest(path) for path in paths if path.is_file()}
    try:
        from satellite_studio_v4.platform.project import Project
        from satellite_studio_v4.analysis.plates import PlateGrid
        from .minimal_storage import SessionStore
        project = Project.open(out/'project') if stage in ('reopen','manage','managed_reopen') else Project.create(out/'project','Saved spatial results','insar')
        window.bind(project); window.resize(1500,950)
        w=window.insar; flow=w.v4_spatial_workflow; panel=w.v3_plates; s=w.spatial
        cat=w.v4_result_catalog; palette=w.v4_palette; compare=w.v4_plate_compare
        wait(idle)
        for canvas in (palette.canvas,panel.map,cat.spatial.canvas): canvas.set_basemap(False)
        if stage=='manage':
            w.v4_go('spatial_results'); cat.refresh(); wait(idle)
            original_ids=ids(); assert len(original_ids)==9
            assert manager_ids()==original_ids
            assert not cat.manager.isHidden(), 'Saved result manager should start open.'
            selected_before=set(sorted(original_ids)[:2]); select_manager(selected_before)
            cat.manager_toggle.click(); pump(); assert cat.manager.isHidden()
            for language in ('en','ko'):
                window.language.set_language(language); cat.refresh(); wait(idle)
                assert cat.manager.isHidden() and not cat.manager_toggle.isChecked()
                assert manager_ids()==original_ids
                assert {item.data(Qt.UserRole) for item in cat.manager_list.selectedItems()}==selected_before
                assert cat.manager_heading.text()==('Analysis result manager' if language=='en' else '분석결과 관리')
                assert cat.manager_toggle.text()==cat.manager_heading.text()
                assert cat.manager_open.text()==('Open result' if language=='en' else '결과 열기')
                assert cat.manager_delete.text()==('Delete selected' if language=='en' else '선택 삭제')
            cat.manager_toggle.click(); pump(); assert not cat.manager.isHidden()
            expected=json.loads((out/'expected.json').read_text(encoding='utf-8'))
            active_id=expected['representatives']['skater']
            select_manager([active_id]); assert cat.manager_open.isEnabled()
            cat.manager_open.click(); wait(idle)
            assert cat._loaded and cat._loaded[0]['id']==active_id
            checkpoint('manager_lists_all_results_toggles_and_preserves_collapse_on_language_refresh')

            native_hashes={p.name:digest(p) for p in flow.store.root.glob('*.npz')}
            native_headers={r['id']:r for r in flow.store.records()}
            legacy_entries=flow.store.saved_moran(); assert len(legacy_entries)==1
            legacy_id,legacy_path=legacy_entries[0][0]['id'],legacy_entries[0][1]
            # Native shared grids, scientific input fixtures and an exported
            # Moran bundle must never be removed by result-list maintenance.
            protected=relative_hashes([*flow.store.root.joinpath('grids').glob('*.npz'),
                *out.joinpath('fixtures').rglob('*'),*legacy_path.parent.rglob('*')])
            select_manager([active_id,legacy_id])
            ask=QMessageBox.question; questions=[]
            def reject_delete(*args,**kwargs):
                questions.append(args); return QMessageBox.No
            QMessageBox.question=reject_delete
            try: cat.delete_selected(confirm=True)
            finally: QMessageBox.question=ask
            wait(idle)
            assert questions and ids()==original_ids and manager_ids()==original_ids
            assert {p.name:digest(p) for p in flow.store.root.glob('*.npz')}==native_hashes
            checkpoint('cancel_multidelete_keeps_all_results_and_files')

            preserved_id=expected['representatives']['comparison']; select_manager([preserved_id])
            original_delete=flow.store.delete
            def fail_delete(*args,**kwargs): raise OSError('QA injected delete failure')
            flow.store.delete=fail_delete
            try: outcome=cat.delete_selected(confirm=False)
            finally: flow.store.delete=original_delete
            wait(idle)
            assert preserved_id in outcome['failed'] and not outcome['deleted'],outcome
            assert ids()==original_ids and manager_ids()==original_ids
            assert 'QA injected delete failure' in cat.manager_status.text()
            assert {p.name:digest(p) for p in flow.store.root.glob('*.npz')}==native_hashes
            checkpoint('failed_delete_is_reported_and_preserves_records')

            # Delay an already-read payload so deletion is guaranteed to happen
            # before this asynchronous result is delivered to the GUI thread.
            import threading
            entered=threading.Event(); release=threading.Event(); original_load=cat.load_record
            def delayed_load(record_id):
                payload=original_load(record_id)
                if record_id==active_id:
                    entered.set()
                    if not release.wait(30): raise TimeoutError('QA load gate was not released.')
                return payload
            cat.load_record=delayed_load
            try:
                cat.choice.setCurrentIndex(cat.choice.findData(active_id)); cat.selected()
                wait(entered.is_set); assert cat.pending_reads>0
                select_manager([active_id,legacy_id])
                outcome=cat.delete_selected(confirm=False)
                assert set(outcome['deleted'])=={active_id,legacy_id} and not outcome['failed'],outcome
            finally:
                release.set(); cat.load_record=original_load
            wait(idle)
            remaining=original_ids-{active_id,legacy_id}
            assert ids()==remaining and manager_ids()==remaining
            assert cat.choice.currentData() not in (active_id,legacy_id)
            assert not cat._loaded or cat._loaded[0]['id'] in remaining
            assert not (flow.store.root/(active_id+'.npz')).exists()
            assert legacy_path.is_file(), 'Explicitly exported Moran bundle should be retained.'
            assert {r['id'] for r in SessionStore(project.root,Project.open(project.path)).records()}==remaining
            assert not SessionStore(project.root,Project.open(project.path)).saved_moran()
            for ident in remaining:
                header,payload=flow.store.load(ident)
                assert header==native_headers[ident]
                assert digest(flow.store.root/(ident+'.npz'))==native_hashes[ident+'.npz']
            for path,sha in protected.items(): assert digest(out/path)==sha
            checkpoint('multi_delete_active_and_legacy_results_discards_late_load_and_preserves_sources')
            display_all(flow.store.records())
            managed=dict(pid=os.getpid(),ids=sorted(remaining),deleted=[active_id,legacy_id],headers={r['id']:r for r in flow.store.records()},
                native_hashes={p.name:digest(p) for p in flow.store.root.glob('*.npz')},protected=protected)
            (out/'managed-expected.json').write_text(json.dumps(managed,ensure_ascii=False,indent=2),encoding='utf-8')
            cat.set_manager_visible(True); pump()
            window.grab().save(str(out/'manager-open.png'))
            cat.set_manager_visible(False); cat.refresh(); wait(idle); assert cat.manager.isHidden()
            checkpoint('managed_history_is_ready_for_fresh_process_verification',remaining=len(remaining))
        elif stage=='managed_reopen':
            expected=json.loads((out/'managed-expected.json').read_text(encoding='utf-8'))
            assert expected['pid']!=os.getpid()
            fresh=SessionStore(project.root,project)
            assert {r['id'] for r in fresh.records()}==set(expected['ids'])
            assert not fresh.saved_moran()
            for name,sha in expected['native_hashes'].items(): assert digest(fresh.root/name)==sha
            for path,sha in expected['protected'].items(): assert digest(out/path)==sha
            assert {r['id']:r for r in fresh.records()}==expected['headers']
            cat.refresh(); wait(idle); assert manager_ids()==set(expected['ids'])
            display_all(fresh.records())
            checkpoint('new_process_keeps_deletions_remaining_results_and_protected_files')
            select_manager(expected['ids'])
            outcome=cat.delete_selected(confirm=False); wait(idle)
            assert set(outcome['deleted'])==set(expected['ids']) and not outcome['failed'],outcome
            assert not ids() and not manager_ids()
            assert cat.choice.currentData() is None and cat._loaded is None
            assert cat.stack.currentWidget() is cat.base
            assert cat.spatial.payload is None
            assert not SessionStore(project.root,Project.open(project.path)).records()
            for path,sha in expected['protected'].items(): assert digest(out/path)==sha
            checkpoint('delete_all_returns_empty_view_and_keeps_source_grids_and_exports')
        elif stage=='reopen':
            expected=json.loads((out/'expected.json').read_text(encoding='utf-8'))
            assert expected['pid']!=os.getpid(), 'Reopen must be a separate process.'
            fresh=SessionStore(project.root, project)
            assert {r['id'] for r in fresh.records()}==set(expected['ids'])
            for name,sha in expected['hashes'].items(): assert digest(fresh.root/name)==sha
            display_all(fresh.records())
            checkpoint('new_process_retains_all_records_and_original_bytes')
            for kind in ('regions','skater','comparison'):
                ident=expected['representatives'][kind]
                cat.choice.setCurrentIndex(cat.choice.findData(ident)); wait(idle)
                cat.resume(); wait(idle)
                if kind=='regions': assert palette.model.names
                elif kind=='skater':
                    assert panel.stations and panel.plan is not None
                    assert np.any(panel.grouping['labels']>0)
                else:
                    assert compare.comparison is not None
                    assert compare.csv_path and not compare.csv_path.exists(), 'Fixture CSV should be unavailable.'
            checkpoint('saved_regions_skater_and_comparison_resume_after_restart_without_source_csv')
        else:
            dates=('20200101','20200201','20200301','20200401','20200501')
            rng=np.random.default_rng(404); shape=(20,22)
            values=np.cumsum(rng.normal(0,.002,(5,*shape)),axis=0)
            grid=PlateGrid(values,np.ones(shape,bool),(20,0,520000,0,-20,3800000),'EPSG:32653',dates,'m',np.ones(shape,int))
            palette.set_grid(grid); w.v4_go('palette')
            from .spatial_canvas import stroke_segment
            corners=[(2,2),(2,18),(16,18),(16,2),(2,2)]; cells=[]
            for a,b in zip(corners,corners[1:]): cells.extend(stroke_segment(a,b))
            palette.canvas.paint_stroke(cells,False,1); pump()
            assert len(palette.model.names)==1
            before=ids(); palette.apply_button.click(); wait(idle)
            added=ids()-before; assert len(added)==1
            region_first=added.pop(); original=flow.store.load(region_first)[1]
            assert flow.store.header(region_first)['kind']=='regions'
            name_id=next(iter(palette.model.names)); palette.model.rename(name_id,'Edited region')
            palette.changed.emit(palette.export_state()); pump()
            assert len(ids('regions'))==1, 'Palette edits unexpectedly saved over history.'
            region_second,new= saved(palette.analysis_save_button,'regions')
            assert flow.store.load(region_first)[1]['palette_state']==original['palette_state']
            assert new['palette_state']!=original['palette_state']
            checkpoint('apply_and_save_create_two_immutable_region_results')

            w.v4_go('plates'); panel.k.setValue(1); before=ids()
            panel.group_button.click(); wait(lambda:panel.worker is None)
            assert panel.grouping is not None, panel.report.toPlainText()
            assert ids()==before, 'Grouping was saved without pressing Save analysis result.'
            panel.edit_mode.setCurrentIndex(panel.edit_mode.findData('add')); panel.radius.setValue(55)
            panel._cell_clicked(7,7); wait(lambda:panel.worker is None)
            assert len(panel.stations)==1 and panel.plan is not None
            assert ids()==before, 'Manual plate changes were saved automatically.'
            labels=panel.grouping['labels'].copy(); first_name=panel.stations[0]['name']
            skater_first,first= saved(panel.analysis_save_button,'skater',lambda:panel.stations[0].update(name='Changed immediately after save'))
            assert first['stations'][0]['name']==first_name
            np.testing.assert_array_equal(first['grouping']['labels'],labels)
            assert first['plan'] is not None and first['panel_state']['stations']
            panel.station_choice.setCurrentIndex(0); panel.station_radius.setValue(95); panel.apply_radius.click()
            wait(lambda:panel.worker is None)
            assert len(ids('skater'))==1
            skater_second,second=saved(panel.analysis_save_button,'skater')
            assert second['stations'][0]['radius_m']==95 and first['stations'][0]['radius_m']==55
            assert flow.store.load(skater_first)[1]['stations'][0]['name']==first_name
            checkpoint('manual_region_and_plates_save_complete_plan_and_freeze_at_click')

            from satellite_studio_v4.platform.spatial.acceptance import fixture_inputs,config
            fixture=fixture_inputs(out/'fixtures'); layer,params=config('S008',fixture)
            s.method.setCurrentIndex(s.method.findData('S008')); s.checked_layer=layer; s.layer=layer; s.method_changed()
            for name,field in s.fields.items():
                if name not in params: continue
                if isinstance(field,QComboBox): field.setCurrentIndex(field.findData(params[name]))
                else: field.setText(str(params[name]))
            s.fields['permutations'].setText('19'); s.refresh_buttons(); w.v4_go('moran')
            before=ids(); s.run_button.click(); wait(lambda:not s.running)
            assert s.result is not None and ids()==before
            z=s.result['arrays']['z'].copy()
            moran_first,first=saved(s.save_button,'moran',lambda:s.result['arrays']['z'].__setitem__(0,12345.))
            np.testing.assert_array_equal(first['result']['arrays']['z'],z)
            s.fields['permutations'].setText('0'); s.run_button.click(); wait(lambda:not s.running)
            assert len(ids('moran'))==1
            moran_second,second=saved(s.save_button,'moran')
            np.testing.assert_array_equal(flow.store.load(moran_first)[1]['result']['arrays']['z'],z)
            checkpoint('moran_rerun_does_not_replace_saved_result_and_each_save_is_distinct')
            s.save_result(); wait(lambda:not s.running)
            legacy=SessionStore(project.root,project).saved_moran()
            assert len(legacy)==1
            legacy_header,legacy_payload=SessionStore(project.root,project).load(legacy[0][0]['id'])
            assert legacy_payload['result']['report']['method_id']=='S008'
            checkpoint('legacy_explicit_moran_bundle_remains_readable')

            csv_path=out/'plate-input.csv'
            csv_path.write_text('gauge_id,date,ground_mm,is_actual\nP1,20200101,0,1\nP1,20200201,11,0\nP1,20200301,22,\nP1,20200401,33,1\nP1,20200501,44,1\n',encoding='utf-8')
            w.v4_go('plate_compare'); compare.plate_sign.setCurrentIndex(compare.plate_sign.findData('down'))
            compare.actual_only.setChecked(False)
            compare.set_insar(dates,[0,-.01,-.02,-.03,-.04],unit='m',component='UP',metadata=dict(row=7,col=7,source='QA current cell'))
            assert compare.load_csv(csv_path) and compare.comparison is not None
            before=ids(); expected_ground=compare.comparison['ground_mm'].copy()
            compare_first,first=saved(compare.analysis_save_button,'comparison',lambda:compare.comparison['ground_mm'].__setitem__(0,999.))
            np.testing.assert_array_equal(first['comparison']['ground_mm'],expected_ground)
            assert first['comparison']['flags']==[True,False,None,True,True]
            compare.reference.setCurrentIndex(compare.reference.findData('2020-03-01')); pump()
            assert len(ids('comparison'))==1
            # A failed writer must leave both the catalog and every prior file
            # intact; the following real Save exercises recovery in this queue.
            original_save=flow.store.save; before_failed=ids()
            before_hashes={p.name:digest(p) for p in flow.store.root.glob('*.npz')}
            def fail_save(*args,**kwargs): raise OSError('QA injected disk write failure')
            flow.store.save=fail_save
            try:
                compare.analysis_save_button.click(); wait(idle)
                assert ids()==before_failed
                assert 'QA injected disk write failure' in flow.status.text()
                assert {p.name:digest(p) for p in flow.store.root.glob('*.npz')}==before_hashes
            finally: flow.store.save=original_save
            compare_second,second=saved(compare.analysis_save_button,'comparison')
            assert 'QA injected disk write failure' not in flow.status.text()
            checkpoint('failed_save_preserves_existing_files_and_next_save_recovers')
            assert second['comparison']['reference_date']=='2020-03-01'
            assert first['comparison']['reference_date']=='2020-01-01'
            assert second['insar']['metadata']['row']==7
            csv_path.unlink()
            checkpoint('comparison_saves_dates_flags_arrays_settings_and_source_independently')

            records=flow.store.records(); counts=Counter(h['kind'] for h in records)
            assert counts==dict(regions=2,skater=2,moran=3,comparison=2),counts
            durable=SessionStore(project.root,Project.open(project.path))
            assert {h['id'] for h in durable.records()}==ids()
            for header in durable.records(): durable.load(header['id'])
            display_all(records,export=True)
            w.v4_go('spatial_results')
            for language in ('en','ko','en','ko'):
                window.language.set_language(language); pump()
                expected_text='Save analysis result' if language=='en' else '분석결과 저장'
                for button in (palette.analysis_save_button,panel.analysis_save_button,s.save_button,compare.analysis_save_button):
                    assert button.text()==expected_text,(language,button.text())
                assert len(ids())==9
            checkpoint('four_save_buttons_follow_language_without_changing_history')
            for ident in (skater_first,compare_first):
                cat.choice.setCurrentIndex(cat.choice.findData(ident)); wait(idle); cat.resume(); wait(idle)
                if ident==skater_first:
                    assert panel.stations[0]['radius_m']==55 and panel.plan is not None
                    displayed=cat.spatial.payload
                    kept_labels=displayed['grouping']['labels'].copy()
                    kept_covered=displayed['plan']['covered'].copy()
                    kept_radius=displayed['stations'][0]['radius_m']
                    row,col=np.argwhere(panel.grouping['labels']>0)[0]
                    panel.grouping['labels'][row,col]=777
                    panel.plan['covered'][row,col]=not bool(panel.plan['covered'][row,col])
                    panel.stations[0]['radius_m']=123
                    np.testing.assert_array_equal(displayed['grouping']['labels'],kept_labels)
                    np.testing.assert_array_equal(displayed['plan']['covered'],kept_covered)
                    assert displayed['stations'][0]['radius_m']==kept_radius
                    persisted=flow.store.load(ident)[1]
                    np.testing.assert_array_equal(persisted['grouping']['labels'],kept_labels)
                    np.testing.assert_array_equal(persisted['plan']['covered'],kept_covered)
                    assert persisted['stations'][0]['radius_m']==kept_radius
                    cat.resume(); wait(idle)
                    checkpoint('continued_skater_edits_do_not_mutate_displayed_history_or_disk')
                else: np.testing.assert_array_equal(compare.comparison['ground_mm'],expected_ground)
            checkpoint('historical_skater_and_comparison_resume_exact_saved_state')
            before=ids(); flow.flush(); wait(idle); assert ids()==before
            expected=dict(pid=os.getpid(),ids=sorted(before),representatives=dict(regions=region_first,skater=skater_first,comparison=compare_first),
                          hashes={p.name:digest(p) for p in flow.store.root.glob('*.npz')})
            (out/'expected.json').write_text(json.dumps(expected,indent=2),encoding='utf-8')
            checkpoint('close_flush_does_not_create_or_overwrite_analysis_results')
        w.v4_go('spatial_results'); window.grab().save(str(out/(stage+'-results.png')))
    except Exception: errors.append(traceback.format_exc())
    finally:
        if w:
            try:
                deadline=time.monotonic()+90
                while not idle():
                    loop=QEventLoop(); QTimer.singleShot(10,loop.quit); loop.exec()
                    if time.monotonic()>deadline: raise TimeoutError('QA shutdown')
                w.shutdown()
            except Exception: errors.append(traceback.format_exc())
        sys.excepthook=previous_hook
        result=dict(status='failed' if errors else 'passed',stage=stage,pid=os.getpid(),checks=checks,errors=errors)
        (out/(stage+'-report.json')).write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
        (out/'report.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
        app.setProperty('qaFailure',bool(errors)); window.close(); app.quit()
