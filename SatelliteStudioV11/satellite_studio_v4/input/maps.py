"""Full viewport raster navigation, exact source-cell selection and bounded VTK meshes."""
import math
import numpy as np
from PySide6.QtCore import Qt, Signal, QPointF, QRectF
from PySide6.QtGui import QColor,QImage,QPixmap,QPen,QPainter
from PySide6.QtWidgets import (QWidget,QVBoxLayout,QHBoxLayout,QPushButton,QLabel,QGraphicsView,
    QGraphicsScene,QFrame,QComboBox,QDoubleSpinBox,QFileDialog,QToolTip,QCheckBox,QSlider,QSizePolicy)
from matplotlib import colormaps

class RasterCanvas(QGraphicsView):
    point=Signal(int,int)
    hover=Signal(int,int)
    def __init__(self,parent=None):
        super().__init__(parent)
        self.setScene(QGraphicsScene(self));self.item=None;self.marker=None;self.press=None
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.ViewportAnchor.AnchorViewCenter)
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag);self.setMouseTracking(True)
        self.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform,False)
        self.update_theme();self.setSceneRect(-1e7,-1e7,2e7,2e7)
    def update_theme(self):
        from satellite_studio_v4.platform.presentation import theme_color
        self.setBackgroundBrush(QColor(theme_color('#0e1b2e')))
    def set_data(self,payload,cmap='viridis',reset=True):
        a=payload['values'];finite=a[np.isfinite(a)]
        low,high=np.percentile(finite,[2,98]) if finite.size else (0.,1.)
        if low==high:high=low+max(abs(low)*.01,1e-9)
        if 'rendered_rgba' in payload:
            rgba=np.ascontiguousarray(payload['rendered_rgba']);low,high=payload['color_range']
        else:
            rgba=colormaps[cmap](np.clip(np.nan_to_num((a-low)/(high-low)),0,1),bytes=True)
            rgba[~np.isfinite(a),3]=0;rgba=np.ascontiguousarray(rgba)
        img=QImage(rgba.data,rgba.shape[1],rgba.shape[0],rgba.strides[0],QImage.Format.Format_RGBA8888).copy()
        if self.item:self.scene().removeItem(self.item)
        self.item=self.scene().addPixmap(QPixmap.fromImage(img));self.item.setScale(payload['stride'])
        self.item.setPos(payload['col_offset']-.5,payload['row_offset']-.5)
        self.payload=payload;self.range=(float(low),float(high));self.cmap=cmap
        if self.marker:self.scene().removeItem(self.marker);self.marker=None
        if reset:self.fit()
        return self.range
    def fit(self):
        if self.item:self.fitInView(self.item.sceneBoundingRect().adjusted(-.25,-.25,.25,.25),Qt.AspectRatioMode.KeepAspectRatio)
    def wheelEvent(self,e):
        if not self.item:return
        factor=1.25**(e.angleDelta().y()/120)
        if 1e-5<self.transform().m11()*factor<300:self.scale(factor,factor)
        e.accept()
    def mousePressEvent(self,e):
        self.press=e.position() if e.button()==Qt.MouseButton.LeftButton else None
        super().mousePressEvent(e)
    def mouseReleaseEvent(self,e):
        if self.press is not None and (e.position()-self.press).manhattanLength()<5:
            p=self.mapToScene(e.position().toPoint());self.point.emit(math.floor(p.y()+.5),math.floor(p.x()+.5))
        self.press=None;super().mouseReleaseEvent(e)
    def mouseMoveEvent(self,e):
        p=self.mapToScene(e.position().toPoint());self.hover.emit(math.floor(p.y()+.5),math.floor(p.x()+.5))
        super().mouseMoveEvent(e)
    def mark(self,row,col):
        if self.marker:self.scene().removeItem(self.marker)
        self.marker=self.scene().addEllipse(-5,-5,10,10,QPen(QColor('#ffb347'),2))
        self.marker.setFlag(self.marker.GraphicsItemFlag.ItemIgnoresTransformations,True)
        self.marker.setPos(col,row);self.marker.setZValue(20)

