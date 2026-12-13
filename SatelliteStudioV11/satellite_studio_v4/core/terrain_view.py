"""VTK OpenGL terrain viewer. All renderer access remains on the Qt thread."""
from satellite_studio_v4.core.form_scroll import FormScrollArea
from pathlib import Path
import numpy as np
from PySide6.QtCore import Signal, QTimer, Qt, QElapsedTimer, QSize
from PySide6.QtGui import QActionGroup, QAction
from PySide6.QtWidgets import QWidget,QVBoxLayout,QLabel,QPushButton,QComboBox,QDoubleSpinBox,QCheckBox,QFileDialog,QToolBar,QMenu,QToolButton,QHBoxLayout,QGridLayout,QFormLayout,QGroupBox,QSizePolicy,QLayout
import vtkmodules.vtkRenderingOpenGL2
import vtkmodules.vtkInteractionStyle
import vtkmodules.vtkRenderingFreeType
from vtkmodules.vtkCommonCore import vtkPoints,vtkLookupTable
from vtkmodules.vtkCommonDataModel import vtkPolyData,vtkCellArray
from vtkmodules.vtkRenderingCore import vtkRenderer,vtkActor,vtkPolyDataMapper,vtkPointPicker,vtkWindowToImageFilter,vtkTextActor
from vtkmodules.vtkRenderingAnnotation import vtkScalarBarActor,vtkCubeAxesActor
from vtkmodules.vtkInteractionStyle import vtkInteractorStyleTrackballCamera
from vtkmodules.vtkFiltersCore import vtkContourFilter,vtkPolyDataNormals
from vtkmodules.vtkIOImage import vtkPNGWriter
from vtkmodules.vtkIOXML import vtkXMLPolyDataWriter
from vtkmodules.util.numpy_support import numpy_to_vtk,numpy_to_vtkIdTypeArray
from matplotlib import colormaps
from .jobs import background
from . import terrain,deformation
from .terrain_navigation import CameraNavigation, TerrainInteractor
from .terrain_motion import MeshTransition, compatible
from .control_icons import camera_icon


def polydata(payload,stride=1):
    xyz=np.ascontiguousarray(payload['xyz'][::stride,::stride])
    cells=terrain.triangles(xyz)
    points=vtkPoints(); points.SetData(numpy_to_vtk(np.nan_to_num(xyz.reshape(-1,3)),deep=True))
    mesh=vtkPolyData();mesh.SetPoints(points)
    ca=vtkCellArray()
    ca.SetData(numpy_to_vtkIdTypeArray(np.arange(0,cells.size+1,3,dtype=np.int64),deep=True),
               numpy_to_vtkIdTypeArray(cells.ravel(),deep=True))
    mesh.SetPolys(ca)
    for key,values in [('Elevation',xyz[:,:,2]),('Result',payload['values'][::stride,::stride]),
                       ('SourceRow',payload['rows'][::stride,::stride]),('SourceColumn',payload['cols'][::stride,::stride])]:
        arr=numpy_to_vtk(np.ascontiguousarray(values.ravel()),deep=True);arr.SetName(key);mesh.GetPointData().AddArray(arr)
    mesh.GetPointData().SetActiveScalars('Result')
    if payload.get('deformed'):
        for key,values in [('BaselineElevation',payload['base_xyz'][::stride,::stride,2]),
                           ('EstimatedVerticalChange',payload['delta_up'][::stride,::stride]),
                           ('LOSChange',payload['los_change'][::stride,::stride]),
                           ('IncidenceAngleDegrees',payload['incidence'][::stride,::stride])]:
            arr=numpy_to_vtk(np.ascontiguousarray(values.ravel()),deep=True);arr.SetName(key);mesh.GetPointData().AddArray(arr)
    normals=vtkPolyDataNormals();normals.SetInputData(mesh);normals.SplittingOff();normals.ComputePointNormalsOn();normals.Update()
    return normals.GetOutput()


def lattice(payload,baseline=False):
    xyz=payload.get('base_xyz',payload['xyz']) if baseline else payload['xyz']
    mesh=vtkPolyData();points=vtkPoints();points.SetData(numpy_to_vtk(np.nan_to_num(xyz.reshape(-1,3)),deep=True));mesh.SetPoints(points)
    segments=terrain.grid_segments(xyz)
    cells=vtkCellArray();cells.SetData(numpy_to_vtkIdTypeArray(np.arange(0,segments.size+1,2,dtype=np.int64),deep=True),numpy_to_vtkIdTypeArray(segments.ravel(),deep=True))
    mesh.SetLines(cells)
    return mesh


