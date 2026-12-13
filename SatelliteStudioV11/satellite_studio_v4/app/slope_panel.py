"""Independent slope workspace: map selection, then an editable 2D/3D result."""
from satellite_studio_v4.app.agent_files import open_data_file, save_data_file
from satellite_studio_v4.core.form_scroll import FormScrollArea
from pathlib import Path
import csv,json
import numpy as np
from PySide6.QtCore import Qt,QObject,QEvent,QTimer,QPointF,QPoint,QRect
from PySide6.QtGui import QPen,QColor,QPolygonF,QPainter
from PySide6.QtWidgets import (QWidget,QVBoxLayout,QHBoxLayout,QFormLayout,QLabel,QPushButton,
    QComboBox,QDoubleSpinBox,QCheckBox,QStackedWidget,QFrame,QSlider,
    QFileDialog,QMessageBox,QButtonGroup,QSplitter)
from satellite_studio_v4.input.maps import MapView
from satellite_studio_v4.core.jobs import background
from .slope_data import prepare_input,load_selection


def number(value,minimum=0,maximum=1e7,decimals=3):
    field=QDoubleSpinBox();field.setDecimals(decimals);field.setRange(minimum,maximum);field.setValue(value)
    field.setKeyboardTracking(False);return field


DIRECTION_LABELS={'rows':'위 → 아래','rows_reverse':'아래 → 위',
                  'cols':'왼쪽 → 오른쪽','cols_reverse':'오른쪽 → 왼쪽'}


def direction_endpoints(bounds,direction):
    """Source-cell centres of the high (A) and low (B) ends of a section."""
    r0,r1,c0,c1=bounds;rm=(r0+r1-1)/2;cm=(c0+c1-1)/2
    points=((r0,cm),(r1-1,cm)) if direction.startswith('rows') else ((rm,c0),(rm,c1-1))
    return points[::-1] if direction.endswith('_reverse') else points


def direction_edge_cells(bounds,direction):
    """Every source sample along the high/red and low/orange strip ends."""
    r0,r1,c0,c1=bounds
    if direction.startswith('rows'):
        high=[(r0,c) for c in range(c0,c1)];low=[(r1-1,c) for c in range(c0,c1)]
    else:
        high=[(r,c0) for r in range(r0,r1)];low=[(r,c1-1) for r in range(r0,r1)]
    return (low,high) if direction.endswith('_reverse') else (high,low)


def straight_upper_line(start,stop,shape):
    """Snap a first drag to one native row or column, retaining its first cell."""
    h,w=shape
    clamp=lambda point:(min(h-1,max(0,int(point[0]))),min(w-1,max(0,int(point[1]))))
    a,b=clamp(start),clamp(stop)
    horizontal=abs(b[1]-a[1])>=abs(b[0]-a[0])
    return (a,(a[0],b[1]) if horizontal else (b[0],a[1])),('cols' if horizontal else 'rows')


def range_from_upper_line(upper,axis,point,shape):
    """A second click extends perpendicular to the first (high/red) line."""
    (ra,ca),(rb,cb)=upper;h,w=shape
    if axis=='cols':
        lower=min(h-1,max(0,int(point[0])))
        if lower==ra:return None
        return (min(ra,lower),max(ra,lower)+1,min(ca,cb),max(ca,cb)+1),('rows' if lower>ra else 'rows_reverse')
    lower=min(w-1,max(0,int(point[1])))
    if lower==ca:return None
    return (min(ra,rb),max(ra,rb)+1,min(ca,lower),max(ca,lower)+1),('cols' if lower>ca else 'cols_reverse')


def resolve_range_direction(data,bounds,mode='auto'):
    """The automatic axis follows the longer physical span of selected cells.

    Explicit directions are never changed. The automatic sign is positive
    row/column order; it is an initial-shape choice, not inferred topography.
    """
    if mode in DIRECTION_LABELS:return mode
    if mode!='auto':raise ValueError('알 수 없는 사면 방향입니다.')
    if data is None or bounds is None:return 'rows'
    from pyproj import Transformer,Geod
    transform=Transformer.from_crs(data.crs,4326,always_xy=True);geod=Geod(ellps='WGS84')
    distances=[]
    for direction in ('rows','cols'):
        a,b=direction_endpoints(bounds,direction)
        positions=[]
        for row,col in (a,b):
            x,y=data.transform*(col+.5,row+.5);positions.append(transform.transform(x,y))
        distances.append(abs(float(geod.inv(*positions[0],*positions[1])[2])))
    # A square defaults to rows. Round-off in the CRS conversion must not
    # turn an effectively equal span into an unstable direction choice.
    return 'cols' if distances[1]>distances[0]+max(distances)*1e-4 else 'rows'


class DragSlider(QSlider):
    def mousePressEvent(self,event):
        if event.button()==Qt.LeftButton:
            self.setValue(round(self.minimum()+(self.maximum()-self.minimum())*max(0,min(1,event.position().x()/max(1,self.width())))))
        super().mousePressEvent(event)


class MapSelection(QObject):
    def __init__(self,panel):
        super().__init__(panel);self.panel=panel;self.reset()
        panel.map.canvas.viewport().installEventFilter(self)
        panel.map.canvas.installEventFilter(self);panel.map.canvas.setMouseTracking(True);panel.map.canvas.viewport().setMouseTracking(True)
    def reset(self):
        self.start=None;self.pan=None;self.phase='idle';self.consume_release=False
    def eventFilter(self,obj,event):
        if not isinstance(event, QEvent):
            return False
        p=self.panel;c=p.map.canvas
        if p.select_mode!='range' or p.data is None:return False
        if event.type()==QEvent.KeyPress and event.key()==Qt.Key_Escape:
            p.clear_selection();p.status.setText('선택을 취소했습니다. 상단 선의 시작 격자를 다시 클릭하세요.');return True
        if event.type()==QEvent.MouseButtonPress and event.button()==Qt.MiddleButton:
            self.pan=event.position();return True
        if event.type()==QEvent.MouseMove and self.pan is not None:
            delta=event.position()-self.pan;self.pan=event.position()
            c.horizontalScrollBar().setValue(c.horizontalScrollBar().value()-round(delta.x()))
            c.verticalScrollBar().setValue(c.verticalScrollBar().value()-round(delta.y()));c.schedule();return True
        if event.type()==QEvent.MouseButtonRelease and event.button()==Qt.MiddleButton:
            self.pan=None;return True
        if event.type()==QEvent.MouseButtonPress and event.button()==Qt.LeftButton:
            c.setFocus();point=c.source_cell(c.mapToScene(event.position().toPoint()));self.consume_release=True
            if self.phase=='width':
                if p.preview_from_upper(point,final=True):self.phase='done'
            elif self.phase=='drawing':
                p.preview_upper(self.start,point)
                if p.range_upper[0]==p.range_upper[1]:
                    p.selection_text.setText('가로 또는 세로로 이동한 뒤 상단 선의 끝 격자를 클릭하세요.')
                else:
                    self.start=None;self.phase='width'
                    p.selection_text.setText('상단 선 확정 · 직각 방향으로 범위를 넓힌 뒤 끝부분을 클릭하면 하단 선이 됩니다.')
            else:
                p.clear_selection();self.start=point;self.phase='drawing';self.consume_release=True
                p.preview_upper(self.start,point)
            return True
        if event.type()==QEvent.MouseMove and self.start is not None:
            stop=c.source_cell(c.mapToScene(event.position().toPoint()));p.preview_upper(self.start,stop);return True
        if event.type()==QEvent.MouseMove and self.phase=='width':
            point=c.source_cell(c.mapToScene(event.position().toPoint()));p.preview_from_upper(point);return True
        if event.type()==QEvent.MouseButtonRelease and event.button()==Qt.LeftButton and self.start is not None:
            stop=c.source_cell(c.mapToScene(event.position().toPoint()));p.preview_upper(self.start,stop)
            # Releasing the first click/drag must not turn the next motion into
            # width selection. Only the next explicit click fixes the upper line.
            self.consume_release=False
            return True
        if event.type()==QEvent.MouseButtonRelease and event.button()==Qt.LeftButton and self.consume_release:
            self.consume_release=False;return True
        return False