class MapView(QWidget):
    point=Signal(int,int)
    def __init__(self,parent=None,compact_controls=False):
        super().__init__(parent);lay=QVBoxLayout(self);lay.setContentsMargins(0,0,0,0)
        self.compact_controls=compact_controls
        bar=QHBoxLayout();self.fit_button=QPushButton('전체 보기');bar.addWidget(self.fit_button)
        self.cmap=QComboBox();self.cmap.addItems(['viridis','RdBu_r','cividis','terrain','YlGnBu']);bar.addWidget(self.cmap)
        self.caption=QLabel('드래그 이동 · 휠 확대/축소 · 클릭 지점 값');bar.addWidget(self.caption,1)
        self.save_button=QPushButton('그림 저장');bar.addWidget(self.save_button);lay.addLayout(bar)
        from satellite_studio_v4.app.map_canvas import ProviderGeoRasterCanvas as GeoRasterCanvas
        self.canvas=GeoRasterCanvas()
        controls=QHBoxLayout();self.basemap=QCheckBox('OpenStreetMap');self.basemap.setChecked(True);controls.addWidget(self.basemap)
        self.grid=QCheckBox('격자선');self.grid.setChecked(True);controls.addWidget(self.grid)
        controls.addWidget(QLabel('결과 불투명도'));self.opacity=QSlider(Qt.Orientation.Horizontal);self.opacity.setRange(0,100);self.opacity.setValue(62);self.opacity.setMaximumWidth(150);controls.addWidget(self.opacity)
        self.coordinates=QLabel('지도 위에 커서를 올리면 위도·경도 표시')
        if not compact_controls:controls.addWidget(self.coordinates,1);lay.addLayout(controls)
        lay.addWidget(self.canvas,1)
        self.map_status=QLabel();lay.addWidget(self.map_status)
        self.attribution=QLabel('<a href="https://www.openstreetmap.org/copyright">© OpenStreetMap contributors</a> · 배경지도는 위치 참고용 · 관측일 영상 아님');self.attribution.setOpenExternalLinks(True);lay.addWidget(self.attribution)
        self.basemap.toggled.connect(self.canvas.set_basemap);self.grid.toggled.connect(self.canvas.set_grid);self.opacity.valueChanged.connect(self.canvas.set_opacity)
        from .language import set_label_text
        self.canvas.location.connect(self.coordinates.setText);self.canvas.map_status.connect(lambda text:set_label_text(self.map_status,text))
        self.scale_label=QLabel();self.scale_label.setWordWrap(True);lay.addWidget(self.scale_label)
        self.canvas.point.connect(self.point);self.fit_button.clicked.connect(self.canvas.fit)
        self.cmap.currentTextChanged.connect(self.recolor);self.save_button.clicked.connect(self.save)
        self.payload=None
        from satellite_studio_v4.app.map_controls import add_provider_controls
        provider=add_provider_controls(self)
        if compact_controls:
            self.caption.setWordWrap(True);self.caption.setMinimumWidth(0)
            self.caption.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Preferred)
            self.cmap.hide()
            self.tools_button=QPushButton('지도 설정');self.tools_button.setCheckable(True)
            self.tools_button.setToolTip('배경지도, 격자선과 불투명도 설정')
            bar.insertWidget(bar.count()-1,self.tools_button)
            self.options=QWidget();options=QVBoxLayout(self.options);options.setContentsMargins(8,6,8,6);options.setSpacing(8)
            options.addWidget(provider);options.addLayout(controls);options.addWidget(self.coordinates)
            controls.setSpacing(10);controls.addStretch(1)
            self.opacity.setMinimumWidth(90)
            self.coordinates.setWordWrap(True)
            self.coordinates.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Preferred)
            self.options.hide();lay.insertWidget(1,self.options)
            self.tools_button.toggled.connect(self.options.setVisible)
            for label in (self.map_status,self.attribution,self.scale_label):
                label.setWordWrap(True);label.setMinimumWidth(0)
                label.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Preferred)
            lay.setSpacing(8)
        else:lay.insertWidget(1,provider)
    def show_data(self,payload,title='',unit='',reset=True):
        self.payload=payload;self.title=title;self.unit=unit;self.caption.setText(title)
        self.cmap.setEnabled('rendered_rgba' not in payload)
        if self.compact_controls:self.cmap.setVisible('rendered_rgba' not in payload)
        low,high=self.canvas.set_data(payload,self.cmap.currentText(),reset)
        if 'legend' in payload:
            self.scale_label.setText(payload['legend']);return
        colors=[colormaps[self.cmap.currentText()](x,bytes=True) for x in np.linspace(0,1,7)]
        swatches=''.join(f'<span style="background:#{c[0]:02x}{c[1]:02x}{c[2]:02x}">&nbsp;&nbsp;&nbsp;</span>' for c in colors)
        self.scale_label.setText(f'{low:.6g} {swatches} {high:.6g} {unit} · 색상 2–98 백분위 · 표시 간격 {payload["stride"]} · 지점 값은 원본 격자')
    def recolor(self):
        if self.payload:self.show_data(self.payload,self.title,self.unit,False)
    def save(self):
        if not self.payload:return
        p,_=QFileDialog.getSaveFileName(self,'지도 저장','','PNG (*.png)')
        if p:self.grab().save(p)