class TerrainView(QWidget):
    pixelSelected=Signal(int,int)
    statusChanged=Signal(str)
    timeSeriesRequested=Signal()

    def __init__(self,parent=None):
        super().__init__(parent)
        self.source=None;self.payload=None;self.token=0;self.cache_key=None;self.dem_path=None;self.busy=False
        self.pending=False;self.initialized=False;self.current_style=('RdBu_r',None,None)
        self._finalized=False
        self._present_timer=QTimer(self);self._present_timer.setSingleShot(True)
        self._present_timer.timeout.connect(self._render_visible)
        self.mode='rotate'
        self.base_payload=None;self.deformation_basis=None;self.basis_key=None;self.date_key=None
        self.transition=None;self.transition_before=None;self.transition_fraction=0
        self.transition_clock=QElapsedTimer();self.transition_timer=QTimer(self)
        self.transition_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.transition_timer.setInterval(16);self.transition_timer.timeout.connect(self.advance_transition)
        box=QHBoxLayout(self);box.setContentsMargins(0,0,0,0);box.setSpacing(6)
        self.vtk=TerrainInteractor(self);box.addWidget(self.vtk,1)
        self.terrain_error=QWidget();error_layout=QVBoxLayout(self.terrain_error)
        error_layout.addStretch()
        self.terrain_error_text=QLabel();self.terrain_error_text.setWordWrap(True)
        error_layout.addWidget(self.terrain_error_text,0,Qt.AlignCenter)
        select_dem=QPushButton('Choose DEM');select_dem.clicked.connect(self.choose_dem)
        error_layout.addWidget(select_dem,0,Qt.AlignCenter);error_layout.addStretch()
        box.addWidget(self.terrain_error,1);self.terrain_error.hide()
        self.sidebar=FormScrollArea();self.sidebar.setWidgetResizable(True)
        self.sidebar.setFixedWidth(300)
        self.sidebar.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        panel=QWidget();panel.setObjectName('terrainControls')
        panel.setStyleSheet("""
            QWidget {font-size:11px;}
            QGroupBox {border:1px solid #dce5ef;border-radius:4px;margin-top:10px;padding:0;}
            QGroupBox::title {subcontrol-origin:margin;left:6px;padding:0 3px;}
            QLineEdit,QComboBox,QDoubleSpinBox {padding:1px 3px;border-radius:3px;}
            QPushButton {padding:2px 6px;border-radius:3px;}
            QToolButton {padding:2px;border:1px solid #cddcec;border-radius:4px;background:white;}
            QToolButton:hover {background:#e2edfc;}
            QToolButton:checked {background:#bfd8ff;border-color:#0866ff;}
            QCheckBox {spacing:4px;padding:0;}
            QLabel {padding:0;}
        """)
        self.side_layout=QVBoxLayout(panel);self.side_layout.setContentsMargins(4,4,4,4);self.side_layout.setSpacing(4);self.side_layout.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
        self.sidebar.setWidget(panel);box.addWidget(self.sidebar)
        def section(title):
            group=QGroupBox(title);layout=QVBoxLayout(group);layout.setContentsMargins(6,8,6,5);layout.setSpacing(3)
            self.side_layout.addWidget(group);return layout
        self.source_options=section('Result selection')
        nav=section('Camera');buttons=QHBoxLayout();buttons.setSpacing(3);nav.addLayout(buttons)
        self.mode_actions={};group=QActionGroup(self);group.setExclusive(True)
        for i,(key,title,tip) in enumerate([('rotate','Rotate (R)','Left-drag to orbit.'),('move','Move (G)','Left-drag to pan.'),('scale','Zoom (S)','Left-drag up or down to zoom. View only.'),('pick','Pick Pixel','Click a source pixel for time series.')]):
            action=QAction(title,self);action.setCheckable(True);action.setToolTip(tip);group.addAction(action)
            action.triggered.connect(lambda checked,k=key:self.set_mode(k));self.mode_actions[key]=action
            action.setIcon(camera_icon(key))
            button=QToolButton();button.setDefaultAction(action);button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly);button.setFixedSize(28,28);button.setIconSize(QSize(20,20));button.setToolTip(title+' — '+tip);button.setAccessibleName(title);buttons.addWidget(button)
        self.mode_actions['rotate'].setChecked(True)
        self.zoom=QDoubleSpinBox();self.zoom.setRange(5,2000);self.zoom.setValue(100);self.zoom.setDecimals(0);self.zoom.setSuffix(' %')
        self.zoom.valueChanged.connect(self.set_zoom)
        form=QFormLayout();form.addRow('Camera zoom',self.zoom);nav.addLayout(form)
        for key,label,fn in [('fit','Fit (F)',self.fit_view),('reset','Reset view',self.reset_camera),('help','Controls',self.show_controls)]:
            button=QToolButton();button.setIcon(camera_icon(key));button.setFixedSize(28,28);button.setIconSize(QSize(20,20));button.setToolTip(label);button.setAccessibleName(label);button.clicked.connect(fn);buttons.addWidget(button)
        buttons.addStretch()
        preset=QComboBox();preset.addItems(['Isometric','Top (+Z)','Front (-Y)','Right (+X)','Bottom (-Z)','Back (+Y)','Left (-X)'])
        preset.activated.connect(lambda i:self.preset_view(preset.itemText(i)));form.addRow('View direction',preset)
        self.ortho=QCheckBox('Orthographic (5)');self.ortho.toggled.connect(self.set_projection);nav.addWidget(self.ortho)
        motion=section('Terrain motion')
        self.deform=QCheckBox('Vertical estimate');self.deform.setChecked(True);motion_flags=QHBoxLayout();motion_flags.setSpacing(5);motion.addLayout(motion_flags);motion_flags.addWidget(self.deform)
        self.deform.setToolTip('Assumption: no horizontal motion. Up = LOS / cos(incidence).')
        form=QFormLayout();motion.addLayout(form)
        self.reference=QComboBox();form.addRow('Reference date',self.reference)
        self.motion_gain=QDoubleSpinBox();self.motion_gain.setRange(1,10000);self.motion_gain.setDecimals(0);self.motion_gain.setValue(1);self.motion_gain.setSuffix(' ×')
        self.motion_gain.setToolTip('1× = estimated displacement. Larger values exaggerate only displayed motion; exports remain unexaggerated.')
        form.addRow('Motion display',self.motion_gain)
        self.vertical=QDoubleSpinBox();self.vertical.setRange(.1,100);self.vertical.setValue(1);self.vertical.setSuffix(' ×')
        self.vertical.setToolTip('Vertical Z-axis exaggeration for the whole terrain. Does not change source or export values.')
        form.addRow('Height scale (Z)',self.vertical)
        self.smooth=QCheckBox('Smooth');self.smooth.setChecked(True)
        self.smooth.setToolTip('Display interpolation between acquisitions; intermediate frames are not observations.')
        self.smooth.toggled.connect(lambda checked:None if checked else self.finish_transition());motion_flags.addWidget(self.smooth)
        self.series_action=QPushButton('Open time series');self.series_action.clicked.connect(self.timeSeriesRequested.emit);motion.addWidget(self.series_action)
        display=section('Display settings');self.display_options=display.parentWidget()
        choose=QPushButton('DEM file');choose.setToolTip('Choose an aligned elevation DEM');choose.clicked.connect(self.choose_dem)
        form=QFormLayout();display.addLayout(form)
        self.units=QComboBox();self.units.addItems(['Auto','m','ft']);dem_row=QHBoxLayout();dem_row.addWidget(self.units,1);dem_row.addWidget(choose);form.addRow('DEM units',dem_row)
        self.quality=QComboBox()
        for name,budget in [('Detailed · 1M',1_000_000),('Maximum · 4M',4_000_000),('Fast · 250K',250_000)]:self.quality.addItem(name,budget)
        form.addRow('Detail',self.quality)
        self.brightness=QDoubleSpinBox();self.brightness.setRange(50,200);self.brightness.setValue(125);self.brightness.setDecimals(0);self.brightness.setSuffix(' %');form.addRow('Brightness',self.brightness)
        self.edges=QCheckBox('Triangles');self.contours=QCheckBox('Contours')
        self.grid=QCheckBox('Source grid');self.grid.setChecked(True);self.baseline=QCheckBox('Baseline grid');self.baseline.setToolTip('Show the unchanged baseline DEM grid')
        toggles=QGridLayout();toggles.setSpacing(2);display.addLayout(toggles)
        for i,control in enumerate((self.grid,self.baseline,self.edges,self.contours)):toggles.addWidget(control,i//2,i%2)
        self.grid_info=QLabel('Grid spacing comes from source coordinates');self.grid_info.setWordWrap(True);display.addWidget(self.grid_info)
        export=QPushButton('Save Mesh');export.clicked.connect(self.export_mesh);display.addWidget(export)
        self.control_hint=QLabel('Left-drag: rotate · Wheel: zoom');self.control_hint.setWordWrap(True);self.side_layout.addWidget(self.control_hint);self.control_hint.hide()
        self.note=QLabel('Open a displacement time series to animate terrain height.');self.note.setWordWrap(True);self.side_layout.addWidget(self.note);self.note.setMaximumHeight(30)
        self.side_layout.addStretch()
        for form in panel.findChildren(QFormLayout):
            form.setVerticalSpacing(2);form.setHorizontalSpacing(5)
            form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
            form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.DontWrapRows)
        for combo in panel.findChildren(QComboBox):
            combo.setMinimumContentsLength(4)
            combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            combo.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Fixed)
        for kind in (QComboBox,QDoubleSpinBox,QPushButton):
            for control in panel.findChildren(kind):control.setFixedHeight(24)
        self.window=self.vtk.GetRenderWindow();self.window.SetMultiSamples(0)
        self.renderer=vtkRenderer();self.renderer.SetBackground(.075,.105,.15);self.window.AddRenderer(self.renderer)
        self.renderer.UseFXAAOn()
        self.navigation=CameraNavigation(self.renderer)
        self.interactor=self.window.GetInteractor();self.interactor.SetInteractorStyle(vtkInteractorStyleTrackballCamera())
        self.interactor.SetDesiredUpdateRate(60.)
        self.interactor.AddObserver('StartInteractionEvent',lambda *_:self.interacting(True))
        self.interactor.AddObserver('EndInteractionEvent',lambda *_:self.interacting(False))
        self.units.currentTextChanged.connect(self.reload);self.quality.currentIndexChanged.connect(self.reload)
        self.vertical.valueChanged.connect(self.appearance);self.edges.toggled.connect(self.appearance);self.contours.toggled.connect(self.appearance)
        self.deform.toggled.connect(self.reload);self.reference.currentIndexChanged.connect(self.reload);self.motion_gain.valueChanged.connect(self.reload)
        self.grid.toggled.connect(self.appearance);self.baseline.toggled.connect(self.appearance);self.brightness.valueChanged.connect(self.colors)

    def showEvent(self,event):
        super().showEvent(event)
        if self._finalized:return
        if not self.initialized:
            self.vtk.Initialize();self.initialized=True
        self._present_timer.start(0)

    def hideEvent(self,event):
        self._present_timer.stop()
        super().hideEvent(event)

    def _render_visible(self):
        if not self._finalized and self.initialized and self.vtk.isVisible():
            self.window.Render()

    def clear(self):
        if self._finalized:return
        self.terrain_error.hide();self.vtk.show()
        self.finish_transition(render=False)
        self.vtk.cancel_drag()
        self.token+=1;self.source=None;self.payload=None;self.cache_key=None
        self.base_payload=None;self.deformation_basis=None;self.basis_key=None;self.date_key=None
        self.renderer.RemoveAllViewProps()
        self._render_visible()

    def set_source(self,info,dataset,index=0,cmap='RdBu_r',vmin=None,vmax=None):
        if self._finalized:return
        date_key=(info.path,dataset)
        if date_key!=self.date_key:
            self.date_key=date_key;self.reference.blockSignals(True);self.reference.clear()
            for i,date in enumerate(info.dates):self.reference.addItem(date,i)
            ref=str(info.attrs.get('REF_DATE',''));selected=info.dates.index(ref) if ref in info.dates else 0
            self.reference.setCurrentIndex(selected);self.reference.blockSignals(False)
        available=not deformation.eligibility(info,dataset)
        self.reference.setEnabled(available);self.motion_gain.setEnabled(available and self.deform.isChecked());self.series_action.setEnabled(not available);self.series_action.setVisible(not available)
        self.source=(info,dataset,index);self.current_style=(cmap,vmin,vmax)
        key=(info.path,dataset,index,self.dem_path,self.units.currentText(),self.quality.currentData(),self.deform.isChecked(),self.reference.currentData(),self.motion_gain.value())
        if self.cache_key==key and self.payload is not None:
            self.colors();return
        if self.busy:
            self.pending=True;self.token+=1;return
        self.load(key)

    def load(self,key):
        if not self.source:return
        self.busy=True;self.pending=False;self.token+=1;token=self.token
        info,ds,index=self.source;dem=self.dem_path;budget=self.quality.currentData();unit=self.units.currentText()
        geometry_key=(info.path,ds,dem,budget,unit)
        previous=self.base_payload if getattr(self,'geometry_key',None)==geometry_key else None
        requested=self.deform.isChecked();reference=self.reference.currentData();gain=self.motion_gain.value()
        basis_key=(geometry_key,reference)
        previous_basis=self.deformation_basis if self.basis_key==basis_key else None
        reuse_static=previous is not None and self.payload is not None and not self.payload.get('deformed')
        self.note.setText('Preparing terrain from source pixels...')
        def work():
            if previous is not None:
                values=terrain.read_samples(info,ds,index,previous['step'])
                base={**previous,'values':values,'index':index}
            else:
                base=terrain.prepare(info,ds,index,dem,budget,unit)
            payload=base;basis=None;reason=deformation.eligibility(info,ds)
            if requested and not reason:
                try:
                    basis=previous_basis or deformation.load_basis(info,ds,base,reference)
                    payload=deformation.apply(base,info,ds,basis,gain)
                except ValueError as exc:
                    reason=str(exc)
            payload={**payload,'deformation_reason':reason if requested and not payload.get('deformed') else ''}
            if reuse_static and not payload.get('deformed'):
                return payload,None,None,base,basis,None,None
            # Renderer access remains on the GUI thread; mesh preparation is background work.
            stride=max(1,int(np.ceil(np.sqrt(payload['values'].size/45_000))))
            return payload,polydata(payload),polydata(payload,stride),base,basis,lattice(payload),lattice(payload,True)
        def done(result):
            self.busy=False
            if token==self.token:
                self.terrain_error.hide();self.vtk.show()
                self.cache_key=key;self.geometry_key=geometry_key
                self.base_payload=result[3];self.deformation_basis=result[4];self.basis_key=basis_key
                if result[1] is None:
                    self.payload=result[0]
                    stride=max(1,int(np.ceil(np.sqrt(self.payload['values'].size/45_000))))
                    for mesh,values in ((self.mesh,self.payload['values']),(self.coarse,self.payload['values'][::stride,::stride])):
                        arr=numpy_to_vtk(np.ascontiguousarray(values.ravel()),deep=True);arr.SetName('Result')
                        mesh.GetPointData().AddArray(arr);mesh.Modified()
                    self.colors()
                    self.describe()
                else:
                    self.install(result[0],result[1],result[2],result[5],result[6])
            self.next_load()
        def failed(message):
            self.busy=False
            if token==self.token:
                self.finish_transition(render=False)
                self.payload=None;self.renderer.RemoveAllViewProps();self.note.setText(message)
                self.terrain_error_text.setText(
                    '3D 지형을 표시하려면 결과와 좌표계·격자·크기가 일치하는 DEM을 선택하세요.'
                    if message.startswith('ValueError: Choose DEM:') else message)
                self.vtk.hide();self.terrain_error.show()
                self.statusChanged.emit(message)
                self._render_visible()
            self.next_load()
        background(work,done,failed)

    def next_load(self):
        if self.pending and self.source:
            self.pending=False
            self.set_source(*self.source,*self.current_style)

    def reload(self,*_):
        self.cache_key=None
        if self.source:self.set_source(*self.source,*self.current_style)

    def choose_dem(self):
        path,_=QFileDialog.getOpenFileName(self,'Choose an aligned elevation DEM','','Elevation (*.h5 *.he5 *.tif *.tiff)')
        if path:self.dem_path=path;self.reload()

    def install(self,payload,mesh,coarse,grid_mesh=None,baseline_mesh=None):
        before=self.displayed_payload()
        previous_range=self.mapper.GetScalarRange() if self.payload is not None else None
        self.finish_transition(render=False)
        had=self.payload is not None and self.payload['source']==payload['source']
        self.payload=payload;self.mesh=mesh;self.renderer.RemoveAllViewProps()
        self.mapper=vtkPolyDataMapper();self.mapper.SetInputData(mesh);self.coarse=coarse
        self.actor=vtkActor();self.actor.SetMapper(self.mapper);self.actor.GetProperty().SetInterpolationToPhong()
        self.actor.GetProperty().SetAmbient(.8);self.actor.GetProperty().SetDiffuse(.2);self.actor.GetProperty().SetSpecular(0)
        self.renderer.AddActor(self.actor)
        self.grid_actor=self.grid_actor_for(grid_mesh or lattice(payload),(.18,.22,.28),.35)
        self.target_grid=self.grid_actor.GetMapper().GetInput()
        self.baseline_actor=self.grid_actor_for(baseline_mesh or lattice(payload,True),(.8,.85,.9),.45)
        self.caption=vtkTextActor();self.caption.SetPosition(12,12);self.caption.GetTextProperty().SetFontSize(14);self.caption.GetTextProperty().SetColor(.95,.96,1);self.renderer.AddViewProp(self.caption)
        self.lut=vtkLookupTable();self.scalarbar=vtkScalarBarActor();self.scalarbar.SetLookupTable(self.lut)
        self.scalarbar.SetNumberOfLabels(5);self.scalarbar.SetWidth(.11);self.scalarbar.SetHeight(.65)
        self.scalarbar.SetPosition(.87,.18);self.scalarbar.GetLabelTextProperty().SetColor(.9,.94,1)
        self.scalarbar.GetTitleTextProperty().SetColor(.9,.94,1);self.renderer.AddActor2D(self.scalarbar)
        self.scalarbar.GetTitleTextProperty().ItalicOff();self.scalarbar.GetTitleTextProperty().BoldOff()
        self.scalarbar.GetLabelTextProperty().ItalicOff();self.scalarbar.GetLabelTextProperty().BoldOff()
        self.contour=vtkContourFilter();self.contour.SetInputData(mesh)
        self.contour.SetInputArrayToProcess(0,0,0,0,'Elevation')
        z=payload['xyz'][:,:,2];z=z[np.isfinite(z)]
        if z.size:self.contour.GenerateValues(15,float(z.min()),float(z.max()))
        cm=vtkPolyDataMapper();cm.SetInputConnection(self.contour.GetOutputPort());cm.ScalarVisibilityOff()
        self.contour_actor=vtkActor();self.contour_actor.SetMapper(cm);self.contour_actor.GetProperty().SetColor(.12,.12,.12)
        self.contour_actor.GetProperty().SetLineWidth(1);self.renderer.AddActor(self.contour_actor)
        self.axes=vtkCubeAxesActor();self.axes.SetCamera(self.renderer.GetActiveCamera())
        self.axes.SetXTitle('Local X (m)');self.axes.SetYTitle('Local Y (m)');self.axes.SetZTitle('Modeled elevation (m)')
        self.axes.SetFlyModeToOuterEdges();self.renderer.AddActor(self.axes)
        if self.smooth.isChecked() and compatible(before,payload):
            self.transition_start_range=previous_range
            self.start_transition(before)
        self.colors();self.appearance()
        if not had:self.reset_camera()
        self.describe()

    @property
    def animating(self):
        return self.transition is not None

    def displayed_payload(self):
        if not self.animating:return self.payload
        a=self.transition_before;b=self.payload;t=self.transition_fraction
        return {**b,'xyz':a['xyz']+t*(b['xyz']-a['xyz']),
                'values':a['values']+t*(b['values']-a['values'])}

    def start_transition(self,before):
        self.transition_before=before;self.transition_fraction=0
        self.transition_stride=max(1,int(np.ceil(np.sqrt(self.payload['values'].size/45_000))))
        target=self.mesh if self.transition_stride==1 else self.coarse
        self.transition=MeshTransition(before,self.payload,target,self.transition_stride)
        self.mapper.SetInputData(self.transition.mesh)
        self.transition_grid=None
        if self.transition_stride==1:
            self.transition_grid=vtkPolyData();self.transition_grid.ShallowCopy(self.grid_actor.GetMapper().GetInput())
            self.transition_grid.SetPoints(self.transition.mesh.GetPoints())
            self.grid_actor.GetMapper().SetInputData(self.transition_grid)
        self.transition_clock.start();self.transition_timer.start()

    def advance_transition(self):
        if not self.animating:return
        self.transition_fraction=min(1.,self.transition_clock.elapsed()/450.)
        if self.transition_fraction>=1:
            self.finish_transition();return
        self.transition.update(self.transition_fraction)
        limits=np.asarray(self.transition_start_range)+self.transition_fraction*(np.asarray(self.transition_end_range)-self.transition_start_range)
        self.mapper.SetScalarRange(*limits);self.lut.SetRange(*limits)
        self.caption.SetInput('DISPLAY INTERPOLATION — not an acquired observation\n'
            f"{self.transition_before['current_date']} -> {self.payload['current_date']} | "
            f"motion {self.payload['display_gain']:g}x | horizontal motion = 0")
        self.renderer.ResetCameraClippingRange()
        self._render_visible()

    def finish_transition(self,render=True):
        self.transition_timer.stop()
        if not self.animating:return
        self.transition=None;self.transition_before=None
        self.mapper.SetInputData(self.mesh)
        self.grid_actor.GetMapper().SetInputData(self.target_grid)
        if hasattr(self,'transition_end_range'):
            self.mapper.SetScalarRange(*self.transition_end_range);self.lut.SetRange(*self.transition_end_range)
        if render:self.appearance()

    def grid_actor_for(self,mesh,color,opacity):
        mapper=vtkPolyDataMapper();mapper.SetInputData(mesh);mapper.ScalarVisibilityOff()
        mapper.SetResolveCoincidentTopologyToPolygonOffset();mapper.SetRelativeCoincidentTopologyLineOffsetParameters(-1,-1)
        actor=vtkActor();actor.SetMapper(mapper);actor.GetProperty().SetColor(*color);actor.GetProperty().SetOpacity(opacity);actor.GetProperty().LightingOff()
        self.renderer.AddActor(actor)
        return actor

    def describe(self):
        payload=self.payload
        spacing=payload.get('grid_spacing_m',(None,None))
        grid_text=' × '.join(f'{v:g}' if v is not None else '?' for v in spacing)+' m'
        self.grid_info.setText(f'Grid: {grid_text} · step {payload["step"]}')
        if payload.get('deformed'):
            finite=payload['delta_up'][np.isfinite(payload['delta_up'])]
            extent=f'{finite.min():+.4f} to {finite.max():+.4f} m' if finite.size else 'No finite vertical estimate'
            message=f"ESTIMATED · horizontal motion = 0 · {payload['reference_date']} → {payload['current_date']} · Up: {extent}"
            gain=payload['display_gain'];message+=f"\nDEM + relative vertical change · Motion display {gain:g}×"+(' (EXAGGERATED)' if gain!=1 else ' (actual scale)')+' · DEM epoch not established'
            exaggeration=' (EXAGGERATED)' if gain!=1 else ' (actual scale)'
            self.caption.SetInput(f"Vertical estimate: horizontal motion = 0\nRef {payload['reference_date']} -> {payload['current_date']} | motion {gain:g}x{exaggeration}\nGrid {grid_text} | height {self.vertical.value():g}x | negative = subsidence")
        else:
            message=payload.get('deformation_reason') or 'Static DEM; selected result shown as color only.'
            self.caption.SetInput(f'Static DEM | grid {grid_text} | height {self.vertical.value():g}×')
        self.note.setText('Vertical estimate · hover for details' if payload.get('deformed') else 'Static DEM · hover for details')
        if self.animating:
            self.caption.SetInput('DISPLAY INTERPOLATION — not an acquired observation\n'
                f"{self.transition_before['current_date']} -> {payload['current_date']} | motion {payload['display_gain']:g}x | horizontal motion = 0")
        self.note.setToolTip(message+f"\nDEM: {payload['dem']}\nVertical datum: {payload['datum']}\n{self.mesh.GetNumberOfPoints():,} displayed vertices\n{payload['frame']}")
        self._render_visible()

    def colors(self,*_):
        if self.payload is None:return
        name,lo,hi=self.current_style;values=self.payload['values'];finite=values[np.isfinite(values)]
        if self.payload.get('deformed') and lo is None and hi is None:
            extent=max(float(np.abs(finite).max()) if finite.size else 0,1e-6);lo,hi=-extent,extent
        lo=float(finite.min()) if lo is None and finite.size else (0. if lo is None else lo)
        hi=float(finite.max()) if hi is None and finite.size else (1. if hi is None else hi)
        if hi<=lo:hi=lo+1e-9
        self.lut.SetNumberOfTableValues(256);self.lut.SetRange(lo,hi);self.lut.SetNanColor(.45,.45,.45,1)
        for i,color in enumerate(colormaps[name](np.linspace(0,1,256))):
            rgb=np.power(color[:3],100/self.brightness.value());self.lut.SetTableValue(i,*rgb,color[3])
        self.lut.Build();self.mapper.SetLookupTable(self.lut);self.mapper.SetScalarRange(lo,hi)
        if self.animating:
            self.transition_end_range=(lo,hi)
            self.mapper.SetScalarRange(*self.transition_start_range);self.lut.SetRange(*self.transition_start_range)
        self.mapper.SetScalarModeToUsePointFieldData();self.mapper.SelectColorArray('Result')
        self.scalarbar.SetTitle('Vertical change\n(estimated m)' if self.payload.get('deformed') else f"{self.payload['dataset']}\n{self.payload['unit']}")
        self._render_visible()

    def appearance(self,*_):
        if self.payload is None:return
        scale=self.vertical.value();self.actor.SetScale(1,1,scale);self.contour_actor.SetScale(1,1,scale)
        self.grid_actor.SetScale(1,1,scale);self.baseline_actor.SetScale(1,1,scale)
        self.grid_actor.SetVisibility(self.grid.isChecked() and (not self.animating or self.transition_stride==1));self.baseline_actor.SetVisibility(self.baseline.isChecked() and self.payload.get('deformed',False))
        self.actor.GetProperty().SetEdgeVisibility(self.edges.isChecked())
        self.actor.GetProperty().SetEdgeColor(.1,.1,.1)
        self.contour_actor.SetVisibility(self.contours.isChecked() and not self.animating)
        self.axes.SetBounds(self.actor.GetBounds());self.axes.SetZTitle(f'Modeled height (m) x{scale:g}')
        self.renderer.ResetCameraClippingRange()
        self._render_visible()
        self.describe()

    def interacting(self,active):
        if self.payload is None:return
        self.mapper.SetInputData(self.transition.mesh if self.animating else self.coarse if active else self.mesh)
        self.contour_actor.SetVisibility(not active and not self.animating and self.contours.isChecked())
        self.actor.GetProperty().SetEdgeVisibility(not active and self.edges.isChecked())
        self.grid_actor.SetVisibility(not active and self.grid.isChecked() and (not self.animating or self.transition_stride==1));self.baseline_actor.SetVisibility(not active and self.baseline.isChecked() and self.payload.get('deformed',False))
        self._render_visible()

    def navigation_changed(self):
        self.zoom.blockSignals(True);self.zoom.setValue(self.navigation.zoom);self.zoom.blockSignals(False)
        self._render_visible()

    def set_mode(self,mode):
        self.vtk.cancel_drag();self.mode=mode;self.mode_actions[mode].setChecked(True)
        self.vtk.setCursor(Qt.CursorShape.CrossCursor if mode=='pick' else Qt.CursorShape.OpenHandCursor if mode=='move' else Qt.CursorShape.SizeAllCursor if mode=='rotate' else Qt.CursorShape.SizeVerCursor)
        descriptions={'rotate':'Rotate: left-drag to orbit','move':'Move: left-drag to pan','scale':'Scale: drag up to zoom in, down to zoom out (view only)','pick':'Pick Pixel: click for time series; dragging does not select'}
        self.control_hint.setText(descriptions[mode]+' · Wheel: zoom · Middle: rotate · Shift+middle: move · F: fit')
        self.vtk.setFocus()

    def set_zoom(self,percent):
        if self.payload is None:return
        self.navigation.set_zoom(percent);self.navigation_changed()

    def zoom_by(self,factor):
        self.set_zoom(self.navigation.zoom*factor)

    def set_projection(self,parallel):
        self.navigation.projection(parallel);self.navigation_changed()

    def fit_view(self):
        if self.payload is None:return
        self.vtk.cancel_drag();self.navigation.fit(self.actor.GetBounds());self.navigation_changed()

    def preset_view(self,name):
        if self.payload is None:return
        self.vtk.cancel_drag();self.navigation.preset(name,self.actor.GetBounds());self.navigation_changed()

    def reset_camera(self):
        self.ortho.setChecked(False)
        self.preset_view('Isometric')

    def show_controls(self):
        from PySide6.QtWidgets import QMessageBox
        QMessageBox.information(self,'3D navigation',
            'Choose Rotate / Move / Scale, then left-drag.\nScale changes the view, not the source data.\n\n'
            'R: Rotate mode   G: Move mode   S: Scale mode\n'
            'Middle-drag: rotate   Shift+middle: move\nCtrl+middle: zoom   Right-drag: move\n'
            'Wheel or + / −: zoom   F / Home: fit\n'
            '7: Top   1: Front   3: Right   5: Orthographic\n'
            'Pick Pixel or Ctrl+click: pixel time series\n\n'
            'Keyboard shortcuts work while the 3D viewport has focus.\n'
            'Views use the displayed X/Y/Z axes. Height scale is a separate, explicit vertical exaggeration.')

    def pick_pixel(self,x,y):
        if self.payload is None or self.busy:return
        self.finish_transition()
        self.mapper.SetInputData(self.mesh)
        picker=vtkPointPicker();picker.SetTolerance(.008);picker.PickFromListOn();picker.AddPickList(self.actor)
        picker.Pick(x,y,0,self.renderer);point=picker.GetPointId()
        if point>=0:
            data=self.mesh.GetPointData()
            self.pixelSelected.emit(int(data.GetArray('SourceRow').GetTuple1(point)),int(data.GetArray('SourceColumn').GetTuple1(point)))

    def save_png(self,path):
        self.finish_transition()
        self.interacting(False);self.window.Render()
        capture=vtkWindowToImageFilter();capture.SetInput(self.window);capture.SetScale(2);capture.ReadFrontBufferOff();capture.Update()
        writer=vtkPNGWriter();writer.SetFileName(str(path));writer.SetInputConnection(capture.GetOutputPort());writer.Write()

    def export_mesh(self):
        if self.payload is None:return
        path,_=QFileDialog.getSaveFileName(self,'Save model mesh (estimated deformation, without display exaggeration)','terrain.vtp','VTK PolyData (*.vtp)')
        if path:
            payload=deformation.physical_export(self.payload)
            mesh=polydata(payload) if payload.get('deformed') else self.mesh
            writer=vtkXMLPolyDataWriter();writer.SetFileName(path);writer.SetInputData(mesh);writer.Write()
            import json
            meta={k:v for k,v in payload.items() if not isinstance(v,np.ndarray)}
            Path(path+'.json').write_text(json.dumps(meta,indent=2),encoding='utf-8')

    def shutdown(self):
        if self._finalized:return
        self._finalized=True;self._present_timer.stop()
        self.finish_transition(render=False)
        self.vtk.wheel_timer.stop();self.vtk.cancel_drag()
        self.token+=1;self.pending=False;self.source=None;self.initialized=False
        self.vtk.setUpdatesEnabled(False);self.vtk.hide()
        if hasattr(self.vtk,'_Timer'):self.vtk._Timer.stop()
        self.interactor.Disable();self.vtk.Finalize()
