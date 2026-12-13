"""Lightweight 2D/3D slope renderers, keeping cameras stable while time changes."""
import numpy as np
from PySide6.QtCore import Qt,Signal,QEvent,QTimer
from PySide6.QtWidgets import QWidget,QVBoxLayout,QLabel,QGroupBox,QCheckBox
from matplotlib.figure import Figure
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from satellite_studio_v4.core.terrain_view import TerrainView


class PairView(QWidget):
    def __init__(self,parent=None):
        super().__init__(parent);layout=QVBoxLayout(self);layout.setContentsMargins(0,0,0,0)
        self.figure=Figure(facecolor='#202124');self.canvas=FigureCanvasQTAgg(self.figure);layout.addWidget(self.canvas)
        self.ax=self.figure.add_subplot(111);self.ax.set_facecolor('#202124')
        self.ax.tick_params(colors='#dddddd');self.ax.xaxis.label.set_color('#dddddd');self.ax.yaxis.label.set_color('#dddddd')
        for spine in self.ax.spines.values():spine.set_color('#aaaaaa')
        self.ax.grid(True,alpha=.25);self.ax.set_aspect('equal',adjustable='box')
        self.initial,=self.ax.plot([],[],'o--',color='#aaaaaa',label='Initial')
        self.current,=self.ax.plot([],[],'o-',color='#27c7cf',lw=2,label='Current')
        self.ax.axhline(0,color='#777777',lw=.7);self.ax.axvline(0,color='#777777',lw=.7)
        self.geometry=None;self._drag=None;self._limits=None
        self.canvas.mpl_connect('button_press_event',self._press)
        self.canvas.mpl_connect('motion_notify_event',self._move)
        self.canvas.mpl_connect('button_release_event',lambda event:setattr(self,'_drag',None))
        self.canvas.mpl_connect('scroll_event',self._wheel)
        self.figure.subplots_adjust(left=.09,right=.98,bottom=.12,top=.96)
        from satellite_studio_v4.input.language import active_language
        language=active_language()
        self.set_language(language.lang if language else 'en')
    def set_language(self,code):
        korean=code=='ko'
        self.ax.set_xlabel('투영 수평거리 X (m)' if korean else 'Projected horizontal distance X (m)')
        self.ax.set_ylabel('높이 Y (m)' if korean else 'Height Y (m)')
        self.initial.set_label('초기' if korean else 'Initial')
        self.current.set_label('현재' if korean else 'Current')
        self.ax.legend(loc='upper right')
        self.canvas.draw_idle()
    def set_geometry(self,geometry):
        self.geometry=geometry;self.initial.set_data(geometry.baseline[:,0],geometry.baseline[:,2]);self.set_date(0);self.fit()
    def set_date(self,epoch,scale=1):
        if self.geometry is None:return
        points=self.geometry.points(epoch,scale=scale)
        self.current.set_data(points[:,0],points[:,2]);self.canvas.draw_idle()
    def fit(self):
        if self.geometry is None:return
        p=np.concatenate((self.geometry.baseline,np.column_stack((self.current.get_xdata(),np.zeros(len(self.current.get_xdata())),self.current.get_ydata()))))
        p=p[np.isfinite(p).all(axis=1)];span=max(float(np.ptp(p[:,0])),float(np.ptp(p[:,2])),1.)
        self.ax.set_xlim(float(p[:,0].min())-.15*span,float(p[:,0].max())+.15*span)
        self.ax.set_ylim(float(p[:,2].min())-.15*span,float(p[:,2].max())+.15*span);self.canvas.draw_idle()
    def _press(self,event):
        if event.inaxes is self.ax and event.button in (1,2):
            self._drag=(event.x,event.y,self.ax.get_xlim(),self.ax.get_ylim())
    def _move(self,event):
        if self._drag is None:return
        x,y,xlim,ylim=self._drag;box=self.ax.bbox
        dx=(event.x-x)/box.width*(xlim[1]-xlim[0]);dy=(event.y-y)/box.height*(ylim[1]-ylim[0])
        self.ax.set_xlim(xlim[0]-dx,xlim[1]-dx);self.ax.set_ylim(ylim[0]-dy,ylim[1]-dy);self.canvas.draw_idle()
    def _wheel(self,event):
        if event.inaxes is not self.ax:return
        factor=1.2**(-event.step);xlim=self.ax.get_xlim();ylim=self.ax.get_ylim()
        x,y=event.xdata,event.ydata
        self.ax.set_xlim(x+(xlim[0]-x)*factor,x+(xlim[1]-x)*factor)
        self.ax.set_ylim(y+(ylim[0]-y)*factor,y+(ylim[1]-y)*factor);self.canvas.draw_idle()
    def shutdown(self):pass


