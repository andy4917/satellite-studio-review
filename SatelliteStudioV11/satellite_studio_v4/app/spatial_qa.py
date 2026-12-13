"""Executable Qt spatial regression; includes real deferred-delete delivery."""
from pathlib import Path
import json, time, sys, traceback, csv, hashlib
import numpy as np
from PySide6.QtCore import QEventLoop, QTimer, Qt, QThread
from PySide6.QtWidgets import QComboBox, QFileDialog
from PySide6.QtTest import QTest

def start(app, window, out):
    out=Path(out); checks=[]; errors=[]
    old_hook=sys.excepthook
    sys.excepthook=lambda *args: errors.append(''.join(traceback.format_exception(*args)))
    window.error=errors.append
    def checkpoint(name, **data):
        checks.append(dict(check=name,**data));print(name, data, flush=True)
        (out/'progress.json').write_text(json.dumps(checks,ensure_ascii=False,indent=2),encoding='utf-8')
    def pump(ms=5):
        loop=QEventLoop();QTimer.singleShot(ms,loop.quit);loop.exec()
        if errors:raise AssertionError(errors)
    def wait(fn, timeout=120):
        until=time.monotonic()+timeout
        while not fn():
            pump()
            if time.monotonic()>until:raise TimeoutError(checks[-1])
        pump()
    try:
        from satellite_studio_v4.platform.project import Project
        from satellite_studio_v4.platform.spatial.acceptance import fixture_inputs,config
        from satellite_studio_v4.platform.spatial.catalog import FEATURES
        from satellite_studio_v4.platform.spatial.registry import execute
        from satellite_studio_v4.analysis.plates import PlateGrid
        from satellite_studio_v4.core.jobs import background
        project=Project.create(out/'project','Spatial audit','insar')
        window.bind(project);window.resize(1550,1000)
        w=window.insar;flow=w.v4_spatial_workflow;panel=w.v3_plates;s=w.spatial;cat=w.v4_result_catalog
        wait(lambda:not flow.busy());flow.poll.stop()
        for c in (panel.map,w.v4_palette.canvas,cat.spatial.canvas):c.set_basemap(False)
        fixture=fixture_inputs(out/'fixtures')
        # All ten offered methods run via the real UI task callback.
        for spec in (() if '--skater-only' in sys.argv else FEATURES):
            mid=spec['id'];layer,params=config(mid,fixture)
            if mid in ('S008','S013','S047','S048'):params['permutations']=19
            checkpoint('begin_'+mid)
            s.method.setCurrentIndex(s.method.findData(mid));s.checked_layer=layer;s.layer=layer;s.method_changed()
            for name,field in s.fields.items():
                if name not in params:continue
                if isinstance(field,QComboBox):field.setCurrentIndex(field.findData(params[name]))
                else:field.setText(str(params[name]))
            before={h['id'] for h in flow.store.records()}
            s.refresh_buttons();w.v4_go('moran');s.run_analysis();wait(lambda:not s.running)
            assert s.result is not None,s.data_report.toPlainText()
            assert {h['id'] for h in flow.store.records()}==before,'Computing must not save or overwrite results'
            s.save_button.click();wait(lambda:not flow.busy() and cat.pending_reads==0)
            added={h['id'] for h in flow.store.records()}-before
            assert len(added)==1,getattr(flow,'_save_error','No new durable result')
            record_id=added.pop()
            assert cat.choice.currentData()==record_id and cat._loaded is not None
            from satellite_studio_v4.app.minimal_storage import SessionStore
            fresh=SessionStore(project.root,project);saved_header,saved_payload=fresh.load(record_id)
            assert saved_header['kind']=='moran' and saved_payload['result']['report']['method_id']==mid
            for key,value in s.result.get('arrays',{}).items():
                if isinstance(value,np.ndarray):
                    assert saved_payload['result']['arrays'][key].dtype==value.dtype
                    np.testing.assert_equal(saved_payload['result']['arrays'][key],value)
            assert cat.choice.count()==len(flow.store.records())+1,'Older results must remain selectable'
            checkpoint(mid+'_explicit_save_reopened',record_id=record_id,array_count=len(s.result.get('arrays',{})))
            cat.choice.setCurrentIndex(cat.choice.findData(record_id));wait(lambda:cat.pending_reads==0)
            assert cat._loaded is not None,cat.status.text()
            w.v4_go('spatial_results');view=cat.spatial
            for i in range(view.layer.count()):
                view.layer.setCurrentIndex(i);pump();view.plot.draw()
                stem=mid+'-'+str(view.layer.currentData()).strip('_')
                dialog=QFileDialog.getSaveFileName
                try:
                    QFileDialog.getSaveFileName=lambda *a,**k:(str(out/(stem+'.csv')),'')
                    view.save_csv();assert (out/(stem+'.csv')).stat().st_size>10
                    QFileDialog.getSaveFileName=lambda *a,**k:(str(out/(stem+'.png')),'')
                    view.save_png();assert (out/(stem+'.png')).stat().st_size>1000
                finally:QFileDialog.getSaveFileName=dialog
            checkpoint(mid+'_all_result_layers',layers=view.layer.count())
            for code in ('en','ko'):
                window.language.set_language(code);pump()
            if mid=='S008':
                # Independent dense definition, rather than comparing two wrappers.
                from satellite_studio_v4.platform.spatial.core import weights
                z=s.result['arrays']['z'];lag=s.result['arrays']['lag'];n=len(z)
                expected=n/s.result['report']['weights']['S0']*float(z@lag/(z@z))
                assert np.isclose(expected,s.result['report']['I'])
                from esda import Moran
                from satellite_studio_v4.platform.spatial.autocorrelation import pysal_weights
                oracle=Moran(s.layer.values[s.layer.valid],pysal_weights(s.result['weights']),transformation='B',permutations=0)
                assert np.isclose(oracle.I,expected,atol=1e-12)
                checkpoint('global_moran_matches_independent_pysal',I=expected)
            s.save_result();wait(lambda:not s.running)
            assert len(project.data.get('spatial',{}).get('runs',[]))==list(FEATURES).index(spec)+1,s.data_report.toPlainText()
            fresh=SessionStore(project.root,project)
            header,path=fresh.saved_moran()[-1];loaded_header,loaded=fresh.load(header['id'])
            assert loaded['result']['report']['method_id']==mid
            cat.refresh();cat.choice.setCurrentIndex(cat.choice.findData(header['id']));wait(lambda:cat.pending_reads==0)
            assert cat._loaded and cat._loaded[0]['id']==header['id']
            checkpoint(mid+'_saved_bundle_reopened')
        checkpoint('all_moran_methods_rendered')
        if '--skater-only' not in sys.argv:
            # A failed bundle load remains visible and Refresh retries it.
            load_record=cat.load_record
            cat.load_record=lambda _:(_ for _ in ()).throw(ValueError('QA damaged result'))
            cat.selected();wait(lambda:cat.pending_reads==0)
            assert cat._loaded is None and 'QA damaged result' in cat.status.text()
            cat.load_record=load_record;cat.refresh();wait(lambda:cat.pending_reads==0)
            assert cat._loaded is not None
            for _ in range(3):
                selected=cat.choice.currentData();cat.choice.showPopup();pump();cat.refresh();pump();cat.choice.hidePopup()
                assert cat.choice.currentData()==selected
                assert cat.choice.count()==len(flow.store.records())+1
            wait(lambda:cat.pending_reads==0)
            checkpoint('result_load_failure_retry_all_history_popup_refresh')
        rng=np.random.default_rng(403);shape=(26,32)
        obs=np.cumsum(rng.normal(0,.001,(5,*shape)),axis=0)
        sectors=np.ones(shape,dtype=int);sectors[:,16:]=2
        grid=PlateGrid(obs,np.ones(shape,bool),(20,0,520000,0,-20,3800000),'EPSG:32653',
            ('20190101','20210101','20230101','20250101','20260101'),'m',sectors)
        palette=w.v4_palette;w.v4_go('palette');palette.set_grid(grid)
        from satellite_studio_v4.app.spatial_canvas import stroke_segment
        corners=[(2,2),(2,14),(20,14),(20,2),(2,2)];cells=[]
        for a,b in zip(corners,corners[1:]):cells.extend(stroke_segment(a,b))
        palette.canvas.paint_stroke(cells,False,1);pump()
        assert len(palette.model.names)==1 and palette.apply_button.isEnabled()
        palette.canvas.paint_stroke([(2,7)],True,1);pump();assert not palette.model.names
        palette.undo_button.click();pump();assert len(palette.model.names)==1
        palette.redo_button.click();pump();assert not palette.model.names
        palette.undo_button.click();palette.apply_button.click();pump()
        assert np.array_equal(panel.grid.sector_ids,palette.model.sectors)
        wait(lambda:not flow.busy() and cat.pending_reads==0)
        assert cat._loaded is not None and cat._loaded[0]['kind']=='regions'
        palette_state=palette.export_state();palette.clear_button.click();palette.restore_state(palette_state)
        assert len(palette.model.names)==1
        checkpoint('palette_boundary_erase_undo_redo_apply_restore_and_result_connection')
        panel.set_grid_object(grid);panel.k.setValue(3);panel.time_limit.setValue(.1)
        # This fixture brackets the last full year for SSE and tests placement;
        # calendar-year merging is also covered by numerical regressions.
        panel.features.selectAll();panel.merge.setChecked(False)
        cycles=int(sys.argv[sys.argv.index('--skater-cycles')+1]) if '--skater-cycles' in sys.argv else 8
        for cycle in range(cycles):
            checkpoint('skater_cycle_start',cycle=cycle)
            w.v4_go('plates');panel.group_button.click()
            window.language.set_language('en' if cycle%2 else 'ko')
            wait(lambda:panel.worker is None)
            assert panel.grouping is not None,panel.report.toPlainText()
            assert len(panel.grouping['groups'])==6
            from scipy.ndimage import label as connected
            for group in panel.grouping['groups']:
                mask=(panel.grouping['labels']==group['group'])&(grid.sector_ids==group['sector'])
                assert connected(mask)[1]==1
                np.testing.assert_allclose(group['mean_timeseries_m'],grid.values[:,mask].mean(axis=1))
            panel.radius.setValue(70+cycle);panel.plan_button.click();wait(lambda:panel.worker is None)
            assert panel.plan is not None and panel.plan['covered'][panel.grouping['labels']>0].all()
            for combo in (panel.group_choice,panel.station_choice,panel.sector_choice):
                combo.showPopup();pump();window.language.set_language('ko' if cycle%2 else 'en');pump();combo.hidePopup();pump()
            for tab in range(panel.views.count()):panel.views.setCurrentIndex(tab);pump()
            panel.views.setCurrentIndex(0)
            for idx in range(panel.layer_choice.count()):panel.layer_choice.setCurrentIndex(idx);pump()
            before={h['id'] for h in flow.store.records()}
            panel.analysis_save_button.click();wait(lambda:not flow.busy() and cat.pending_reads==0)
            added={h['id'] for h in flow.store.records()}-before
            assert len(added)==1,getattr(flow,'_save_error','SKATER result was not saved')
            last_skater_id=added.pop()
            w.v4_go('spatial_results');cat.choice.setCurrentIndex(cat.choice.findData(last_skater_id))
            wait(lambda:cat.pending_reads==0);assert cat._loaded is not None,cat.status.text()
            assert cat._loaded[0]['kind']=='skater' and cat._loaded[1]['plan'] is not None
            assert cat.spatial.layer.findData('coverage')>=0
            np.testing.assert_array_equal(cat._loaded[1]['grouping']['labels'],panel.grouping['labels'])
            assert len(cat._loaded[1]['stations'])==len(panel.stations)
            for idx in range(cat.spatial.layer.count()):cat.spatial.layer.setCurrentIndex(idx);pump()
            cat.spatial.point(5,5);pump();cat.spatial.close_series.click()
            panel.export_report(out/f'plates-{cycle}.json')
            checkpoint('skater_cycle_complete',cycle=cycle,plates=len(panel.stations))
        checkpoint('repeated_skater_runs_and_popup_language_changes',cycles=cycles)
        saved_labels=panel.grouping['labels'].copy();cat.refresh();cat.choice.setCurrentIndex(cat.choice.findData(last_skater_id))
        wait(lambda:cat.pending_reads==0);cat.resume();wait(lambda:cat.pending_reads==0)
        np.testing.assert_array_equal(panel.grouping['labels'],saved_labels)
        checkpoint('continue_editing_restores_groups_stations_and_settings')
        for toggle in (cat.spatial.osm,cat.spatial.lines,cat.spatial.boundaries,cat.spatial.labels):
            toggle.click();pump();toggle.click();pump()
        # Manual edits and selected-sector automatic placement preserve fixed sites.
        w.v4_go('plates');panel.edit_mode.setCurrentIndex(panel.edit_mode.findData('add'))
        panel._cell_clicked(5,5);wait(lambda:panel.worker is None)
        assert any(s['source']=='manual' and s['grid_index']==5*shape[1]+5 for s in panel.stations)
        panel.station_radius.setValue(91);panel._apply_radius();wait(lambda:panel.worker is None)
        manual=[dict(s) for s in panel.stations if s['source']=='manual']
        panel.scope.setCurrentIndex(panel.scope.findData('selected'));panel.sector_choice.setCurrentIndex(0)
        panel.run_plan();wait(lambda:panel.worker is None)
        assert all(any(x['grid_index']==m['grid_index'] and x['radius_m']==m['radius_m'] for x in panel.stations) for m in manual)
        panel._remove_selected();wait(lambda:panel.worker is None)
        checkpoint('manual_add_radius_selected_scope_preservation_remove')
        # Deletion, cancellation, failed input, then successful retry.
        panel._remove_all();wait(lambda:panel.worker is None)
        assert not panel.stations and not panel.plan['covered'].any()
        panel.features.clearSelection();panel.run_grouping();pump();assert panel.worker is None
        panel.features.selectAll();panel.run_grouping();panel.cancel();wait(lambda:panel.worker is None)
        panel.run_grouping();wait(lambda:panel.worker is None);assert panel.grouping is not None
        checkpoint('cancel_invalid_input_retry')
        # A crashed numerical subprocess must leave the UI alive and retryable.
        panel.run_plan();worker=panel.worker
        wait(lambda:worker.process is not None and worker.process.pid is not None)
        worker.process.terminate();wait(lambda:panel.worker is None)
        assert panel.group_button.isEnabled()
        panel.run_grouping();wait(lambda:panel.worker is None);assert panel.grouping is not None
        checkpoint('aborted_child_does_not_close_gui_and_retry_succeeds')
        compare=w.v4_plate_compare;w.v4_go('plate_compare')
        comparison_dates=('20200101','20200201','20200301','20200401','20200501')
        ground=out/'ground.csv';ground.write_text('gauge_id,date,ground_mm,is_actual\nP1,20200101,0,1\nP1,20200201,-10,1\nP1,20200301,-20,1\nP1,20200401,-30,1\n',encoding='utf-8')
        compare.plate_sign.setCurrentIndex(compare.plate_sign.findData('up'))
        compare.set_insar(comparison_dates,[0,-.01,-.02,-.03,-.04],unit='m',component='UP');compare.load_csv(ground);pump()
        assert compare.comparison is not None,compare.status.text()
        assert compare.comparison['metrics']['rmse_mm']<1e-10
        compare.export_comparison(out/'comparison.csv')
        compare.set_insar(comparison_dates,[0,-.01,-.02,-.03,-.04],unit='m',component='LOS');pump();assert compare.comparison is not None
        original_los=compare.comparison['insar_mm'].copy()
        compare.convert_los.setChecked(True);compare.incidence.setValue(30);pump()
        np.testing.assert_array_equal(compare.comparison['insar_mm'],original_los)
        assert compare.comparison['metrics']['rmse_mm']<1e-10
        checkpoint('plate_comparison_original_signs_reference_no_los_conversion_and_csv')
        if '--spatial-input' in sys.argv:
            source=Path(sys.argv[sys.argv.index('--spatial-input')+1]);digest=hashlib.sha256(source.read_bytes()).hexdigest()
            flow.load_file(str(source));wait(lambda:not flow.loading)
            actual=palette.grid;assert actual is not None
            from scipy.ndimage import uniform_filter
            candidates=np.argwhere(uniform_filter(actual.support().astype(float),size=21,mode='constant')>.99999)
            assert len(candidates)>0
            row,col=map(int,candidates[len(candidates)//2]);regions=np.zeros(actual.shape,int);regions[row-10:row+11,col-10:col+11]=1
            real=PlateGrid(actual.values,actual.valid_mask,actual.transform,actual.crs,actual.dates,actual.unit,regions,actual.source)
            panel.set_grid_object(real);panel.k.setValue(3);panel.run_grouping();wait(lambda:panel.worker is None)
            assert panel.grouping is not None,panel.report.toPlainText()
            panel.radius.setValue(80);panel.scope.setCurrentIndex(0);panel.run_plan();wait(lambda:panel.worker is None)
            assert panel.plan is not None and panel.plan['covered'][panel.grouping['labels']>0].all()
            # Actual file through Data Check -> Moran -> results, full native support.
            w.v4_go('moran');s.path.setText(str(source));s.probe();s.dataset.setCurrentIndex(s.dataset.findText('timeseries'))
            s.mask.clear();s.quality.clear();s.threshold.clear();s.check_button.click();wait(lambda:not s.running)
            assert s.checked_layer is not None,s.data_report.toPlainText()
            s.method.setCurrentIndex(s.method.findData('S008'));s.method_changed()
            for field,key in (('input_map','selected'),('kind','rook'),('normalization','binary')):
                s.fields[field].setCurrentIndex(s.fields[field].findData(key))
            s.fields['permutations'].setText('0');s.run_button.click();wait(lambda:not s.running)
            assert s.result is not None,s.data_report.toPlainText()
            s.save_button.click();wait(lambda:not flow.busy() and cat.pending_reads==0);assert cat._loaded is not None
            assert cat._loaded[0]['kind']=='moran'
            checkpoint('real_kansai_full_map_data_check_moran_results',valid_cells=int(s.layer.valid.sum()),I=s.result['report']['I'])
            assert hashlib.sha256(source.read_bytes()).hexdigest()==digest
            checkpoint('real_kansai_441_native_cells',shape=list(actual.shape),dates=len(actual.dates),source_sha256=digest)
        # Open another project while this one's calculation continues.
        panel.run_grouping();previous=w;worker=panel.worker
        other=Project.create(out/'other-project','Concurrent project','insar');window.bind(other)
        assert window.insar is not previous
        wait(lambda:panel.worker is None)
        assert previous.v3_plates.grouping is not None
        window.bind(project);assert window.insar is previous
        checkpoint('switch_project_during_compute_and_return_preserves_result')
        delivery=[];background(lambda:True,lambda _:delivery.append(QThread.currentThread()==app.thread()),errors.append)
        wait(lambda:bool(delivery));assert delivery==[True]
        checkpoint('background_delivery_on_gui_thread')
        w.v4_go('spatial_results');wait(lambda:cat.pending_reads==0);window.grab().save(str(out/'spatial-audit.png'))
    except Exception:errors.append(traceback.format_exc())
    finally:
        print('FINAL',errors,flush=True)
        (out/'report.json').write_text(json.dumps(dict(status='failed' if errors else 'passed',checks=checks,errors=errors),ensure_ascii=False,indent=2),encoding='utf-8')
        sys.excepthook=old_hook;app.setProperty('qaFailure',bool(errors));window.close()


