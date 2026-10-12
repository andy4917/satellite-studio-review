"""V3 shell integration: reuse the exact V2 engine and preserve independent track state."""
from pathlib import Path
from types import MethodType
import json
from PySide6.QtCore import Qt,QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QWidget,QVBoxLayout,QHBoxLayout,QLabel,QPushButton,QComboBox,QGroupBox,QLineEdit,QTabWidget
from .multi_view import MultiGeometryPanel,path_row


class TrackInputs(QWidget):
    def __init__(self,workspace,project):
        super().__init__();self.workspace=workspace;self.project=project;self.restoring=False
        self.defaults=dict(coherence=workspace.coherence.value(),memory=workspace.memory.value(),endstep=workspace.endstep.currentData(),reference='auto')
        self.state=project.data.setdefault('v3',{}).setdefault('tracks',{});self.active=project.data['v3'].get('active_track','ASC')
        if self.active not in ('ASC','DESC'):self.active='ASC'
        if not self.state and workspace.input_path.text():
            self.state[self.active]=dict(input=workspace.input_path.text(),output=workspace.output_path.text(),
                coherence=workspace.coherence.value(),coherence_enabled=workspace.filter_coherence.isChecked(),memory=workspace.memory.value(),
                endstep=workspace.endstep.currentData(),reference=workspace.reference_date.currentData(),extra=workspace.extra_cfg.toPlainText(),
                migration='Existing V2 settings retained; orbit must be verified with Data Check.')
        outer=QVBoxLayout(self);outer.setContentsMargins(0,0,0,0);row=QHBoxLayout();outer.addLayout(row);self.paths={};self.buttons={};self.view_buttons={}
        for track,title in [('ASC','Ascending'),('DESC','Descending')]:
            card=QGroupBox(title);layout=QVBoxLayout(card);edit=QLineEdit();edit.setPlaceholderText('Preprocessed '+title+' interferogram folder');self.paths[track]=edit
            layout.addWidget(path_row(edit,title+' input folder',True));button=QPushButton('Configure / process '+track);self.buttons[track]=button;layout.addWidget(button);row.addWidget(card,1)
            view=QPushButton(track+' · View this result only');self.view_buttons[track]=view;layout.addWidget(view);view.clicked.connect(lambda _,t=track:self.view_result(t))
            edit.setText(self.state.get(track,{}).get('input',''));edit.textChanged.connect(lambda value,t=track:self.path_changed(t,value));button.clicked.connect(lambda _,t=track:self.switch(t))
        self.caption=QLabel();self.caption.setWordWrap(True);outer.addWidget(self.caption)
        from .research_hub import ResearchLabels
        self.labels=ResearchLabels(self)
        for t,view in self.view_buttons.items():self.labels.add(view,'setText',t+' · View this result only',t+' · 이 결과만 보기')
        self.restore(self.active)
        workspace.input_path.textChanged.connect(self.live_changed)
        self.old_capture=workspace.capture
        def capture(w):
            self.capture()
            if hasattr(w,'v3_multi'):w.v3_multi.save()
            self.old_capture()
        workspace.capture=MethodType(capture,workspace)
        workspace.run_recorded.connect(self.record_run)
        self.pending_run=None
        previous_run=workspace.run
        def run(w,request):
            if w.job.active or w.preparing:return previous_run(request)
            self.pending_run=dict(track=self.active,folder=str(request.cwd),tool=request.tool,preflight=request.preflight)
            previous_run(request)
            if not w.job.active:self.pending_run=None
        workspace.run=MethodType(run,workspace)
        workspace.job.finished.connect(self.engine_finished)

    def path_changed(self,track,value):
        if self.restoring:return
        self.state.setdefault(track,{})['input']=value
        if track==self.active:self.workspace.input_path.setText(value)
        self.project.save()

    def live_changed(self,value):
        if not self.restoring:
            self.paths[self.active].blockSignals(True);self.paths[self.active].setText(value);self.paths[self.active].blockSignals(False)

    def capture(self):
        if self.restoring:return
        w=self.workspace
        self.state[self.active]=dict(self.state.get(self.active,{}),input=w.input_path.text(),output=w.output_path.text(),
            coherence=w.coherence.value(),coherence_enabled=w.filter_coherence.isChecked(),memory=w.memory.value(),
            endstep=w.endstep.currentData(),reference=w.reference_date.currentData(),extra=w.extra_cfg.toPlainText(),area=w.saved_area())
        self.project.data.setdefault('v3',{})['active_track']=self.active

    def restore(self,track):
        self.restoring=True;w=self.workspace;state=self.state.get(track,{})
        w.input_path.setText(state.get('input',''));w.output_path.setText(state.get('output',str(self.project.root/'analysis'/track)))
        for key,control in [('coherence',w.coherence),('memory',w.memory)]:
            control.setValue(state.get(key,self.defaults[key]))
        w.filter_coherence.setChecked(state.get('coherence_enabled',False))
        for key,control in [('endstep',w.endstep),('reference',w.reference_date)]:
            value=state.get(key,self.defaults[key]);index=control.findData(value)
            if index<0 and key=='reference':control.addItem(str(value)+' (check data to validate)',value);index=control.count()-1
            if index>=0:control.setCurrentIndex(index)
        w.extra_cfg.setPlainText(state.get('extra',w.default_extra_config))
        if state.get('area') is not None:w.settings.setValue(w.area_key(),json.dumps(state['area']))
        w.invalidate_scan()
        self.active=track;self.restoring=False
        for key,button in self.buttons.items():button.setText(('● Active · ' if key==track else 'Configure / process ')+key)
        self.caption.setText(track+' settings below · ASC and DESC are processed independently. Verify orbit direction in Data Check before starting.')

    def switch(self,track):
        if track==self.active:return
        w=self.workspace
        if w.job.active or w.preparing or w.checking or w.validation_pending:
            self.caption.setText('Finish or stop the current check / analysis before switching tracks.');return
        self.capture();self.restore(track);self.project.data['v3']['active_track']=track;self.project.save()

    def record_run(self):
        self.capture()
        self.project.save()

    def engine_finished(self,code,cancelled):
        run=self.pending_run;self.pending_run=None
        if run and code==0 and not cancelled and not run['preflight'] and run['tool']=='smallbaselineApp.py':
            self.completed_run(run['track'],Path(run['folder']))

    def completed_run(self,track,folder):
        """Attach only this completed track's final LOS and same-run geometry."""
        from satellite_studio_v4.platform import result_sync
        import h5py
        folder=Path(folder).resolve();m=self.workspace.v3_multi
        source=result_sync.display_file(result_sync.outputs(folder))
        geometry=folder/'inputs/geometryGeo.h5'
        self.state.setdefault(track,{})['last_run']=str(folder)
        try:
            if source is None or not geometry.is_file():raise ValueError('Select the final LOS time series and its geometry in Multi-Geometry.')
            with h5py.File(source,'r') as h:
                if 'timeseries' not in h or h['timeseries'].ndim!=3 or h.attrs.get('V3_COMPONENT'):raise ValueError('This run has no final cumulative LOS time series yet.')
                shape=h['timeseries'].shape[-2:]
                direction=str(h.attrs.get('ORBIT_DIRECTION','')).upper()
                if direction and not direction.startswith(track):raise ValueError('Completed result orbit direction differs from the active track.')
            with h5py.File(geometry,'r') as h:
                if 'incidenceAngle' not in h or h['incidenceAngle'].shape!=shape:raise ValueError('Look geometry does not match this time series.')
            files={'series':str(source),'geometry':str(geometry)}
            previous=self.state[track].get('linked_files',{})
            for key,value in files.items():
                edit=m.fields[track+'_'+key]
                if not edit.text() or edit.text()==previous.get(key):edit.setText(value)
            self.state[track]['linked_files']=files;m.save()
            self.view_result(track)
            self.caption.setText(track+' completed · View this track or configure the other track for Multi-Geometry.')
        except (OSError,ValueError) as exc:
            self.workspace.v3_go('input');self.caption.setText(track+' completed · '+str(exc))
        self.project.save()

    def view_result(self,track):
        from satellite_studio_v4.platform import result_sync
        state=self.state.get(track,{})
        source=state.get('linked_files',{}).get('series')
        if not source:
            source=self.workspace.v3_multi.fields[track+'_series'].text()
        if not source or not Path(source).is_file():
            self.caption.setText(track+' · No completed result. Check and process this track first.');return
        import h5py
        try:
            with h5py.File(source,'r') as h:
                from .multigeometry import _text
                direction=_text(h.attrs.get('ORBIT_DIRECTION','')).upper()
                if h.attrs.get('V3_COMPONENT') or (direction and not direction.startswith(track)):
                    raise ValueError('Choose the matching '+track+' LOS result.')
        except (OSError,ValueError) as exc:
            self.caption.setText(str(exc));return
        folder=Path(source).parent
        files=result_sync.outputs(folder)
        self.workspace.v3_results.select_source(track)
        self.workspace.v3_go('results',legacy=True)
        self.workspace.spatial.path.setText(str(source));self.workspace.spatial.mask.clear();self.workspace.spatial.quality.clear();self.workspace.spatial.probe()



