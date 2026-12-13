"""Real-data UI regression. All project/settings writes belong to the QA copy."""
from pathlib import Path
import json,time,traceback,sys
from PySide6.QtCore import QTimer,QThreadPool


def start(app,window,out):
    out=Path(out);out.mkdir(parents=True,exist_ok=True)
    state={'phase':0,'deadline':time.monotonic()+300,'done':False};checks=[];errors=[]
    timer=QTimer(window);timer.setInterval(200);window._v4_qa_timer=timer
    project=Path(sys.argv[sys.argv.index('--qa-project')+1])
    def finish(error=None):
        if state['done']:return
        state['done']=True;timer.stop()
        if error:errors.append(error)
        payload={'status':'failed' if errors else 'passed','checks':checks,'errors':errors,'project':str(project)}
        (out/'report.json').write_text(json.dumps(payload,ensure_ascii=False,indent=2),encoding='utf-8')
        app.setProperty('qaFailure',bool(errors))
        if window.insar:
            window.insar.viewer.play.setChecked(False)
            window.insar.viewer.animation.stop()
            dispatch=getattr(window.insar.viewer,'date_dispatch',None)
            if dispatch is not None:dispatch.stop()
            # Window.close owns cancellation and waits for pending reads.
        window.close()
    window.error=lambda message:finish(str(message))
    def shot(name):window.grab().save(str(out/(name+'.png')))
    def save_to(path,callback):
        from PySide6.QtWidgets import QFileDialog
        original=QFileDialog.getSaveFileName
        QFileDialog.getSaveFileName=lambda *a,**k:(str(path),'')
        try:callback()
        finally:QFileDialog.getSaveFileName=original
    def step():
        try:
            if time.monotonic()>state['deadline']:raise TimeoutError('UI QA timed out at '+str(state['phase']))
            phase=state['phase']
            if phase==0:
                window.resize(1600,1000);shot('00-start')
                window.load_project(str(project));w=window.insar
                assert w is not None and hasattr(w,'v4_navigation')
                from .workflow import STEPS
                assert [w.v4_navigation.item(i).text() for i in range(w.v4_navigation.count())]==[title for _,title in STEPS]
                for key,_ in STEPS:
                    w.v4_go(key);assert w.pages.currentWidget() is w.v4_pages[key],key
                for key,index in [('aster',1),('multi',2),('tools',3)]:
                    w.v4_go(key);assert w.v4_inputs.currentIndex()==index
                w.v4_go('plates');assert w.v4_spatial.currentIndex()==1
                checks.append('Seven destinations; ASTER/MintPy/multi-geometry nested in input; SKATER in spatial')
                w.workflow_nav.setCurrentRow(3);assert w.pages.currentWidget() is w.v3_results
                w.nav.setCurrentRow(0);assert w.pages.currentWidget() is w.v4_inputs
                checks.append('Frozen workflow callbacks route to correct V4 pages')
                w.v4_go('input');state['phase']=.1
            elif phase==.1:
                w=window.insar
                assert w.v4_navigation.isVisible() and w.v4_navigation.viewport().height()>250
                for i in range(w.v4_navigation.count()):assert w.v4_navigation.viewport().rect().contains(w.v4_navigation.visualItemRect(w.v4_navigation.item(i)))
                shot('01-input');checks.append('All navigation items are visible, inside the sidebar viewport')
                state['input_report']=w.report;state['scan_text']=w.scan_status.text()
                w.checking=True;w.scan_status.setText('Checking pair 121 of 405: QA-progress-example.tif');w.refresh_buttons();state['phase']=.2
            elif phase==.2:
                w=window.insar;panel=w.v4_input.check_status
                assert panel.progress.maximum()==405 and panel.progress.value()==121
                assert 'QA-progress-example.tif' in panel.current_filename.text()
                shot('01-input-progress-fixture')
                import copy
                reports=sorted(project.parent.rglob('prepared_data_check.json'))
                fixture=json.loads(reports[-1].read_text(encoding='utf-8'))
                fixture['messages']=[{'code':'MISSING_FILE','severity':'WARNING','message':'UI QA fixture: required correlation raster is missing.',
                    'path':str(out/'qa-example'/'correlation.tif'),'action':'Restore the matching correlation raster.'}]
                w.checking=False;w.report=fixture;w.refresh_buttons();state['phase']=.3
            elif phase==.3:
                w=window.insar;panel=w.v4_input.check_status
                assert panel.issues_toggle.isChecked() and panel.issues_view.isVisible()
                detail=panel.issues_view.toPlainText()
                assert 'required correlation raster is missing' in detail and 'correlation.tif' in detail and '할 일' in detail
                assert '확인사항' in panel.title.text();shot('01-input-warning-fixture')
                checks.append('Input progress uses real worker counts; warning fixture exposes cause, action, original text and exact file inline')
                w.report=state.pop('input_report');w.scan_status.setText(state.pop('scan_text'));w.refresh_buttons()
                w.v4_go('cloud');state['phase']=1
            elif phase==1:
                w=window.insar;cloud=w.v4_cloud
                if cloud._scan is not None:return
                assert cloud.entries,'Cloud should find copied real result runs'
                if cloud.list.count():cloud.list.setCurrentRow(0)
                shot('02-cloud');checks.append(f'Local library indexed {len(cloud.entries)} real runs')
                w.v4_go('results');w.v3_results.select_source('ASC');state['phase']=2
            elif phase==2:
                w=window.insar;v=w.viewer
                if v.info is None or getattr(v,'v2_pending',0) or v.v2_map.payload is None:return
                assert v.info.shapes[v.dataset.currentText()][-2:]==(89,124)
                state['result_path']=str(v.info.path)
                w.v3_results.setCurrentIndex(0);w.v4_result_ui.toggle.setChecked(False)
                state['phase']=3
            elif phase==3:
                w=window.insar;v=w.viewer;shot('03-result-2d')
                state['closed_width']=v.v2_map.canvas.width()
                w.v4_result_ui.toggle.setChecked(True);state['phase']=4
            elif phase==4:
                w=window.insar;v=w.viewer;shot('04-result-tools')
                assert v.v2_map.canvas.width()<state['closed_width']-200
                assert w.v3_results.sources.width()>=110
                checks.append('Right inspector toggles; closing returns >200px to the result canvas')
                w.v4_result_ui.toggle.setChecked(False);window.set_focus_view(True);state['phase']=5
            elif phase==5:
                w=window.insar;v=w.viewer;shot('05-result-focus')
                canvas=v.v2_map.canvas;ratio=canvas.width()*canvas.height()/(window.width()*window.height())
                checks.append({'focus_canvas_area_ratio':round(ratio,4)})
                assert ratio>=.80,ratio
                window.set_focus_view(False)
                from pyproj import Transformer
                from PySide6.QtCore import QRectF
                transform,crs=canvas.geo;h,width=v.info.shapes[v.dataset.currentText()][-2:]
                xy=[transform*(col,row) for col,row in ((0,0),(width,0),(0,h),(width,h))]
                tr=Transformer.from_crs(crs,3857,always_xy=True)
                points=[tr.transform(x,y) for x,y in xy];xs=[p[0] for p in points];ys=[-p[1] for p in points]
                rect=QRectF(min(xs)-1,min(ys)-1,max(xs)-min(xs)+2,max(ys)-min(ys)+2)
                w.v4_result_ui.region(canvas,rect);state['phase']=5.5
            elif phase==5.5:
                w=window.insar;v=w.viewer;text=w.v4_result_ui.selection_status.text()
                if '읽는 중' in text:return
                assert '선택 영역 · 유효' in text,text
                import numpy as np,h5py
                from satellite_studio_v4.core import raster
                with h5py.File(v.info.path) as f:
                    ds=f[v.dataset.currentText()];a=raster._valid(ds[v.slider.value()],raster.hdf_attrs(v.info,ds))
                assert f'{np.isfinite(a).sum():,}/{a.size:,}' in text,text
                checks.append('Rectangle selection reads all native finite pixels without display resampling')
                shot('05-selection-statistics')
                save_to(out/'export-map.png',w.v4_result_ui.png_button.click)
                save_to(out/'export-grid.tif',w.v4_result_ui.tiff_button.click)
                save_to(out/'export-earth.kml',w.v4_result_ui.actions['earth'].trigger)
                from xml.etree import ElementTree
                earth=ElementTree.parse(out/'export-earth.kml')
                coordinates=earth.find('.//{http://www.opengis.net/kml/2.2}LinearRing/{http://www.opengis.net/kml/2.2}coordinates')
                points=[tuple(map(float,point.split(','))) for point in coordinates.text.split()]
                assert len(points)>=5 and points[0]==points[-1]
                assert all(-180<=p[0]<=180 and -90<=p[1]<=90 for p in points)
                checks.append('File menu exports a closed WGS84 KML result footprint for Google Earth')
                assert (out/'export-map.png').stat().st_size>10000
                payload=v.v2_map.payload;positions=np.argwhere(np.isfinite(payload['values']))
                assert len(positions)>0
                row,col=map(int,positions[len(positions)//2]);w.v3_results.los_pick(row,col);state['phase']=6
            elif phase==6:
                w=window.insar
                if w.v3_results.los_series is None:return
                assert len(w.v3_results.los_series[0])>=200
                w.v3_results.setCurrentIndex(2);shot('06-timeseries');checks.append('Real selected grid time series loads with original date axis')
                save_to(out/'export-point.csv',w.v3_results.export.click)
                save_to(out/'export-timeseries.png',w.v4_result_ui.save_png)
                import csv,numpy as np
                rows=list(csv.DictReader((out/'export-point.csv').open(encoding='utf-8-sig')))
                dates,values,row,col,_,unit=w.v3_results.los_series
                assert len(rows)==len(dates) and all(x['unit']==unit and x['component']=='LOS' for x in rows)
                np.testing.assert_allclose([float(x['displacement']) if x['displacement'] else np.nan for x in rows],values,equal_nan=True)
                assert [x['date'] for x in rows]==list(dates)
                state['phase']=6.1
            elif phase==6.1:
                w=window.insar;v=w.viewer
                if not (out/'export-grid.tif').is_file() or 'Saving GeoTIFF' in v.status.text():return
                import numpy as np,rasterio,h5py
                from satellite_studio_v4.core import raster
                with rasterio.open(out/'export-grid.tif') as t:
                    assert t.shape==(89,124) and t.crs.to_epsg()==32652 and t.transform==v.info.transform
                    exported=t.read(1,masked=True).filled(np.nan)
                with h5py.File(v.info.path) as f:
                    ds=f[v.dataset.currentText()];expected=raster._valid(ds[v.slider.value()],raster.hdf_attrs(v.info,ds))
                np.testing.assert_allclose(exported,expected,equal_nan=True)
                checks.append('Actual export buttons save map PNG, time-series PNG/CSV and original-grid GeoTIFF; CSV dates/values/units and TIFF values/CRS/transform round-trip exactly')
                w.v3_results.setCurrentIndex(1);state['phase']=7
            elif phase==7:
                w=window.insar;t=w.viewer.terrain
                if getattr(t,'payload',None) is None:return
                from satellite_studio_v4.analysis.qa import terrain_pixels
                import numpy as np
                w.v4_result_ui.toggle.setChecked(False)
                visible=terrain_pixels(t,out/'07-terrain-gpu.png');t.actor.SetVisibility(False)
                hidden=terrain_pixels(t);t.actor.SetVisibility(True);terrain_pixels(t)
                changed=int(np.any(np.abs(visible.astype(int)-hidden.astype(int))>3,axis=-1).sum())
                assert changed>100,changed
                save_to(out/'export-terrain.png',w.v4_result_ui.save_png)
                assert (out/'export-terrain.png').stat().st_size>10000
                checks.append({'actual_gpu_mesh_pixels':changed})
                shot('07-result-3d');state['phase']=8
            elif phase==8:
                w=window.insar;t=w.viewer.terrain
                w.v4_result_ui.toggle.setChecked(True);assert t.sidebar.parentWidget() is w.v4_result_ui.mode_tools
                shot('08-result-3d-tools');checks.append('Real 3D terrain and right camera controls retain their data and can be hidden')
                w.v3_results.setCurrentIndex(2);w.v4_result_ui.send_plate()
                assert w.v4_spatial.currentIndex()==3 and w.v4_plate_compare.insar is not None
                checks.append('Selected real grid time series and incidence metadata reach plate comparison')
                shot('09-plate-compare')
                w.v4_go('plates');shot('09-skater');w.v4_go('help');shot('10-engine-help')
                if '--qa-library-root' not in sys.argv:finish();return
                import os
                library=Path(sys.argv[sys.argv.index('--qa-library-root')+1]).resolve()
                os.environ['SATELLITE_STUDIO_PROJECT_ROOT']=str(library)
                projects=[p for p in library.glob('*/project.json') if '간사이' in p.parent.name]
                assert len(projects)==1,projects
                state['kansai_project']=projects[0]
                window.load_project(str(projects[0]));window.insar.v4_go('cloud');state['phase']=9
            elif phase==9:
                w=window.insar;cloud=w.v4_cloud
                if cloud._scan is not None:return
                candidates=[(i,cloud.list.item(i).data(__import__('PySide6.QtCore',fromlist=['Qt']).Qt.UserRole)) for i in range(cloud.list.count())]
                index,entry=next((i,e) for i,e in candidates if e.scientific_status=='internal_reference_relative_los_diagnostic')
                state['base_entry']=next(e for _,e in candidates if e.scientific_status=='airport_quality_failed')
                cloud.list.setCurrentRow(index);state['chosen_path']=str(entry.result_path)
                assert entry.date_count==42 and entry.crs=='EPSG:32653'
                assert '2,111' in cloud.note.text() and entry.diagnostic_mask.is_file()
                assert cloud.canvas.provider=='osm'
                cloud.canvas.set_provider('gsi')
                state['phase']=9.1
            elif phase==9.1:
                cloud=window.insar.v4_cloud;canvas=cloud.canvas
                if canvas.pending or canvas.queue or len(canvas.tiles)<8:return
                assert canvas.provider=='gsi'
                shot('11-kansai-cloud-aerial')
                checks.append({'Kansai_GSI_cloud_photo_tiles':len(canvas.tiles),'unavailable_tiles':len(canvas.failed)})
                cloud.open_selected();state['phase']=10
            elif phase==10:
                w=window.insar;v=w.viewer
                if v.info is None or getattr(v,'v2_pending',0) or v.v2_map.payload is None:return
                assert str(v.info.path)==state['chosen_path'],(v.info.path,state['chosen_path'])
                assert w.pages.currentWidget() is w.v3_results and len(v.info.dates)==42
                assert w.v4_result_ui.quality_notice.isVisible() and '2,111' in w.v4_result_ui.quality_notice.text()
                v.v2_map.canvas.set_provider('gsi');v.v2_map.opacity.setValue(55);state['phase']=10.1
            elif phase==10.1:
                w=window.insar;canvas=w.viewer.v2_map.canvas
                if canvas.pending or canvas.queue or len(canvas.tiles)<8:return
                shot('12-kansai-result-aerial')
                checks.append('Cloud button opens the exact selected diagnostic run with 42 epochs, aerial basemap and persistent scientific warning')
                entry=state['base_entry'];state['chosen_path']=str(entry.result_path)
                window.open_cloud_result(str(entry.project_path),str(entry.result_path));state['phase']=11
            elif phase==11:
                w=window.insar;v=w.viewer
                if v.info is None or getattr(v,'v2_pending',0) or v.v2_map.payload is None:return
                assert str(v.info.path)==state['chosen_path'],(v.info.path,state['chosen_path'])
                assert '통과 0개' in w.v4_result_ui.quality_notice.text()
                assert w.v3_results.los_series is None,'Old time-series cache survived run switch'
                checks.append('Switching to the base run keeps the exact chosen file, replaces the quality warning, and clears previous point-series cache')
                finish()
        except Exception:finish(traceback.format_exc())
    timer.timeout.connect(step);timer.start()