class SurfaceView(QWidget):
    point=Signal(int,int)
    def __init__(self,parent=None):
        super().__init__(parent)
        from vtkmodules.qt.QVTKRenderWindowInteractor import QVTKRenderWindowInteractor
        from vtkmodules.vtkRenderingCore import vtkRenderer
        from vtkmodules.vtkInteractionStyle import vtkInteractorStyleTrackballCamera
        import vtkmodules.vtkRenderingOpenGL2
        lay=QVBoxLayout(self);lay.setContentsMargins(0,0,0,0);bar=QHBoxLayout()
        reset=QPushButton('전체 보기');reset.clicked.connect(self.fit);bar.addWidget(reset)
        self.mode=QComboBox();self.mode.addItems(['회전','이동','확대/축소']);bar.addWidget(self.mode)
        self.gain=QDoubleSpinBox();self.gain.setRange(.001,1e6);self.gain.setDecimals(3);self.gain.setValue(1)
        bar.addWidget(QLabel('수직 배율'));bar.addWidget(self.gain)
        self.caption=QLabel('드래그 회전 · Shift+드래그 이동 · 휠 확대 · 더블 클릭 지점');bar.addWidget(self.caption,1)
        save=QPushButton('그림 저장');save.clicked.connect(self.save);bar.addWidget(save);lay.addLayout(bar)
        self.vtk=QVTKRenderWindowInteractor(self);lay.addWidget(self.vtk,1)
        self.renderer=vtkRenderer();self.renderer.SetBackground(.055,.105,.18)
        self.vtk.GetRenderWindow().AddRenderer(self.renderer);self.vtk.GetRenderWindow().SetMultiSamples(0)
        self.iren=self.vtk.GetRenderWindow().GetInteractor();self.style=vtkInteractorStyleTrackballCamera();self.iren.SetInteractorStyle(self.style)
        self.style.AddObserver('LeftButtonPressEvent',self.down);self.style.AddObserver('LeftButtonReleaseEvent',self.up)
        self.iren.SetDesiredUpdateRate(30);self.actor=None;self.scale_bar=None;self.payload=None;self.initialized=False
        self._finalized=False
        self.gain.valueChanged.connect(self.scale_z)
        from satellite_studio_v4.platform.presentation import theme_terrain
        theme_terrain(self)
    def showEvent(self,e):
        super().showEvent(e)
        if self._finalized:return
        if not self.initialized:self.vtk.Initialize();self.initialized=True
        self._render_visible()

    def _render_visible(self):
        if not self._finalized and self.initialized and self.vtk.isVisible():
            self.vtk.GetRenderWindow().Render()
    def down(self,*_):
        if self.iren.GetRepeatCount():self.pick();return
        self.iren.SetShiftKey(1 if self.mode.currentIndex()==1 else self.iren.GetShiftKey())
        self.iren.SetControlKey(1 if self.mode.currentIndex()==2 else self.iren.GetControlKey())
        if self.mode.currentIndex()==2:self.style.OnRightButtonDown()
        else:self.style.OnLeftButtonDown()
    def up(self,*_):
        if self.mode.currentIndex()==2:self.style.OnRightButtonUp()
        else:self.style.OnLeftButtonUp()
        self.iren.SetShiftKey(0);self.iren.SetControlKey(0)
    def show_data(self,payload,title,unit,dem=None):
        if self._finalized:return
        from vtkmodules.vtkCommonCore import vtkPoints,vtkLookupTable
        from vtkmodules.vtkCommonDataModel import vtkPolyData,vtkCellArray
        from vtkmodules.vtkRenderingCore import vtkActor,vtkPolyDataMapper
        from vtkmodules.vtkRenderingAnnotation import vtkScalarBarActor
        from vtkmodules.util.numpy_support import numpy_to_vtk,numpy_to_vtkIdTypeArray
        # Date changes on the same native grid keep the user's view. A different
        # area, CRS or sampling grid still receives the normal initial fit.
        previous=self.payload
        same_grid=(previous is not None and self.actor is not None
            and previous['values'].shape==payload['values'].shape
            and all(previous[k]==payload[k] for k in ('stride','row_offset','col_offset'))
            and all(np.array_equal(previous[k],payload[k]) for k in ('x','y')))
        if same_grid:
            from .geo_map import georeference
            old_geo,new_geo=georeference(previous),georeference(payload)
            same_grid=(old_geo is None and new_geo is None) or (
                old_geo is not None and new_geo is not None
                and old_geo[0]==new_geo[0] and old_geo[1]==new_geo[1])
        camera=self.renderer.GetActiveCamera()
        camera_state=(camera.GetPosition(),camera.GetFocalPoint(),camera.GetViewUp(),
            camera.GetParallelScale(),camera.GetParallelProjection(),camera.GetViewAngle()) if same_grid else None
        a=payload['values'];step=max(1,math.ceil(max(a.shape)/320));values=a[::step,::step]
        xx,yy=np.meshgrid(payload['x'][::step],payload['y'][::step]);z=values if dem is None else dem[::step,::step]
        good=np.isfinite(z)&np.isfinite(values);h,w=values.shape
        xyz=np.stack([xx-xx[0,0],yy-yy[0,0],np.where(good,z,np.nan)],axis=-1)
        p=vtkPoints();p.SetData(numpy_to_vtk(np.ascontiguousarray(np.nan_to_num(xyz.reshape(-1,3))),deep=True))
        ids=np.arange(h*w).reshape(h,w)
        triangles=np.concatenate([np.stack([ids[:-1,:-1],ids[1:,:-1],ids[:-1,1:]],-1).reshape(-1,3),
                                  np.stack([ids[1:,:-1],ids[1:,1:],ids[:-1,1:]],-1).reshape(-1,3)])
        triangles=triangles[good.ravel()[triangles].all(axis=1)].astype(np.int64)
        ca=vtkCellArray();ca.SetData(numpy_to_vtkIdTypeArray(np.arange(0,triangles.size+1,3,dtype=np.int64),deep=True),numpy_to_vtkIdTypeArray(triangles.ravel(),deep=True))
        mesh=vtkPolyData();mesh.SetPoints(p);mesh.SetPolys(ca)
        scalars=numpy_to_vtk(np.ascontiguousarray(values.ravel()),deep=True);scalars.SetName(unit);mesh.GetPointData().SetScalars(scalars)
        finite=values[np.isfinite(values)];lo,hi=np.percentile(finite,[2,98]) if finite.size else (0,1)
        if hi==lo:hi=lo+1e-9
        lut=vtkLookupTable();lut.SetNumberOfTableValues(256);lut.SetRange(float(lo),float(hi));lut.Build()
        for i,c in enumerate(colormaps['viridis'](np.linspace(0,1,256))):lut.SetTableValue(i,*c)
        mapper=vtkPolyDataMapper();mapper.SetInputData(mesh);mapper.SetLookupTable(lut);mapper.SetScalarRange(float(lo),float(hi))
        if self.actor:self.renderer.RemoveActor(self.actor)
        self.actor=vtkActor();self.actor.SetMapper(mapper);self.renderer.AddActor(self.actor)
        if self.scale_bar:self.renderer.RemoveActor2D(self.scale_bar)
        self.scale_bar=vtkScalarBarActor();self.scale_bar.SetLookupTable(lut);self.scale_bar.SetTitle(unit);self.scale_bar.SetWidth(.08);self.scale_bar.SetHeight(.65);self.scale_bar.SetPosition(.89,.18);self.renderer.AddActor2D(self.scale_bar)
        self.payload=payload;self.pick_step=step;self.pick_width=w
        self.caption.setText(title+(' · 실제 DEM 지형 (m)' if dem is not None else ' · 측정값 표면 (지형 고도 아님)'))
        extent=max(float(np.ptp(xx)),float(np.ptp(yy)),1);zrange=float(np.nanmax(z)-np.nanmin(z)) if np.isfinite(z).any() else 0
        gain=1 if dem is not None or zrange==0 else min(1e6,extent*.18/zrange)
        self.gain.setValue(gain);self.scale_z()
        if camera_state is not None:
            position,focal,up,scale,parallel,angle=camera_state
            camera.SetPosition(*position);camera.SetFocalPoint(*focal);camera.SetViewUp(*up)
            camera.SetParallelScale(scale);camera.SetParallelProjection(parallel);camera.SetViewAngle(angle)
            self.renderer.ResetCameraClippingRange();self._render_visible()
        else:
            camera.SetPosition(0,-1,1);camera.SetFocalPoint(0,0,0);camera.SetViewUp(0,0,1)
            self.fit()
    def scale_z(self,*_):
        if self.actor:self.actor.SetScale(1,1,self.gain.value());self.renderer.ResetCameraClippingRange();self._render_visible()
    def fit(self):
        self.renderer.ResetCamera();self._render_visible()
    def pick(self):
        from vtkmodules.vtkRenderingCore import vtkPointPicker
        if self.payload is None:return
        picker=vtkPointPicker();picker.SetTolerance(.01);picker.Pick(*self.iren.GetEventPosition(),0,self.renderer)
        i=picker.GetPointId()
        if i<0 or picker.GetActor()!=self.actor:return
        r,c=divmod(i,self.pick_width);p=self.payload
        self.point.emit(p['row_offset']+r*self.pick_step*p['stride'],p['col_offset']+c*self.pick_step*p['stride'])
    def save(self):
        from vtkmodules.vtkRenderingCore import vtkWindowToImageFilter
        from vtkmodules.vtkIOImage import vtkPNGWriter
        path,_=QFileDialog.getSaveFileName(self,'3D 저장','','PNG (*.png)')
        if path:
            f=vtkWindowToImageFilter();f.SetInput(self.vtk.GetRenderWindow());f.SetScale(2);f.Update()
            w=vtkPNGWriter();w.SetFileName(path);w.SetInputConnection(f.GetOutputPort());w.Write()
    def shutdown(self):
        if self._finalized:return
        self._finalized=True;self.initialized=False
        self.vtk.setUpdatesEnabled(False);self.vtk.hide()
        if hasattr(self.vtk,'_Timer'):self.vtk._Timer.stop()
        self.iren.Disable()
        self.vtk.Finalize()
