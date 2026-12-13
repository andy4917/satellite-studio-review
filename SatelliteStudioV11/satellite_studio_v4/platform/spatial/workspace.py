"""Spatial workbench, using the host's existing appearance and project lifecycle."""
from __future__ import annotations
import json
import threading
from pathlib import Path
import numpy as np
from PySide6.QtCore import Qt,QUrl,QTimer,QPoint,Signal,QEvent
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QWidget,QVBoxLayout,QHBoxLayout,QFormLayout,QLineEdit,QComboBox,QPushButton,
    QLabel,QSplitter,QTabWidget,QPlainTextEdit,QTextBrowser,QFileDialog,QTableWidget,QTableWidgetItem,QHeaderView,QProgressBar,QSizePolicy,QToolTip)
from matplotlib.figure import Figure
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg,NavigationToolbar2QT
from satellite_studio_v4.core.jobs import background
from satellite_studio_v4.core.form_scroll import FormCheckBox, FormScrollArea
from ..presentation import register_surface,theme_canvas,theme_tool_icons,spatial_method_title,spatial_parameter_hint
from .data import inspect,load_layer
from .core import moran,correlogram,period_velocity,summary
from .catalog import FEATURES,BY_ID
from .storage import write_run,register_run,open_run,json_value


class SettingsPage(FormScrollArea):
    def __init__(self, content):
        super().__init__()
        self.setFrameShape(FormScrollArea.Shape.NoFrame)
        self.setWidget(content)

    def reflow(self):
        super().reflow()
        # An editable field may have a zero minimum width. Give it a full row
        # before the label consumes most of a narrow Moran settings panel.
        policy = QFormLayout.WrapAllRows if self.viewport().width() < 310 else QFormLayout.WrapLongRows
        for form in self.widget().findChildren(QFormLayout):
            form.setProperty('ownsRowWrap',True)
            if form.rowWrapPolicy() != policy:
                form.setRowWrapPolicy(policy)


class SettingsPanel(QWidget):
    def event(self, event):
        if event.type() in (QEvent.Type.Resize, QEvent.Type.LayoutRequest) and self.layout():
            # Reflow the footer buttons on resize or after a translation change.
            FormScrollArea.fit_layout(self.layout(), self.width())
        return super().event(event)


