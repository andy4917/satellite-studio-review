"""Packaged V4 integration test on read-only real MintPy outputs."""
from pathlib import Path
import json,time,traceback,hashlib
import numpy as np
from PySide6.QtCore import QTimer


def start(app,window,out):
    config=json.loads((out/'fixture.json').read_text(encoding='utf8'))
    state={'phase':0,'since':time.monotonic(),'checks':[]};timer=QTimer(window);window._results_qa=timer
    def step(phase,label):
        state.update(phase=phase,since=time.monotonic());state['checks'].append(label)
        (out/'progress.json').write_text(json.dumps(state['checks'],ensure_ascii=False),encoding='utf8')
    def finish(error=None):
        timer.stop();report=dict(status='failed' if error else 'passed',error=error,phase=state['phase'],checks=state['checks'],project=str(window.project.path) if window.project else None)
        (out/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
        window.grab().save(str(out/('failed.png' if error else 'mintpy-velocity.png')))
        app.setProperty('qaFailure',bool(error));app.quit()
    window.error=lambda message:finish(str(message))
    def ready(v,path=None):
        return v.info is not None and (path is None or Path(v.info.path)==Path(path)) and v.data is not None and not getattr(v,'v2_pending',0)
    def product_paths(choice):
        for i in range(choice.count()):
            data=choice.itemData(i)
            path=data.get('path') if isinstance(data,dict) else data
            if path:yield Path(path)
    def terrain_check(t,name):
        from satellite_studio_v4.analysis.qa import terrain_pixels
        visible=terrain_pixels(t,out/(name+'-native.png'))
        t.save_png(str(out/(name+'-export.png')))
        assert (out/(name+'-export.png')).stat().st_size>10000
        t.actor.SetVisibility(False);hidden=terrain_pixels(t);t.actor.SetVisibility(True);terrain_pixels(t)
        assert np.any(np.abs(visible.astype(int)-hidden.astype(int))>3,axis=1).sum()>100,'No terrain pixels in the rendered frame'
    def tick():
        try:
            if time.monotonic()-state['since']>90:raise TimeoutError(str(state['phase']))
            phase=state['phase'];w=window.insar
            if phase==0:
                window.resize(1500,960);window.create_project('MintPy results validation',str(out/'projects'),'insar');w=window.insar
                for track in ('ASC','DESC'):
                    folder=Path(config[track]);w.v3_multi.fields[track+'_series'].setText(str(folder/'timeseries.h5'))
                    w.v3_multi.fields[track+'_geometry'].setText(str(folder/'inputs/geometryGeo.h5'))
                w.v3_multi.save();w.v4_go('results');w.v3_results.select_source('ASC')
                step(1,'Opened ASC series through the V4 track selector')
            elif phase==1:
                if not ready(w.viewer):return
                r=w.v3_results;v=w.viewer;p=w.v4_result_ui.products
                assert [w.v4_navigation.item(i).text() for i in range(w.v4_navigation.count())]==['자료검색','데이터 인풋','MintPy 결과 보기','구역팔레트','공간분석','최근 작업물','엔진 및 도움말']
                assert not r.isAncestorOf(w.v4_result_catalog)
                names=[path.name for path in product_paths(p.choice)]
                assert all(n in names for n in ['velocity.h5','timeseries.h5','temporalCoherence.h5','maskTempCoh.h5','geometryGeo.h5','smallbaselineApp.cfg'])
                from satellite_studio_v4.core.raster import inspect
                from satellite_studio_v4.core.result_files import result_products,RASTER_SUFFIXES
                state['queue']=[]
                for path in result_products(config['ASC']):
                    if path.suffix.lower() in RASTER_SUFFIXES:
                        info=inspect(str(path))
                        state['queue'] += [(str(path),ds) for ds in info.datasets]
                state['tested']=[];step(2,'All run products available in the visible 2D catalog; spatial page has separate ownership')
            elif phase==2:
                if not state['queue']:
                    step(5,f"Rendered {len(state['tested'])} raster datasets");return
                path,ds=state['queue'].pop(0);state['target']=(path,ds)
                w.v4_result_ui.products.open_path(path);step(3,'Open '+Path(path).name+' / '+ds)
            elif phase==3:
                path,ds=state['target'];v=w.viewer
                if not ready(v,path):return
                if v.dataset.currentText()!=ds:v.dataset.setCurrentText(ds)
                step(4,'Select dataset '+ds)
            elif phase==4:
                path,ds=state['target'];v=w.viewer
                if not ready(v,path):return
                from satellite_studio_v4.core import raster
                expected=raster.preview(v.info,ds,v.slider.value())
                np.testing.assert_allclose(v.data,expected,equal_nan=True)
                if ds in ('coherence','temporalCoherence','mask'):assert v.info.attrs['UNIT']=='1'
                if ds in ('velocity','velocityStd'):assert v.info.attrs['UNIT']=='m/year'
                if ds in ('incidenceAngle','azimuthAngle'):assert v.info.attrs['UNIT']=='degree'
                assert w.v3_results.key=='ASC'
                assert w.v3_results.modes.currentIndex()==0
                assert w.v4_result_ui.timeline.isHidden()==(len(v.info.shapes[ds])!=3)
                state['tested'].append((path,ds));step(2,'Values and unit checked against original file')
            elif phase==5:
                p=w.v4_result_ui.products;p.open_path(Path(config['ASC'])/'smallbaselineApp.cfg')
                assert p.text.toPlainText();assert w.v3_results.stack.currentWidget() is p.page
                assert not w.v3_results.modes.isTabEnabled(1)
                assert not w.v4_result_ui.actions['tiff'].isEnabled()
                png=next(Path(config['ASC']).glob('*.png'));p.open_path(png);assert not p.image.pixmap().isNull()
                if config.get('pdf'):
                    p.open_path(config['pdf']);assert p.pdf_doc.pageCount()>0
                p.open_path(Path(config['ASC'])/'timeseries.h5');step(6,'Configuration and PNG render inside 2D; document mode cannot enter 3D')
            elif phase==6:
                if not ready(w.viewer,Path(config['ASC'])/'timeseries.h5'):return
                w.v3_results.modes.setCurrentIndex(1);step(7,'Entered native 3D from the same input series')
            elif phase==7:
                t=w.viewer.terrain
                if t.busy or t.payload is None:return
                assert t.payload['values'].size>0
                terrain_check(t,'mintpy-3d')
                assert not w.v4_result_ui.timeline.isHidden()
                window.grab().save(str(out/'mintpy-3d.png'))
                w.v4_result_ui.products.open_path(Path(config['ASC'])/'velocity.h5');step(8,'Native 3D prepared; switch to velocity explicitly returns to 2D')
            elif phase==8:
                if not ready(w.viewer,Path(config['ASC'])/'velocity.h5'):return
                assert w.v3_results.modes.currentIndex()==0;assert w.viewer.terrain.payload is None
                catalog=w.v4_result_catalog
                payload={'result':{'report':{'method':'Isolation regression','I':0.25},'arrays':{}},'layer':dict(values=np.arange(4,dtype=float).reshape(2,2),valid=np.ones((2,2),bool),
                    extras={},unit='m',report={'dataset':'timeseries'},grid=dict(
                    transform=[289000,4162000,20,-20],crs='EPSG:32652',metric=True,coordinate_unit='m')),
                    'palette_state':{'display':{'osm':False}}}
                h=catalog.store.save('moran','Isolation check',payload);state['spatial_id']=h['id'];catalog.refresh(select_id=h['id'])
                w.v4_go('spatial');assert w.pages.currentWidget() is w.v4_pages['spatial'];step(9,'Opened a spatial-only test record without changing the MintPy selection')
            elif phase==9:
                catalog=w.v4_result_catalog
                if catalog.pending_reads:return
                assert catalog._loaded and catalog.choice.currentData()==state['spatial_id'],(catalog.status.text(),catalog.choice.currentData(),state['spatial_id'])
                before=w.viewer.info.path
                window.grab().save(str(out/'spatial-results.png'))
                w.v4_go('results');assert w.viewer.info.path==before
                catalog.select_basic();assert catalog.choice.currentData()==state['spatial_id']
                w.v3_results.select_source('DESC');step(10,'Spatial selection survives return to MintPy; DESC switch retains its own run')
            elif phase==10:
                if not ready(w.viewer,Path(config['DESC'])/'timeseries.h5'):return
                assert Path(config['DESC'])/'velocity.h5' in product_paths(w.v4_result_ui.products.choice)
                w.v3_multi.load_result(config['combined']);w.v3_results.pending='up';step(11,'Load existing combined bundle through the V4 result loader')
            elif phase==11:
                if w.v3_multi.task:return
                assert w.v3_multi.result is not None,w.v3_multi.status.text()
                assert w.v3_results.key=='up'
                w.v3_multi.date_choice.setCurrentIndex(len(w.v3_multi.result.dates)-1)
                state['combined_date']=w.v3_multi.date_choice.currentText()
                w.v3_results.modes.setCurrentIndex(1);step(12,'Combined paths initialized before rendering; enter combined 3D')
            elif phase==12:
                t=w.v3_multi.terrain
                if t is None or t._prepared is None or t.payload is None:return
                terrain_check(t,'combined-3d')
                assert w.v3_multi.date_choice.currentText()==state['combined_date']==t.date.currentText()
                window.grab().save(str(out/'combined-3d.png'))
                t.set_date(t._index-1);step(12.1,'Advance combined date with smooth display enabled')
            elif phase==12.1:
                t=w.v3_multi.terrain
                if time.monotonic()-state['since']<1 or t.animating:return
                assert w.v3_multi.date_choice.currentText()==t.date.currentText()
                t.set_component('east');t.play.setChecked(True);state['play_index']=t._index
                step(12.2,'Switch Up to East and start native date playback')
            elif phase==12.2:
                t=w.v3_multi.terrain
                (out/'playback-state.json').write_text(json.dumps(dict(index=t._index,initial=state['play_index'],visible=t.isVisible(),playing=t.play.isChecked(),animating=t.animating,busy=t.busy)),encoding='utf8')
                if t._index==state['play_index']:return
                t.play.setChecked(False);t.finish_transition();t.set_component('up');terrain_check(t,'combined-after-playback')
                w.v3_results.modes.setCurrentIndex(0);w.v3_results.select_source('ASC');step(13,'Combined 3D renders and returns to independent ASC results')
            elif phase==13:
                if not ready(w.viewer,Path(config['ASC'])/'timeseries.h5'):return
                w.v4_result_ui.products.open_path(Path(config['ASC'])/'velocity.h5');step(14,'Final display: ASC velocity in MintPy 2D')
            elif phase==14:
                if not ready(w.viewer,Path(config['ASC'])/'velocity.h5'):return
                assert w.v4_result_catalog.choice.currentData()==state['spatial_id']
                window.save();finish()
        except Exception:finish(traceback.format_exc())
    timer.timeout.connect(tick);timer.start(250)
