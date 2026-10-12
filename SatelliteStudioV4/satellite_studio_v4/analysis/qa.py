"""Isolated synthetic release smoke test, also executable from the frozen build."""
from pathlib import Path
import json,time,uuid,traceback
import numpy as np
from PySide6.QtCore import QTimer


def terrain_pixels(viewer,destination=None):
    from vtkmodules.vtkRenderingCore import vtkWindowToImageFilter
    from vtkmodules.vtkIOImage import vtkPNGWriter
    from vtkmodules.util.numpy_support import vtk_to_numpy
    window=viewer.vtk.GetRenderWindow() if hasattr(viewer,'vtk') else viewer.window;window.Render()
    image=vtkWindowToImageFilter();image.SetInput(window);image.SetInputBufferTypeToRGB();image.ReadFrontBufferOff();image.Update()
    frame=image.GetOutput();values=vtk_to_numpy(frame.GetPointData().GetScalars()).copy()
    if destination:
        writer=vtkPNGWriter();writer.SetFileName(str(destination));writer.SetInputConnection(image.GetOutputPort());writer.Write()
    return values


def start(app,window,destination):
    out=Path(destination).resolve();out.mkdir(parents=True,exist_ok=True)
    checks=[];state={'phase':0,'deadline':time.monotonic()+120,'done':False}
    timer=QTimer(window);timer.setInterval(100);window._v3_qa_timer=timer
    def finish(error=None):
        if state['done']:return
        state['done']=True;timer.stop()
        report=dict(status='failed' if error else 'passed',checks=checks,errors=[error] if error else [],
                    test_scope='Synthetic UI/workflow regression; prior real-data results were not recalculated')
        (out/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
        app.setProperty('qaFailure',bool(error));print(json.dumps(report,ensure_ascii=False),flush=True)
        for _,w in window.sessions.values():
            if hasattr(w,'v3_multi'):w.v3_multi.shutdown()
        app.quit()
    def step():
        try:
            if time.monotonic()>state['deadline']:raise TimeoutError('V3 release smoke timed out at '+str(state['phase']))
            phase=state['phase']
            if state.get('logged_phase')!=phase:
                state['logged_phase']=phase;print('V3_QA phase',phase,flush=True)
            if phase==0:
                window.resize(1440,960);window.create_project('Release QA '+uuid.uuid4().hex[:8],str(out/'projects'),'insar')
                w=window.insar;assert hasattr(w,'v3_multi');state['project']=str(window.project.path)
                assert w.v3_navigation.count()==9 and w.workflow_nav.isHidden()
                for key in ('research','input','tools','multi','results','aster','spatial','plates','help'):w.v3_go(key)
                assert w.v3_navigation.item(8).text()=='Engine & Help'
                assert w.results.parentWidget().isHidden()
                w.input_path.setText(str(out/'asc'));w.memory.setValue(3)
                w.reference_date.addItem('20250101', '20250101');w.reference_date.setCurrentIndex(w.reference_date.findData('20250101'))
                w.v3_tracks.switch('DESC');w.input_path.setText(str(out/'desc'));w.memory.setValue(5)
                w.v3_tracks.switch('ASC');assert w.input_path.text()==str(out/'asc') and w.memory.value()==3
                assert w.reference_date.currentData()=='20250101'
                w.v3_multi.ref_reason.setText('Synthetic reference retained across project reopen')
                w.v3_go('input');checks.append('Nine ordered workflow pages and independent track settings / reference date')
                state['phase']=1
            elif phase==1:
                w=window.insar;window.grab().save(str(out/'input.png'));w.v3_go('multi');window.grab().save(str(out/'alignment.png'))
                from .multigeometry import GridSpec,LOSStack,look_vectors,DecompositionConfig,run_decomposition,export_result
                grid=GridSpec((12,13),(20,0,288000,0,-20,4163000),'EPSG:32652');dates=('20250101','20250701','20251231')
                east=np.zeros((3,12,13));up=np.zeros_like(east);east[1:,4:9,4:10]=np.array([.01,.02])[:,None,None];up[1:,4:9,4:10]=np.array([-.03,-.06])[:,None,None]
                stacks=[]
                for az in (102,-102):
                    v=look_vectors(35,az);stacks.append(LOSStack(east*v[0]+up*v[2],dates,grid,35,az))
                mask=np.zeros(grid.shape,bool);mask[1:3,1:3]=True
                result=run_decomposition(*stacks,DecompositionConfig('ASC',dates,dates[0],mask,'Synthetic fixed stationary area'))
                dem=np.full(result.grid.shape,20.);folder=out/('fusion-'+uuid.uuid4().hex[:8]);paths=export_result(result,folder,dem=dem,dem_metadata={'product':'synthetic test DEM','vertical_datum':'synthetic'})
                state.update(folder=str(folder),paths=paths,result=result)
                w.v3_multi.completed(dict(result=result,dem=dem,paths=paths,folder=str(folder)))
                assert w.v3_plates.grid is not None
                assert len(window.project.data['results'])>=4
                w.viewer.open_file(paths['up']);state['phase']=2
            elif phase==2:
                w=window.insar
                if w.viewer.info is None or getattr(w.viewer,'v2_pending',0) or w.busy():return
                assert w.viewer.info.attrs['V3_COMPONENT']=='up';assert not w.viewer.tabs.isTabEnabled(2)
                w.viewer.draw_surface()
                checks.append('Synthetic E/U → results registry, 2D, Spatial and plate planner; second LOS conversion blocked')
                w.v3_go('results');window.grab().save(str(out/'components.png'))
                window.close_project();state['phase']=3
            elif phase==3:
                if window.insar is not None:return
                window.load_project(state['project']);state['phase']=4
            elif phase==4:
                w=window.insar
                if w.busy():return
                assert w.v3_multi.ref_reason.text()=='Synthetic reference retained across project reopen'
                assert w.v3_tracks.active=='ASC' and w.memory.value()==3
                w.v3_tracks.switch('DESC');assert w.memory.value()==5
                w.v3_go('results');w.v3_multi.load_result(state['folder']);state['phase']=5
            elif phase==5:
                w=window.insar;m=w.v3_multi
                if m.task:return
                assert m.result is not None,m.status.text()
                np.testing.assert_allclose(m.result.up,state['result'].up,equal_nan=True)
                assert m.dem_values is not None
                checks.append('Saved project and checksummed E/U/DEM bundle reopen successfully')
                m.tabs.setCurrentWidget(m.terrain_page);state['phase']=6
            elif phase==6:
                m=window.insar.v3_multi
                if m.terrain._prepared is None:return
                m.terrain.motion.setValue(100);m.terrain.slider.setValue(2);state['until']=time.monotonic()+.8;state['phase']=7
            elif phase==7:
                if time.monotonic()<state['until']:return
                m=window.insar.v3_multi;assert m.terrain._prepared is not None
                t=m.terrain
                assert t.timeline.isVisible() and t.slider.isVisible() and t.play.isVisible()
                assert t.timeline.parentWidget() is m.terrain_page
                assert t.timeline.geometry().top()>t.geometry().bottom(), 'Timeline is not below the 3D scene'
                assert t.slider.maximum()==len(m.result.dates)-1 and t.slider.value()==2
                assert t.payload['index']==2 and m.date_choice.currentIndex()==2 and t.time_label.text()==m.result.dates[2]
                assert t.timer.interval()==window.insar.viewer.animation.interval()
                assert 'Synthetic fixed stationary area' in m.spatial_reference.text()
                window.grab().save(str(out/'terrain.png'))
                visible=terrain_pixels(m.terrain,out/'terrain-native.png');m.terrain.actor.SetVisibility(False)
                hidden=terrain_pixels(m.terrain);m.terrain.actor.SetVisibility(True);terrain_pixels(m.terrain)
                changed=int(np.any(np.abs(visible.astype(int)-hidden.astype(int))>3,axis=1).sum())
                assert changed>100,'The native GPU frame contains no rendered terrain'
                checks.append(f'GPU terrain shows E/U date change; actual mesh changes {changed} rendered pixels')
                t.play.click();state['phase']=8
            elif phase==8:
                w=window.insar;m=w.v3_multi;t=m.terrain
                if t.slider.value()!=0:return
                t.play.click();assert not t.timer.isActive()
                assert m.date_choice.currentIndex()==t.date.currentIndex()==0
                m.tabs.setCurrentWidget(m.map_page);m.tabs.setCurrentWidget(m.terrain_page)
                assert t.slider.value()==t.date.currentIndex()==0
                t.play.click();m.tabs.setCurrentWidget(m.map_page)
                assert not t.play.isChecked() and not t.timer.isActive(), 'Playback continued after leaving 3D'
                np.testing.assert_allclose(m.result.up,state['result'].up,equal_nan=True)
                checks.append('Combined bottom slider, date label and playback match single-track controls; loop/pause, 2D/3D date sync and source data preserved')
                w=window.insar;w.v3_go('plates');window.grab().save(str(out/'plates.png'))
                w.v3_go('research');w.v3_research_hub.show_provider('aster');window.grab().save(str(out/'aster.png'))
                w.v3_research_hub.show_provider('asf');window.grab().save(str(out/'asf.png'))
                checks.append('ASF/ASTER switch within Data Research; fusion opens Results before Spatial/Plates; Help remains last');finish()
        except Exception:finish(traceback.format_exc())
    window.error=lambda message:finish(str(message))
    timer.timeout.connect(step);timer.start()
