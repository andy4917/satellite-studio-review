from satellite_studio_v4.core.folder_picker import choose_directory
from pathlib import Path
from datetime import datetime,timezone
import json,uuid
from PySide6.QtCore import Qt,Signal,QUrl,QTimer
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QWidget,QVBoxLayout,QHBoxLayout,QFormLayout,QLabel,QPushButton,
    QListWidget,QStackedWidget,QTabWidget,QTreeWidget,QTreeWidgetItem,QLineEdit,QComboBox,
    QFileDialog,QPlainTextEdit,QCheckBox,QSplitter,QListWidgetItem,QProgressBar)
from satellite_studio_v4.core.jobs import background
from satellite_studio_v4.platform.smooth_viewer import SmoothViewer
from satellite_studio_v4.platform.spatial.workspace import SpatialWorkspace
from satellite_studio_v4.platform.presentation import register_surface,style_tables
from .products import inspect,batch_check
from .research import Research
from .viewer import Viewer
from .engine import Engine,resources
from .analysis import analyze_sme2

class Workspace(QWidget):
    run_recorded=Signal()
    def __init__(self,project):
        super().__init__();self.project=project;self.products=[];self.paths=[];self.check=None;self.checking=False;self.analyzing=False;self.active_run_id=None
        self.aoi=project.data.get('nisar',{}).get('aoi');self.generation=0
        lay=QHBoxLayout(self);lay.setContentsMargins(0,0,0,0);lay.setSpacing(0)
        sidebar=QWidget();sidebar.setObjectName('sidebar');sidebar.setFixedWidth(190);sl=QVBoxLayout(sidebar);sl.setContentsMargins(12,10,12,16)
        brand=QLabel('NISAR');brand.setObjectName('brand');sl.addWidget(brand)
        caption=QLabel('WORKSPACE');caption.setObjectName('sidebarCaption');sl.addWidget(caption)
        self.workflow_nav=QListWidget();self.workflow_nav.setObjectName('navigation');self.workflow_nav.addItems(['Data Research','Data Input','Analysis Tools','Results Viewer','Spatial','Engine & Help']);sl.addWidget(self.workflow_nav,1)
        caption=QLabel('MintPy · SME2');caption.setObjectName('sidebarCaption');sl.addWidget(caption)
        guide=QPushButton('User Guide');guide.clicked.connect(lambda:self.window().open_guide());sl.addWidget(guide);lay.addWidget(sidebar)
        content=QWidget();whole=QVBoxLayout(content);whole.setContentsMargins(16,10,16,8);whole.setSpacing(10);lay.addWidget(content,1)
        self.topbar=QWidget();self.topbar.setObjectName('topbar');header=QHBoxLayout(self.topbar)
        self.section_title=QLabel('Data Research');self.section_title.setObjectName('topTitle');header.addWidget(self.section_title);header.addStretch()
        self.engine_status=QLabel('');self.engine_status.setObjectName('engineBadge');header.addWidget(self.engine_status);whole.addWidget(self.topbar)
        self.pages=QStackedWidget();whole.addWidget(self.pages,1)
        self.research=Research(project);self.pages.addWidget(self.research)
        self.pages.addWidget(self.input_page());self.pages.addWidget(self.analysis_page())
        self.result_tabs=QTabWidget();self.native=Viewer();self.native.aoi=self.aoi;self.result_tabs.addTab(self.native,'NISAR 원본 / 수분')
        self.viewer=SmoothViewer();self.result_tabs.addTab(self.viewer,'MintPy 변위 결과');self.pages.addWidget(self.result_tabs)
        self.result_choice=QComboBox();self.result_choice.addItems(['보정 결과','보정 전 비교']);self.result_choice.setVisible(False)
        self.result_tabs.setCornerWidget(self.result_choice);self.result_choice.currentIndexChanged.connect(self.select_comparison)
        self.result_tabs.tabBar().hide()
        self.result_mode=QComboBox();self.result_mode.addItems(['NISAR 원본','분석 결과']);header.insertWidget(1,self.result_mode)
        self.result_mode.currentIndexChanged.connect(self.result_tabs.setCurrentIndex)
        self.result_tabs.currentChanged.connect(self.sync_result_mode)
        from .insar_view import install
        install(self.viewer)
        from types import MethodType
        original_open=self.viewer.open_file
        self.viewer.cmap.addItem('YlGnBu')
        def open_result(viewer,path):
            self.result_context(path)
            original_open(path)
        self.viewer.open_file=MethodType(open_result,self.viewer)
        self.spatial=SpatialWorkspace(self);self.spatial.bind_project(project);self.spatial.zero.setText('실제 0 값 보존');self.pages.addWidget(self.spatial)
        from .spatial_view import install as install_spatial
        install_spatial(self.spatial)
        self.pages.addWidget(self.help_page());self.job=Engine(self);self.job.message.connect(self.log.insertPlainText);self.job.finished.connect(self.engine_finished)
        bottom=QHBoxLayout();self.progress=QProgressBar();self.progress.setRange(0,1);self.progress.setValue(0);self.progress.setFormat('Ready');bottom.addWidget(self.progress,1)
        self.cancel_button=QPushButton('Stop Analysis');self.cancel_button.setProperty('role','danger');self.cancel_button.clicked.connect(lambda:self.job.cancel());bottom.addWidget(self.cancel_button)
        folder=QPushButton('Open Results Folder');folder.clicked.connect(self.open_run);bottom.addWidget(folder)
        self.log_toggle=QPushButton('Show Log');self.log_toggle.clicked.connect(lambda:self.set_log_visible(self.log.isHidden()));bottom.addWidget(self.log_toggle)
        self.bottom_bar=QWidget();self.bottom_bar.setLayout(bottom);whole.addWidget(self.bottom_bar)
        self.log.setObjectName('processingLog');self.log.setMaximumHeight(110);self.log.setPlaceholderText('No process output');whole.addWidget(self.log)
        self.workflow_nav.currentRowChanged.connect(self.navigate_workflow);self.nav=self.workflow_nav
        self.research.input_ready.connect(lambda p:self.add_paths([p]));self.research.aoi_changed.connect(self.set_aoi)
        self.engine_path.textChanged.connect(self.refresh_buttons);self.dem.textChanged.connect(self.dem_changed);self.datum.currentIndexChanged.connect(self.refresh_buttons)
        self.workflow_nav.setCurrentRow(0);self.navigate_workflow(0);register_surface(self);style_tables(self)
        state=project.data.get('nisar',{})
        self.engine_path.setText(state.get('engine',self.engine_path.text()));self.dem.setText(state.get('dem',''))
        self.datum.setCurrentIndex(1 if state.get('dem_ellipsoid_confirmed') else 0)
        for key,box in self.correction_boxes.items():box.setChecked(key in state.get('corrections',['ionosphere','troposphere','tides']))
        self.dem_error.setChecked(state.get('dem_error',False))
        self.paths=[str(project.resolve(p)) for p in state.get('files',[])];self.populate();self.refresh_buttons()
        if self.aoi:self.area_status.setText('선택 구역 · '+', '.join(f'{v:.6f}' for v in self.aoi))
        if self.paths:self.validate()
        QTimer.singleShot(0,self.restore_result)
    def restore_result(self):
        state=self.project.data.get('nisar',{})
        if state.get('last_mintpy'):
            folder=self.project.resolve(state['last_mintpy'])
            if (folder/'velocity.h5').is_file():
                files=self.result_files(folder)
                self.viewer.set_result_files(files,folder,selected=folder/'velocity.h5');self.viewer.open_file(str(folder/'velocity.h5'))
                self.spatial.connect_run(folder,None)
        elif state.get('last_sme2'):
            path=self.project.resolve(state['last_sme2'])/'latest_soil_moisture.tif'
            if path.is_file():self.spatial.path.setText(str(path));self.spatial.mask.clear();self.spatial.quality.clear();self.spatial.probe()
        self.refresh_result_list()
    def open_run(self):
        from ..core.result_folders import open_results_folder
        return open_results_folder(self, nisar=True)

    def result_files(self,folder):
        files=[folder/n for n in ('velocity.h5','timeseries.h5','temporalCoherence.h5','maskTempCoh.h5') if (folder/n).is_file()]
        state=self.project.data.get('nisar',{})
        if state.get('last_sme2'):
            moisture=self.project.resolve(state['last_sme2'])
            files.extend(moisture/n for n in ('soil_moisture.h5','latest_soil_moisture.tif','change_last_minus_first.tif') if (moisture/n).is_file())
        return files
    def refresh_result_list(self):
        self.results.clear();state=self.project.data.get('nisar',{})
        for key,names in [('last_mintpy',('velocity.h5','timeseries.h5','temporalCoherence.h5','maskTempCoh.h5')),('last_sme2',('soil_moisture.h5','latest_soil_moisture.tif','change_last_minus_first.tif'))]:
            if not state.get(key):continue
            folder=self.project.resolve(state[key])
            for name in names:
                path=folder/name
                if path.is_file():
                    from satellite_studio_v4.core.result_labels import result_label
                    item=QListWidgetItem(result_label(path)+'\n'+name);item.setData(Qt.ItemDataRole.UserRole,str(path));self.results.addItem(item)
        if self.results.count():self.data_tabs.setCurrentIndex(1)
    def set_log_visible(self,visible):
        self.log.setVisible(visible);self.log_toggle.setText('Hide Log' if visible else 'Show Log')
    def toggle_log(self):self.set_log_visible(self.log.isHidden())
    def navigate_workflow(self,index):
        if index<0:return
        self.pages.setCurrentIndex(index)
        self.section_title.setText(['Data Research','Data Input','Analysis Tool Library','Results Visualization','Spatial','Engine & Help'][index])
        self.topbar.setVisible(index not in (0,4));self.result_mode.setVisible(index==3)
        self.bottom_bar.setVisible(index not in (0,3,4) or bool(getattr(getattr(self,'job',None),'active',False)))
        self.set_log_visible(index in (1,2,5))
    def sync_result_mode(self,index):
        self.result_mode.blockSignals(True);self.result_mode.setCurrentIndex(index);self.result_mode.blockSignals(False)
        self.result_choice.setVisible(index==1 and bool(getattr(self,'show_comparison',False)))
    def result_context(self,path):
        from satellite_studio_v4.core import raster
        info=raster.inspect(Path(path))
        moisture=info.attrs.get('FILE_TYPE')=='soilMoisture' or info.attrs.get('SOURCE')=='NISAR SME2'
        state=self.project.data.get('nisar',{});folder=self.project.resolve(state['last_mintpy']) if state.get('last_mintpy') else None
        self.show_comparison=bool(not moisture and folder and (folder/'uncorrected/velocity.h5').is_file())
        self.result_choice.setVisible(self.result_tabs.currentIndex()==1 and self.show_comparison)
        if moisture!=getattr(self,'viewing_moisture',None):
            self.viewer.cmap.setCurrentText('YlGnBu' if moisture else 'RdBu_r')
            self.viewer.v2_map.cmap.setCurrentText('YlGnBu' if moisture else 'RdBu_r')
        self.viewing_moisture=moisture
    def update_tool_names(self,code):
        labels = {
            'ko': ('MintPy · GUNW 변위','SME2 · 표층수분'),
            'en': ('MintPy · GUNW displacement','SME2 · Surface soil moisture'),
            'ja': ('MintPy・GUNW変位','SME2・表層土壌水分'),
        }[code]
        for i,label in enumerate(labels):
            self.tools_list.item(i).setText(label)
        # QTreeWidget owns its header item even before the first file row.
        # Do not rebuild its model or the current file selection on a switch.
        headers = {
            'ko': ('파일','자동 판별','격자 / 관측','검사'),
            'en': ('File','Auto-detect','Grid / obs.','Check'),
            'ja': ('ファイル','自動判定','格子 / 観測','確認'),
        }[code]
        self.files.setHeaderLabels(headers)
        header = self.files.header()
        required = header.fontMetrics().horizontalAdvance(headers[0]) + 24
        if header.sectionSize(0) < required:
            header.resizeSection(0, required)

    def update_tool(self,index):
        self.tool_title.setText('MintPy · GUNW 변위' if index==0 else 'SME2 · 표층수분')
        self.tool_description.setText('같은 궤도·격자의 간섭쌍과 실제 DEM으로 LOS 시계열·속도를 계산합니다.\n공식 보정층과 보정 전 결과를 함께 보존합니다.' if index==0 else '제품의 표층수분·품질 플래그로 날짜별 통계와 변화량을 저장합니다.\n입력 검사가 완료되면 Data Input에서 실행할 수 있습니다.')
        self.tool_start.setEnabled(self.run_mintpy.isEnabled() if index==0 else self.run_sme.isEnabled())
    def input_page(self):
        page=QWidget();outer=QHBoxLayout(page);outer.setContentsMargins(0,0,0,0)
        settings=QWidget();settings.setObjectName('card');lay=QVBoxLayout(settings)
        title=QLabel('Analysis setup');title.setObjectName('pageTitle');lay.addWidget(title)
        row=QHBoxLayout()
        for label,fn in [('Select Input File',self.choose_files),('Select Input Folder',self.choose_folder),('선택 제거',self.remove_files)]:
            b=QPushButton(label);b.clicked.connect(fn);row.addWidget(b)
        lay.addLayout(row)
        self.input_status=QLabel('입력 파일을 선택하면 GUNW / SME2를 검사합니다.');self.input_status.setWordWrap(True);lay.addWidget(self.input_status)
        aoi=QPushButton('Select Area on Map');aoi.clicked.connect(self.show_research);lay.addWidget(aoi)
        self.area_status=QLabel('Data Research에서 분석 구역을 선택하세요.');self.area_status.setWordWrap(True);lay.addWidget(self.area_status)
        self.setup_tabs=QTabWidget();lay.addWidget(self.setup_tabs)
        displacement=QWidget();options=QVBoxLayout(displacement);self.setup_tabs.addTab(displacement,'변위 · GUNW')
        form=QFormLayout();self.engine_path=QLineEdit()
        candidates=[Path.home()/'miniforge3/envs/insar/python.exe',Path.home()/'AppData/Local/SatelliteStudioPrototype/engine/python.exe']
        self.engine_path.setText(str(next((p for p in candidates if p.exists()),'')))
        self.dem=QLineEdit();self.dem.setPlaceholderText('GUNW 분석용 실제 고도 DEM');form.addRow('DEM (m)',self.path_row(self.dem,'GeoTIFF (*.tif *.tiff)'))
        self.datum=QComboBox();self.datum.addItems(['수직 기준 확인 필요','타원체고 DEM (m)']);form.addRow('DEM 수직 기준',self.datum)
        options.addLayout(form)
        note=QLabel('공식 보정층');note.setObjectName('groupTitle');options.addWidget(note)
        row=QHBoxLayout();self.correction_boxes={}
        for key,label in [('ionosphere','이온권'),('troposphere','대류권'),('tides','고체지구조석')]:
            box=QCheckBox(label);box.setChecked(True);row.addWidget(box);self.correction_boxes[key]=box
        options.addLayout(row);self.dem_error=QCheckBox('DEM 잔차 추정 · 관측 6개 이상');self.dem_error.setToolTip('관측 6개 이상과 기준선 독립성 검사를 통과해야 실행됩니다.');options.addWidget(self.dem_error)
        note=QLabel('LOS 변위(m) · 속도(m/year)');note.setObjectName('muted');options.addWidget(note)
        moisture=QWidget();options=QVBoxLayout(moisture);self.setup_tabs.addTab(moisture,'표층수분 · SME2')
        self.sme_quality=QCheckBox('제품 정의의 권장 품질만 분석');self.sme_quality.setChecked(True);options.addWidget(self.sme_quality)
        self.sme_note=QLabel('200 m 표층 체적수분율(m³/m³) · 날짜별 통계·변화량\nPROVISIONAL 제품 · 사면 내부 수분량과 구분하세요.');self.sme_note.setWordWrap(True);options.addWidget(self.sme_note)
        row=QHBoxLayout();self.check_button=QPushButton('1. Check Data');self.check_button.clicked.connect(self.validate);row.addWidget(self.check_button)
        self.run_mintpy=QPushButton('2. Start MintPy');self.run_mintpy.setProperty('role','primary');self.run_mintpy.clicked.connect(self.start_mintpy);row.addWidget(self.run_mintpy)
        self.run_sme=QPushButton('2. Start SME2');self.run_sme.setProperty('role','primary');self.run_sme.clicked.connect(self.start_sme);row.addWidget(self.run_sme);lay.addLayout(row)
        self.readiness=QLabel();self.readiness.setWordWrap(True);lay.addWidget(self.readiness)
        view=QPushButton('Open Existing Results');view.clicked.connect(lambda:self.workflow_nav.setCurrentRow(3));lay.addWidget(view);lay.addStretch()
        panel=QWidget();panel.setObjectName('card');pl=QVBoxLayout(panel)
        title=QLabel('Analysis Results');title.setStyleSheet('font-size:18px;font-weight:600;padding:10px 0;');pl.addWidget(title)
        self.data_tabs=QTabWidget();pl.addWidget(self.data_tabs,1)
        self.files=QTreeWidget();self.files.setProperty('nisarInputFiles', True);self.files.setHeaderLabels(['파일','자동 판별','격자 / 관측','검사']);self.files.setSelectionMode(QTreeWidget.SelectionMode.ExtendedSelection);self.files.setRootIsDecorated(False);self.files.setMinimumWidth(340);self.data_tabs.addTab(self.files,'Input Files')
        self.results=QListWidget();self.results.setWordWrap(True);self.results.itemDoubleClicked.connect(lambda item:self.load_results(item.data(Qt.ItemDataRole.UserRole)));self.data_tabs.addTab(self.results,'Analysis Results')
        split=QSplitter();split.addWidget(settings);split.addWidget(panel);split.setSizes([580,650]);split.setChildrenCollapsible(False);outer.addWidget(split)
        self.log=QPlainTextEdit();self.log.setReadOnly(True);self.log.setMaximumBlockCount(5000)
        return page
    def analysis_page(self):
        page=QWidget();outer=QHBoxLayout(page);outer.setContentsMargins(0,0,0,0)
        self.tools_list=QListWidget();self.tools_list.addItems(['MintPy · GUNW 변위','SME2 · 표층수분']);self.tools_list.setMaximumWidth(280);outer.addWidget(self.tools_list)
        self.tools_list.setProperty('localeKeep',True)
        self.tools_list.setProperty('localeRawContent',True)
        from .language import active_language
        language=active_language()
        if language:
            language.changed.connect(self.update_tool_names)
            self.update_tool_names(language.lang)
        card=QWidget();card.setObjectName('card');lay=QVBoxLayout(card);outer.addWidget(card,1)
        self.tool_title=QLabel();self.tool_title.setObjectName('pageTitle');lay.addWidget(self.tool_title)
        self.tool_description=QLabel();self.tool_description.setWordWrap(True);lay.addWidget(self.tool_description)
        configure=QPushButton('Analysis setup');configure.clicked.connect(lambda:self.workflow_nav.setCurrentRow(1));lay.addWidget(configure)
        self.tool_start=QPushButton('Start Analysis');self.tool_start.setProperty('role','primary');self.tool_start.clicked.connect(lambda:self.start_mintpy() if self.tools_list.currentRow()==0 else self.start_sme());lay.addWidget(self.tool_start);lay.addStretch()
        self.tools_list.currentRowChanged.connect(self.update_tool);self.tools_list.setCurrentRow(0)
        return page
    def help_page(self):
        page=QWidget();lay=QVBoxLayout(page)
        title=QLabel('Analysis Engine');title.setObjectName('pageTitle');lay.addWidget(title)
        form=QFormLayout();form.addRow('MintPy Python',self.path_row(self.engine_path,'Python (*.exe)'));lay.addLayout(form)
        text=QLabel('NISAR\n\n1. Data Research에서 ASF 검색·다운로드와 OSM 구역 선택\n2. Data Input에 같은 제품·궤도·프레임 파일 추가\n3. GUNW는 실제 DEM과 MintPy, SME2는 별도 수분 분석\n4. Results Viewer에서 자유 이동·확대, 클릭 지점 값, 시계열·CSV\n\n수분: 원본 200 m급 격자를 더 세밀한 관측으로 바꾸지 않습니다.\n변위: LOS 방향이며 지표 수직 변위로 자동 변환하지 않습니다.\n3D: DEM을 선택하면 지형 위에 표시합니다. DEM이 없으면 측정값 표면이라고 표시합니다.');text.setWordWrap(True);lay.addWidget(text)
        for title,url in [('ASF NISAR 사용 설명서','https://nisar-docs.asf.alaska.edu/'),('GUNW','https://nisar-docs.asf.alaska.edu/gunw/'),('SME2','https://nisar-docs.asf.alaska.edu/sme2/')]:
            b=QPushButton(title);b.clicked.connect(lambda checked=False,u=url:QDesktopServices.openUrl(QUrl(u)));lay.addWidget(b)
        lay.addStretch();return page
    def path_row(self,field,filter):
        w=QWidget();row=QHBoxLayout(w);row.setContentsMargins(0,0,0,0);row.addWidget(field,1);b=QPushButton('…');b.setFixedWidth(34)
        def choose():
            p,_=QFileDialog.getOpenFileName(self,'파일 선택','',filter)
            if p:field.setText(p)
        b.clicked.connect(choose);row.addWidget(b);return w
    def choose_files(self):
        paths,_=QFileDialog.getOpenFileNames(self,'NISAR HDF5 파일 선택','','HDF5 (*.h5 *.hdf5)')
        if paths:self.add_paths(paths)
    def choose_folder(self):
        p=choose_directory(self,'NISAR 제품 폴더')
        if p:self.add_paths([str(f) for f in Path(p).rglob('*.h5') if not f.name.endswith('_QA_STATS.h5')])
    def add_paths(self,paths):
        if self.busy():self.input_status.setText('진행 중인 작업이 끝난 뒤 입력을 변경하세요.');return
        self.paths=list(dict.fromkeys(self.paths+[str(Path(p).resolve()) for p in paths]));self.populate();self.data_tabs.setCurrentIndex(0);self.workflow_nav.setCurrentRow(1);self.validate()
    def remove_files(self):
        if self.busy():return
        selected={i.toolTip(0) for i in self.files.selectedItems()};self.paths=[p for p in self.paths if p not in selected];self.populate();self.validate()
    def populate(self):
        self.files.clear()
        for p in self.paths:
            row=QTreeWidgetItem([Path(p).name,'검사 전','','']);row.setToolTip(0,p);self.files.addTopLevelItem(row)
        self.files.resizeColumnToContents(0)
    def validate(self):
        if self.checking or self.analyzing or getattr(getattr(self,'job',None),'active',False):return
        self.generation+=1;token=self.generation;paths=list(self.paths);self.check=None;self.products=[];self.checking=True;self.refresh_buttons();self.input_status.setText('파일 구조·좌표·날짜를 검사하는 중…')
        def work():
            rows=[]
            for p in paths:
                try:rows.append((inspect(p),''))
                except Exception as e:rows.append((None,str(e)))
            return rows
        def done(rows):
            self.checking=False
            if token!=self.generation:return
            for i,(p,error) in enumerate(rows):
                row=self.files.topLevelItem(i)
                if p:
                    self.products.append(p);l=p.layers[0];row.setText(1,p.kind);row.setText(2,f'{abs(l.transform.a):g} m · {p.date}');row.setText(3,'구조 확인')
                else:row.setText(3,error)
            try:
                if len(self.products)!=len(paths):raise ValueError('검사 오류 파일을 제거하거나 다시 선택하세요.')
                self.check=batch_check(self.products);self.input_status.setText(f'{self.check["kind"]} · {len(self.products)}개 · 날짜 {len(self.check["dates"])}개 · 격자 일치')
            except Exception as e:self.input_status.setText(str(e))
            self.native.set_products(self.products);self.refresh_buttons();self.capture()
        def failed(e):self.checking=False;self.input_status.setText(str(e));self.refresh_buttons()
        background(work,done,failed)
    def dem_changed(self):
        self.native.dem=self.dem.text();self.native.terrain_token=None;self.datum.setCurrentIndex(0);self.refresh_buttons()
    def refresh_buttons(self,*_):
        if not hasattr(self,'run_sme'):return
        busy=self.checking or self.analyzing or getattr(getattr(self,'job',None),'active',False)
        check=self.check or {};kind=check.get('kind')
        for box in self.correction_boxes.values():box.setEnabled(kind=='GUNW' and not busy)
        self.dem_error.setEnabled(kind=='GUNW' and len(check.get('dates',[]))>=6 and not busy)
        if not busy and len(check.get('dates',[]))<6:self.dem_error.setChecked(False)
        gunw=kind=='GUNW' and check.get('time_series_ready') and bool(self.aoi) and Path(self.engine_path.text()).is_file() and Path(self.dem.text()).is_file() and self.datum.currentIndex()==1
        self.run_mintpy.setEnabled(bool(gunw and not busy));self.run_sme.setEnabled(kind=='SME2' and not busy);self.cancel_button.setEnabled(bool(getattr(getattr(self,'job',None),'active',False)))
        self.check_button.setEnabled(not busy)
        self.engine_status.setText('검사 중…' if self.checking else (kind+' 입력 · '+str(len(check.get('dates',[])))+' dates' if kind else '입력 검사 필요'))
        self.progress.setRange(0,0 if busy else 1);self.progress.setFormat('Running' if busy else 'Ready')
        if kind and kind!=getattr(self,'setup_kind',None):self.setup_tabs.setCurrentIndex(1 if kind=='SME2' else 0);self.setup_kind=kind
        self.update_tool(self.tools_list.currentRow())
        self.readiness.setText('작업 중…' if busy else 'SME2 분석 가능' if kind=='SME2' else 'MintPy 분석 가능' if gunw else 'GUNW: 연결된 날짜 3개 이상 · OSM 구역 · MintPy Python · 타원체고 DEM이 필요합니다.' if kind=='GUNW' else 'Data Input에서 먼저 파일 검사를 완료하세요.')
    def set_aoi(self,a):
        self.aoi=a
        if hasattr(self,'native'):self.native.aoi=a;self.native.load()
        self.area_status.setText('분석 구역: '+', '.join(f'{v:.6f}' for v in a));self.refresh_buttons();self.capture()
    def start_sme(self):
        if not self.run_sme.isEnabled():return
        self.analyzing=True;self.refresh_buttons();products=list(self.products);aoi=self.aoi;quality=self.sme_quality.isChecked()
        def done(result):
            self.analyzing=False;self.log.appendPlainText('SME2 분석 완료: '+result['folder']);self.native.quality.setChecked(quality)
            self.spatial.path.setText(str(Path(result['folder'])/'latest_soil_moisture.tif'));self.spatial.mask.clear();self.spatial.quality.clear();self.spatial.probe()
            for name in ('soil_moisture.h5','latest_soil_moisture.tif','area_summary.csv'):self.project.register_result(Path(result['folder'])/name)
            self.project.data.setdefault('nisar',{})['last_sme2']=self.project.location(result['folder']);self.capture();self.refresh_buttons();self.refresh_result_list()
            self.load_results(Path(result['folder'])/'soil_moisture.h5');self.run_recorded.emit()
        def failed(e):self.analyzing=False;self.log.appendPlainText(str(e));self.refresh_buttons()
        background(lambda:analyze_sme2(products,self.project.root/'analysis',aoi,quality),done,failed)
    def start_mintpy(self):
        try:
            self.log.clear();self.job.start(self.products,self.engine_path.text(),self.dem.text(),self.project.root/'analysis',self.aoi,
                corrections=[key for key,box in self.correction_boxes.items() if box.isChecked()],dem_error=self.dem_error.isChecked())
            self.active_run_id=uuid.uuid4().hex
            self.project.data['runs'].append(dict(id=self.active_run_id,tool='smallbaselineApp.py',preflight=False,state='running',started=datetime.now(timezone.utc).isoformat(),working_directory=self.project.location(self.job.folder),engine=self.engine_path.text(),request=self.project.location(self.job.manifest)))
            self.capture();self.refresh_buttons();self.run_recorded.emit()
        except Exception as e:self.log.appendPlainText(str(e));self.refresh_buttons()
    def engine_finished(self,result):
        self.project.end_run(self.active_run_id,result['code'],result['cancelled']);run_id=self.active_run_id;self.active_run_id=None
        if result['code']==0 and not result['cancelled']:
            folder=Path(result['folder']);files=[folder/n for n in ('velocity.h5','timeseries.h5','temporalCoherence.h5','maskTempCoh.h5') if (folder/n).is_file()]
            self.project.register_results(files,run_id);self.viewer.set_result_files(self.result_files(folder),folder,selected=folder/'velocity.h5');self.viewer.open_file(str(folder/'velocity.h5'))
            self.spatial.connect_run(folder,run_id);self.project.data.setdefault('nisar',{})['last_mintpy']=self.project.location(folder)
            self.result_choice.blockSignals(True);self.result_choice.setCurrentIndex(0);self.result_choice.blockSignals(False)
            self.result_choice.setVisible((folder/'uncorrected/velocity.h5').is_file())
            if (folder/'corrections.json').is_file():
                report=json.loads((folder/'corrections.json').read_text());self.log.appendPlainText('보정 적용: '+', '.join(report['selected'])+' · 공통 유효 격자 '+str(report['common_valid_pixels']))
            self.workflow_nav.setCurrentRow(3);self.result_tabs.setCurrentIndex(1)
        self.capture();self.refresh_buttons();self.refresh_result_list();self.run_recorded.emit()
    def capture(self):
        data=self.project.data.setdefault('nisar',{});data.update(files=[self.project.location(p) for p in self.paths],aoi=self.aoi,engine=self.engine_path.text(),dem=self.dem.text(),dem_ellipsoid_confirmed=self.datum.currentIndex()==1,
            corrections=[key for key,box in self.correction_boxes.items() if box.isChecked()],dem_error=self.dem_error.isChecked())
        self.spatial.capture() if hasattr(self,'spatial') else None;self.project.save()
    def select_comparison(self,index):
        state=self.project.data.get('nisar',{});value=state.get('last_mintpy')
        if not value:return
        folder=self.project.resolve(value)
        if index:folder=folder/'uncorrected'
        if not (folder/'velocity.h5').is_file():return
        files=[folder/n for n in ('velocity.h5','timeseries.h5','temporalCoherence.h5','maskTempCoh.h5') if (folder/n).is_file()]
        self.viewer.set_result_files(self.result_files(folder),folder,selected=folder/'velocity.h5');self.viewer.open_file(str(folder/'velocity.h5'));self.spatial.connect_run(folder,None)
    def busy(self):return self.checking or self.analyzing or getattr(self,'native',None) and bool(self.native.pending) or getattr(self,'job',None) and self.job.active or self.research.busy() or getattr(self,'spatial',None) and self.spatial.running
    def show_research(self):self.workflow_nav.setCurrentRow(0)
    def start_workflow(self):self.workflow_nav.setCurrentRow(2)
    def load_results(self,path):
        path=Path(path)
        from satellite_studio_v4.core import raster
        info=raster.inspect(path)
        moisture=info.attrs.get('FILE_TYPE')=='soilMoisture' or info.attrs.get('SOURCE')=='NISAR SME2'
        self.viewer.open_file(str(path));self.result_tabs.setCurrentIndex(1);self.workflow_nav.setCurrentRow(3)
        self.result_choice.setVisible(not moisture and bool(self.project.data.get('nisar',{}).get('last_mintpy')))
        if moisture:
            self.viewer.v2_map.cmap.setCurrentText('YlGnBu')
            spatial_path=path.parent/'latest_soil_moisture.tif' if path.suffix.lower()=='.h5' else path
            if spatial_path.is_file():self.spatial.path.setText(str(spatial_path));self.spatial.mask.clear();self.spatial.quality.clear();self.spatial.probe()
    def shutdown(self):self.native.terrain.shutdown();self.viewer.terrain.shutdown();self.research.shutdown()