class SpatialWorkspace(QWidget):
    result_ready=Signal()
    def __init__(self,host):
        super().__init__();self.host=host;self.project=None;self.layer=None;self.checked_layer=None;self.result=None;self.running=False;self.restoring=False;self.cancel_event=threading.Event()
        self.mask_auto=True;self.probed_path=None
        self.quality_auto=True;self.follow_latest=True;self.source_run_id=None;self.pending_run=None
        layout=QVBoxLayout(self);layout.setContentsMargins(18,12,18,12)
        top=QHBoxLayout();title=QLabel('Moran 공간분석');title.setObjectName('sectionTitle');top.addWidget(title);top.addStretch()
        self.history=QComboBox();self.history.setMinimumWidth(240);top.addWidget(self.history)
        self.open_button=QPushButton('Open result');self.open_button.clicked.connect(self.restore_selected);top.addWidget(self.open_button)
        layout.addLayout(top)
        split=QSplitter(Qt.Orientation.Horizontal);self.splitter=split;split.setChildrenCollapsible(False);split.setHandleWidth(7);layout.addWidget(split,1)
        panel=SettingsPanel();panel.setObjectName('spatialControls');panel.setMinimumWidth(225);panel.setMaximumWidth(420)
        panel_layout=QVBoxLayout(panel);panel_layout.setContentsMargins(0,0,10,0);panel_layout.setSpacing(8);split.addWidget(panel)
        self.controls=QTabWidget();self.settings_tabs=self.controls;panel_layout.addWidget(self.controls,1)
        data_page=QWidget();form=self.compact_form(data_page);self.controls.addTab(SettingsPage(data_page),'1 데이터')
        self.path=QLineEdit();form.addRow('결과 파일',self.file_row(self.path,self.choose_source))
        current=QPushButton('현재 결과 연결');current.clicked.connect(self.use_current);form.addRow(current)
        self.dataset=QComboBox();form.addRow('데이터셋',self.dataset)
        self.epoch=QComboBox();form.addRow('관측 날짜',self.epoch)
        self.mask=QLineEdit();self.mask.setPlaceholderText('같은 작업의 maskTempCoh');form.addRow('유효 영역 마스크',self.file_row(self.mask,lambda:self.choose_aux(self.mask)))
        self.quality=QLineEdit();self.quality.setPlaceholderText('같은 작업의 temporalCoherence');form.addRow('품질 파일 (선택)',self.file_row(self.quality,lambda:self.choose_aux(self.quality)))
        self.threshold=QLineEdit();self.threshold.setToolTip('품질 파일은 이 기준을 입력할 때만 추가로 적용합니다. 비워두면 유효 영역 마스크만 사용합니다. 원본 파일은 바꾸지 않습니다.');self.threshold.setPlaceholderText('0~1 · 비우면 추가 필터 없음');form.addRow('추가 품질 기준',self.threshold)
        self.zero=FormCheckBox('실제 0 변위 보존');self.zero.setChecked(True);self.zero.setToolTip('Ignores a declared NoData value of zero. Other NoData values and the active mask still apply.');form.addRow(self.zero)
        self.check_button=QPushButton('① 데이터 확인');self.check_button.setObjectName('primary');self.check_button.clicked.connect(self.check_data);form.addRow(self.check_button)
        self.method=QComboBox();self.method.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon);self.method.setMinimumContentsLength(8)
        self.method.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.method.currentTextChanged.connect(self.method.setToolTip)
        for f in FEATURES:
            self.method.addItem(spatial_method_title(f),f['id']);self.method.setItemData(self.method.count()-1,f['category']+' · '+f['name'],Qt.ItemDataRole.ToolTipRole)
        self.method.setEditable(True);self.method.setInsertPolicy(QComboBox.InsertPolicy.NoInsert);self.method.completer().setFilterMode(Qt.MatchFlag.MatchContains)
        analysis_page=QWidget();analysis_layout=QVBoxLayout(analysis_page);analysis_layout.setContentsMargins(8,8,8,8);analysis_layout.setSpacing(8);self.controls.addTab(SettingsPage(analysis_page),'2 분석')
        self.method.setCurrentIndex(self.method.findData('S008'));analysis_layout.addWidget(self.method)
        from ...app.period_settings import PeriodSettings
        self.use_calendar=FormCheckBox('해석조건값')
        self.calendar=PeriodSettings('moran')
        analysis_layout.addWidget(self.use_calendar);analysis_layout.addWidget(self.calendar)
        self.use_calendar.toggled.connect(self.parameter_availability)
        self.calendar.changed.connect(self.refresh_buttons)
        self.params_widget=QWidget();self.params_form=self.compact_form(self.params_widget);self.params_form.setContentsMargins(0,0,0,0);analysis_layout.addWidget(self.params_widget)
        self.capability_text=QLabel();self.capability_text.setWordWrap(True);analysis_layout.addWidget(self.capability_text);analysis_layout.addStretch(1)
        self.fields={};self.param_cache={};self.active_method=None
        row=QHBoxLayout();self.run_button=QPushButton('연산');self.run_button.setObjectName('primary');self.run_button.clicked.connect(self.run_analysis);row.addWidget(self.run_button)
        self.cancel_button=QPushButton('Cancel');self.cancel_button.clicked.connect(self.cancel_event.set);self.cancel_button.setEnabled(False);row.addWidget(self.cancel_button)
        self.save_button=QPushButton('결과 저장');self.save_button.clicked.connect(self.save_result);row.addWidget(self.save_button);panel_layout.addLayout(row)
        self.detail=QTabWidget();split.addWidget(self.detail);split.setStretchFactor(1,1);split.setSizes([400,900])
        map_page=QWidget();ml=QVBoxLayout(map_page);display=QHBoxLayout()
        self.display=QComboBox();self.display.addItems(['Valid pixels only','All finite pixels']);display.addWidget(self.display)
        self.invalid=QComboBox();self.invalid.addItems(['Invalid: transparent','Invalid: gray']);display.addWidget(self.invalid)
        self.map_choice=QComboBox();self.map_choice.addItem('Input');display.addWidget(self.map_choice);ml.addLayout(display)
        self.pick=QComboBox();self.pick.addItems(['Navigate','Pick point 1','Pick point 2']);display.addWidget(self.pick)
        for combo in (self.display,self.invalid,self.map_choice,self.pick):
            combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon);combo.setMinimumContentsLength(4);combo.setMinimumWidth(80);combo.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Fixed);display.setStretch(display.indexOf(combo),1)
        self.figure=Figure(figsize=(8,6));self.canvas=FigureCanvasQTAgg(self.figure);theme_canvas(self.canvas)
        self.canvas.mpl_connect('button_press_event',self.pick_point)
        self.toolbar=NavigationToolbar2QT(self.canvas,self);self.toolbar.setObjectName('spatialMapToolbar');theme_tool_icons(self.toolbar);ml.addWidget(self.toolbar);ml.addWidget(self.canvas,1)
        self.count=QLabel('');self.count.setWordWrap(True);ml.addWidget(self.count);self.detail.addTab(map_page,'Map')
        self.graph=Figure(figsize=(8,6),layout='constrained');self.graph_canvas=FigureCanvasQTAgg(self.graph);theme_canvas(self.graph_canvas)
        self.graph_canvas.mpl_connect('motion_notify_event',self.graph_hover)
        self.graph_canvas.mpl_connect('figure_leave_event',lambda event:QToolTip.hideText())
        from satellite_studio_v4.input.language import active_language
        language=active_language()
        if language:language.changed.connect(self.update_graph_language)
        graph_page=QWidget();gl=QVBoxLayout(graph_page);self.graph_toolbar=NavigationToolbar2QT(self.graph_canvas,self);self.graph_toolbar.setObjectName('spatialMapToolbar');theme_tool_icons(self.graph_toolbar);gl.addWidget(self.graph_toolbar);gl.addWidget(self.graph_canvas,1);self.detail.addTab(graph_page,'Graph')
        from ..floating_plot import FloatingPlot,wheel_zoom
        self.floating_plots=[FloatingPlot(self,self.detail,map_page,'Map',self.toolbar),FloatingPlot(self,self.detail,graph_page,'Graph',self.graph_toolbar)]
        from ..plot_frame import PlotFrame
        self.map_frame=PlotFrame(self.canvas,self.toolbar);self.graph_frame=PlotFrame(self.graph_canvas,self.graph_toolbar,graph=True)
        self.pick.currentIndexChanged.connect(lambda index:self.map_frame.action.setChecked(False) if index else None)
        self.canvas.mpl_connect('scroll_event',wheel_zoom)
        from ..plot_navigation import install as install_plot_navigation
        self.graph_navigation=install_plot_navigation(self.graph_canvas,self.graph_toolbar)
        self.table=QTableWidget();self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers);self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents);self.detail.addTab(self.table,'Table')
        from ..table_navigation import TableNavigation
        self.table_navigation=TableNavigation(self.table)
        self.data_report=QPlainTextEdit();self.data_report.setReadOnly(True);self.detail.addTab(self.data_report,'검사 / 결과 안내')
        self.method_text=QTextBrowser();self.method_text.setOpenExternalLinks(True);self.detail.addTab(self.method_text,'분석 설명 / 출처')
        self.progress=QProgressBar();self.progress.hide();layout.addWidget(self.progress)
        self.status=QLabel('결과를 연결한 뒤 ① 데이터 확인 → ② 분석 선택 → 연산 순서로 진행하세요.');self.status.setWordWrap(True);layout.addWidget(self.status)
        for field in (self.path,self.mask,self.quality,self.threshold):field.textChanged.connect(self.invalidate)
        self.mask.textEdited.connect(self.manual_mask)
        self.quality.textEdited.connect(lambda *_:setattr(self,'quality_auto',False))
        self.path.textEdited.connect(lambda *_:setattr(self,'follow_latest',False))
        for field in (self.path,self.mask,self.quality):field.textChanged.connect(field.setToolTip)
        self.path.editingFinished.connect(self.probe)
        self.dataset.currentIndexChanged.connect(self.invalidate);self.epoch.currentIndexChanged.connect(self.invalidate);self.zero.toggled.connect(self.invalidate)
        self.method.currentIndexChanged.connect(self.method_changed)
        self.display.currentIndexChanged.connect(self.draw_map);self.invalid.currentIndexChanged.connect(self.draw_map);self.map_choice.currentIndexChanged.connect(self.draw_map)
        self.method_changed();register_surface(self);self.refresh_buttons()

    def file_row(self,field,fn):
        w=QWidget();row=QHBoxLayout(w);row.setContentsMargins(0,0,0,0);row.addWidget(field,1);b=QPushButton('…');b.setFixedWidth(32);b.clicked.connect(fn);row.addWidget(b);return w

    @staticmethod
    def compact_form(widget):
        form=QFormLayout(widget);form.setContentsMargins(8,8,8,8);form.setSpacing(4)
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        form.setFormAlignment(Qt.AlignmentFlag.AlignTop);return form

    def choose_source(self):
        path,_=QFileDialog.getOpenFileName(self,'Existing MintPy result',str(self.project.root if self.project else Path.home()),'HDF5 (*.h5 *.hdf5 *.he5)')
        if path:self.follow_latest=False;self.path.setText(path);self.probe()

    def choose_aux(self,field):
        path,_=QFileDialog.getOpenFileName(self,'Select analysis input',str(Path(self.path.text()).parent),'Analysis input (*.h5 *.hdf5 *.he5 *.json *.csv *.npz)')
        if path:
            if field is self.mask:self.manual_mask()
            if field is self.quality:self.quality_auto=False
            field.setText(path)

    def manual_mask(self,*args):
        self.mask_auto=False

    def use_current(self):
        info=getattr(self.host.viewer,'info',None)
        if info:
            self.connect_view(info)
        else:self.status.setText('Results Viewer에서 결과를 열거나 결과 파일을 선택하세요.')

    def connect_view(self,info,dataset=None,epoch=None):
        from satellite_studio_v4.core.view_masks import export_mask_snapshot
        snapshot=export_mask_snapshot(info)
        self.follow_latest=False;self.mask_auto=False;self.quality_auto=False;self.source_run_id=None
        self.probed_path=None;self.threshold.clear();self.quality.clear()
        self.path.setText(str(info.path));self.mask.setText(str(snapshot) if snapshot else '')
        self.probe()
        if dataset and self.dataset.findText(dataset)>=0:self.dataset.setCurrentText(dataset)
        if epoch is not None:self.epoch.setCurrentIndex(min(max(0,epoch),self.epoch.count()-1))
        self.status.setText('현재 보기 연결 · '+info.mask_label+' · ① 데이터 확인을 누르세요.')
        self.capture()

    def connect_run(self,folder,run_id):
        if self.running:
            self.pending_run=(folder,run_id);return
        from ..result_sync import spatial_inputs
        files=spatial_inputs(folder);self.follow_latest=True;self.mask_auto=True;self.quality_auto=True
        self.path.setText(str(files['path']) if files['path'] else '')
        self.mask.setText(str(files['mask']) if files['mask'] else '')
        self.quality.setText(str(files['quality']) if files['quality'] else '')
        self.threshold.clear();self.probed_path=None;self.invalidate()
        if files['path']:self.probe()
        else:self.dataset.clear();self.epoch.clear()
        self.source_run_id=run_id;self.settings_tabs.setCurrentIndex(0);self.capture()
        self.status.setText('최근 해석 결과가 연결되었습니다. ① 데이터 확인을 눌러 시작하세요.' if files['path'] else '이 작업에는 Spatial에서 읽을 결과 HDF5가 없습니다.')

    def apply_pending_run(self):
        if self.pending_run and not self.running:
            folder,run_id=self.pending_run;self.pending_run=None;self.connect_run(folder,run_id)

    def probe(self):
        if not self.path.text():return
        try:
            meta=inspect(self.path.text());old=self.dataset.currentText();self.dataset.clear()
            for d in meta['datasets']:self.dataset.addItem(d['name'])
            choice=old if old in [d['name'] for d in meta['datasets']] else 'velocity' if any(d['name']=='velocity' for d in meta['datasets']) else 'timeseries'
            self.dataset.setCurrentIndex(max(0,self.dataset.findText(choice)));self.epoch.clear();self.epoch.addItems(meta['dates']);self.epoch.setCurrentIndex(max(0,self.epoch.count()-1))
            source=Path(self.path.text()).resolve();folder=source.parent
            if self.mask_auto and source!=self.probed_path:
                candidate=folder/'maskTempCoh.h5'
                self.mask.setText(str(candidate) if candidate.is_file() else '')
            if self.quality_auto and source!=self.probed_path:
                candidate=folder/'temporalCoherence.h5';self.quality.setText(str(candidate) if candidate.is_file() else '')
                if self.probed_path and source.parent!=self.probed_path.parent:self.threshold.clear()
            if source!=self.probed_path:self.source_run_id=None
            self.probed_path=source
            self.meta=meta;self.method_changed()
        except Exception as exc:self.status.setText(str(exc))

    def invalidate(self,*args):
        if self.restoring:return
        self.layer=None;self.checked_layer=None;self.result=None;self.figure.clear();self.canvas.draw_idle();self.graph.clear();self.graph_canvas.draw_idle();self.table.clear();self.table.setRowCount(0)
        if hasattr(self,'_sync_free_map'):self._sync_free_map()
        self.count.setText('');self.status.setText('입력이 바뀌었습니다. ① 데이터 확인을 눌러주세요.');self.refresh_buttons()

    def input_options(self):
        if self.threshold.text().strip() and not self.quality.text().strip():raise ValueError('추가 품질 기준을 적용하려면 같은 작업의 품질 파일을 선택하세요. 추가 필터가 필요 없으면 기준을 비워두세요.')
        return dict(path=self.path.text(),dataset=self.dataset.currentText(),epoch=max(0,self.epoch.currentIndex()),mask_path=self.mask.text(),quality_path=self.quality.text() if self.threshold.text().strip() else '',
            threshold=float(self.threshold.text()) if self.threshold.text().strip() else None,keep_zero=self.zero.isChecked())

    def task(self,fn,done,label):
        if self.running:return
        self.running=True;self.cancel_event.clear();self.controls.setEnabled(False);self.cancel_button.setEnabled(True)
        # Cancel remains outside disabled controls via the header action.
        self.open_button.setText('Cancel');self.open_button.clicked.disconnect();self.open_button.clicked.connect(self.cancel_event.set)
        self.progress.setRange(0,0);self.progress.show();self.status.setText(label);self.refresh_buttons()
        def finish():
            self.running=False;self.controls.setEnabled(True);self.cancel_button.setEnabled(False);self.progress.hide();self.open_button.setText('Open result')
            self.open_button.clicked.disconnect();self.open_button.clicked.connect(self.restore_selected);self.refresh_buttons()
            if self.pending_run:QTimer.singleShot(0,self.apply_pending_run)
        def ok(value):
            finish()
            if self.cancel_event.is_set():self.status.setText('Cancelled.');return
            try:done(value)
            except Exception:
                import traceback
                report_failure(traceback.format_exc())
            self.refresh_buttons()
        def report_failure(message):
            import logging
            logging.getLogger(__name__).error('%s\n%s',label,message)
            if self.project:
                from datetime import datetime,timezone
                record=dict(time=datetime.now(timezone.utc).isoformat(),operation=label,method=self.method.currentData(),parameters=self.parameters(),input=self.path.text(),error=message)
                log=self.project.root/'logs'/'spatial-errors.jsonl';log.parent.mkdir(parents=True,exist_ok=True)
                with log.open('a',encoding='utf-8') as stream:stream.write(json.dumps(record,ensure_ascii=False,default=str)+'\n')
            self.status.setText('완료하지 못했습니다. 오른쪽 검사 안내를 확인하세요.');self.data_report.setPlainText(label+'\n\n'+message);self.detail.setCurrentWidget(self.data_report)
        def fail(message):
            finish();report_failure(message)
        background(fn,ok,fail)

    def check_data(self):
        try:options=self.input_options()
        except ValueError as exc:self.status.setText(str(exc));return
        self.invalidate()
        def done(layer):
            self.layer=layer;self.checked_layer=layer;self.result=None;self.data_report.setPlainText(json.dumps(layer.report,ensure_ascii=False,indent=2,default=json_value))
            self.map_choice.clear();self.map_choice.addItem('Input');self.draw_map();self.detail.setCurrentIndex(0);self.status.setText('데이터 확인 완료 · 유효 픽셀 '+str(layer.valid.sum())+'개 · 분석을 선택하세요.');self.settings_tabs.setCurrentIndex(1);self.method_changed();self.capture()
        self.task(lambda:load_layer(**options),done,'파일·격자·유효 영역을 확인하고 있습니다…')

    def method_changed(self,*args):
        if self.active_method and self.fields and getattr(self,'params_initialized',False):self.param_cache[self.active_method]=self.parameters()
        while self.params_form.rowCount():self.params_form.removeRow(0)
        self.fields={}
        from .registry import parameter_schema,capability
        method=self.method.currentData()
        if method not in BY_ID:return
        spec=BY_ID[method];self.active_method=method
        from .readiness import defaults
        values=defaults(method,self.checked_layer);values.update(self.param_cache.get(method,{}))
        for key,label,default,choices in parameter_schema(method):
            value=values.get(key,default)
            if method in ('S008','S009') and key in ('start','end') and self.checked_layer:
                dates=self.checked_layer.report.get('temporal_support',{}).get('dates',[])
                if dates:choices=[(d[:4]+'-'+d[4:6]+'-'+d[6:],d) for d in dates]
            if choices:
                field=QComboBox()
                from ..presentation import spatial_choice_title
                for title,data in choices:
                    field.addItem(spatial_choice_title(title),data)
                field.setCurrentIndex(max(0,field.findData(value)))
            else:field=QLineEdit(str(value))
            if isinstance(field,QLineEdit):field.setPlaceholderText({'roi':'비우면 전체 영역','start':'YYYYMMDD','end':'YYYYMMDD','exclude':'YYYYMMDD, …'}.get(key,''))
            field.setToolTip(spatial_parameter_hint(key,label));field.setMinimumWidth(0);field.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Fixed)
            if key in ('row','column','row2','column2'):field.setToolTip(field.toolTip()+'\n초기 지점은 유효한 픽셀에서 선택합니다. 지도 상단 Pick point로 원하는 지점을 지정하세요.')
            if key=='radii':field.setToolTip(field.toolTip()+'\n초기 거리 구간은 격자 간격의 1~6배입니다. 연구 목적에 맞게 변경하세요.')
            if key=='exclude':field.setToolTip(field.toolTip()+'\n같은 MintPy 작업의 exclude_date.txt가 있으면 초기값으로 표시합니다. 비우면 모든 관측일을 사용합니다.')
            if isinstance(field,QComboBox):field.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon);field.setMinimumContentsLength(4)
            self.fields[key]=field
            from ..presentation import spatial_parameter_label
            caption=QLabel(spatial_parameter_label(key,label));caption.setWordWrap(True);caption.setFixedWidth(128);caption.setToolTip(spatial_parameter_hint(key,label))
            if key.endswith('_path'):self.params_form.addRow(caption,self.file_row(field,lambda f=field:self.choose_aux(f)))
            else:self.params_form.addRow(caption,field)
        import html
        e=lambda value:html.escape(str(value))
        sources=''.join('<li><a href="'+e(url)+'">'+e(url)+'</a></li>' for url in spec.get('source_urls',[]))
        self.method_text.setHtml('<h2>'+e(method+' · '+spec['name'])+'</h2><h3>필요한 자료</h3><p>Z: 현재 지도 값 · T: 날짜별 변위 시계열 · W: 이웃 가중치 · AOI: 분석 영역 · F: 설명변수</p><p>'+e(spec['required_inputs'])+'</p><h3>계산식</h3><p>'+e(spec['representative_equation'])+'</p><h3>사용 조건</h3><p>'+e(spec['conditions'])+'</p><h3>출처</h3><ul>'+sources+'</ul><p>Exact variant, support, units, assumptions and result status are recorded in Data Check after each run. Version 1.0 includes Moran-related analysis only.</p>')
        for field in self.fields.values():
            (field.currentIndexChanged if isinstance(field,QComboBox) else field.textChanged).connect(self.refresh_buttons)
            (field.activated if isinstance(field,QComboBox) else field.textEdited).connect(lambda *_:setattr(self,'params_initialized',True))
        dates=(self.checked_layer.report.get('temporal_support',{}).get('dates',[]) if self.checked_layer else [])
        supported=bool(dates and self.checked_layer.report.get('dataset')=='timeseries' and method!='S056')
        self.use_calendar.setVisible(supported)
        self.use_calendar.setChecked(bool(supported and values.get('calendar')))
        if supported:
            self.calendar.bind(dates)
            if method in ('S057','S058') and not values.get('calendar'):
                self.calendar.unit.setCurrentIndex(self.calendar.unit.findData('monthly'))
                self.calendar.quantity.setCurrentIndex(self.calendar.quantity.findData('change'))
            self.calendar.restore(values.get('calendar'))
            self.calendar.layout().setRowVisible(self.calendar.period,method not in ('S057','S058'))
        self.params_initialized=self.checked_layer is not None
        self.parameter_availability()
        for key in ('kind','input_map','period_scope','angle'):
            if key in self.fields:
                f=self.fields[key]
                (f.currentIndexChanged if isinstance(f,QComboBox) else f.textChanged).connect(self.parameter_availability)
        self.refresh_buttons()

    def parameter_availability(self,*args):
        calendar=self.use_calendar.isChecked()
        self.calendar.setVisible(calendar)
        if 'kind' in self.fields:
            distance=self.fields['kind'].currentData() in ('distance','square')
            for key in ('radius','inner'):
                if key in self.fields:
                    self.fields[key].setEnabled(distance)
                    if not distance:self.fields[key].setToolTip('주변 지점 기준에서 지정 거리 이내를 선택할 때만 사용합니다.')
                    else:self.fields[key].setToolTip(spatial_parameter_hint(key,key))
                    if 'input_map' in self.fields:self.params_form.setRowVisible(self.fields[key],distance)
        if 'input_map' in self.fields:
            mode=self.fields['input_map'].currentData();period=mode!='selected'
            full=self.fields['period_scope'].currentData()=='full'
            for key in ('period_scope','start','end','exclude','min_samples'):
                f=self.fields[key]
                self.params_form.setRowVisible(f,period and (key not in ('exclude','min_samples') or mode=='period_velocity'))
                f.setEnabled(not (key in ('start','end') and full))
            if full and self.checked_layer:
                dates=self.checked_layer.report.get('temporal_support',{}).get('dates',[])
                if dates:
                    for key,d in (('start',dates[0]),('end',dates[-1])):
                        f=self.fields[key];f.blockSignals(True)
                        if isinstance(f,QComboBox):f.setCurrentIndex(f.findData(d))
                        else:f.setText(d)
                        f.blockSignals(False)
            if 'tolerance_angle' in self.fields:
                self.params_form.setRowVisible(self.fields['tolerance_angle'],bool(self.fields['angle'].text().strip()))
        if calendar or self.method.currentData() in ('S057','S058'):
            for key in ('input_map','start','end','period_scope','min_samples','exclude','temporal_maps'):
                if key in self.fields:self.params_form.setRowVisible(self.fields[key],not calendar)
        elif 'input_map' in self.fields:
            self.params_form.setRowVisible(self.fields['input_map'],True)
        self.refresh_buttons()

    def parameters(self):
        values={k:(f.currentData() if isinstance(f,QComboBox) else f.text().strip()) for k,f in self.fields.items()}
        if self.use_calendar.isChecked():values['calendar']=self.calendar.config()
        return values

    def run_analysis(self):
        if self.checked_layer is None:return
        from .registry import execute
        layer=self.checked_layer;method=self.method.currentData();params=self.parameters()
        from .readiness import check
        state,reason=check(method,layer,params)
        if state!='AVAILABLE':self.status.setText(reason);return
        # Publish map, table and graph together when the worker returns.
        def done(value):
            self.layer,self.result=value;self.render_result();self.detail.setCurrentIndex(1 if self.result['report'].get('method_id') in ('S008','S009') or 'curve_x' in self.result.get('arrays',{}) else 0);self.status.setText(('Partial · ' if self.result['report'].get('status')=='PARTIAL' else 'Completed · ')+BY_ID[method]['name']);self.capture()
            self.result_ready.emit()
        self.task(lambda:execute(method,layer,params,self.cancel_event),done,'Running '+BY_ID[method]['name']+'…')

    def render_result(self):
        self.map_choice.blockSignals(True);self.map_choice.clear();self.map_choice.addItem('분석에 사용한 값' if self.layer.report.get('moran_input_mode','selected')!='selected' else 'Input')
        for key,v in self.result.get('arrays',{}).items():
            if key.startswith('map_') and np.asarray(v).shape==self.layer.values.shape:self.map_choice.addItem(key[4:],key)
        from .figures import primary_map
        preferred=primary_map(self.result)
        if preferred:self.map_choice.setCurrentIndex(max(0,self.map_choice.findData(preferred)))
        self.map_choice.blockSignals(False);self.draw_map();self.draw_graph()
        report=self.result['report'];rows=report.get('rows') or [dict(statistic=k,value=v) for k,v in report.items() if not isinstance(v,(dict,list))]
        keys=list(dict.fromkeys(k for row in rows for k,v in row.items() if not isinstance(v,(dict,list))))
        self.table.setUpdatesEnabled(False)
        try:
            self.table.setColumnCount(len(keys));self.table.setHorizontalHeaderLabels(keys);self.table.setRowCount(len(rows))
            for r,row in enumerate(rows):
                for c,key in enumerate(keys):self.table.setItem(r,c,QTableWidgetItem(str(row.get(key,''))))
        finally:self.table.setUpdatesEnabled(True)
        summary=[report['method'],'상태: '+report.get('status','COMPLETE'),f'유효 픽셀: {int(self.layer.valid.sum()):,} · 단위: {self.layer.unit}',
            '저장: 지도·그래프 PNG(300 dpi), PDF, SVG, 표, 설정 및 원본 해시']
        for key in ('I','C','expected_I','p_two_sided','permutations','successful','failed'):
            if key in report:summary.append(f'{key}: {report[key] if report[key] is not None else "계산하지 않음"}')
        summary+=['','상세 재현 정보',json.dumps(dict(input=self.layer.report,result=report),ensure_ascii=False,indent=2,default=json_value)]
        self.data_report.setPlainText('\n'.join(summary))

    def draw_map(self,*args):
        if self.layer is None:return
        from .figures import map_figure
        key=self.map_choice.currentData()
        ax,colorbar,valid,prediction=map_figure(self.figure,self.layer,self.result,key,self.display.currentIndex()==1,self.invalid.currentIndex()==1)
        if hasattr(self,'_sync_free_map'):self._sync_free_map()
        else:
            from ..presentation import center_raster
            center_raster(self.canvas,ax,colorbar);self.canvas.draw_idle()
        self.count.setText(f'Defined {int(valid.sum()):,} · Unavailable {int(valid.size-valid.sum()):,} · '+('Model prediction · not new observations' if prediction else 'Analysis support'))

    def pick_point(self,event):
        if self.layer is None or self.pick.currentIndex()==0 or event.xdata is None or event.ydata is None or event.inaxes!=self.figure.axes[0] or self.toolbar.mode:return
        tr=self.layer.grid['transform']
        if tr:c=int(np.floor((event.xdata-tr[0])/tr[2]));r=int(np.floor((event.ydata-tr[1])/tr[3]))
        else:c=int(round(event.xdata));r=int(round(event.ydata))
        if not (0<=r<self.layer.values.shape[0] and 0<=c<self.layer.values.shape[1]):return
        suffix='2' if self.pick.currentIndex()==2 else ''
        if 'row'+suffix in self.fields:
            self.fields['row'+suffix].setText(str(r));self.fields['column'+suffix].setText(str(c));self.status.setText(f'Point {2 if suffix else 1} · row {r}, column {c}')

    def draw_graph(self):
        QToolTip.hideText()
        self.graph_navigation.finish()
        from .figures import graph
        graph(self.graph,self.layer,self.result)
        from satellite_studio_v4.input.language import active_language
        language=active_language()
        if language:self.update_graph_language(language.lang)
        self.graph_toolbar.update();self.graph_canvas.draw_idle()

    def update_graph_language(self,code):
        from satellite_studio_v4.app.spatial_ui import localize_moran_graph
        localize_moran_graph(self.graph,code)
        if self.graph.axes:self.graph_canvas.draw_idle()

    def graph_hover(self,event):
        if not self.result or self.result['report'].get('method_id')!='S009' or not self.graph.axes or event.inaxes is not self.graph.axes[0] or event.button is not None:
            QToolTip.hideText();return
        rows=self.result['report'].get('rows',[])
        points=[(r.get('radius_m'),r.get('I')) for r in rows if r.get('radius_m') is not None and r.get('I') is not None]
        if not points:QToolTip.hideText();return
        values=np.asarray(points,float);values=values[np.isfinite(values).all(axis=1)]
        if not len(values):QToolTip.hideText();return
        screen=event.inaxes.transData.transform(values);distance=np.linalg.norm(screen-[event.x,event.y],axis=1);index=int(np.argmin(distance))
        ratio=self.graph_canvas.device_pixel_ratio
        if distance[index]>10*ratio:QToolTip.hideText();return
        position=self.graph_canvas.mapToGlobal(QPoint(round(event.x/ratio),round(self.graph_canvas.height()-event.y/ratio)))
        from ..presentation import moran_hover_text
        QToolTip.showText(position,moran_hover_text(*values[index]),self.graph_canvas)

    def save_result(self):
        if not self.project or not self.result:return
        try:
            project=self.project;layer=self.layer;result=self.result;key=self.map_choice.currentData()
            def write():
                from .figures import exports
                figures=exports(layer,result,key)
                return write_run(project,layer,result,result['report'].get('parameters',{}),figures['map.png'],self.cancel_event,figures=figures)
            def done(path):register_run(project,path);self.status.setText('저장 완료 · 지도/그래프 PNG·PDF·SVG 및 재현 자료 · '+str(path.parent));self.refresh_history()
            self.task(write,done,'지도·그래프·표·재현 정보를 저장하고 있습니다…')

        except Exception as exc:self.status.setText(str(exc))

    def refresh_history(self):
        from satellite_studio_v4.app.spatial_controls import replace_choices
        entries=[]
        if self.project:
            for r in reversed(self.project.data.get('spatial',{}).get('runs',[])):
                if r['method'].split(' · ')[0] in BY_ID:entries.append((r['method']+' · '+r['id'],r['location']))
        replace_choices(self.history,entries)

    def restore_selected(self):
        if not self.project or not self.history.currentData():return
        path=self.project.resolve(self.history.currentData())
        def done(value):
            self.layer,self.result,manifest=value;self.checked_layer=None;self.render_result();self.status.setText('Saved result · '+manifest['id']+' · Data Check to start another analysis.')
            self.result_ready.emit()
        self.task(lambda:open_run(path),done,'Verifying saved result…')

    def bind_project(self,project):
        self.project=project;self.layer=None;self.checked_layer=None;self.result=None;self.refresh_history();saved=project.data.get('spatial',{}).get('selection',{})
        self.restoring=True
        try:
            for name in ('path','mask','quality'):
                location=saved.get(name);getattr(self,name).setText(str(project.resolve(location)) if location else '')
            # Legacy selections used the default mask beside the result. A
            # deliberately chosen custom mask is retained and validated.
            default=Path(self.path.text()).resolve().parent/'maskTempCoh.h5' if self.path.text() else None
            self.mask_auto=saved.get('mask_auto',not self.mask.text() or Path(self.mask.text()).resolve()==default)
            self.quality_auto=saved.get('quality_auto',not self.quality.text() or Path(self.quality.text()).resolve()==default.with_name('temporalCoherence.h5') if default else True)
            self.follow_latest=saved.get('follow_latest',True);self.pending_run=None
            self.probed_path=None
            self.probe();self.dataset.setCurrentIndex(max(0,self.dataset.findText(saved.get('dataset',''))));self.epoch.setCurrentIndex(saved.get('epoch',max(0,self.epoch.count()-1)))
            self.zero.setChecked(saved.get('keep_zero',True));self.threshold.setText(saved.get('threshold',''))
            self.source_run_id=saved.get('run_id')
            for field in self.fields.values():field.blockSignals(True)
            self.fields={};self.active_method=None;self.param_cache={}
            caches=saved.get('method_parameters',{saved.get('method','S008'):saved.get('parameters',{})})
            for mid,params in caches.items():
                if mid not in BY_ID:continue
                self.param_cache[mid]=dict(params)
                for key,value in params.items():
                    if key.endswith('_path') and isinstance(value,dict):self.param_cache[mid][key]=str(project.resolve(value))
            self.method.setCurrentIndex(max(0,self.method.findData(saved.get('method','S008'))));self.method_changed()
        finally:self.restoring=False
        if project.data.get('spatial',{}).get('last_run'):
            try:self.layer,self.result,_=open_run(project.resolve(project.data['spatial']['last_run']));self.render_result();self.status.setText('Saved result restored.')
            except Exception as exc:self.status.setText('Saved result unavailable: '+str(exc))
        self.refresh_buttons()

    def capture(self):
        if self.project and not self.restoring:
            saved={name:self.project.location(getattr(self,name).text()) if getattr(self,name).text() else None for name in ('path','mask','quality')}
            params=self.parameters()
            for key,value in list(params.items()):
                if key.endswith('_path') and value:params[key]=self.project.location(value)
            caches={mid:dict(values) for mid,values in self.param_cache.items()};caches[self.method.currentData()]=dict(params)
            for values in caches.values():
                for key,value in list(values.items()):
                    if key.endswith('_path') and value and not isinstance(value,dict):values[key]=self.project.location(value)
            saved.update(method_parameters=caches,dataset=self.dataset.currentText(),epoch=self.epoch.currentIndex(),keep_zero=self.zero.isChecked(),threshold=self.threshold.text(),method=self.method.currentData(),parameters=params,mask_auto=self.mask_auto,quality_auto=self.quality_auto,follow_latest=self.follow_latest,run_id=self.source_run_id)
            self.project.data.setdefault('spatial',{})['selection']=saved

    def refresh_buttons(self):
        if not hasattr(self,'run_button'):return
        from .readiness import check
        if self.method.currentData() not in BY_ID:return
        state,reason=check(self.method.currentData(),self.checked_layer,self.parameters())
        guide={'Run Data Check.':'먼저 ① 데이터 확인을 눌러주세요.','Review the method inputs and parameters.':'설정 확인 후 연산을 누르세요. 각 항목에 마우스를 올리면 설명이 나옵니다.','Select a dated displacement timeseries dataset.':'날짜별 변위 시계열(timeseries)을 선택하고 데이터 확인을 해주세요.'}.get(reason,reason)
        self.capability_text.setText(guide);self.capability_text.setVisible(True)
        self.run_button.setEnabled(not self.running and state=='AVAILABLE')
        self.run_button.setToolTip(reason);self.save_button.setEnabled(not self.running and self.result is not None)
        if hasattr(self,'analysis_export_button'):
            self.analysis_export_button.setEnabled(not self.running and self.result is not None)

    def busy(self):return self.running