class SlopeView3D(TerrainView):
    """The MintPy 3D viewport and camera controls, with a slope mesh adapter."""
    strip_picked=Signal(int,bool)
    mode_changed=Signal(str)
    def __init__(self,parent=None):
        super().__init__(parent);self.geometry=None;self.selected=set();self._pick_add=False
        self._closed=False;self._show_render=QTimer(self);self._show_render.setSingleShot(True);self._show_render.timeout.connect(self._render_if_open)
        self.epoch=0;self.motion_scale=1.;self._last_valid=None;self._face_ids=np.empty(0,dtype=int)
        self.actor=None;self.initial_actor=None;self.axes=None;self.grid_actor=None;self.end_actors=[];self.selected_actor=None;self.scalarbar=None;self._navigating=False
        self.iren=self.interactor
        # Reuse the actual MintPy camera group, not a second implementation of
        # its gestures. The parent slope panel mounts these controls in its
        # single right drawer beside the part editors.
        from .slope_display_controls import configure_controls
        configure_controls(self)
        self.slope_axis_ranges=QLabel();self.slope_axis_ranges.setWordWrap(True)
        self.slope_display_group.layout().addWidget(self.slope_axis_ranges)
        self.mode_actions['pick'].setText('사면 부분 선택')
        self.vtk.installEventFilter(self)
        from satellite_studio_v4.platform.presentation import theme_terrain
        theme_terrain(self)
        self.set_mode('rotate')
    def showEvent(self,event):
        QWidget.showEvent(self,event)
        if self._closed:return
        if not self.initialized:self.vtk.Initialize();self.initialized=True
        # Use an owned timer, rather than a detached callback to window.Render,
        # so closing the view cancels even a show-and-close in one event turn.
        self._show_render.start(0)
    def _render_if_open(self):
        if not self._closed and self.initialized:self.window.Render()
    @property
    def selection_mode(self):return self.mode=='pick'
    @selection_mode.setter
    def selection_mode(self,value):self.set_mode('pick' if value else 'rotate')
    def set_mode(self,mode):
        super().set_mode(mode)
        if mode=='pick':self.control_hint.setText('클릭: 사면 선택 · Shift+클릭: 추가/해제 · 가운데 드래그: 회전 · 오른쪽 드래그: 이동 · 휠: 확대/축소')
        self.mode_changed.emit(mode)
    def eventFilter(self,watched,event):
        if not isinstance(event, QEvent):
            return False
        if getattr(self,'_closed',False) and watched is self.vtk and event.type() in (QEvent.Paint,QEvent.Resize,QEvent.Show):return True
        if watched is self.vtk and event.type()==QEvent.MouseButtonPress:
            self._pick_add=bool(event.modifiers() & Qt.ShiftModifier)
        return super().eventFilter(watched,event)
    def pick_pixel(self,x,y):
        if self.geometry is None:return
        from vtkmodules.vtkRenderingCore import vtkCellPicker
        picker=vtkCellPicker();picker.SetTolerance(.003);picker.PickFromListOn();picker.AddPickList(self.actor);picker.Pick(x,y,0,self.renderer)
        cell=picker.GetCellId()
        if picker.GetActor() is self.actor and 0<=cell<len(self._face_ids):
            self.strip_picked.emit(int(self.geometry.face_strips[self._face_ids[cell]]),self._pick_add)
    def fit(self):self.fit_view()
    def interacting(self,active):
        self._navigating=bool(active)
        self.appearance()
    def appearance(self,*_):
        if getattr(self,'_closed',False) or self.actor is None:return
        scale=self.vertical.value()
        for actor in (self.actor,self.grid_actor,self.initial_actor,self.selected_actor,*self.end_actors):
            if actor:actor.SetScale(1,1,scale)
        self.actor.GetProperty().SetEdgeVisibility(self.edges.isChecked() and not self._navigating)
        if self.grid_actor:self.grid_actor.SetVisibility(self.grid.isChecked() and not self._navigating)
        if self.initial_actor:self.initial_actor.SetVisibility(self.baseline.isChecked() and not self._navigating)
        if self.axes:
            self.axes.SetVisibility(self.show_axes.isChecked())
            bounds=self.actor.GetBounds()
            if bounds[0]<=bounds[1]:
                self.axes.SetBounds(bounds)
                # The scaled axis explicitly reports displayed height; metrics
                # and CSV continue to use the unexaggerated model.
                from .slope_axes import configure_slope_axes
                configure_slope_axes(self.axes,bounds)
                if scale!=1:self.axes.SetZTitle(f'Z (m) x{scale:g}')
                self.slope_axis_ranges.setText(f'X 사면 방향 거리: {bounds[0]:.3g} ~ {bounds[1]:.3g} m\nY 폭: {bounds[2]:.3g} ~ {bounds[3]:.3g} m\nZ 표시 높이: {bounds[4]:.3g} ~ {bounds[5]:.3g} m'+(f' (높이축 {scale:g}배)' if scale!=1 else ''))
        self.renderer.ResetCameraClippingRange()
        if self.initialized:self.window.Render()
    @staticmethod
    def _grid_segments(geometry):
        along,nodes=geometry.metadata['vertex_grid_shape'];ids=np.arange(along*nodes).reshape(along,nodes)
        # Boundary columns are 20 m apart for a 20 m source. Interpolated
        # centreline vertices and triangle diagonals are not extra grid cells.
        longitudinal=np.stack((ids[:-1,::2],ids[1:,::2]),axis=-1).reshape(-1,2)
        transverse=np.stack((ids[:,:-1],ids[:,1:]),axis=-1).reshape(-1,2)
        return np.concatenate((longitudinal,transverse))
    @staticmethod
    def _lines(segments):
        from vtkmodules.vtkCommonDataModel import vtkCellArray
        from vtkmodules.util.numpy_support import numpy_to_vtkIdTypeArray
        segments=np.ascontiguousarray(segments,dtype=np.int64).reshape(-1,2);cells=vtkCellArray()
        cells.SetData(numpy_to_vtkIdTypeArray(np.arange(0,segments.size+1,2,dtype=np.int64),deep=True),numpy_to_vtkIdTypeArray(segments.ravel(),deep=True));return cells
    @staticmethod
    def _verts(ids):
        from vtkmodules.vtkCommonDataModel import vtkCellArray
        from vtkmodules.util.numpy_support import numpy_to_vtkIdTypeArray
        ids=np.ascontiguousarray(ids,dtype=np.int64);cells=vtkCellArray()
        cells.SetData(numpy_to_vtkIdTypeArray(np.arange(len(ids)+1,dtype=np.int64),deep=True),numpy_to_vtkIdTypeArray(ids,deep=True));return cells
    def set_geometry(self,geometry,reset=True):
        from vtkmodules.vtkCommonCore import vtkPoints,vtkStringArray
        from vtkmodules.vtkCommonDataModel import vtkPolyData
        from vtkmodules.vtkRenderingCore import vtkActor,vtkPolyDataMapper
        from vtkmodules.vtkRenderingAnnotation import vtkCubeAxesActor
        from vtkmodules.util.numpy_support import numpy_to_vtk
        self.geometry=geometry;self.payload={'slope':True};self._last_valid=None
        self._segments=self._grid_segments(geometry)
        points=vtkPoints();points.SetData(numpy_to_vtk(np.ascontiguousarray(geometry.baseline),deep=True))
        self.mesh=vtkPolyData();self.mesh.SetPoints(points);self.points=points
        mapper=vtkPolyDataMapper();mapper.SetInputData(self.mesh);mapper.SetColorModeToDirectScalars();mapper.SetScalarModeToUsePointData()
        if self.actor:self.renderer.RemoveActor(self.actor)
        self.actor=vtkActor();self.actor.SetMapper(mapper)
        self.actor.GetProperty().SetEdgeColor(.15,.22,.26);self.actor.GetProperty().SetAmbient(.65);self.actor.GetProperty().SetDiffuse(.35)
        self.renderer.AddActor(self.actor)
        if self.selected_actor:self.renderer.RemoveActor(self.selected_actor)
        self.selected_mesh=vtkPolyData();self.selected_mesh.SetPoints(points)
        selected_mapper=vtkPolyDataMapper();selected_mapper.SetInputData(self.selected_mesh);selected_mapper.ScalarVisibilityOff()
        selected_mapper.SetResolveCoincidentTopologyToPolygonOffset();selected_mapper.SetRelativeCoincidentTopologyPolygonOffsetParameters(-2,-2)
        self.selected_actor=vtkActor();self.selected_actor.SetMapper(selected_mapper);self.selected_actor.PickableOff()
        self.selected_actor.GetProperty().SetColor(.95,.12,.15);self.selected_actor.GetProperty().SetOpacity(.8);self.renderer.AddActor(self.selected_actor)
        if self.initial_actor:self.renderer.RemoveActor(self.initial_actor)
        initial=vtkPolyData();p=vtkPoints();p.SetData(numpy_to_vtk(np.ascontiguousarray(geometry.baseline),deep=True));initial.SetPoints(p)
        initial.SetLines(self._lines(self._segments))
        m=vtkPolyDataMapper();m.SetInputData(initial);m.ScalarVisibilityOff()
        self.initial_actor=vtkActor();self.initial_actor.SetMapper(m)
        self.initial_actor.GetProperty().SetColor(.7,.72,.75)
        self.initial_actor.GetProperty().SetOpacity(.35);self.initial_actor.PickableOff();self.renderer.AddActor(self.initial_actor)
        if self.grid_actor:self.renderer.RemoveActor(self.grid_actor)
        self.grid_mesh=vtkPolyData();self.grid_mesh.SetPoints(points)
        self.grid_actor=self.grid_actor_for(self.grid_mesh,(.12,.17,.2),.9);self.grid_actor.PickableOff()
        for actor in self.end_actors:self.renderer.RemoveActor(actor)
        self.end_actors=[];self.end_meshes=[];self.end_segments=[];self.end_vertices=[]
        along,nodes=geometry.metadata['vertex_grid_shape']
        for offset,color in ((0,(.95,.15,.16)),((along-1)*nodes,(1.,.52,.08))):
            segments=np.column_stack((np.arange(1,nodes-2)+offset,np.arange(2,nodes-1)+offset))
            endpoint_ids=np.arange(1,nodes,2)+offset
            mesh=vtkPolyData();mesh.SetPoints(points)
            actor=self.grid_actor_for(mesh,color,1.);actor.PickableOff();actor.GetProperty().SetLineWidth(3);actor.GetProperty().SetPointSize(6)
            self.end_actors.append(actor);self.end_meshes.append(mesh);self.end_segments.append(segments);self.end_vertices.append(endpoint_ids)
        if self.axes:self.renderer.RemoveActor(self.axes)
        self.axes=vtkCubeAxesActor();self.axes.SetBounds(initial.GetBounds());self.axes.SetCamera(self.renderer.GetActiveCamera())
        from .slope_axes import configure_slope_axes
        configure_slope_axes(self.axes,initial.GetBounds())
        self.axes.SetFlyModeToOuterEdges();self.axes.PickableOff();self.renderer.AddActor(self.axes)
        self.set_date(min(self.epoch,len(geometry.dates)-1),self.motion_scale)
        if reset:
            self.reset_camera()
    @staticmethod
    def _cells(faces):
        from vtkmodules.vtkCommonDataModel import vtkCellArray
        from vtkmodules.util.numpy_support import numpy_to_vtkIdTypeArray
        faces=np.asarray(faces,dtype=np.int64).reshape(-1,3);cells=vtkCellArray()
        cells.SetData(numpy_to_vtkIdTypeArray(np.arange(0,faces.size+1,3,dtype=np.int64),deep=True),
            numpy_to_vtkIdTypeArray(np.ascontiguousarray(faces.ravel()),deep=True));return cells
    def set_date(self,epoch,scale=1):
        if self._closed or self.geometry is None:return
        from vtkmodules.util.numpy_support import numpy_to_vtk,vtk_to_numpy
        self.epoch=int(epoch);self.motion_scale=float(scale);points=self.geometry.points(epoch,scale=scale)
        valid=np.isfinite(points).all(axis=1)
        target=vtk_to_numpy(self.points.GetData());target[:]=np.nan_to_num(points);self.points.GetData().Modified();self.points.Modified()
        if self._last_valid is None or not np.array_equal(valid,self._last_valid):
            self._face_ids=np.flatnonzero(valid[self.geometry.faces].all(axis=1));self.mesh.SetPolys(self._cells(self.geometry.faces[self._face_ids]));self._last_valid=valid
            self.grid_mesh.SetLines(self._lines(self._segments[valid[self._segments].all(axis=1)]))
            for mesh,segments,ids in zip(self.end_meshes,self.end_segments,self.end_vertices):
                mesh.SetLines(self._lines(segments[valid[segments].all(axis=1)]));mesh.SetVerts(self._verts(ids[valid[ids]]))
        self._colors();self.mesh.Modified();self.appearance()
    def _colors(self):
        if self.geometry is None:return
        from vtkmodules.util.numpy_support import numpy_to_vtk
        from vtkmodules.vtkCommonCore import vtkLookupTable
        from vtkmodules.vtkRenderingAnnotation import vtkScalarBarActor
        from matplotlib import colormaps
        mode=self.slope_color_source.currentData()
        values=self.geometry.displacement[self.epoch,:,2] if mode=='up' else self.geometry.points(self.epoch)[:,2]
        finite=values[np.isfinite(values)]
        if self.slope_auto_range.isChecked():
            if mode=='up':extent=max(float(np.max(np.abs(finite))) if finite.size else 0,1e-6);lo,hi=-extent,extent
            else:lo=float(finite.min()) if finite.size else 0;hi=float(finite.max()) if finite.size else 1;hi=max(hi,lo+1e-6)
            for field,value in ((self.slope_vmin,lo),(self.slope_vmax,hi)):
                blocked=field.blockSignals(True);field.setValue(value);field.blockSignals(blocked)
        else:
            lo,hi=self.slope_vmin.value(),self.slope_vmax.value()
            if lo>=hi and mode!='solid':self.slope_color_status.setText('색상 최솟값은 최댓값보다 작아야 합니다.');return
        if mode=='solid':lo,hi=0.,1.
        self.slope_color_status.setText('단색 표시' if mode=='solid' else '색상 단위: m · 표시 배율을 적용하기 전의 값')
        cmap=colormaps[self.slope_cmap.currentText()]
        rgb=np.tile(np.asarray(self.solid_rgb,dtype=float)/255,(len(values),1)) if mode=='solid' else cmap(np.clip((values-lo)/(hi-lo),0,1))[:,:3]
        rgb=np.power(rgb,100/self.brightness.value());rgb[~np.isfinite(values)]=[.45,.45,.45]
        self.mesh.GetPointData().SetScalars(numpy_to_vtk(np.ascontiguousarray(np.clip(rgb*255,0,255).astype('uint8')),deep=True))
        strips=self.geometry.face_strips[self._face_ids]
        self.mesh.GetCellData().SetScalars(numpy_to_vtk(np.ascontiguousarray(strips),deep=True))
        chosen=np.isin(strips,list(self.selected));self.selected_mesh.SetPolys(self._cells(self.geometry.faces[self._face_ids[chosen]]))
        if self.scalarbar is None:
            self.lut=vtkLookupTable();self.lut.SetNumberOfTableValues(256)
            self.scalarbar=vtkScalarBarActor();self.scalarbar.SetLookupTable(self.lut);self.scalarbar.SetWidth(.08);self.scalarbar.SetHeight(.50);self.scalarbar.SetPosition(.90,.25);self.scalarbar.SetNumberOfLabels(4);self.scalarbar.SetLabelFormat('%.3g');self.renderer.AddActor(self.scalarbar)
        self.lut.SetRange(lo,hi);self.lut.Build()
        for i,color in enumerate(cmap(np.linspace(0,1,256))):self.lut.SetTableValue(i,*np.power(color[:3],100/self.brightness.value()),1)
        self.scalarbar.SetTitle('Up (m)' if mode=='up' else 'Height (m)');self.scalarbar.SetVisibility(mode!='solid')
    def colors(self,*_):
        if getattr(self,'_closed',False) or self.geometry is None:return
        self._colors()
        if self.initialized:self.window.Render()
    def display_settings(self):
        return dict(height_scale=self.vertical.value(),brightness=self.brightness.value(),color_source=self.slope_color_source.currentData(),
            cmap=self.slope_cmap.currentText(),auto_range=self.slope_auto_range.isChecked(),vmin=self.slope_vmin.value(),vmax=self.slope_vmax.value(),
            solid_rgb=list(self.solid_rgb),grid=self.grid.isChecked(),triangles=self.edges.isChecked(),baseline=self.baseline.isChecked(),axes=self.show_axes.isChecked())
    def restore_display(self,saved):
        self.slope_auto_range.setChecked(saved.get('auto_range',True))
        for field,key in ((self.vertical,'height_scale'),(self.brightness,'brightness'),(self.slope_vmin,'vmin'),(self.slope_vmax,'vmax')):
            if key in saved:field.setValue(saved[key])
        self.slope_color_source.setCurrentIndex(max(0,self.slope_color_source.findData(saved.get('color_source','up'))))
        self.slope_cmap.setCurrentText(saved.get('cmap','RdBu_r'))
        for field,key in ((self.grid,'grid'),(self.edges,'triangles'),(self.baseline,'baseline'),(self.show_axes,'axes')):
            if key in saved:field.setChecked(saved[key])
        if len(saved.get('solid_rgb',[]))==3:self.solid_rgb=tuple(int(np.clip(x,0,255)) for x in saved['solid_rgb'])
        self.colors();self.appearance()
    def set_selected(self,selected):
        self.selected=set(selected);self._colors();self.vtk.GetRenderWindow().Render()
    def snapshot_image(self):
        from PySide6.QtGui import QImage
        from vtkmodules.vtkRenderingCore import vtkWindowToImageFilter
        from vtkmodules.util.numpy_support import vtk_to_numpy
        window=self.vtk.GetRenderWindow();window.Render()
        capture=vtkWindowToImageFilter();capture.SetInput(window);capture.SetInputBufferTypeToRGB();capture.ReadFrontBufferOff();capture.Update()
        output=capture.GetOutput();width,height,_=output.GetDimensions()
        pixels=np.ascontiguousarray(vtk_to_numpy(output.GetPointData().GetScalars()).reshape(height,width,3)[::-1])
        return QImage(pixels.data,width,height,pixels.strides[0],QImage.Format_RGB888).copy()
    def shutdown(self):
        if self._closed:return
        self._closed=True;self.hide();self.setUpdatesEnabled(False)
        self._show_render.stop();self.transition_timer.stop();self.vtk.wheel_timer.stop()
        self.vtk.cancel_drag();self.vtk.setUpdatesEnabled(False);self.vtk.hide()
        if hasattr(self.vtk,'_Timer'):self.vtk._Timer.stop()
        self.initialized=False;self.payload=None;self.token+=1;self.pending=False;self.source=None
        self.interactor.Disable();self.vtk.Finalize()
