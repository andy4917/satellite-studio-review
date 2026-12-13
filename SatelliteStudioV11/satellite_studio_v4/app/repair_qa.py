"""V4.0.1 regression checks; every write is confined to the QA directory."""
from pathlib import Path
from types import SimpleNamespace
import csv
import json
import sys
import time
import traceback
import numpy as np
from PySide6.QtCore import Qt, QThread
from PySide6.QtGui import QStandardItemModel, QStandardItem
from PySide6.QtWidgets import QComboBox, QFileDialog


def start(app,window,out):
    if '--dialog-callers' in sys.argv:
        return dialog_callers(app,window,out)
    out=Path(out);checks=[];errors=[]
    original_hook=sys.excepthook
    sys.excepthook=lambda *args:errors.append(''.join(traceback.format_exception(*args)))
    window.error=errors.append
    def check(name,**data):
        checks.append(dict(check=name,**data));print(name,flush=True)
    def wait(predicate,timeout=120):
        deadline=time.monotonic()+timeout
        while not predicate():
            app.processEvents();time.sleep(.005)
            if errors:raise AssertionError(errors)
            if time.monotonic()>deadline:raise TimeoutError(checks[-1] if checks else 'initialization')
        app.processEvents()
    try:
        from satellite_studio_v4.analysis.plates import PlateGrid
        from satellite_studio_v4.platform.project import Project
        from satellite_studio_v4.input.language import Language,ROLE
        from .plate_edit import group_regions,evaluate_coverage,add_station
        from .spatial_results import SpatialResultView
        from .localization import Localization
        project=Project.create(out/'project','Repair regression','insar')
        window.bind(project);window.resize(1600,1000)
        w=window.insar;flow=w.v4_spatial_workflow;panel=w.v3_plates
        wait(lambda:not flow.busy())
        from .workflow import STEPS
        assert w.v4_navigation.count()==len(STEPS)==7
        for key,_ in STEPS:
            w.v4_go(key);assert w.pages.currentWidget() is w.v4_pages[key]
        check('seven_navigation_destinations')

        # Model reset during setData must never reuse a dangling native item.
        for role in (ROLE,Qt.DisplayRole,ROLE+1,Qt.ToolTipRole):
            model=QStandardItemModel();item=QStandardItem('Source')
            item.setToolTip('Tip');model.appendRow(item)
            def reset(first,last,roles,target=int(role),m=model):
                if target in roles:m.clear()
            model.dataChanged.connect(reset)
            context=SimpleNamespace(text=lambda text:'Translated '+text)
            assert Language.model(context,model) is False
            assert model.rowCount()==0
        for role in (ROLE,Qt.DisplayRole):
            combo=QComboBox();combo.addItem('공간분석')
            def reset_choice(first,last,roles,target=int(role),c=combo):
                if target in roles:c.clear()
            combo.model().dataChanged.connect(reset_choice)
            state={'dirty':True,'language':None}
            context=SimpleNamespace(language=SimpleNamespace(lang='en',revision=0,protected=set()),_model_state=lambda m:state)
            Localization._choices(context,combo)
            assert combo.count()==0 and not combo.signalsBlocked() and state['dirty']
            combo.deleteLater()
        check('six_reentrant_model_resets_no_stale_item_access')

        values=np.array([[[1.,1.,10.,10.]],[[2.,2.,20.,20.]]])
        sectors=np.array([[1,1,2,2]]);labels=np.ones((1,4),dtype=int)
        grid=PlateGrid(values,np.ones((1,4),bool),(10,0,520000,0,-10,3800000),
                       'EPSG:32653',('20200101','20210101'),'m',sectors)
        grouping=group_regions(grid,1,start_year=2020,end_year=2020,feature_indices=[0,1],initial_labels=labels)
        plan=evaluate_coverage(grid,labels,[],'center')
        view=SpatialResultView();view.canvas.set_basemap(False)
        header=dict(kind='plates',title='Fixture',created='2026-10-12T00:00:00')
        payload=dict(grid=grid,grouping=grouping,plan=plan,stations=[])
        view.show_record(header,payload)
        dialog=QFileDialog.getSaveFileName
        try:
            QFileDialog.getSaveFileName=lambda *a,**k:(str(out/'coverage.csv'),'')
            view.save_csv()
            rows=list(csv.DictReader((out/'coverage.csv').open(encoding='utf-8-sig')))
            assert len(rows)==4 and [int(row['coverage']) for row in rows]==[0,0,0,0]
            stations=add_station(grid,labels,[],0,1)
            payload['plan']=evaluate_coverage(grid,labels,stations,'center');payload['stations']=stations
            view.show_record(header,payload);view.save_csv()
            rows=list(csv.DictReader((out/'coverage.csv').open(encoding='utf-8-sig')))
            assert [int(row['coverage']) for row in rows]==[1,0,0,0]
            payload['plan']=None;view.show_record(header,payload)
            assert not view.csv.isEnabled()
            QFileDialog.getSaveFileName=lambda *a,**k:(_ for _ in ()).throw(AssertionError('Pending coverage exported'))
            view.save_csv()
        finally:QFileDialog.getSaveFileName=dialog
        check('coverage_csv_includes_uncovered_cells_and_rejects_pending_plan')
        view.point(0,0)
        np.testing.assert_allclose(view.series_figure.axes[0].lines[1].get_ydata(),[1,2])
        grid2=PlateGrid(np.array([[[1.,3.,10.,20.]],[[2.,6.,20.,40.]]]),grid.valid_mask,
                       grid.transform,grid.crs,grid.dates,'m',sectors)
        grouping2=group_regions(grid2,1,start_year=2020,end_year=2020,feature_indices=[0,1],initial_labels=np.array([[1,2,3,4]]))
        view.show_record(dict(header,kind='skater'),dict(grid=grid2,grouping=grouping2,stations=[]))
        view.layer.setCurrentIndex(view.layer.findData('regions'));view.point(0,2)
        np.testing.assert_allclose(view.series_figure.axes[0].lines[1].get_ydata(),[15,30])
        view.layer.setCurrentIndex(view.layer.findData('initial'));view.point(0,2)
        np.testing.assert_allclose(view.series_figure.axes[0].lines[1].get_ydata(),[10,20])
        view.close();view.deleteLater()
        check('sector_scoped_means_and_selected_region_initial_layers')

        rng=np.random.default_rng(401);shape=(35,40)
        observations=np.cumsum(rng.normal(0,.001,(4,*shape)),axis=0)
        sectors=np.ones(shape,dtype=int);sectors[:,20:]=2
        grid=PlateGrid(observations,np.ones(shape,bool),(20,0,520000,0,-20,3800000),
                       'EPSG:32653',('20200101','20200201','20200301','20210101'),'m',sectors)
        panel.start_year.setValue(2020);panel.end_year.setValue(2020)
        panel.set_grid_object(grid);panel.osm.setChecked(False);panel.k.setValue(2)
        panel.time_limit.setValue(.2);panel.run_grouping();wait(lambda:panel.worker is None)
        assert panel.grouping is not None
        original_done=panel._done;threads=[]
        def done(kind,value):
            threads.append(QThread.currentThread()==app.thread());original_done(kind,value)
        panel._done=done
        for i in range(4):
            panel.radius.setValue(60+i*10);panel.run_plan()
            window.language.set_language('en' if i%2 else 'ko')
            w.v4_go('plates');wait(lambda:panel.worker is None)
            assert panel.plan is not None and panel.plan['covered'][panel.grouping['labels']>0].all()
            assert panel.station_choice.count()==len(panel.stations)
            catalog=w.v4_result_catalog;w.v4_go('spatial')
            saved_id=flow.save_skater()
            assert saved_id
            wait(lambda:not flow.busy())
            catalog.refresh(select_id=saved_id)
            wait(lambda:catalog.pending_reads==0)
            assert catalog._loaded and catalog._loaded[0]['id']==saved_id, catalog.status.text()
        check('four_automatic_runs_1400_cells_with_language_and_catalog_changes',plates=len(panel.stations))
        panel.station_radius.setValue(30);panel._apply_radius();wait(lambda:panel.worker is None)
        panel._remove_all();wait(lambda:panel.worker is None)
        assert len(panel.stations)==0 and not panel.plan['covered'].any()
        panel._cell_clicked(0,0)  # Inspection remains safe with no stations.
        panel.run_plan();panel.cancel();wait(lambda:panel.worker is None)
        assert all(threads)
        check('radius_edit_remove_all_cancel_gui_thread_delivery')

        if '--repair-input' in sys.argv:
            path=Path(sys.argv[sys.argv.index('--repair-input')+1])
            flow.load_file(str(path));wait(lambda:not flow.loading)
            palette=w.v4_palette;actual=palette.grid;assert actual is not None
            from scipy.ndimage import uniform_filter
            candidates=np.argwhere(uniform_filter(actual.support().astype(float),size=35,mode='constant')>.9999)
            assert len(candidates)>0,'Need a contiguous 35 x 35 native-data patch'
            row,col=map(int,candidates[len(candidates)//2]);mask=np.zeros(actual.shape,dtype=int)
            mask[row-17:row+18,col-17:col+18]=1
            real=PlateGrid(actual.values,actual.valid_mask,actual.transform,actual.crs,actual.dates,'m',mask,actual.source)
            panel.set_grid_object(real);panel.k.setValue(3);panel.run_grouping();wait(lambda:panel.worker is None)
            assert panel.grouping is not None
            panel.radius.setValue(80);panel.run_plan();wait(lambda:panel.worker is None)
            assert panel.plan is not None and panel.plan['covered'][panel.grouping['labels']>0].all()
            check('actual_kansai_native_grid_1225_cells_auto_plan',shape=list(real.shape),dates=len(real.dates),plates=len(panel.stations))
        window.language.set_language('ko');w.v4_go('plates');app.processEvents()
        window.grab().save(str(out/'repaired-window.png'))
        if errors:raise AssertionError(errors)
    except Exception:
        errors.append(traceback.format_exc())
    finally:
        (out/'report.json').write_text(json.dumps(dict(status='failed' if errors else 'passed',checks=checks,errors=errors),ensure_ascii=False,indent=2),encoding='utf-8')
        sys.excepthook=original_hook;app.setProperty('qaFailure',bool(errors));window.close()


def dialog_callers(app,window,out):
    """Check chooser return values and real handlers without desktop input."""
    from contextlib import contextmanager
    class CallRecorder:
        def __init__(self):self.call_args_list=[]
        def __call__(self,*args,**kwargs):self.call_args_list.append(SimpleNamespace(args=args,kwargs=kwargs))
        def assert_not_called(self):assert not self.call_args_list,self.call_args_list
        def assert_called_once_with(self,*args,**kwargs):
            assert len(self.call_args_list)==1,self.call_args_list
            call=self.call_args_list[0]
            assert call.args==args and call.kwargs==kwargs,(call,args,kwargs)
    class patch:
        @staticmethod
        @contextmanager
        def object(target,name,replacement=None):
            original=getattr(target,name)
            replacement=CallRecorder() if replacement is None else replacement
            setattr(target,name,replacement)
            try:yield replacement
            finally:setattr(target,name,original)
    from PySide6.QtWidgets import QPushButton,QLineEdit
    from satellite_studio_v4.platform.project import Project
    from satellite_studio_v4.core.main_window import MainWindow
    from satellite_studio_v4.analysis.multi_view import path_row
    from satellite_studio_v4.analysis.plates import PlateGrid
    from .plate_edit import group_regions
    from .results_layout import choose_result
    out=Path(out);out.mkdir(parents=True,exist_ok=True)
    checks=[];errors=[];calls=[]
    original_hook=sys.excepthook
    sys.excepthook=lambda *args:errors.append(''.join(traceback.format_exception(*args)))
    window.error=lambda error:errors.append(str(error))
    replies=dict(directory='',open='',multiple=[],save='')
    def picker(kind,*args,**kwargs):
        calls.append(dict(kind=kind,caption=str(args[1]) if len(args)>1 else '',filter=str(args[3]) if len(args)>3 else ''))
        value=replies[kind]
        return value if kind=='directory' else (value,'')
    def checkpoint(name):
        if errors:raise AssertionError(errors)
        checks.append(dict(check=name));print(name,flush=True)
    def wait(predicate):
        deadline=time.monotonic()+30
        while not predicate():
            app.processEvents();time.sleep(.005)
            if errors:raise AssertionError(errors)
            if time.monotonic()>deadline:raise TimeoutError('Dialog caller QA initialization')
    def cancel():replies.update(directory='',open='',multiple=[],save='')
    try:
        project=Project.create(out/'project','Native dialog callers')
        window.bind(project);w=window.insar;wait(lambda:not w.busy())
        fixture=out/'한글 자료 및 결과';fixture.mkdir()
        selected_folder=fixture/'MintPy 입력 폴더';selected_folder.mkdir()
        chosen_hdf=fixture/'선택 시계열.h5';chosen_hdf.write_bytes(b'path forwarding fixture')
        chosen_tif=fixture/'선택 래스터.tif';chosen_tif.write_bytes(b'path forwarding fixture')
        csv_input=fixture/'실측값 데이터 관측.csv'
        csv_input.write_text('gauge_id,date,ground_mm,is_actual\nA,2020-01-01,0,1\nA,2020-02-01,-10,1\nA,2021-01-01,-20,1\n',encoding='utf-8')
        original_source={p:p.read_bytes() for p in (chosen_hdf,chosen_tif,csv_input)}
        grid=PlateGrid(np.arange(147,dtype=float).reshape(3,7,7)*.001,np.ones((7,7),bool),
            (20,0,520000,0,-20,3800000),'EPSG:32653',('20200101','20200201','20210101'),'m')
        palette=w.v4_palette;palette.set_grid(grid);palette.canvas.set_basemap(False)
        perimeter=[(r,c) for r in range(1,6) for c in range(1,6) if r in (1,5) or c in (1,5)]
        palette.model.paint_cells(perimeter);palette._refresh()
        from .plate_compare import PlateComparePanel
        plate_input=w.v4_plate_compare
        compare=PlateComparePanel(window)
        compare.hide()
        panel=w.v3_plates;panel.set_grid_object(grid);panel.map.set_basemap(False)
        panel.grouping=group_regions(grid,1,start_year=2020,end_year=2020,feature_indices=[0,1,2])
        panel._refresh_results();panel._busy(False)
        result_view=w.v4_result_catalog.spatial;result_view.canvas.set_basemap(False)
        result_view.show_record(dict(kind='skater',title='Dialog fixture',created='2026-10-12T00:00:00'),
            dict(grid=grid,grouping=panel.grouping,stations=[],plan=None))
        with patch.object(QFileDialog,'getExistingDirectory',lambda *a,**k:picker('directory',*a,**k)), \
             patch.object(QFileDialog,'getOpenFileName',lambda *a,**k:picker('open',*a,**k)), \
             patch.object(QFileDialog,'getOpenFileNames',lambda *a,**k:picker('multiple',*a,**k)), \
             patch.object(QFileDialog,'getSaveFileName',lambda *a,**k:picker('save',*a,**k)):
            for language in ('ko','en','ja'):
                window.language.set_language(language);app.processEvents();cancel()
                for directory in (True,False):
                    row,edit=MainWindow.path_row(w,'keep this path',directory)
                    button=row.findChild(QPushButton);button.click();assert edit.text()=='keep this path'
                    replies['directory' if directory else 'open']=str(selected_folder if directory else fixture/'엔진 python.exe')
                    button.click();assert edit.text()==str(selected_folder if directory else fixture/'엔진 python.exe')
                    row.deleteLater();cancel()
                checkpoint(language+'_mintpy_input_and_engine_paths_cancel_and_unicode')
                for folder in (False,True):
                    edit=QLineEdit('keep output');row=path_row(edit,folder=folder);button=row.findChild(QPushButton)
                    button.click();assert edit.text()=='keep output'
                    replies['directory' if folder else 'open']=str(selected_folder if folder else chosen_tif)
                    button.click();assert edit.text()==str(selected_folder if folder else chosen_tif)
                    row.deleteLater();cancel()
                previous=window.hub.location.text();window.hub.choose_parent();assert window.hub.location.text()==previous
                replies['directory']=str(selected_folder);window.hub.choose_parent();assert window.hub.location.text()==str(selected_folder);cancel()
                checkpoint(language+'_fusion_input_output_and_new_project_folder')
                with patch.object(window,'load_project') as load:
                    window.open_project();load.assert_not_called()
                    replies['open']=str(project.path);window.open_project();load.assert_called_once_with(str(project.path));cancel()
                with patch.object(w.viewer,'open_file') as opened:
                    w.viewer.choose_file();opened.assert_not_called()
                    for file in (chosen_hdf,chosen_tif):replies['open']=str(file);w.viewer.choose_file()
                    assert [args.args[0] for args in opened.call_args_list]==[str(chosen_hdf),str(chosen_tif)];cancel()
                with patch.object(window,'open_cloud_result') as opened:
                    choose_result(w.v4_result_ui);opened.assert_not_called()
                    replies['open']=str(chosen_tif);choose_result(w.v4_result_ui)
                    opened.assert_called_once_with(str(project.path),str(chosen_tif));cancel()
                checkpoint(language+'_project_hdf_and_geotiff_open_forwarding')
                flow=w.v4_spatial_workflow
                with patch.object(flow,'load_file') as loaded:
                    flow.choose_file();loaded.assert_not_called()
                    replies['open']=str(chosen_hdf);flow.choose_file();loaded.assert_called_once_with(str(chosen_hdf));cancel()
                source=w.spatial.path.text();follow=w.spatial.follow_latest
                with patch.object(w.spatial,'probe'):
                    w.spatial.choose_source();assert w.spatial.path.text()==source and w.spatial.follow_latest==follow
                    replies['open']=str(chosen_hdf);w.spatial.choose_source();assert w.spatial.path.text()==str(chosen_hdf) and not w.spatial.follow_latest;cancel()
                checkpoint(language+'_spatial_time_series_and_moran_source_forwarding')
                previous=list(project.data['results']);window.register_results();assert project.data['results']==previous
                replies['multiple']=[str(chosen_hdf),str(chosen_tif)];window.register_results();cancel()
                locations={str(project.resolve(item['location'])) for item in project.data['results']}
                assert {str(chosen_hdf),str(chosen_tif)}<=locations
                checkpoint(language+'_multiple_result_registration_cancel_and_two_paths')
                previous=plate_input.csv_path;plate_input.choose_csv();assert plate_input.csv_path==previous
                replies['open']=str(csv_input);plate_input.choose_csv();cancel()
                assert plate_input.csv_path==csv_input and len(plate_input.records)==3
                # The registered input panel intentionally does not perform comparisons.
                compare.set_insar(grid.dates,[0,-.011,-.023],component='UP')
                previous=compare.csv_path;compare.choose_csv();assert compare.csv_path==previous
                replies['open']=str(csv_input);compare.choose_csv();cancel()
                assert compare.csv_path==csv_input and compare.comparison is not None, (compare.csv_path,compare.status.text(),calls[-1])
                before=set(fixture.iterdir());compare.choose_export();assert set(fixture.iterdir())==before
                output=fixture/f'비교 결과 {language}.csv';replies['save']=str(output);compare.choose_export();cancel()
                rows=list(csv.DictReader(output.open(encoding='utf-8-sig')));assert len(rows)==3 and rows[1]['gauge_id']=='A'
                checkpoint(language+'_plate_csv_open_and_export_contents')
                state=palette.export_state();palette.open_boundary_file();assert palette.export_state()==state
                before=set(fixture.iterdir());palette.save_boundary_file();assert set(fixture.iterdir())==before
                output=fixture/f'구역 경계 {language}.json';replies['save']=str(output);palette.save_boundary_file();cancel()
                boundary=json.loads(output.read_text(encoding='utf-8'))
                assert 'settlement_state' not in boundary
                assert boundary==json.loads(json.dumps({k:v for k,v in state.items() if k!='settlement_state'}))
                replies['open']=str(output);palette.open_boundary_file();cancel();assert palette.export_state()==state
                checkpoint(language+'_boundary_json_save_and_load_roundtrip')
                before=set(fixture.iterdir());panel.save_result();assert set(fixture.iterdir())==before
                output=fixture/f'SKATER 보고서 {language}.json';replies['save']=str(output);panel.save_result();cancel()
                assert output.is_file() and output.with_suffix('.stations.csv').is_file()
                json.loads(output.read_text(encoding='utf-8'))
                before=set(fixture.iterdir());result_view.save_png();result_view.save_csv();assert set(fixture.iterdir())==before
                png=fixture/f'공간분석 지도 {language}.png';replies['save']=str(png);result_view.save_png();cancel()
                csv_file=fixture/f'공간분석 격자 {language}.csv';replies['save']=str(csv_file);result_view.save_csv();cancel()
                assert png.read_bytes().startswith(b'\x89PNG\r\n\x1a\n') and len(list(csv.DictReader(csv_file.open(encoding='utf-8-sig'))))==49
                checkpoint(language+'_skater_json_and_spatial_png_csv_exports')
        assert all(path.read_bytes()==data for path,data in original_source.items())
        assert {call['kind'] for call in calls}=={'directory','open','multiple','save'}
        checkpoint('all_four_qfiledialog_return_contracts_and_original_sources_preserved')
    except Exception:
        errors.append(traceback.format_exc())
    finally:
        report=dict(status='failed' if errors else 'passed',checks=checks,errors=errors,dialog_calls=calls)
        (out/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
        sys.excepthook=original_hook;app.setProperty('qaFailure',bool(errors));window.close()