class SlopePanel(QWidget):
    def __init__(self,workspace,window,parent=None):
        super().__init__(parent);self.w=workspace;self.window=window;self.data=None;self.source=None;self.geometry=None
        self.loading=False;self.closed=False;self.generation=0;self.select_mode='pan';self.cells=[];self.bounds=None
        self.groups=[];self.selected=set();self.next_group=1;self._overlays=[];self.view=None;self._result_views={};self.mode='pair'
        self._model_args=None;self._requested_date=0;self._date_pending=False;self._last_good_groups=[]
        self.saved_settings=dict(workspace.project.data.get('slope_analysis',{}));self._restored=False;self._restoring=False;self._preserve_saved=False
        self.stack=QStackedWidget();root=QVBoxLayout(self);root.setContentsMargins(0,0,0,0);root.addWidget(self.stack)
        from .panel_splitter import PanelSplitter
        self.setup=QWidget();layout=QHBoxLayout(self.setup);layout.setContentsMargins(0,0,0,0);layout.setSpacing(16)
        left=FormScrollArea();left.setWidgetResizable(True)
        tools=QWidget();form=QVBoxLayout(tools);form.setContentsMargins(12,12,12,12);form.setSpacing(10);left.setWidget(tools)
        title=QLabel('기울기 분석');title.setStyleSheet('font-size:19px;font-weight:600;');form.addWidget(title)
        current=QPushButton('현재 InSAR 결과 불러오기');current.clicked.connect(self.load_current);form.addWidget(current)
        opened=QPushButton('시계열 파일 열기…');opened.clicked.connect(self.choose_file);form.addWidget(opened)
        self.source_label=QLabel('누적 변위 시계열을 불러오세요.');self.source_label.setWordWrap(True);form.addWidget(self.source_label)
        from .period_settings import PeriodSettings
        self.periods=PeriodSettings('slope');form.addWidget(QLabel('해석조건값'));form.addWidget(self.periods)
        self.periods.changed.connect(self.update_epochs)
        form.addWidget(QLabel('조건'))
        self.selectors=QButtonGroup(self);self.selectors.setExclusive(True);self.selector_buttons={}
        for name,key in (('지도 이동','pan'),('두 점 클릭','pair'),('상단 선 · 범위 선택','range')):
            b=QPushButton(name);b.setCheckable(True);b.setChecked(key=='pan');self.selectors.addButton(b)
            self.selector_buttons[key]=b
            b.clicked.connect(lambda checked=False,k=key:self.set_selection_mode(k));form.addWidget(b)
        self.selection_text=QLabel('선택 없음');self.selection_text.setWordWrap(True);form.addWidget(self.selection_text)
        clear=QPushButton('선택 지우기');clear.clicked.connect(self.clear_selection);form.addWidget(clear)
        fields=QFormLayout();self.setup_fields=fields;form.addLayout(fields)
        self.method=QComboBox();self.method.addItems(['사면비 입력','수평거리 · 고도차 입력']);fields.addRow('초기 형상',self.method)
        self.ratio=number(2,.001,100000,3);fields.addRow('사면비 1 : n (수직:수평)',self.ratio)
        self.distance=number(20,.001);self.height=number(10,0);fields.addRow('수평거리 (m)',self.distance);fields.addRow('고도차 (m)',self.height)
        self.direction=QComboBox()
        for title,key in (('위쪽 변이 높음 → 아래쪽','rows'),('아래쪽 변이 높음 → 위쪽','rows_reverse'),('왼쪽 변이 높음 → 오른쪽','cols'),('오른쪽 변이 높음 → 왼쪽','cols_reverse')):self.direction.addItem(title,key)
        fields.addRow('사면 상단 (높은 쪽)',self.direction)
        self.direction_preview=QLabel('① 시작 클릭 → ② 상단 끝 클릭 → ③ 범위 끝 클릭\n가로·세로 선택 · 빨강: 상단 · 주황: 하단');self.direction_preview.setWordWrap(True);form.addWidget(self.direction_preview)
        self.reference=QComboBox();fields.addRow('형상 기준 날짜',self.reference)
        self.assume=QCheckBox('LOS → 수직 추정: 수평 이동 0 가정');self.assume.setChecked(False);form.addWidget(self.assume)
        self.incidence_mode=QComboBox();self.incidence_mode.addItems(['자료의 입사각 사용','입사각 직접 입력'])
        self.incidence=number(0,0,89,3);fields.addRow('입사각 자료',self.incidence_mode);fields.addRow('직접 입력 입사각 (°)',self.incidence)
        self.assumption_note=QLabel('단일 LOS는 수평·수직을 독립적으로 결정할 수 없습니다. 수직 추정은 위 가정을 직접 선택해야 합니다.');self.assumption_note.setWordWrap(True);form.addWidget(self.assumption_note)
        self.run=QPushButton('기울기 연산');self.run.setProperty('role','primary');self.run.clicked.connect(self.execute);form.addWidget(self.run)
        self.status=QLabel();self.status.setWordWrap(True);form.addWidget(self.status);form.addStretch()
        self.map=MapView(compact_controls=True);self.map.point.connect(self.pick_cell);self.selector=MapSelection(self)
        layout.addWidget(PanelSplitter(self.map, left, 320, panel_first=True, minimum=270));self.stack.addWidget(self.setup)
        self.result=QWidget();result_layout=QVBoxLayout(self.result);result_layout.setContentsMargins(0,0,0,0)
        header=QHBoxLayout();back=QPushButton('← 지도 · 입력으로');back.clicked.connect(self.show_setup);header.addWidget(back)
        self.result_title=QLabel('사면 분석 결과');header.addWidget(self.result_title,1)
        self.fit=QPushButton('전체 보기');self.fit.clicked.connect(lambda:self.view.fit() if self.view else None);header.addWidget(self.fit)
        save=QPushButton('결과 내보내기');save.clicked.connect(self.export);header.addWidget(save)
        image=QPushButton('그림 저장');image.clicked.connect(self.save_image);header.addWidget(image)
        self.drawer_toggle=QPushButton('도구 열기');self.drawer_toggle.setCheckable(True);header.addWidget(self.drawer_toggle);result_layout.addLayout(header)
        self.view_host=QWidget();self.view_layout=QVBoxLayout(self.view_host);self.view_layout.setContentsMargins(0,0,0,0)
        self.drawer=FormScrollArea();self.drawer.setWidgetResizable(True)
        inner=QWidget();drawer_layout=QVBoxLayout(inner);self.drawer_layout=drawer_layout;self.camera_controls=None;drawer_layout.setContentsMargins(12,12,12,12);self.drawer.setWidget(inner)
        self.edit_mode=QCheckBox('사면 부분 선택 모드');self.edit_mode.toggled.connect(self.selection_mode_changed);drawer_layout.addWidget(self.edit_mode)
        self.selected_label=QLabel('클릭 선택 · Shift+클릭 추가/해제');self.selected_label.setWordWrap(True);drawer_layout.addWidget(self.selected_label)
        add=QPushButton('비율 바꾸기 · 편집 구역 등록');add.clicked.connect(self.create_group);drawer_layout.addWidget(add);self.add_group=add
        self.motion=number(1,.001,1000000,3);f=QFormLayout();f.addRow('변위 표시 배율',self.motion);self.motion_label=f.labelForField(self.motion);drawer_layout.addLayout(f)
        note=QLabel('표시 배율은 그림에만 적용됩니다. 수치·CSV는 실제 변위입니다.');self.motion_note=note;note.setWordWrap(True);drawer_layout.addWidget(note)
        self.cards=QWidget();self.cards_layout=QVBoxLayout(self.cards);self.cards_layout.setContentsMargins(0,0,0,0);drawer_layout.addWidget(self.cards);drawer_layout.addStretch()
        result_layout.addWidget(PanelSplitter(self.view_host, self.drawer, 310),1);self.drawer.hide()
        self.metrics_label=QLabel();self.metrics_label.setWordWrap(True);result_layout.addWidget(self.metrics_label)
        timeline=QHBoxLayout();self.play=QPushButton('▶ 재생');self.play.setCheckable(True);timeline.addWidget(self.play)
        self.slider=DragSlider(Qt.Horizontal);timeline.addWidget(self.slider,1);self.date_label=QLabel();timeline.addWidget(self.date_label);result_layout.addLayout(timeline)
        self.result_note=QLabel();self.result_note.setWordWrap(True);result_layout.addWidget(self.result_note);self.stack.addWidget(self.result)
        self.timer=QTimer(self);self.timer.setInterval(300);self.timer.timeout.connect(self.advance)
        self.play.toggled.connect(lambda value:self.timer.start() if value else self.timer.stop())
        self.slider.valueChanged.connect(self.request_date);self.motion.valueChanged.connect(lambda _:self.request_date(self.slider.value()))
        self.drawer_toggle.toggled.connect(self.toggle_drawer);self.method.currentIndexChanged.connect(self.update_controls)
        self.direction.currentIndexChanged.connect(self.direction_changed)
        self.incidence_mode.currentIndexChanged.connect(self.update_controls);self.update_controls()
        self.restore_settings()
        from .spatial_controls import install
        install(self)

    def busy(self):return self.loading
    def showEvent(self,event):
        super().showEvent(event)
        if not self._restored:
            self._restored=True;QTimer.singleShot(0,self.restore_analysis)
    def restore_analysis(self):
        if self.closed or self.data is not None or not self.saved_settings:return
        settings=self.saved_settings;path=settings.get('source')
        if path and path!='E/U' and Path(path).is_file():
            def read():
                from satellite_studio_v4.core import raster
                info=raster.inspect(path)
                if settings.get('mask_snapshot'):
                    import h5py
                    mask_path=self.w.project.resolve(settings['mask_snapshot']);mask_info=raster.inspect(str(mask_path))
                    if mask_info.transform!=info.transform or mask_info.crs!=info.crs:raise ValueError('저장된 표시 마스크 좌표가 달라 복원을 중단했습니다.')
                    with h5py.File(mask_path,'r') as f:mask=np.asarray(f['mask'][...],bool)
                    if mask.shape!=info.shapes['timeseries'][-2:]:raise ValueError('저장된 표시 마스크 크기가 달라 복원을 중단했습니다.')
                    info.view_mask=mask;info.mask_label=settings.get('mask_label','저장된 표시 마스크')
                    info.mask_mode=settings.get('mask_mode','');info.mask_threshold=settings.get('mask_threshold',0)
                return prepare_input(view_info=info)
            self._prepare(read,restore_state=settings)
        elif path=='E/U':
            multi=getattr(getattr(self.w,'v3_multi',None),'result',None)
            if multi is not None:self._prepare(lambda:prepare_input(multi=multi),restore_state=settings)
            else:self.status.setText('저장한 E/U 결과를 먼저 연 뒤 현재 결과를 불러오세요.')
    def restore_settings(self):
        settings=self.w.project.data.get('slope_analysis',{})
        if settings:
            self.ratio.setValue(settings.get('ratio_n',2));self.distance.setValue(settings.get('distance',20));self.height.setValue(settings.get('height',10))
            index=self.direction.findData(settings.get('direction_mode',settings.get('direction','rows')))
            if index<0:index=self.direction.findData(settings.get('direction','rows'))
            self.direction.setCurrentIndex(max(0,index))
    def update_epochs(self):
        from ..analysis.slope_model import slope_epochs
        if self.data is None:return
        current=self.reference.currentText()
        self.reference.clear()
        self.reference.addItems(slope_epochs(self.data.dates,self.periods.config()))
        index=self.reference.findText(current)
        if index>=0:self.reference.setCurrentIndex(index)

    def capture(self):
        if self.data is None or self._restoring or self._preserve_saved:return self.saved_settings
        settings=dict(temporal=self.periods.config(),ratio_n=self.ratio.value(),distance=self.distance.value(),height=self.height.value(),
            direction=self.resolved_direction(),direction_mode=self.direction.currentData(),mode=self.mode,cells=[list(p) for p in self.cells],bounds=self.bounds,
            groups=self.groups,source=str(self.data.info.path) if self.data and self.data.info else 'E/U' if self.data else None,
            method=self.method.currentIndex(),reference_index=self.reference.currentIndex(),assume_vertical=self.assume.isChecked(),
            incidence_mode=self.incidence_mode.currentIndex(),incidence=self.incidence.value(),epoch=self.slider.value(),
            result_ready=self.geometry is not None,motion_scale=self.motion.value())
        if self.geometry is not None and self._model_args:
            args=self._model_args
            settings.update(temporal=args.get('temporal',self.periods.config()),ratio_n=1/args['ratio'],mode=args['mode'],cells=[list(p) for p in args['cells']],bounds=list(args['bounds']),
                direction=args['direction'],direction_mode=args.get('direction_mode',args['direction']),reference_index=args['reference_index'],method=int(args['distance'] is not None),
                groups=self._last_good_groups,assume_vertical=args['assume_vertical'],incidence_mode=args['incidence_mode'],
                incidence=args['manual_incidence'] if args['manual_incidence'] is not None else 0)
            if args['distance'] is not None:settings.update(distance=args['distance'],height=args['height'])
        if self.data.info:
            settings['source_stat']=self.data.source_stat
            if self.data.incidence_origin:settings['incidence_origin']=self.data.incidence_origin
            if self.data.info.view_mask is not None:
                from satellite_studio_v4.core.view_masks import export_mask_snapshot
                snapshot=export_mask_snapshot(self.data.info,self.w.project.root/'slope_analysis_masks')
                settings.update(mask_snapshot=self.w.project.location(snapshot),mask_label=self.data.info.mask_label,
                    mask_mode=self.data.info.mask_mode,mask_threshold=self.data.info.mask_threshold)
        elif self.data.multi is not None:settings['multi_identity']=self.data.source_stat
        if self.view is not None and hasattr(self.view,'display_settings'):settings['display3d']=self.view.display_settings()
        self.w.project.data['slope_analysis']=settings;return settings
    def save_state(self):
        self.capture();self.w.project.save()
    def set_selection_mode(self,mode):
        self.select_mode=mode
        self.selector_buttons[mode].setChecked(True)
        if mode in ('pair','range'):
            if mode!=self.mode:self.clear_selection()
            self.mode=mode
        self.map.caption.setText('시작 클릭 → 가로/세로 상단 끝 클릭 → 범위 끝 클릭 · 휠 확대/축소 · Esc 취소' if mode=='range' else '클릭 두 점 선택 · 드래그 이동 · 휠 확대/축소' if mode=='pair' else '드래그 이동 · 휠 확대/축소')
        self.update_controls()
    def update_controls(self,*_):
        pair=self.mode=='pair'
        if not pair:self.method.setCurrentIndex(0)
        self.method.setEnabled(pair);manual=pair and self.method.currentIndex()==1
        self.ratio.setEnabled(not manual);self.distance.setEnabled(manual);self.height.setEnabled(manual);self.direction.setEnabled(not pair)
        self.direction_preview.setVisible(not pair)
        los=bool(self.data and self.data.component=='los')
        for widget in (self.assume,self.incidence_mode,self.incidence,self.assumption_note):widget.setVisible(los)
        for field in (self.incidence_mode,self.incidence):self.setup_fields.labelForField(field).setVisible(los)
        for field in (self.distance,self.height):field.setVisible(pair and manual);self.setup_fields.labelForField(field).setVisible(pair and manual)
        self.incidence.setEnabled(self.incidence_mode.currentIndex()==1)
        self.run.setEnabled(self.data is not None and not self.loading)
        for widget in (*self.selector_buttons.values(),self.reference,self.assume):widget.setEnabled(not self.loading)
        if self.loading:
            for widget in (self.method,self.ratio,self.distance,self.height,self.direction,self.incidence_mode,self.incidence):widget.setEnabled(False)
        else:self.incidence_mode.setEnabled(True)
    def _replace_allowed(self):
        if self.geometry is None:return True
        return QMessageBox.question(self,'사면 분석 바꾸기','현재 사면 결과와 편집 구역을 버리고 새 자료를 불러오겠습니까?',QMessageBox.Yes|QMessageBox.No,QMessageBox.No)==QMessageBox.Yes
    def choose_file(self):
        path,_=open_data_file(self,'누적 변위 시계열 선택','','HDF5 (*.h5 *.he5 *.hdf5)')
        if path:self.load_file(path)
    def load_file(self,path):
        if self.loading or not self._replace_allowed():return
        self._prepare(lambda:prepare_input(path=path))
    def load_current(self):
        if self.loading or not self._replace_allowed():return
        result=getattr(getattr(self.w,'v3_multi',None),'result',None)
        key=getattr(getattr(self.w,'v3_results',None),'key','current')
        if result is not None and key in ('up','east'):
            self._prepare(lambda:prepare_input(multi=result));return
        info=getattr(self.w.viewer,'info',None)
        if info is None:self.status.setText('결과 보기에서 누적 변위 결과를 먼저 여세요.');return
        self._prepare(lambda:prepare_input(view_info=info))
    def _prepare(self,work,restore_state=None):
        self._restoring=restore_state is not None
        self._preserve_saved=restore_state is not None
        self.generation+=1;token=self.generation;self.loading=True;self.status.setText('지도와 원본 시계열 정보를 읽는 중…');self.update_controls()
        def done(data):
            if self.closed or token!=self.generation:return
            self.loading=False;self.data=data;self.geometry=None;self.source=None;self.groups=[];self.next_group=1;self.clear_selection()
            self.map.show_data(data.preview,'원본 격자 선택 · '+data.component,'m')
            self.periods.bind(data.dates)
            if restore_state:self.periods.restore(restore_state.get('temporal'))
            self.source_label.setText(('E/U 결합 · 남북 이동 0 가정' if data.component=='east_up' else '수직 변위' if data.component=='up' else '단일 LOS' if data.component=='los' else '동서 변위')+f' · {data.shape[0]} × {data.shape[1]} 격자 · {len(data.dates)} 시점')
            self.assume.setChecked(False);self.status.setText('분석할 두 점 또는 범위를 선택하세요.');self.stack.setCurrentWidget(self.setup);self.update_controls()
            if restore_state:
                saved=restore_state
                if data.info and saved.get('source_stat'):
                    stat=Path(data.info.path).stat()
                    if [stat.st_size,stat.st_mtime_ns]!=saved['source_stat']:
                        self._restoring=False;self.status.setText('원본 파일이 변경되어 이전 사면 편집을 자동 복원하지 않았습니다. 범위를 다시 선택하세요.');return
                if data.multi is not None and saved.get('multi_identity')!=data.source_stat:
                    self._restoring=False;self.status.setText('저장된 사면의 E/U 실행과 현재 실행이 다릅니다. 원래 E/U 결과를 열거나 범위를 새로 선택하세요.');return
                if saved.get('incidence_mode',0)==0 and saved.get('incidence_origin')!=data.incidence_origin:
                    self._restoring=False;self.status.setText('입사각 자료가 변경되어 이전 사면 편집을 자동 복원하지 않았습니다. 입사각을 확인하고 다시 실행하세요.');return
                self.set_selection_mode(saved.get('mode','pair'));self.selector_buttons[self.mode].setChecked(True)
                self.cells=[tuple(p) for p in saved.get('cells',[])];self.bounds=saved.get('bounds')
                index=self.direction.findData(saved.get('direction_mode',saved.get('direction','rows')))
                if index<0:index=self.direction.findData(saved.get('direction','rows'))
                self.direction.setCurrentIndex(max(0,index))
                self.method.setCurrentIndex(saved.get('method',0));self.reference.setCurrentIndex(min(saved.get('reference_index',0),self.reference.count()-1))
                self.assume.setChecked(saved.get('assume_vertical',False));self.incidence_mode.setCurrentIndex(saved.get('incidence_mode',0));self.incidence.setValue(saved.get('incidence',0))
                self.motion.setValue(saved.get('motion_scale',1));self.draw_selection()
                if saved.get('result_ready'):self.execute(restore_state=saved)
                else:self._restoring=False;self._preserve_saved=False
        self._defer_worker(token, work, done)

    def _defer_worker(self, token, work, done):
        # Defer worker creation until the selection/show event has unwound.
        # Suppress obsolete completions after closing or replacing the request.
        def begin_read():
            if self.closed or token != self.generation:
                return
            try:
                background(work,done,lambda error:self.failed(error,token))
            except Exception as error:
                self.failed(error,token)
        QTimer.singleShot(0, self, begin_read)

    def failed(self,error,token=None):
        if self.closed or token is not None and token!=self.generation:return
        self.loading=False;self._restoring=False;self.status.setText(str(error));self.result_note.setText(str(error));self.update_controls()
    def clear_selection(self):
        self.cells=[];self.bounds=None;self.range_upper=None
        if hasattr(self,'selector'):self.selector.reset()
        self.selection_text.setText('선택 없음');self.draw_selection()
    def pick_cell(self,row,col):
        if self.data is None or self.select_mode!='pair':return
        if not (0<=row<self.data.shape[0] and 0<=col<self.data.shape[1]):return
        if len(self.cells)==2:self.cells=[]
        if (row,col) not in self.cells:self.cells.append((row,col))
        self.selection_text.setText(' → '.join(f'{name}: [{r}, {c}]' for name,(r,c) in zip(('A','B'),self.cells)));self.draw_selection()
    def select_bounds(self,start,stop,preview=False):
        h,w=self.data.shape;r0=max(0,min(start[0],stop[0]));r1=min(h,max(start[0],stop[0])+1)
        c0=max(0,min(start[1],stop[1]));c1=min(w,max(start[1],stop[1])+1)
        if r0>=r1 or c0>=c1:return
        self.bounds=(r0,r1,c0,c1);self.selection_text.setText(f'행 {r0}–{r1-1}, 열 {c0}–{c1-1} · {(r1-r0)*(c1-c0):,} 격자');self.draw_selection()
    def preview_upper(self,start,stop):
        self.bounds=None;self.range_upper,self.upper_axis=straight_upper_line(start,stop,self.data.shape)
        self.selection_text.setText('가로 또는 세로로 상단 선을 늘린 뒤 끝 격자를 다시 클릭하세요.\n마우스 버튼을 놓아도 상단 선은 계속 선택 중입니다.');self.draw_selection()
    def preview_from_upper(self,point,final=False):
        choice=range_from_upper_line(self.range_upper,self.upper_axis,point,self.data.shape)
        if choice is None:
            self.bounds=None;self.draw_selection()
            self.selection_text.setText('상단 선과 다른 행/열을 클릭하여 사면 길이를 정하세요.')
            return False
        bounds,direction=choice
        self.direction.blockSignals(True);self.direction.setCurrentIndex(self.direction.findData(direction));self.direction.blockSignals(False)
        self.select_bounds((bounds[0],bounds[2]),(bounds[1]-1,bounds[3]-1),preview=not final)
        if not final:self.selection_text.setText(self.selection_text.text()+'\n범위를 넓힌 끝부분이 주황 하단입니다. 클릭하면 확정됩니다.')
        else:
            self.selection_text.setText(self.selection_text.text()+'\n선택 완료 · 빨간 상단 → 주황 하단')
            self.status.setText('선택 완료 · 사면비와 방향을 확인한 뒤 기울기 분석을 실행하세요.')
        return True
    def resolved_direction(self):
        return resolve_range_direction(self.data,self.bounds,self.direction.currentData())
    def direction_changed(self,*_):
        self.draw_selection()
    def draw_selection(self):
        from shiboken6 import isValid
        canvas=self.map.canvas
        for item in self._overlays:
            if isValid(item) and item.scene() is canvas.scene():canvas.scene().removeItem(item)
        self._overlays=[];self._direction_edges={}
        if self.data is None or self.bounds is None:
            self.direction_preview.setText('① 시작 클릭 → ② 상단 끝 클릭 → ③ 범위 끝 클릭\n가로·세로 선택 · 빨강: 상단 · 주황: 하단')
        if self.data is None:return
        points=[]
        if self.mode=='pair':
            for i,(r,c) in enumerate(self.cells):
                p=canvas.source_point(r,c);points.append(p)
                item=canvas.scene().addEllipse(-6,-6,12,12,QPen(QColor('#ffb347'),2),QColor('#ffb347'))
                item.setFlag(item.GraphicsItemFlag.ItemIgnoresTransformations,True);item.setPos(p);item.setZValue(30);self._overlays.append(item)
            if len(points)==2:
                item=canvas.scene().addLine(points[0].x(),points[0].y(),points[1].x(),points[1].y(),QPen(QColor('#ffb347'),0));item.setZValue(30);self._overlays.append(item)
        elif self.bounds is not None:
            r0,r1,c0,c1=self.bounds;tr=self.data.transform
            for c,r in ((c0,r0),(c1,r0),(c1,r1),(c0,r1)):
                x,y=tr*(c,r);mx,my=canvas.to_merc.transform(x,y);points.append(QPointF(mx,-my))
            item=canvas.scene().addPolygon(QPolygonF(points),QPen(QColor('#ffb347'),0),QColor(255,150,40,45));item.setZValue(30);self._overlays.append(item)
            direction=self.resolved_direction()
            orientation='사면 길이: 세로 · 폭: 가로' if direction.startswith('rows') else '사면 길이: 가로 · 폭: 세로'
            self.direction_preview.setText(('자동 · ' if self.direction.currentData()=='auto' else '')+DIRECTION_LABELS[direction]+'\n빨강: 상단(높음) · 주황: 하단(낮음)\n'+orientation+'\n입력 형상의 방향이며, 실제 지형의 높은 쪽을 추정한 것은 아닙니다.')
            high,low=direction_edge_cells(self.bounds,direction)
            self._direction_edges={'high':high,'low':low}
            for cells,color in ((high,QColor('#ff3b30')),(low,QColor('#ff9f0a'))):
                edge=[]
                for row,col in cells:
                    x,y=tr*(col+.5,row+.5);mx,my=canvas.to_merc.transform(x,y);point=QPointF(mx,-my);edge.append(point)
                    dot=canvas.scene().addEllipse(-4,-4,8,8,QPen(Qt.NoPen),color)
                    dot.setFlag(dot.GraphicsItemFlag.ItemIgnoresTransformations,True);dot.setPos(point);dot.setZValue(36);self._overlays.append(dot)
                edge_pen=QPen(color,3);edge_pen.setCosmetic(True)
                for a,b in zip(edge,edge[1:]):
                    line=canvas.scene().addLine(a.x(),a.y(),b.x(),b.y(),edge_pen);line.setZValue(35);self._overlays.append(line)
            ends=[]
            for row,col in direction_endpoints(self.bounds,direction):
                x,y=tr*(col+.5,row+.5);mx,my=canvas.to_merc.transform(x,y);ends.append(QPointF(mx,-my))
            a,b=ends;line=canvas.scene().addLine(a.x(),a.y(),b.x(),b.y(),QPen(QColor('#ffeb7a'),2))
            pen=line.pen();pen.setCosmetic(True);line.setPen(pen);line.setZValue(32);self._overlays.append(line)
            if (a-b).manhattanLength()>1e-9:
                arrow=canvas.scene().addPolygon(QPolygonF([QPointF(0,0),QPointF(-13,-5),QPointF(-13,5)]),QPen(Qt.NoPen),QColor('#ffeb7a'))
                arrow.setFlag(arrow.GraphicsItemFlag.ItemIgnoresTransformations,True);arrow.setPos(b)
                arrow.setRotation(float(np.degrees(np.arctan2(b.y()-a.y(),b.x()-a.x()))));arrow.setZValue(33);self._overlays.append(arrow)
            for name,p,color in zip(('A 상단 · 높음','B 하단 · 낮음'),ends,('#ff3b30','#ff9f0a')):
                label=canvas.scene().addSimpleText(name);label.setBrush(QColor(color))
                label.setFlag(label.GraphicsItemFlag.ItemIgnoresTransformations,True);label.setPos(p);label.setZValue(34);self._overlays.append(label)
        elif self.mode=='range' and getattr(self,'range_upper',None):
            (ra,ca),(rb,cb)=self.range_upper
            cells=[(ra,c) for c in range(min(ca,cb),max(ca,cb)+1)] if self.upper_axis=='cols' else [(r,ca) for r in range(min(ra,rb),max(ra,rb)+1)]
            self._direction_edges={'high':cells,'low':[]};points=[];color=QColor('#ff3b30');pen=QPen(color,3);pen.setCosmetic(True)
            for row,col in cells:
                point=canvas.source_point(row,col);points.append(point)
                dot=canvas.scene().addEllipse(-4,-4,8,8,QPen(Qt.NoPen),color)
                dot.setFlag(dot.GraphicsItemFlag.ItemIgnoresTransformations,True);dot.setPos(point);dot.setZValue(36);self._overlays.append(dot)
            for a,b in zip(points,points[1:]):
                line=canvas.scene().addLine(a.x(),a.y(),b.x(),b.y(),pen);line.setZValue(35);self._overlays.append(line)
    def execute(self,checked=False,restore_state=None):
        if self.loading or self.data is None:return
        if restore_state is None:self._restoring=False
        if self.mode=='pair' and len(self.cells)!=2:self.status.setText('서로 다른 격자 두 개를 선택하세요.');return
        if self.mode=='range' and self.bounds is None:self.status.setText('시작점과 상단 선 끝을 차례로 클릭한 뒤, 직각 방향으로 범위를 넓혀 하단 끝을 클릭하세요.');return
        if self.mode=='range' and self.selector.phase in ('drawing','width'):
            self.status.setText('상단 선을 놓은 뒤, 직각 방향으로 이동하여 한 번 더 클릭해 범위를 확정하세요.');return
        if self.data.component=='los' and not self.assume.isChecked():self.status.setText('LOS를 사용하려면 수평 이동 0의 수직 추정 가정을 직접 선택하세요.');return
        if self.mode=='pair':
            rows,cols=zip(*self.cells);bounds=(min(rows),max(rows)+1,min(cols),max(cols)+1)
        else:bounds=self.bounds
        epochs=[self.reference.itemText(i) for i in range(self.reference.count())]
        if not epochs:self.status.setText('선택 기간에 완전한 집계 구간이 없습니다.');return
        args=dict(temporal=self.periods.config(),mode=self.mode,bounds=bounds,cells=tuple(self.cells),ratio=1/self.ratio.value(),
            distance=self.distance.value() if self.method.currentIndex()==1 else None,
            height=self.height.value() if self.method.currentIndex()==1 else None,
            direction=self.resolved_direction(),direction_mode=self.direction.currentData(),reference_index=self.reference.currentIndex())
        assume=self.assume.isChecked();inc=self.incidence.value() if self.incidence_mode.currentIndex()==1 else None
        args.update(assume_vertical=assume,incidence_mode=self.incidence_mode.currentIndex(),manual_incidence=inc)
        if self.data.component=='los' and inc is not None and inc<=0:self.status.setText('입사각을 직접 입력하세요(0°보다 크고 89° 미만).');return
        groups=json.loads(json.dumps(restore_state.get('groups',[]))) if restore_state else []
        self.loading=True;self.status.setText('선택한 격자의 시계열과 사면 형상을 준비하는 중…');self.update_controls()
        self.generation+=1;token=self.generation;data=self.data
        def work():
            source=load_selection(data,bounds,assume_vertical=assume,manual_incidence=inc)
            from ..analysis.slope_model import sample_slope
            source=sample_slope(source,args['temporal'],epochs)
            return source,self.build(source,args,groups)
        def done(result):
            if self.closed or token!=self.generation:return
            self.source,self.geometry=result;self._model_args=args;self.groups=groups;self._last_good_groups=json.loads(json.dumps(groups));self.next_group=max([int(g['id']) for g in groups]+[0])+1;self.selected=set();self.loading=False;self._restoring=False;self._preserve_saved=False
            self.install_geometry(reset=True);self.rebuild_cards();self.update_controls()
            if restore_state and restore_state.get('display3d') and hasattr(self.view,'restore_display'):self.view.restore_display(restore_state['display3d'])
            if restore_state:self.slider.setValue(min(restore_state.get('epoch',0),self.slider.maximum()))
            self.save_state()
        self._defer_worker(token, work, done)
    @staticmethod
    def build(source,args,groups):
        from satellite_studio_v4.analysis.slope_model import build_pair,build_range
        r0,r1,c0,c1=args['bounds']
        if args['mode']=='pair':
            cells=tuple((r-r0,c-c0) for r,c in args['cells'])
            return build_pair(source,cells=cells,ratio=args['ratio'],distance=args['distance'],height=args['height'],reference_index=args['reference_index'])
        return build_range(source,bounds=(0,r1-r0,0,c1-c0),direction=args['direction'],ratio=args['ratio'],reference_index=args['reference_index'],groups=groups)
    def install_geometry(self,reset=False):
        from .slope_view import PairView,SlopeView3D
        wanted=PairView if self._model_args['mode']=='pair' else SlopeView3D
        if self.view is None or not isinstance(self.view,wanted):
            # Keep the two native views alive while switching modes. Finalizing
            # a VTK Win32 window here lets queued Qt paints reopen a detached
            # OpenGL window (white popup, then native access violation).
            if self.view:self.view.hide()
            created=wanted not in self._result_views
            if created:
                self._result_views[wanted]=wanted(self.view_host)
                self.view_layout.addWidget(self._result_views[wanted])
            self.view=self._result_views[wanted]
            if created and isinstance(self.view,SlopeView3D):
                view=self.view
                view.strip_picked.connect(lambda strip,add,v=view:self.strip_selected(strip,add) if self.view is v and not self.closed else None)
                view.mode_changed.connect(lambda mode,v=view:self.navigation_mode_changed(mode) if self.view is v and not self.closed else None)
                self.camera_controls=self.view.sidebar.takeWidget();self.view.sidebar.hide()
                self.drawer_layout.insertWidget(0,self.camera_controls);self.camera_controls.show()
                view.motion_gain.valueChanged.connect(lambda value,v=view:self.motion.setValue(value) if self.view is v and not self.closed else None)
                self.motion.valueChanged.connect(lambda value,v=view:v.motion_gain.setValue(value) if self.view is v and not self.closed else None)
            self.view.show()
        if self.camera_controls is not None:self.camera_controls.setVisible(wanted is SlopeView3D)
        if isinstance(self.view,SlopeView3D):
            self.view.motion_gain.setValue(self.motion.value())
            self.view.set_geometry(self.geometry,reset=reset);self.view.selection_mode=self.edit_mode.isChecked();self.view.set_selected(self.selected)
        else:self.view.set_geometry(self.geometry)
        self.edit_mode.setEnabled(wanted is SlopeView3D);self.add_group.setEnabled(wanted is SlopeView3D)
        for widget in (self.motion,self.motion_label,self.motion_note):widget.setVisible(wanted is PairView)
        self.slider.setRange(0,len(self.geometry.dates)-1);self.slider.setValue(min(self.slider.value(),len(self.geometry.dates)-1))
        self.result_title.setText('두 점 사면 · 2D' if wanted is PairView else f'연속 사면 · 3D · {self.geometry.strip_count}개 띠')
        if wanted is SlopeView3D:
            widths=self.geometry.metadata.get('native_strip_width_m',[])
            if widths:self.result_title.setText(self.result_title.text()+f' · 원본 띠 폭 {min(widths):.2f}–{max(widths):.2f} m')
        self.result_note.setText('초기 사면은 입력 형상입니다. '+('LOS / cos(입사각) · 수평 이동 0 가정' if self.data.component=='los' else 'E/U 변위 · 남북 이동 0 가정' if self.data.component=='east_up' else '수직 변위 · 수평 이동 0 가정')+' · 결측 관측은 연결하지 않습니다.'+(' 2D는 초기 사면 방향의 단면 투영이며, 횡방향 이동은 수치로 표시합니다.' if wanted is PairView else ''))
        self.stack.setCurrentWidget(self.result);self.request_date(self.slider.value())
    def show_setup(self):self.play.setChecked(False);self.stack.setCurrentWidget(self.setup)
    def toggle_drawer(self,visible):self.drawer.setVisible(visible);self.drawer_toggle.setText('도구 닫기' if visible else '도구 열기')
    def selection_mode_changed(self,value):
        if self.view is not None and hasattr(self.view,'selection_mode'):self.view.selection_mode=value
    def navigation_mode_changed(self,mode):
        blocked=self.edit_mode.blockSignals(True);self.edit_mode.setChecked(mode=='pick');self.edit_mode.blockSignals(blocked)
    def strip_selected(self,strip,add=False):
        if not add:self.selected={strip}
        elif strip in self.selected:self.selected.remove(strip)
        else:self.selected.add(strip)
        self.selected_label.setText('선택한 사면 띠: '+(', '.join(str(i+1) for i in sorted(self.selected)) or '없음'))
        if self.view is not None and hasattr(self.view,'set_selected'):self.view.set_selected(self.selected)
    def create_group(self):
        if self.loading:return
        if not self.selected:self.result_note.setText('사면 부분 선택 모드에서 띠를 클릭하세요. Shift+클릭으로 여러 띠를 묶습니다.');return
        claimed=set(i for group in self.groups for i in group['strips'])
        if claimed & self.selected:
            answer=QMessageBox.question(self,'구역 다시 지정','이미 편집 구역에 속한 띠가 있습니다. 선택한 띠를 새 구역으로 옮기겠습니까?',QMessageBox.Yes|QMessageBox.No,QMessageBox.No)
            if answer!=QMessageBox.Yes:return
            for group in self.groups:group['strips']=[i for i in group['strips'] if i not in self.selected]
            self.groups=[group for group in self.groups if group['strips']]
        group=dict(id=self.next_group,name=f'사면부분 {self.next_group}',strips=sorted(self.selected),ratio=self._model_args['ratio'])
        self.next_group+=1;self.groups.append(group);self.rebuild_cards();self.recalculate()
    def rebuild_cards(self):
        while self.cards_layout.count():
            item=self.cards_layout.takeAt(0)
            if item.widget():item.widget().deleteLater()
        for group in self.groups:
            card=QFrame();card.setFrameShape(QFrame.StyledPanel);form=QFormLayout(card)
            title=QPushButton(group['name']+' · '+', '.join(str(i+1) for i in group['strips']))
            title.clicked.connect(lambda checked=False,g=group:self.select_group(g));form.addRow(title)
            method=QComboBox();method.addItems(['사면비','수평거리 · 고도차']);method.setCurrentIndex(1 if 'distance' in group else 0);form.addRow('입력',method)
            ratio=number(1/group.get('ratio',self._model_args['ratio']),.001,100000)
            distance=number(group.get('distance',20),.001);height=number(group.get('height',10),0)
            form.addRow('사면비 1 : n',ratio);form.addRow('수평거리 (m)',distance);form.addRow('고도차 (m)',height)
            def enable(index,r=ratio,d=distance,h=height):r.setEnabled(index==0);d.setEnabled(index==1);h.setEnabled(index==1)
            method.currentIndexChanged.connect(enable);enable(method.currentIndex())
            row=QHBoxLayout();apply=QPushButton('적용');remove=QPushButton('구역 삭제');row.addWidget(apply);row.addWidget(remove);form.addRow(row)
            apply.clicked.connect(lambda checked=False,g=group,m=method,r=ratio,d=distance,h=height:self.apply_group(g,m.currentIndex(),r.value(),d.value(),h.value()))
            remove.clicked.connect(lambda checked=False,g=group:self.remove_group(g));self.cards_layout.addWidget(card)
    def select_group(self,group):
        self.selected=set(group['strips']);self.selected_label.setText(group['name']+' 선택');self.view.set_selected(self.selected)
    def apply_group(self,group,method,ratio,distance,height):
        if self.loading:return
        if method:group.pop('ratio',None);group.update(distance=distance,height=height)
        else:group.pop('distance',None);group.pop('height',None);group['ratio']=1/ratio
        self.recalculate()
    def remove_group(self,group):
        if self.loading:return
        self.groups.remove(group);self.rebuild_cards();self.recalculate()
    def recalculate(self):
        if self.loading:return
        self.loading=True;self.generation+=1;token=self.generation;groups=json.loads(json.dumps(self.groups));source=self.source;args=self._model_args
        self.result_note.setText('구역별 초기 형상을 다시 구성하는 중…')
        def done(geometry):
            if self.closed or token!=self.generation:return
            self.loading=False;self.geometry=geometry;self._last_good_groups=json.loads(json.dumps(groups));self.install_geometry(reset=False);self.rebuild_cards();self.save_state()
        def failed(error):
            self.groups=json.loads(json.dumps(self._last_good_groups));self.rebuild_cards();self.failed(error,token)
        background(lambda:self.build(source,args,groups),done,failed)
    def request_date(self,index):
        self._requested_date=index
        if not self._date_pending:self._date_pending=True;QTimer.singleShot(16,self.render_date)
    def render_date(self):
        self._date_pending=False
        if self.closed or self.geometry is None or self.view is None:return
        index=max(0,min(self._requested_date,len(self.geometry.dates)-1));self.view.set_date(index,self.motion.value())
        self.date_label.setText(self.geometry.dates[index])
        metrics=self.geometry.metrics(index)
        self.metrics_label.setText(self.metric_text(metrics))
    @staticmethod
    def metric_text(metrics):
        if isinstance(metrics,dict):
            records=metrics.get('per_strip',[])
            good=[record for record in records if record.get('valid')]
            if len(records)==1 and good:
                r=good[0];return f"수평거리 {r['horizontal_distance_m']:.3f} m · 고도차 {r['height_difference_m']:.3f} m · 실제 연결선 경사각 {r['angle_deg']:.4f}° · 변화 {r['angle_change_deg']:+.4f}° · 횡이동 A {r['displacement_a_m'][1]:+.4f} / B {r['displacement_b_m'][1]:+.4f} m"
            if records:
                return f"유효 사면 {len(good)} / {len(records)} · "+('경사각 '+f"{min(r['angle_deg'] for r in good):.3f}° ~ {max(r['angle_deg'] for r in good):.3f}°" if good else '선택 날짜의 관측 없음')
            parts=[]
            for key,value in metrics.items():
                if np.isscalar(value) and not isinstance(value,(str,bytes)):parts.append(f'{key}: {float(value):.4g}')
            return ' · '.join(parts) or '구역별 실제 경사 수치는 CSV로 저장할 수 있습니다.'
        return str(metrics)
    def advance(self):
        if self.slider.value()>=self.slider.maximum():self.play.setChecked(False)
        else:self.slider.setValue(self.slider.value()+1)
    def export(self):
        if self.geometry is None:return
        path,_=save_data_file(self,'사면 분석 저장','','JSON (*.json)')
        if not path:return
        path=Path(path).with_suffix('.json');settings=self.capture()
        records=[dict(date=date,metrics=self.geometry.metrics(i)) for i,date in enumerate(self.geometry.dates)]
        def plain(value):
            if isinstance(value,np.ndarray):return value.tolist()
            if isinstance(value,np.generic):return value.item()
            raise TypeError(type(value).__name__)
        path.write_text(json.dumps(dict(settings=settings,source=self.source.provenance,observations=records),ensure_ascii=False,indent=2,default=plain),encoding='utf8')
        fields=['date','strip','valid','initial_distance_m','initial_height_m','initial_angle_deg','horizontal_distance_m','height_difference_m','angle_deg','angle_change_deg','length_m','ratio_h_over_v','grade_percent']
        with path.with_suffix('.csv').open('w',newline='',encoding='utf-8-sig') as f:
            writer=csv.DictWriter(f,fieldnames=fields,extrasaction='ignore');writer.writeheader()
            for record in records:
                for strip in record['metrics'].get('per_strip',[]):writer.writerow(dict(date=record['date'],**strip))
        self.result_note.setText('저장 완료: '+str(path))
    def save_image(self):
        if self.geometry is None:return
        path,_=save_data_file(self,'사면 그림 저장','','PNG (*.png)')
        if path:self.result_image().save(str(Path(path).with_suffix('.png')))
    def result_image(self):
        """Capture Qt controls plus the native VTK child, which QWidget.grab omits."""
        pixmap=self.result.grab()
        if self.view is not None and hasattr(self.view,'snapshot_image'):
            image=self.view.snapshot_image();position=self.view.vtk.mapTo(self.result,QPoint(0,0))
            painter=QPainter(pixmap);painter.drawImage(QRect(position,self.view.vtk.size()),image);painter.end()
        return pixmap
    def shutdown(self):
        if not self.closed:self.capture()
        self.closed=True;self.generation+=1;self.timer.stop();self.play.setChecked(False)
        for view in self._result_views.values():view.shutdown()
