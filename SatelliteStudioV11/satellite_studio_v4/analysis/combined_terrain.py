"""The original 3D controls with a physical E/U adapter, never a LOS conversion."""
import threading
from pathlib import Path
import numpy as np
from PySide6.QtCore import QTimer,Signal,QThreadPool,Qt
from PySide6.QtWidgets import QWidget,QComboBox,QPushButton,QHBoxLayout,QLabel,QFileDialog,QSlider
from satellite_studio_v4.platform.smooth_viewer import SmoothTerrainView,original_terrain
from .multi_view import Task
from .terrain_view import prepare_terrain


class CombinedTerrain(SmoothTerrainView):
    point=Signal(int,int)
    date_changed=Signal(int)

    def __init__(self):
        self._result=None;self._prepared=None;self._closed=False;self._generation=0
        self._cancel=threading.Event();self._jobs={};self._index=0;self.component='up';self._updating=False
        super().__init__()
        self.motion=self.motion_gain;self.gain=self.vertical
        self.source_options.parentWidget().hide()
        # The native single-track viewer keeps time controls below the scene.
        # Keep the same order, labels and playback cadence for combined results.
        self.date=QComboBox(self);self.date.hide();self.date.currentIndexChanged.connect(self.set_date)
        self.timeline=QWidget();self.timeline.setObjectName('combinedDateTimeline')
        row=QHBoxLayout(self.timeline);row.setContentsMargins(0,0,0,0)
        self.time_title=QLabel('Date / Slice');self.slider=QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(0,0);self.slider.setEnabled(False);self.slider.valueChanged.connect(self.seek_date)
        self.time_label=QLabel('');self.time_label.setMinimumWidth(80)
        self.play=QPushButton('Play dates');self.play.setCheckable(True);self.play.setEnabled(False);self.play.toggled.connect(self.play_changed)
        row.addWidget(self.time_title);row.addWidget(self.slider,1);row.addWidget(self.time_label);row.addWidget(self.play)
        self.date_dispatch=QTimer(self);self.date_dispatch.setSingleShot(True);self.date_dispatch.setInterval(30)
        self.date_dispatch.timeout.connect(self.rebuild)
        self.timer=QTimer(self);self.timer.setInterval(500);self.timer.timeout.connect(self.advance_date)
        from .research_hub import ResearchLabels
        self.labels=ResearchLabels(self)
        self.labels.add(self.time_title,'setText','Date / Slice','날짜 / 단면')
        self.play.setProperty('localeKeep',True);self.refresh_research_labels()
        self.pixelSelected.connect(self.point)
        self.assumption=self.note
        self.deform.setText('Apply E/U motion')
        self.deform.setToolTip('Apply physical combined East and Up motion. No single-track LOS-to-vertical conversion.')

    def set_result(self,result,dem,paths=None):
        self.play.setChecked(False);self.date_dispatch.stop();self._cancel.set();self._cancel=threading.Event();self._generation+=1
        self._result=result;self._dem=np.asarray(dem,float);self._prepared=None;self._index=0
        self._paths=paths or {};self._updating=True
        # Do not send intermediate index 0 to the parent time selector while
        # creating a new terrain. Its selected acquisition must be preserved.
        blocked=self.date.blockSignals(True)
        self.date.clear();self.date.addItems(result.dates)
        self.date.blockSignals(blocked)
        self.reference.clear()
        for i,d in enumerate(result.dates):self.reference.addItem(d,i)
        self.reference.setCurrentIndex(result.dates.index(result.provenance['reference_date']))
        self._updating=False
        self.sync_time_controls()
        generation=self._generation;cancel=self._cancel
        self.note.setText('Preparing combined E/U terrain…')
        def work(report):return prepare_terrain(result,self._dem,cancel)
        task=Task(work);self._jobs[generation]=task
        def done(prepared):
            self._jobs.pop(generation,None)
            if self._closed or generation!=self._generation or prepared is None:return
            self._prepared=prepared
            if self._paths.get('up'):
                from satellite_studio_v4.core import raster
                info=raster.inspect(self._paths['up'])
                self.set_source(info,'timeseries',self._index)
            else:self.rebuild()
        def error(message):
            self._jobs.pop(generation,None)
            if not self._closed:self.note.setText(message)
        task.signals.done.connect(done);task.signals.error.connect(error);QThreadPool.globalInstance().start(task)

    def load(self,key):self.rebuild()
    def reload(self,*_):
        if not self._updating:self.rebuild()

    def set_component(self,component):
        if component not in ('up','east'):raise ValueError(component)
        self.component=component;self.rebuild()

    def rebuild(self):
        if self._prepared is None or self._closed or self._updating:return
        r=self._result;p=self._prepared;i=self._index
        ref=max(0,self.reference.currentIndex());reference_date=r.dates[ref]
        # Datum selection is display-only. E/U files and reference masks stay intact.
        offset=p['offsets'][i]-p['offsets'][ref]
        valid=p['valid'][i]&p['valid'][ref]
        base=p['base'].copy()
        if self.units.currentText()=='ft':base[:,2]*=.3048
        xyz=base.copy()
        if self.deform.isChecked():xyz+=offset*self.motion_gain.value()
        xyz[~valid]=np.nan
        shape=r.grid.shape;values=(getattr(r,self.component)[i]-getattr(r,self.component)[ref]).copy()
        values[~valid.reshape(shape)]=np.nan;rows,cols=np.indices(shape)
        payload=dict(xyz=xyz.reshape(*shape,3),base_xyz=base.reshape(*shape,3),values=values,rows=rows,cols=cols,
            dem=str(r.provenance.get('terrain',{}).get('path','MintPy terrain')),step=1,frame=p['local_crs'],origin=(0.,0.),shape=shape,
            height_unit='m',datum='Original terrain DEM',unit='m',dataset='Vertical U' if self.component=='up' else 'East–West E',index=i,
            source=self._paths.get(self.component,'ASC + DESC'),grid_spacing_m=(abs(r.grid.transform[0]),abs(r.grid.transform[4])),
            delta_up=(r.up[i]-r.up[ref]),los_change=np.full(shape,np.nan),incidence=np.full(shape,np.nan),source_dataset=self.component,deformed=self.deform.isChecked(),display_gain=self.motion_gain.value(),reference_date=reference_date,
            current_date=r.dates[i],geometry='ASC + DESC',assumption='Combined physical E/U; N=0. No LOS conversion.',
            height_interpretation='Original DEM + relative U; horizontal shift from E. Display reference only.',deformation_reason='')
        limit=self.quality.currentData() or 1000000
        step=max(1,int(np.ceil(np.sqrt(np.prod(shape)/limit))))
        if step>1:
            for name in ('xyz','base_xyz','values','rows','cols','delta_up','los_change','incidence'):payload[name]=payload[name][::step,::step]
            payload['step']=step
        stride=max(1,int(np.ceil(np.sqrt(payload['values'].size/45_000))))
        mesh=original_terrain.polydata(payload);coarse=original_terrain.polydata(payload,stride=stride)
        self.base_payload=payload;self.install(payload,mesh,coarse,original_terrain.lattice(payload),original_terrain.lattice(payload,baseline=True))
        # install() owns interpolation, including compatibility and color-range
        # initialization. Starting it again here bypasses those checks.
        self.labels_for_combined()

    def labels_for_combined(self):
        if self._result is None or self.payload is None:return
        title='Vertical U (m)' if self.component=='up' else 'East–West E (m)'
        if getattr(self,'scalarbar',None):self.scalarbar.SetTitle(title)
        text=f'Combined E/U · N=0 | colour: {self.component.upper()}\nRef {self.payload["reference_date"]} → {self.payload["current_date"]} | motion ×{self.motion_gain.value():g} | height ×{self.vertical.value():g}'
        if getattr(self,'caption',None):self.caption.SetInput(text)
        self.note.setText('ASC + DESC · N=0 · DEM + U · '+title)
        self.note.setToolTip(self.payload['height_interpretation'])

    def describe(self):
        super().describe();self.labels_for_combined()

    def colors(self,*args):
        super().colors(*args);self.labels_for_combined()

    def appearance(self,*args):
        super().appearance(*args);self.labels_for_combined()

    def advance_transition(self):
        super().advance_transition();self.labels_for_combined()

    def sync_time_controls(self):
        count=len(self._result.dates) if self._result is not None else 0
        blocked=self.slider.blockSignals(True)
        self.slider.setRange(0,max(0,count-1));self.slider.setValue(self._index);self.slider.blockSignals(blocked)
        self.slider.setEnabled(count>1);self.play.setEnabled(count>1)
        self.time_label.setText(self._result.dates[self._index] if count else '')

    def seek_date(self,index):
        # Coalesce slider movement just as SmoothViewer does for ASC/DESC.
        self.set_date(index,defer=True)

    def set_date(self,index,*,defer=False):
        if self._result is None or not 0<=index<len(self._result.dates):return
        if self._updating:return
        self._index=int(index);blocked=self.date.blockSignals(True);self.date.setCurrentIndex(index);self.date.blockSignals(blocked)
        self.sync_time_controls()
        if defer:self.date_dispatch.start()
        else:self.date_dispatch.stop();self.rebuild()
        self.date_changed.emit(index)

    def refresh_research_labels(self):
        if not hasattr(self,'labels'):return
        self.play.setText(self.labels.text('Pause','일시 정지') if self.play.isChecked() else self.labels.text('Play dates','날짜 재생'))

    def play_changed(self,active):
        self.refresh_research_labels()
        if active and self._result is not None and len(self._result.dates)>1:self.timer.start()
        else:self.timer.stop()

    def advance_date(self):
        if not self.isVisible():self.play.setChecked(False);return
        if self.busy or self.animating or self.date_dispatch.isActive():return
        if self._result is not None:self.set_date((self._index+1)%len(self._result.dates))

    def choose_dem(self):
        path,_=QFileDialog.getOpenFileName(self,'Terrain DEM','','DEM (*.h5 *.tif *.tiff)')
        if not path or self._result is None:return
        from .terrain_source import geometry_terrain
        from .multigeometry import align_dem
        def work(report):
            if Path(path).suffix.lower()=='.h5':return geometry_terrain(path,self._result.grid)[0]
            return align_dem(path,self._result.grid,vertical_datum='User DEM datum not specified',product='User terrain')[0]
        task=Task(work);self._jobs['dem']=task
        def done(dem):self._jobs.pop('dem',None);self.set_result(self._result,dem,self._paths)
        task.signals.done.connect(done);task.signals.error.connect(self.note.setText);QThreadPool.globalInstance().start(task)

    def shutdown(self):
        if self._closed:return
        self._closed=True;self._cancel.set();self.timer.stop();self.date_dispatch.stop();super().shutdown()