def install(workspace,project):
    if getattr(workspace,'v3_multi',None):return
    # V2 Results remain in Results Viewer; remove the duplicated Data Input card.
    input_page=workspace.pages.widget(0);workspace.results.parentWidget().hide()
    wrapper=QWidget();layout=QVBoxLayout(wrapper);layout.setContentsMargins(0,0,0,0)
    workspace.v3_input_page=input_page;workspace.v3_input_wrapper=wrapper
    workspace.pages.removeWidget(input_page);input_page.setParent(wrapper)
    track=TrackInputs(workspace,project);workspace.v3_tracks=track;layout.addWidget(track);layout.addWidget(input_page,1)
    workspace.pages.insertWidget(0,wrapper)
    input_page.show();track.setMaximumHeight(205)
    multi=MultiGeometryPanel(project);workspace.v3_multi=multi
    from .plates_view import PlatesPanel
    plates=PlatesPanel();workspace.v3_plates=plates
    from .research_view import TerrainResearch
    research=TerrainResearch(project);workspace.v3_terrain_research=research
    from .presentation import keep_labels
    for panel in (track,multi,plates,research):keep_labels(panel)
    from .research_hub import ResearchHub
    hub=ResearchHub(project,workspace.research,research);workspace.v3_research_hub=hub
    from .workflow import install as install_workflow
    from .aster_view import AsterPanel
    aster=AsterPanel(project,multi);workspace.v3_aster=aster
    install_workflow(workspace,multi,plates,hub,aster)
    aster.research.clicked.connect(lambda:(workspace.v3_go('research'),hub.show_provider('aster')))
    previous_shutdown=multi.shutdown
    def shutdown():
        aster.shutdown();previous_shutdown()
    multi.shutdown=shutdown
    old_busy=workspace.busy
    workspace.busy=MethodType(lambda w:bool(multi.task) or bool(aster.task) or plates.worker is not None or research.busy() or old_busy(),workspace)
    from .lifecycle import install_shutdown
    install_shutdown(workspace)
    def ready(payload):
        r=payload['result'];paths=payload['paths']
        project.register_results([Path(paths['up']),Path(paths['east']),Path(paths['audit']),Path(paths['provenance'])])
        workspace.v3_results.refresh_sources()
        workspace.spatial.path.setText(paths['up']);workspace.spatial.mask.clear();workspace.spatial.quality.clear();workspace.spatial.probe()
        try:plates.set_grid(r.up,r.support_mask,r.grid.transform,r.grid.crs,r.dates,unit='m',source=dict(component='up',provenance=paths['provenance']))
        except ValueError as exc:multi.audit.appendPlainText('Plate planner: '+str(exc))
        workspace.v3_go('results')
    multi.result_ready.connect(ready)
    # Components already contain physical E/U. The legacy LOS terrain adapter
    # must never divide them by incidence or treat East as vertical movement.
    viewer=workspace.viewer;old_opened=viewer.opened;old_surface=viewer.draw_surface
    def is_component(info):
        return info is not None and str(info.attrs.get('V3_COMPONENT','')) in ('east','up')
    def opened(v,info,token):
        if token!=v.generation:return
        component=is_component(info)
        v.tabs.setTabEnabled(2,not component)
        v.tabs.setTabToolTip(2,'Select Combined in Results Viewer → 3D.' if component else '')
        if component and v.tabs.currentIndex()==2:v.tabs.setCurrentIndex(0)
        old_opened(info,token)
        workspace.v3_results.on_legacy_opened(info)
    def surface(v):
        if is_component(getattr(v,'info',None)):
            v.status.setText('Derived E/U: select Combined in the unified Results Viewer.');return
        old_surface()
    viewer.opened=MethodType(opened,viewer);viewer.draw_surface=MethodType(surface,viewer)
    send=QPushButton('Send selected component to SKATER / Plates')
    multi.map_page.layout().addWidget(send)
    def send_component():
        if multi.result is None:return
        r=multi.result;component='up' if multi.component.currentIndex()==0 else 'east'
        try:
            plates.set_grid(getattr(r,component),r.support_mask,r.grid.transform,r.grid.crs,r.dates,unit='m',source=dict(component=component,provenance=multi.paths['provenance']))
            workspace.v3_go('plates')
        except ValueError as exc:multi.status.setText(str(exc))
    send.clicked.connect(send_component)
    def linked(path):aster.set_path(path);workspace.v3_go('aster')
    research.dem_selected.connect(linked)
    # Expose saved components immediately without loading full arrays on start.
    last=project.data.get('v3',{}).get('last_fusion',{})
    last_folder=Path(last.get('folder',''))
    saved_paths=[last_folder/'timeseries_up.h5',last_folder/'timeseries_east.h5']
    if last.get('folder') and all(p.is_file() for p in saved_paths):
        workspace.v3_results.refresh_sources()
        multi.status.setText('Saved E / U result available. Open saved E / U result to restore the maps, terrain and plate planner.')

