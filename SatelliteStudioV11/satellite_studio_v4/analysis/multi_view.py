"""Explicit ASC/DESC fusion controls; heavy reads and calculation run off the UI thread."""
from satellite_studio_v4.core.folder_picker import choose_directory
from satellite_studio_v4.app.agent_files import open_data_file
from satellite_studio_v4.core.form_scroll import FormCheckBox, FormScrollArea
from pathlib import Path
from datetime import datetime
import json
import uuid
import numpy as np
from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal, Qt, QTimer
from PySide6.QtWidgets import (QWidget,QVBoxLayout,QHBoxLayout,QFormLayout,QGroupBox,QLabel,
    QLineEdit,QPushButton,QFileDialog,QComboBox,QPlainTextEdit,QTabWidget,QSplitter,
    QSpinBox,QProgressBar,QSlider)
from satellite_studio_v4.input.maps import MapView
from .multigeometry import (load_mintpy_stack,DecompositionConfig,run_decomposition,
    align_dem,export_result,common_dates)


class Signals(QObject):
    done=Signal(object)
    error=Signal(str)
    progress=Signal(str)


class Task(QRunnable):
    def __init__(self,fn):
        super().__init__();self.signals=Signals();self.fn=fn
    def run(self):
        try:self.signals.done.emit(self.fn(self.signals.progress.emit))
        except Exception as exc:self.signals.error.emit(f'{type(exc).__name__}: {exc}')


def path_row(edit,caption='Select file',folder=False):
    row=QWidget();layout=QHBoxLayout(row);layout.setContentsMargins(0,0,0,0)
    button=QPushButton('…');button.setFixedWidth(34);button.setToolTip(caption)
    def choose():
        path=choose_directory(row,caption,edit.text()) if folder else open_data_file(row,caption,edit.text(),'Data (*.h5 *.he5 *.hdf5 *.tif *.tiff);;All files (*)')[0]
        if path:edit.setText(path)
    button.clicked.connect(choose);layout.addWidget(edit,1);layout.addWidget(button)
    return row


