"""Development/packaged integration check against separately downloaded real files."""
import json,time,traceback,uuid
from pathlib import Path
import numpy as np
from PySide6.QtCore import QTimer,Qt

def start(app,window,config_path):
    config=json.loads(Path(config_path).read_text(encoding='utf-8'));out=Path(config['output']);out.mkdir(parents=True,exist_ok=True)
    report={'checks':[]};state={'step':0,'since':time.monotonic()};window.resize(1560,980)
    def error(e):raise RuntimeError(str(e))
    window.error=error
    def shot(name):window.grab().save(str(out/(name+'.png')))
    def advance(label):report['checks'].append(label);state['step']+=1;state['since']=time.monotonic();print('QA',label,flush=True)
    def tick():
        try:
            step=state['step'];w=window.insar
            if time.monotonic()-state['since']>180:raise TimeoutError('QA step '+str(step)+' · '+(w.spatial.status.text() if hasattr(w,'spatial') else ''))
            if step==0:
                window.select_nisar();window.hub.name.setText('NISAR QA '+uuid.uuid4().hex[:6]);window.hub.location.setText(str(out/'projects'));assert window.hub.create.isEnabled();shot('hub');window.hub.create.click()
                assert window.project.data['module']=='nisar';state['nisar_path']=str(window.project.path)
                window.insar.set_aoi(config['aoi']);window.insar.add_paths(config['sme2']);advance('NISAR project created; native input inspection started')
            elif step==1:
                if w.busy():return
                assert w.check['kind']=='SME2',w.input_status.text();assert w.run_sme.isEnabled();assert not w.run_mintpy.isEnabled()
                w.workflow_nav.setCurrentRow(3);w.native.tabs.setCurrentIndex(0)
                p=w.native.payload;r,c=np.argwhere(np.isfinite(p['values']))[0];w.native.pick(int(r*p['stride']+p['row_offset']),int(c*p['stride']+p['col_offset']));advance('SME2 recognized; correct analysis gated; source point selected')
            elif step==2:
                if w.busy():return
                assert len(w.native.series)==3;assert all(s['valid'] for s in w.native.series)
                shot('sme2-map');w.native.tabs.setCurrentIndex(1);shot('sme2-series');w.native.tabs.setCurrentIndex(2);advance('SME2 exact point values and 3-date series')
            elif step==3:
                if w.busy():return
                assert w.native.terrain.actor is not None;shot('sme2-3d')
                from vtkmodules.vtkRenderingCore import vtkWindowToImageFilter
                from vtkmodules.vtkIOImage import vtkPNGWriter
                f=vtkWindowToImageFilter();f.SetInput(w.native.terrain.vtk.GetRenderWindow());f.ReadFrontBufferOff();f.Update()
                writer=vtkPNGWriter();writer.SetFileName(str(out/'sme2-3d-render.png'));writer.SetInputConnection(f.GetOutputPort());writer.Write()
                w.workflow_nav.setCurrentRow(2);w.start_sme();advance('SME2 VTK surface built; analysis started')
            elif step==4:
                if w.busy():return
                assert w.project.data.get('nisar',{}).get('last_sme2'),w.log.toPlainText()
                folder=w.project.resolve(w.project.data['nisar']['last_sme2']);manifest=json.loads((folder/'provenance.json').read_text(encoding='utf-8'))
                assert manifest['status']=='completed';assert len(manifest['summary'])==3
                report['sme2_summary']=manifest['summary'];w.paths=[];w.add_paths(config['gunw']);advance('SME2 native analysis/GeoTIFF/CSV/HDF5 exports completed')
            elif step==5:
                if w.busy():return
                assert w.check['kind']=='GUNW';assert not w.run_sme.isEnabled();assert not w.run_mintpy.isEnabled()
                w.dem.setText(config['dem']);w.datum.setCurrentIndex(1);w.engine_path.setText(config['engine']);assert w.run_mintpy.isEnabled(),w.readiness.text()
                w.workflow_nav.setCurrentRow(2);w.start_mintpy();advance('GUNW network validated; MintPy started with explicit DEM')
            elif step==6:
                if not w.job.active and w.job.request['state']!='completed':raise RuntimeError(w.log.toPlainText()[-3000:])
                if w.busy() or w.viewer.info is None or w.viewer.data is None or w.viewer.v2_pending or w.viewer.v2_map.payload is None:return
                if not state.get('raw_comparison_started'):
                    state['raw_comparison_started']=True;w.result_choice.setCurrentIndex(1);return
                if not state.get('raw_comparison_checked'):
                    assert Path(w.viewer.info.path).parent.name=='uncorrected';assert 'uncorrected' in w.spatial.path.text()
                    state['raw_comparison_checked']=True;w.result_choice.setCurrentIndex(0);return
                if not state.get('spatial_checked'):
                    if not w.spatial.check_button.isEnabled():return
                    state['spatial_checked']=True;w.workflow_nav.setCurrentRow(4);w.spatial.check_data();return
                if w.spatial.layer is None or w.spatial.v2_map.payload is None:return
                assert np.isfinite(w.spatial.v2_map.payload['values']).any()
                w.spatial.detail.setCurrentIndex(w.spatial.detail.count()-1);shot('spatial-map');w.workflow_nav.setCurrentRow(3)
                assert w.job.request['state']=='completed',w.log.toPlainText()[-2000:]
                assert Path(w.viewer.info.path).name=='velocity.h5';assert str(w.job.folder) in w.spatial.path.text()
                assert w.viewer.v2_map.payload is not None;shot('gunw-result');report['mintpy_folder']=str(w.job.folder)
                w.viewer.expand_view();w.viewer.expand_view();advance('Real GUNW MintPy result + same-run Spatial linkage + expand restoration')
            elif step==7:
                window.save();window.change_theme(1);window.theme_picker.setCurrentIndex(1);shot('white-mode')
                window.show_launcher();window.create_project('InSAR QA '+uuid.uuid4().hex[:6],str(out/'projects'),'insar');state['insar_path']=str(window.project.path)
                window.insar.viewer.open_file(config['insar_result']);window.show_insar(2);advance('Project/theme switching; V1 InSAR opened unchanged')
            elif step==8:
                if w.viewer.info is None or w.viewer.data is None or getattr(w.viewer,'v2_pending',0):return
                assert w.viewer.v2_map.payload is not None
                shot('insar-map');window.load_project(state['nisar_path']);window.load_project(state['insar_path']);window.load_project(state['nisar_path']);advance('InSAR full viewport map and repeated project switching')
            elif step==9:
                if w.busy():return
                window.save();window.close_project();window.load_project(state['nisar_path']);advance('NISAR project saved, closed and reopened')
            elif step==10:
                if w.busy() or w.viewer.info is None or w.viewer.v2_map.payload is None or w.viewer.v2_pending:return
                assert len(w.paths)==2;assert w.aoi==config['aoi'];assert w.check['kind']=='GUNW';assert w.datum.currentIndex()==1
                assert str(Path(w.viewer.info.path).parent)==str(w.project.resolve(w.project.data['nisar']['last_mintpy']))
                folder=w.project.resolve(w.project.data['nisar']['last_mintpy'])
                correction=json.loads((folder/'corrections.json').read_text())
                assert correction['state']=='completed';assert len(correction['selected'])==3
                assert w.result_choice.isVisibleTo(w.result_tabs)
                assert (folder/'uncorrected/timeseries.h5').is_file();assert (folder/'correction_velocity_change.tif').is_file()
                report['corrections']=correction
                advance('Input paths, AOI, confirmed DEM datum and matching MintPy results persisted on reopen')
            else:
                report['status']='passed';finish(0)
        except Exception:
            report.update(status='failed',error=traceback.format_exc(),step=state['step']);print(report['error'],flush=True);shot('failed');finish(1)
    def finish(code):
        timer.stop();(out/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
        for p,w in window.sessions.values():
            try:
                if hasattr(w,'shutdown'):w.shutdown()
                else:w.viewer.terrain.shutdown();w.research.shutdown()
            except Exception:pass
        app.exit(code)
    timer=QTimer(window);timer.timeout.connect(tick);timer.start(200);window._v2_qa_timer=timer