class MultiGeometryPanel(QWidget):
    result_ready=Signal(object)
    def __init__(self,project,parent=None):
        super().__init__(parent);self.project=project;self.task=None;self.result=None;self.dem_values=None;self.loaded=None;self.paths={}
        root=QVBoxLayout(self);root.setContentsMargins(4,4,4,4)
        title=QLabel('Multi-Geometry · Ascending + Descending');title.setObjectName('pageTitle');root.addWidget(title)
        notice=QLabel('Two independent MintPy LOS series → common grid / date / reference area → East–West + Vertical. North motion is assumed zero.');notice.setWordWrap(True);root.addWidget(notice)
        self.spatial_reference=QLabel('공통 변위 기준영역: ASC + DESC 결합에서 지정한 영역입니다.')
        self.spatial_reference.setTextFormat(Qt.TextFormat.PlainText);self.spatial_reference.setWordWrap(True);root.addWidget(self.spatial_reference)
        self.tabs=QTabWidget();root.addWidget(self.tabs,1)
        scroll=FormScrollArea();scroll.setWidgetResizable(True);self.form_widget=QWidget();form=QVBoxLayout(self.form_widget);scroll.setWidget(self.form_widget);self.tabs.addTab(scroll,'Input & Alignment')
        row=QHBoxLayout();form.addLayout(row);self.fields={};self.heading={}
        for track,title_ in [('ASC','Ascending'),('DESC','Descending')]:
            group=QGroupBox(title_+' · independent LOS result');g=QFormLayout(group);row.addWidget(group,1)
            for key,label in [('series','Time series (m)'),('geometry','Look geometry'),('mask','Mask (optional)')]:
                edit=QLineEdit();edit.setMinimumWidth(80);g.addRow(label,path_row(edit,label));self.fields[track+'_'+key]=edit
            box=FormCheckBox('Heading fallback · right-looking');box.setToolTip('Use HEADING only if azimuthAngle is absent. Explicit single-heading geometry approximation, recorded in provenance.');box.setChecked(False);g.addRow(box);self.heading[track]=box
        self.inspect_button=QPushButton('Inspect ASC / DESC');self.inspect_button.clicked.connect(self.inspect_inputs);form.addWidget(self.inspect_button)
        self.input_info=QLabel('Select final LOS series and matching geometry. Where available, cells with no inversion or disconnected dates are excluded.');self.input_info.setWordWrap(True);form.addWidget(self.input_info)
        group=QGroupBox('Reference grid and time');f=QFormLayout(group);form.addWidget(group)
        self.reference=QComboBox();self.reference.addItems(['ASC','DESC']);f.addRow('Reference grid',self.reference)
        grid_note=QLabel('Keep reference-grid samples; bilinear alignment of the other track. Crop inside both source boundaries by 1 source pixel. No extrapolation or zero filling.');grid_note.setWordWrap(True);f.addRow(grid_note)
        self.aoi=QLineEdit();self.aoi.setPlaceholderText('xmin, ymin, xmax, ymax · reference CRS · blank = common coverage');f.addRow('AOI bounds',self.aoi)
        self.dates=QLineEdit();self.dates.setPlaceholderText('YYYYMMDD, YYYYMMDD, …');f.addRow('Common output dates',self.dates)
        dates_row=QHBoxLayout();self.monthly=QPushButton('Use monthly dates within overlap');self.native=QPushButton('Use reference acquisitions');dates_row.addWidget(self.monthly);dates_row.addWidget(self.native);f.addRow(dates_row)
        self.monthly.clicked.connect(lambda:self.suggest_dates(True));self.native.clicked.connect(lambda:self.suggest_dates(False))
        self.ref_date=QLineEdit();self.ref_date.setPlaceholderText('YYYYMMDD · within common observed period');f.addRow('Common reference date',self.ref_date)
        self.gap=QLineEdit();self.gap.setPlaceholderText('Positive days');self.uncapped=FormCheckBox('Explicitly allow all gaps within observed coverage');f.addRow('Maximum interpolation gap',self.gap);f.addRow(self.uncapped)
        self.ref_pixels=QLineEdit();self.ref_pixels.setPlaceholderText('r0,r1,c0,c1 · end exclusive, full reference grid');f.addRow('Common reference area',self.ref_pixels)
        self.ref_reason=QLineEdit();self.ref_reason.setPlaceholderText('Describe this reference region and its stability evidence / assumption');f.addRow('Reference-area meaning',self.ref_reason)
        note=QLabel('The same fixed common-area pixels establish the spatial datum for both tracks. A moving reference area makes all outputs relative to that motion. No stable area is selected automatically.');note.setWordWrap(True);f.addRow(note)
        self.dem=QLineEdit();self.dem.hide()
        note=QLabel('3D uses the reference track MintPy terrain height + relative U. ASTER is available separately below Results Viewer.');note.setWordWrap(True);f.addRow(note)
        self.output=QLineEdit(str(project.root/'multi_geometry'));f.addRow('Output parent',path_row(self.output,'Output parent',True))
        self.run_button=QPushButton('Align and decompose E / U');self.run_button.setProperty('role','primary');self.run_button.clicked.connect(self.execute);form.addWidget(self.run_button);form.addStretch()
        self.map_page=QWidget();ml=QVBoxLayout(self.map_page);controls=QHBoxLayout();self.component=QComboBox();self.component.addItems(['Vertical (U)','East–West (E)']);self.date_choice=QComboBox();controls.addWidget(self.component);controls.addWidget(self.date_choice,1);ml.addLayout(controls)
        self.map=MapView();ml.addWidget(self.map,1);self.tabs.addTab(self.map_page,'2D Components')
        timeline=QHBoxLayout();ml.addLayout(timeline)
        self.time_previous=QPushButton('◀');self.time_play=QPushButton('▶');self.time_next=QPushButton('▶|')
        self.time_play.setCheckable(True)
        self.time_slider=QSlider(Qt.Orientation.Horizontal);self.time_slider.setRange(0,0);self.time_slider.setTracking(False)
        self.time_label=QLabel('—');self.time_label.setMinimumWidth(185)
        for button in (self.time_previous,self.time_play,self.time_next):button.setFixedWidth(40);timeline.addWidget(button)
        timeline.addWidget(self.time_slider,1);timeline.addWidget(self.time_label)
        self.time_previous.clicked.connect(lambda:self.date_choice.setCurrentIndex(max(0,self.date_choice.currentIndex()-1)))
        self.time_next.clicked.connect(lambda:self.date_choice.setCurrentIndex(min(self.date_choice.count()-1,self.date_choice.currentIndex()+1)))
        self.time_slider.valueChanged.connect(self.date_choice.setCurrentIndex)
        self.time_timer=QTimer(self);self.time_timer.setInterval(900);self.time_timer.timeout.connect(self.advance_time)
        self.time_play.toggled.connect(self.play_time)
        self.sync_time_controls()
        self.terrain_page=QWidget();self.terrain_layout=QVBoxLayout(self.terrain_page);self.terrain_notice=QLabel('Complete decomposition to view the original MintPy terrain + relative U.');self.terrain_layout.addWidget(self.terrain_notice);self.terrain=None;self.tabs.addTab(self.terrain_page,'3D Terrain')
        self.audit=QPlainTextEdit();self.audit.setReadOnly(True);self.tabs.addTab(self.audit,'Processing record')
        self.status=QLabel('Ready · input checks not run');self.status.setWordWrap(True);root.addWidget(self.status)
        self.progress=QProgressBar();self.progress.setRange(0,1);self.progress.setValue(0);root.addWidget(self.progress)
        self.component.currentIndexChanged.connect(self.draw_map);self.date_choice.currentIndexChanged.connect(self.draw_map);self.tabs.currentChanged.connect(self.show_terrain)
        self.open_saved=QPushButton('Open saved E / U result…');root.insertWidget(2,self.open_saved)
        self.open_saved.clicked.connect(self.open_result)
        self.restore()
        from .presentation import keep_labels
        keep_labels(self)

    def separate_results(self,container):
        """Keep alignment controls here and place all output views in Results."""
        if getattr(self,'results_container',None) is not None:return
        self.results_container=container
        inputs=self.tabs.widget(0);self.tabs.removeTab(0)
        root=self.layout();root.removeWidget(self.tabs)
        root.insertWidget(3,inputs,1);inputs.show()
        layout=QVBoxLayout(container);layout.setContentsMargins(0,0,0,0)
        root.removeWidget(self.open_saved);layout.addWidget(self.open_saved)
        root.removeWidget(self.spatial_reference);layout.addWidget(self.spatial_reference)
        layout.addWidget(self.tabs,1)
        self.results_notice=QLabel('Run Multi-Geometry or open a saved E / U result.');self.results_notice.setWordWrap(True)
        layout.addWidget(self.results_notice)

    def settings(self):
        return dict(files={key:edit.text() for key,edit in self.fields.items()},heading={key:box.isChecked() for key,box in self.heading.items()},
            reference=self.reference.currentText(),aoi=self.aoi.text(),dates=self.dates.text(),ref_date=self.ref_date.text(),gap=self.gap.text(),uncapped=self.uncapped.isChecked(),
            ref_pixels=self.ref_pixels.text(),ref_reason=self.ref_reason.text(),dem=self.dem.text(),output=self.output.text())

    def restore(self):
        state=self.project.data.get('v3',{}).get('fusion',{})
        for key,value in state.get('files',{}).items():
            if key in self.fields:self.fields[key].setText(value)
        for key,value in state.get('heading',{}).items():
            if key in self.heading:self.heading[key].setChecked(value)
        for key in ('aoi','dates','ref_date','gap','ref_pixels','ref_reason','dem','output'):
            if key in state:getattr(self,key).setText(state[key])
        self.reference.setCurrentText(state.get('reference','ASC'));self.uncapped.setChecked(state.get('uncapped',False))

    def save(self):
        self.project.data.setdefault('v3',{})['fusion']=self.settings();self.project.save()

    def start_task(self,fn,done):
        if self.task:return
        self.time_play.setChecked(False)
        self.save();self.form_widget.setEnabled(False);self.open_saved.setEnabled(False);self.progress.setRange(0,0)
        self.task=Task(fn);self.task.signals.progress.connect(self.status.setText)
        def finish(value):
            self.task=None;self.form_widget.setEnabled(True);self.open_saved.setEnabled(True);self.progress.setRange(0,1);self.progress.setValue(1)
            try:done(value)
            except Exception as exc:self.failed(str(exc))
        self.task.signals.done.connect(finish);self.task.signals.error.connect(self.failed);QThreadPool.globalInstance().start(self.task)

    def failed(self,message):
        self.task=None;self.form_widget.setEnabled(True);self.open_saved.setEnabled(True);self.progress.setRange(0,1);self.progress.setValue(0);self.status.setText(message);self.audit.appendPlainText(message)

    def open_result(self):
        previous=self.project.data.get('v3',{}).get('last_fusion',{}).get('folder',str(self.project.root/'multi_geometry'))
        folder=choose_directory(self,'Open saved fusion folder',previous)
        if folder:self.load_result(folder)

    def load_result(self,folder):
        from .result_io import load_saved_result
        def work(report):
            report('Verifying and loading saved E / U components and terrain…')
            payload=load_saved_result(folder)
            provenance=payload['result'].provenance
            reference=provenance.get('reference_track','ASC').lower()
            geometry=provenance.get(reference,{}).get('metadata',{}).get('geometry_path','')
            if geometry and Path(geometry).is_file():
                from .terrain_source import geometry_terrain
                try:
                    expected=provenance.get('source_sha256',{}).get(geometry)
                    from .multigeometry import _file_fingerprint
                    if expected and _file_fingerprint(geometry)!=expected:raise ValueError('Recorded terrain geometry hash differs.')
                    payload['dem'],payload['display_terrain']=geometry_terrain(geometry,payload['result'].grid)
                except (OSError,ValueError,KeyError) as exc:
                    payload['dem']=None;payload.setdefault('notes',[]).append('Original terrain unavailable: '+str(exc))
            elif 'ASTER' in str(payload['result'].provenance.get('terrain',{})).upper():
                payload['dem']=None;payload.setdefault('notes',[]).append('ASTER background belongs to the separate ASTER page. Select matching MintPy geometry for the main terrain.')
            return payload
        self.start_task(work,self.completed)

    @staticmethod
    def load(settings,progress):
        stacks={}
        for track in ('ASC','DESC'):
            progress('Reading '+track+' cumulative LOS and geometry…');files=settings['files'];heading=settings['heading'][track]
            stacks[track]=load_mintpy_stack(files[track+'_series'],files[track+'_geometry'],mask_path=files[track+'_mask'] or None,
                allow_heading_geometry=heading,look_direction='right' if heading else None)
            meta=stacks[track].metadata.get('source_attributes',{});direction=str(meta.get('ORBIT_DIRECTION','')).upper()
            if direction and not direction.startswith(track):raise ValueError(track+' input declares orbit direction '+direction)
        return stacks

    def inspect_inputs(self):
        state=self.settings()
        def done(stacks):
            self.loaded=(state['files'],state['heading'],stacks)
            parts=[f'{key}: {stack.grid.shape[1]} × {stack.grid.shape[0]}, {len(stack.dates)} dates ({stack.dates[0]}–{stack.dates[-1]}), {stack.grid.crs}' for key,stack in stacks.items()]
            from ..core.network_quality import summary
            from ..input.language import active_language
            lang=getattr(active_language(),'lang','ko')
            parts.extend(f'{key} · '+summary(stack.metadata['network_quality'],lang)
                         for key,stack in stacks.items() if stack.metadata.get('network_quality'))
            self.input_info.setText('\n'.join(parts));self.status.setText('Input read completed. Review dates and select the common reference area.');self.audit.setPlainText('\n'.join(parts))
        self.start_task(lambda report:self.load(state,report),done)

    def suggest_dates(self,monthly):
        if not self.loaded or self.loaded[:2]!=(self.settings()['files'],self.settings()['heading']):self.status.setText('Inspect the current ASC / DESC files first.');return
        stacks=self.loaded[2];a,d=stacks['ASC'],stacks['DESC'];dates=common_dates(a.dates,d.dates,reference_track=self.reference.currentText())
        if monthly:
            start=max(a.dates[0],d.dates[0]);end=min(a.dates[-1],d.dates[-1]);year,month=int(start[:4]),int(start[4:6]);dates=[]
            while f'{year:04}{month:02}01'<=end:
                day=f'{year:04}{month:02}01'
                if day>=start:dates.append(day)
                month+=1
                if month==13:year+=1;month=1
        self.dates.setText(', '.join(dates));self.status.setText('Proposed dates are within both observation periods. Select a common reference date and gap rule.')

    def execute(self):
        state=self.settings()
        try:
            dates=tuple(v.strip().replace('-','') for v in state['dates'].split(',') if v.strip())
            if not dates or not state['ref_date'].strip():raise ValueError('Select output dates and the common reference date.')
            gap=None if state['uncapped'] else float(state['gap'])
            if gap is not None and (not np.isfinite(gap) or gap<=0):raise ValueError('Enter a positive maximum interpolation gap.')
            pixels=tuple(int(v.strip()) for v in state['ref_pixels'].split(','))
            if len(pixels)!=4:raise ValueError('Reference area: r0,r1,c0,c1.')
            aoi=tuple(float(v.strip()) for v in state['aoi'].split(',')) if state['aoi'].strip() else None
            if aoi is not None and len(aoi)!=4:raise ValueError('AOI: xmin,ymin,xmax,ymax.')
            if not Path(state['output']).is_absolute():raise ValueError('Choose an absolute output directory.')
        except ValueError as exc:self.status.setText(str(exc));return
        # Inspect may have retained complete stacks. Release these before
        # re-reading current files so two identical stacks are not kept in RAM.
        self.loaded=None
        def work(report):
            stacks=self.load(state,report);ref=stacks[state['reference']];r0,r1,c0,c1=pixels
            if not (0<=r0<r1<=ref.grid.shape[0] and 0<=c0<c1<=ref.grid.shape[1]):raise ValueError('Common reference area is outside the reference grid.')
            mask=np.zeros(ref.grid.shape,bool);mask[r0:r1,c0:c1]=True
            config=DecompositionConfig(state['reference'],dates,state['ref_date'].replace('-','').strip(),mask,state['ref_reason'],aoi_bounds=aoi,max_gap_days=gap)
            report('Aligning grids, dates and reference frame; solving E / U…');result=run_decomposition(stacks['ASC'],stacks['DESC'],config)
            dem=None;metadata=None
            from .terrain_source import geometry_terrain
            report('Aligning the reference MintPy terrain height…')
            try:dem,metadata=geometry_terrain(state['files'][state['reference']+'_geometry'],result.grid)
            except (OSError,ValueError,KeyError) as exc:result.provenance['terrain_unavailable']=str(exc)
            folder=Path(state['output'])/('fusion_'+datetime.now().strftime('%Y%m%d_%H%M%S')+'_'+uuid.uuid4().hex[:6]);report('Saving component time series and processing record…')
            paths=export_result(result,folder,dem=dem,dem_metadata=metadata)
            return dict(result=result,dem=dem,paths=paths,folder=str(folder))
        self.start_task(work,self.completed)

    def completed(self,payload):
        self.result=payload['result'];self.dem_values=payload['dem'];self.paths=payload['paths']
        self.project.data.setdefault('v3',{})['last_fusion']=dict(folder=payload['folder'],paths=self.paths);self.project.save()
        self.audit.setPlainText(json.dumps(self.result.provenance,indent=2,ensure_ascii=False))
        description=self.result.provenance.get('common_reference_description','Reference-area description is not recorded in this result.')
        self.spatial_reference.setText('공통 변위 기준영역 · '+description)
        self.date_choice.blockSignals(True);self.date_choice.clear();self.date_choice.addItems(self.result.dates);self.date_choice.setCurrentIndex(len(self.result.dates)-1);self.date_choice.blockSignals(False)
        if self.terrain:
            self.terrain.date_changed.disconnect(self.terrain_date_changed)
            self.terrain.date.currentIndexChanged.disconnect(self.terrain_date_changed)
            self.terrain_layout.removeWidget(self.terrain.timeline);self.terrain.timeline.deleteLater()
            self.terrain.shutdown();self.terrain_layout.removeWidget(self.terrain);self.terrain.deleteLater();self.terrain=None
        self.terrain_identity=None
        self.terrain_notice.setText('Open this tab to prepare original MintPy terrain + relative U.' if self.dem_values is not None else 'Original terrain is unavailable. Select matching reference-track MintPy geometry and reopen this result.');self.terrain_notice.show()
        notes=list(payload.get('notes',[]))
        if self.result.provenance.get('reference_date_added_to_output'):notes.append('The selected reference date was included in the saved date axis.')
        self.status.setText('Completed · East / Up in metres, North assumed zero · '+payload['folder']+ ('\n'+'\n'.join(notes) if notes else ''))
        if hasattr(self,'results_notice'):self.results_notice.setText(self.status.text())
        self.draw_map();self.tabs.setCurrentWidget(self.map_page);self.result_ready.emit(payload)

    def draw_map(self,*_):
        self.sync_time_controls()
        if self.result is None or self.date_choice.currentIndex()<0:return
        result=self.result;i=self.date_choice.currentIndex();values=(result.up if self.component.currentIndex()==0 else result.east)[i]
        from affine import Affine
        transform=Affine(*result.grid.transform);h,w=values.shape
        self.map.show_data(dict(values=values,stride=1,row_offset=0,col_offset=0,transform=transform,crs=result.grid.crs,
            x=np.arange(w),y=np.arange(h)),self.component.currentText()+' · '+result.dates[i]+' · relative to '+result.provenance['reference_date'],'m',False)
        self.sync_terrain_date(i)

    def sync_time_controls(self):
        count=self.date_choice.count();index=self.date_choice.currentIndex();ready=self.result is not None and count>0
        blocked=self.time_slider.blockSignals(True)
        try:self.time_slider.setRange(0,max(0,count-1));self.time_slider.setValue(max(0,index))
        finally:self.time_slider.blockSignals(blocked)
        self.time_slider.setEnabled(ready and count>1);self.time_play.setEnabled(ready and count>1)
        self.time_previous.setEnabled(ready and index>0);self.time_next.setEnabled(ready and index<count-1)
        date=self.date_choice.currentText()
        self.time_label.setText((date[:4]+'-'+date[4:6]+'-'+date[6:]+f'  ·  {index+1}/{count}') if ready else '—')

    def play_time(self,active):
        self.time_play.setText('Ⅱ' if active else '▶')
        if active and self.result is not None and self.date_choice.count()>1:
            if self.date_choice.currentIndex()==self.date_choice.count()-1:self.date_choice.setCurrentIndex(0)
            self.time_timer.start()
        else:self.time_timer.stop()

    def advance_time(self):
        if not self.map_page.isVisible() or self.result is None or self.date_choice.currentIndex()>=self.date_choice.count()-1:
            self.time_play.setChecked(False);return
        self.date_choice.setCurrentIndex(self.date_choice.currentIndex()+1)

    def sync_terrain_date(self,index):
        # The terrain selector changes immediately, before background preparation
        # or animation completes. Avoid restarting a transition for the same date.
        if self.terrain and self.terrain.date.currentIndex()!=index:self.terrain.set_date(index)

    def terrain_date_changed(self,index):
        if self.result is None or not 0<=index<len(self.result.dates) or self.date_choice.currentIndex()==index:return
        blocked=self.date_choice.blockSignals(True)
        try:self.date_choice.setCurrentIndex(index)
        finally:self.date_choice.blockSignals(blocked)
        self.draw_map()

    def show_terrain(self,index):
        if self.tabs.widget(index) is not self.terrain_page:return
        if self.result is None or self.dem_values is None:
            self.terrain_notice.setText('3D에는 결합 결과와 같은 격자의 지형 높이가 필요합니다. 결과는 2D에서 확인할 수 있습니다.')
            self.terrain_notice.show()
            if self.terrain:self.terrain.hide();self.terrain.timeline.hide()
            return
        self.terrain_notice.hide()
        if self.terrain:self.terrain.show();self.terrain.timeline.show()
        if self.terrain is None:
            from .combined_terrain import CombinedTerrain
            self.terrain=CombinedTerrain();self.terrain_layout.addWidget(self.terrain,1);self.terrain_notice.hide()
            self.terrain_layout.addWidget(self.terrain.timeline)
            self.terrain.date_changed.connect(self.terrain_date_changed)
            # User selection must also sync while terrain preparation is pending;
            # date_changed is emitted only once prepared, and is used by playback.
            self.terrain.date.currentIndexChanged.connect(self.terrain_date_changed)
            from .presentation import keep_labels
            keep_labels(self.terrain)
        identity=(id(self.result),id(self.dem_values))
        if getattr(self,'terrain_identity',None)!=identity:
            self.terrain.set_result(self.result,self.dem_values,self.paths);self.terrain_identity=identity
        self.sync_terrain_date(max(0,self.date_choice.currentIndex()))

    def shutdown(self):
        self.time_play.setChecked(False);self.time_timer.stop()
        if self.terrain:self.terrain.shutdown()
