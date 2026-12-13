from __future__ import annotations
from satellite_studio_v4.core.folder_picker import choose_directory
from satellite_studio_v4.core.form_scroll import FormScrollArea
import json
import hashlib
import threading
import queue
import os
from pathlib import Path
from PySide6.QtCore import Qt, QSettings, QUrl, QTimer
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QListWidget,
    QStackedWidget, QLabel, QPushButton, QLineEdit, QFileDialog, QFormLayout,
    QDoubleSpinBox, QComboBox, QPlainTextEdit, QProgressBar, QMessageBox, QSplitter)
from .engine import catalog, candidates, RunRequest, resource_root
from .jobs import background, EngineJob
from .tools_panel import ToolsPanel
from .viewer import Viewer
from .workflow import scan, stage, validate_reference_date
from .result_labels import result_label
from .data_check_dialog import DataCheckDialog
from .area_dialog import AreaDialog
from .failures import classify_failure, format_failure


STEPS = ['load_data', 'modify_network', 'reference_point', 'quick_overview', 'correct_unwrap_error',
         'invert_network', 'correct_LOD', 'correct_SET', 'correct_ionosphere', 'correct_troposphere',
         'deramp', 'correct_topography', 'residual_RMS', 'reference_date', 'velocity', 'geocode',
         'google_earth', 'hdfeos5']


from .theme import STYLE


def engine_controls_busy(workspace):
    """Single gate for the settings page and the installer click handler."""
    return bool(workspace.job.active or workspace.preparing or workspace.checking
                or getattr(workspace, 'catalog_loading', False))


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle('Satellite Studio Next · Deforming DEM Terrain  |  0.3.3')
        self.resize(1420, 940)
        self.setMinimumSize(1050, 740)
        self.setStyleSheet(STYLE)
        self.settings = QSettings('SatelliteStudioNext', 'Desktop')
        self.validated = None
        self.validation_pending = False
        self.python = None
        self.preparing = False
        self.catalog_loading = False
        self.checking = False
        self.report = None
        self.last_run = None
        self.job = EngineJob(self)
        self.job.output.connect(self.append_log)
        self.job.finished.connect(self.finished)
        central = QWidget()
        self.setCentralWidget(central)
        shell = QHBoxLayout(central)
        shell.setContentsMargins(0, 0, 0, 0)
        shell.setSpacing(0)
        sidebar = QWidget()
        sidebar.setObjectName('sidebar')
        sidebar.setFixedWidth(205)
        side = QVBoxLayout(sidebar)
        side.setContentsMargins(12, 10, 12, 16)
        brand = QLabel('SatelliteStudio\nNext')
        brand.setObjectName('brand')
        side.addWidget(brand)
        caption = QLabel('InSAR ANALYSIS WORKSPACE')
        caption.setObjectName('sidebarCaption')
        side.addWidget(caption)
        shell.addWidget(sidebar)
        content = QWidget()
        shell.addWidget(content, 1)
        whole = QVBoxLayout(content)
        whole.setContentsMargins(16, 10, 16, 8)
        whole.setSpacing(10)
        topbar = QWidget()
        topbar.setObjectName('topbar')
        header = QHBoxLayout(topbar)
        self.section_title = QLabel('Data Input')
        self.section_title.setObjectName('topTitle')
        header.addWidget(self.section_title)
        header.addStretch()
        self.engine_status = QLabel('Checking analysis engine...')
        self.engine_status.setObjectName('engineBadge')
        header.addWidget(self.engine_status)
        whole.addWidget(topbar)
        self.nav = QListWidget()
        self.nav.setObjectName('navigation')
        self.nav.addItems(['01    Data Input', '02    MintPy Tools', '03    Results Viewer', '04    Engine & Help'])
        side.addWidget(self.nav, 1)
        note = QLabel('POWERED BY MintPy\nTime series · Motion · Visualization')
        note.setObjectName('sidebarCaption')
        side.addWidget(note)
        guide = QPushButton('User Guide')
        guide.clicked.connect(lambda: open_local_guide())
        side.addWidget(guide)
        self.pages = QStackedWidget()
        self.pages.addWidget(self.workflow_page())
        self.tools = ToolsPanel()
        self.tools.requested.connect(self.run)
        self.pages.addWidget(self.tools)
        self.viewer = Viewer()
        self.pages.addWidget(self.viewer)
        self.pages.addWidget(self.settings_page())
        self.nav.currentRowChanged.connect(self.pages.setCurrentIndex)
        self.nav.currentRowChanged.connect(lambda i: self.section_title.setText(
            ['Data Input', 'MintPy Tool Library', 'Results Visualization', 'Engine & Help'][i]))
        self.nav.setCurrentRow(0)
        whole.addWidget(self.pages, 1)
        bottom = QHBoxLayout()
        self.progress = QProgressBar()
        self.progress.setRange(0, 1)
        self.progress.setValue(0)
        self.progress.setFormat('Ready')
        bottom.addWidget(self.progress, 1)
        self.stop = QPushButton('Stop Analysis')
        self.stop.setProperty('role', 'danger')
        self.stop.setEnabled(False)
        self.stop.clicked.connect(self.job.cancel)
        bottom.addWidget(self.stop)
        open_log = QPushButton('Open Results Folder')
        open_log.clicked.connect(self.open_run)
        bottom.addWidget(open_log)
        self.log_toggle = QPushButton('Hide Log')
        self.log_toggle.clicked.connect(self.toggle_log)
        bottom.addWidget(self.log_toggle)
        whole.addLayout(bottom)
        self.log = QPlainTextEdit()
        self.log.setObjectName('processingLog')
        self.log.setPlaceholderText('Analysis progress will appear here when a job starts.')
        self.log.setReadOnly(True)
        self.log.setMaximumHeight(110)
        self.log.setMaximumBlockCount(2500)
        whole.addWidget(self.log)
        self.nav.currentRowChanged.connect(lambda index: self.set_log_visible(index != 2))
        self.statusBar().showMessage('Original units and coordinate systems are preserved.')
        self.invalidate_scan()
        for signal in (self.output_path.textChanged,
                       self.memory.valueChanged,self.extra_cfg.textChanged,self.reference_date.currentIndexChanged,self.endstep.currentIndexChanged):
            signal.connect(self.refresh_buttons)
        QTimer.singleShot(100, self.auto_connect)
        last_results = str(self.settings.value('results', ''))
        if last_results and Path(last_results).is_dir():
            self.last_run = last_results
            QTimer.singleShot(250, lambda: self.load_results(last_results))

    def set_log_visible(self, visible):
        self.log.setVisible(visible)
        self.log_toggle.setText('Hide Log' if visible else 'Show Log')

    def toggle_log(self):
        self.set_log_visible(self.log.isHidden())

    def path_row(self, initial, directory=True):
        page = QWidget()
        layout = QHBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        edit = QLineEdit(initial)
        button = QPushButton('Browse')
        def choose():
            path = choose_directory(self, 'Select Folder', edit.text()) if directory else QFileDialog.getOpenFileName(self, 'Python Executable', edit.text(), 'Python (python.exe)')[0]
            if path:
                edit.setText(path)
        button.clicked.connect(choose)
        layout.addWidget(edit, 1)
        layout.addWidget(button)
        return page, edit

    def workflow_page(self):
        page = QWidget()
        outer = QHBoxLayout(page)
        outer.setContentsMargins(0, 0, 0, 0)
        settings = QWidget()
        settings.setObjectName('card')
        layout = QVBoxLayout(settings)
        title = QLabel('Input Data & Analysis')
        title.setObjectName('pageTitle')
        layout.addWidget(title)
        description = QLabel('Select preprocessed HyP3 data, check the files, and run MintPy in a new analysis folder.\n'
                             'Use MintPy Tools for other data processors and advanced operations.')
        description.setWordWrap(True)
        layout.addWidget(description)
        form = QFormLayout()
        row, self.input_path = self.path_row(str(self.settings.value('input', '')))
        self.input_path.textChanged.connect(lambda _: self.invalidate_scan())
        form.addRow('Input Data Folder', row)
        row, self.output_path = self.path_row(str(self.settings.value('output', Path.home()/'Documents/SatelliteStudioNext/Projects')))
        form.addRow('Output Folder', row)
        self.memory = QDoubleSpinBox()
        self.memory.setRange(.5, 64)
        self.memory.setValue(4)
        self.memory.setSuffix(' GB')
        form.addRow('Memory Budget', self.memory)
        self.endstep = QComboBox()
        self.endstep.addItem('Estimate Displacement & Velocity', 'velocity')
        self.endstep.addItem('Load Data Only', 'load_data')
        self.endstep.addItem('Full Workflow (HDF-EOS5)', 'hdfeos5')
        form.addRow('Analysis Scope', self.endstep)
        self.reference_date = QComboBox()
        self.reference_date.addItem('Automatic (lowest residual error)', 'auto')
        self.reference_date.addItem('First acquisition date', 'no')
        saved_date = str(self.settings.value('reference_date', 'auto'))
        if saved_date not in ('auto', 'no'):
            self.reference_date.addItem(f'{saved_date} (saved; check data to validate)', saved_date)
        self.reference_date.setCurrentIndex(max(0, self.reference_date.findData(saved_date)))
        self.reference_date.setToolTip('Sets the zero-displacement date for new analyses. Check Data to list available acquisition dates. The spatial reference pixel is configured separately.')
        form.addRow('Reference Date', self.reference_date)
        layout.addLayout(form)
        buttons = QHBoxLayout()
        self.check = QPushButton('1. Check Data')
        self.check.clicked.connect(self.check_data)
        self.start = QPushButton('3. Start Analysis')
        self.start.setProperty('role', 'primary')
        self.start.clicked.connect(self.start_workflow)
        self.start.setEnabled(False)
        self.validate_button = QPushButton('2. Validate in MintPy')
        self.validate_button.clicked.connect(self.validate_mintpy)
        self.validate_button.setEnabled(False)
        result = QPushButton('Open Existing Results')
        result.clicked.connect(self.choose_results)
        for button in (self.check, self.validate_button, self.start, result):
            buttons.addWidget(button)
        layout.addLayout(buttons)
        self.scan_status = QLabel('Choose an input folder, then click Check Data.')
        self.scan_status.setWordWrap(True)
        layout.addWidget(self.scan_status)
        report_buttons = QHBoxLayout()
        self.check_details = QPushButton('View Data Check Report')
        self.check_details.setEnabled(False)
        self.check_details.clicked.connect(lambda: DataCheckDialog(self.report, self).exec() if self.report else None)
        self.cancel_check = QPushButton('Cancel Data Check')
        self.cancel_check.setEnabled(False)
        self.cancel_check.clicked.connect(lambda: self.scan_cancel.set() if self.checking else None)
        choose_input_file = QPushButton('Select Input File')
        def choose_file():
            path, _ = QFileDialog.getOpenFileName(self, 'Select Data to Identify', '', 'Satellite data (*.h5 *.he5 *.hdf5 *.tif *.tiff *.zip);;All files (*)')
            if path: self.input_path.setText(path)
        choose_input_file.clicked.connect(choose_file)
        report_buttons.addWidget(choose_input_file)
        report_buttons.addWidget(self.check_details)
        report_buttons.addWidget(self.cancel_check)
        layout.addLayout(report_buttons)
        area_buttons = QHBoxLayout()
        self.area_button = QPushButton('Select Area on Map')
        self.area_button.setEnabled(False)
        self.area_button.clicked.connect(self.select_area)
        self.clear_area_button = QPushButton('Clear Saved Area')
        self.clear_area_button.clicked.connect(self.clear_area)
        area_buttons.addWidget(self.area_button);area_buttons.addWidget(self.clear_area_button)
        layout.addLayout(area_buttons)
        self.area_status = QLabel('No saved area. Check Data to load raster outlines.')
        self.area_status.setWordWrap(True);layout.addWidget(self.area_status)
        label = QLabel('Advanced Settings · MintPy Template Options')
        label.setObjectName('groupTitle')
        layout.addWidget(label)
        from satellite_studio_v4.analysis.mintpy_settings import MintPySettingsEditor
        self.extra_cfg = MintPySettingsEditor()
        layout.addWidget(self.extra_cfg)
        hint = QLabel('Atmospheric and phase-unwrapping corrections are off by default. Configure them here or in MintPy Tools if needed.\n'
                      'The memory budget is a MintPy setting, not an operating-system limit. Input data is copied to a new folder.')
        hint.setWordWrap(True)
        layout.addWidget(hint)
        layout.addStretch()
        result_panel = QWidget()
        result_panel.setObjectName('card')
        result_layout = QVBoxLayout(result_panel)
        label = QLabel('Analysis Results')
        label.setStyleSheet('font-size:18px; font-weight:700; color:#174878; padding:10px 0;')
        label.setWordWrap(True)
        result_layout.addWidget(label)
        result_hint = QLabel('Double-click a result to open it. Original filenames are shown below each title.')
        result_hint.setWordWrap(True)
        result_layout.addWidget(result_hint)
        self.results = QListWidget()
        self.results.setMinimumWidth(340)
        self.results.setTextElideMode(Qt.TextElideMode.ElideNone)
        self.results.setWordWrap(True)
        self.results.setStyleSheet('QListWidget {font-size:15px; background:white; border:2px solid #b8cde5; border-radius:6px;} '
                                  'QListWidget::item {padding:12px 10px; border-bottom:1px solid #e6edf5;} '
                                  'QListWidget::item:selected {background:#dcecff; color:#174878;}')
        self.results.itemDoubleClicked.connect(self.open_result)
        result_layout.addWidget(self.results, 1)
        scroll = FormScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(settings)
        scroll.setMinimumWidth(360)
        split = QSplitter(Qt.Orientation.Horizontal)
        split.addWidget(scroll)
        split.addWidget(result_panel)
        split.setChildrenCollapsible(False)
        split.setSizes([560, 540])
        outer.addWidget(split)
        return page

    def settings_page(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        title = QLabel('Analysis Engine & Help')
        title.setObjectName('pageTitle')
        layout.addWidget(title)
        layout.addWidget(QLabel('MintPy runs in a separate Python environment. Existing environments are detected automatically.'))
        row, self.python_path = self.path_row(str(self.settings.value('python', '')), directory=False)
        layout.addWidget(row)
        connect = QPushButton('Connect Engine / Reload Tools')
        self.engine_connect_button = connect
        connect.clicked.connect(self.connect_engine)
        layout.addWidget(connect)
        self.details = QPlainTextEdit()
        self.details.setReadOnly(True)
        self.details.setPlainText('This PC: automatically detect an existing MintPy environment.\nNew PC: install a separate engine using the button below (internet required).\n\n'
            'Data Input: HyP3 folder → Check Data → Start Analysis\n'
            'Tools: select a tool → configure options → run\n'
            'Results Viewer: Open HDF5 / GeoTIFF → choose a dataset → click a map pixel\n'
            'Time series: click a pixel and confirm to display its history. Matching time-series files can be linked automatically.\n'
            '3D uses an aligned DEM with an optional vertical-motion estimate under the labeled zero-horizontal-motion assumption.\n'
            'Logs and run arguments: working folder/.satellite-studio\n\n'
            'The tool list exposes the installed CLI tools. Each tool requires suitable inputs and may need extra dependencies.\n'
            'Relative line-of-sight displacement is not automatically converted to vertical subsidence.')
        layout.addWidget(self.details, 1)
        self.install_button = QPushButton('Install MintPy Engine (Online)')
        self.install_button.clicked.connect(self.install_engine)
        layout.addWidget(self.install_button)
        manual = QPushButton('Open User Guide')
        manual.clicked.connect(lambda: open_local_guide())
        layout.addWidget(manual)
        return page

    def error(self, text):
        message = format_failure(text)
        self.append_log('\n'+message+'\n')
        QMessageBox.warning(self, 'Satellite Studio', message)

    def auto_connect(self):
        preferred = Path(self.python_path.text()) if self.python_path.text() else None
        found = list(dict.fromkeys(p for p in [preferred, *candidates()] if p and p.is_file()))
        if found:
            self.python_path.setText(str(found[0]))
            self.connect_engine(candidates_left=found[1:])
        else:
            self.engine_status.setText('Engine not installed · Install MintPy Engine to begin')

    def connect_engine(self, checked=False, *, candidates_left=None):
        if self.catalog_loading or self.job.active or self.preparing:
            return
        python = Path(self.python_path.text())
        if not python.is_file():
            self.error('Select python.exe from a MintPy environment.')
            return
        self.catalog_loading = True
        self.refresh_buttons()
        self.engine_status.setText('Loading MintPy tools and options...')
        def done(data):
            self.catalog_loading = False
            self.python = python
            self.settings.setValue('python', str(python))
            self.tools.set_catalog(data)
            self.engine_status.setText(f"MintPy {data['version']} · {len(data['tools'])} tools connected")
            self.append_log(f"Engine connected: {python}\nMintPy {data['version']} · {len(data['tools'])} tools\n")
            self.refresh_buttons()
        def failed(message):
            self.catalog_loading = False
            self.python = None
            self.append_log(f'Engine validation failed: {python}\n{message}\n')
            if candidates_left:
                self.python_path.setText(str(candidates_left[0]))
                self.connect_engine(candidates_left=candidates_left[1:])
                return
            if candidates_left is not None:
                self.engine_status.setText('No working engine found · Install MintPy Engine to create a V11 engine')
                self.refresh_buttons()
                return
            self.engine_status.setText('Engine connection failed')
            self.refresh_buttons()
            self.error(message)
        background(lambda: catalog(python), done, failed)

    def area_key(self):
        path = str(Path(self.input_path.text()).resolve()).casefold()
        return 'analysis_area/' + hashlib.sha256(path.encode('utf-8')).hexdigest()

    def saved_area(self):
        try: return json.loads(str(self.settings.value(self.area_key(), 'null')))
        except (ValueError, TypeError): return None

    def select_area(self):
        if not self.report or self.checking or self.preparing or self.job.active: return
        try:
            dialog = AreaDialog(self.report, self.saved_area(), self)
            if dialog.exec() and dialog.selection:
                self.settings.setValue(self.area_key(), json.dumps(dialog.selection))
                self.settings.sync()
                self.invalidate_scan()
                self.scan_status.setText('Area saved. Run Check Data again before starting analysis.')
            dialog.deleteLater()
        except Exception as exc: self.error(str(exc))

    def clear_area(self):
        if self.checking or self.preparing or self.job.active: return
        self.settings.remove(self.area_key());self.settings.sync();self.invalidate_scan()
        self.scan_status.setText('Saved area cleared. Run Check Data again.')

    def invalidate_scan(self):
        self.validated = None
        self.report = None
        self.check_details.setEnabled(False)
        self.area_button.setEnabled(False)
        area = self.saved_area()
        self.area_status.setText(f"Saved area: {area['width']:,} × {area['height']:,} pixels — recheck required." if area else 'No saved area. Check Data to load raster outlines.')
        self.start.setEnabled(False)

    def refresh_buttons(self):
        busy = self.job.active or self.preparing or self.checking
        ready=bool(self.report and self.report.get('status')=='READY' and self.python and not busy)
        self.validate_button.setEnabled(ready)
        self.start.setEnabled(bool(ready and self.validated and self.validated['signature']==self.validation_signature()))
        self.area_button.setEnabled(bool(not busy and self.report and self.report.get('pairs') and self.report['grid']['status'] in ('EXACT_MATCH','CROP_ONLY')))
        self.clear_area_button.setEnabled(not busy)
        self.check.setEnabled(not busy)
        engine_ready = not engine_controls_busy(self)
        self.install_button.setEnabled(engine_ready)
        if hasattr(self, 'engine_connect_button'):
            self.engine_connect_button.setEnabled(engine_ready)
            self.python_path.setEnabled(engine_ready)
        self.stop.setEnabled(self.job.active)

    def check_data(self):
        if self.checking or self.job.active or self.preparing:
            return
        self.invalidate_scan()
        self.checking = True
        self.scan_cancel = threading.Event()
        updates = queue.SimpleQueue()
        timer = QTimer(self)
        def tick():
            latest = None
            while not updates.empty():
                latest = updates.get_nowait()
            if latest:
                current, total, name = latest
                self.scan_status.setText(f'Checking pair {current} of {total}: {name}')
        timer.timeout.connect(tick)
        timer.start(200)
        self.cancel_check.setEnabled(True)
        self.refresh_buttons()
        def finish_check():
            timer.stop()
            timer.deleteLater()
            self.checking = False
            self.cancel_check.setEnabled(False)
        path = self.input_path.text()
        self.scan_status.setText('Checking input pairs and coordinate grids...')
        self.check.setEnabled(False)
        def done(report):
            finish_check()
            if path != self.input_path.text():
                self.check.setEnabled(True)
                return
            self.report = report
            self.check_details.setEnabled(True)
            selected = self.reference_date.currentData()
            self.reference_date.clear()
            self.reference_date.addItem('Automatic (lowest residual error)', 'auto')
            self.reference_date.addItem('First acquisition date', 'no')
            for date in report.get('dates', []):
                self.reference_date.addItem(f'{date[:4]}-{date[4:6]}-{date[6:]}', date)
            if self.reference_date.findData(selected) < 0:
                self.reference_date.addItem(f'{selected} (not in this input)', selected)
            self.reference_date.setCurrentIndex(self.reference_date.findData(selected))
            display_status='READY TO VALIDATE' if report['status']=='READY' else report['status']
            self.scan_status.setText(f"{display_status} · {report['count']} pairs · {len(report['dates'])} dates · "
                                     f"Grid: {report['grid']['status']}\nDetected: {', '.join(sorted({r['format'] for r in report.get('detected_data', [])}))}\nDiscovery only. Click Validate in MintPy for actual engine checks.")
            self.area_status.setText(report.get('area_check', 'No saved area. Select Area on Map to choose a common pixel window.'))
            self.settings.setValue('input', path)
            self.refresh_buttons()
        def failed(text):
            finish_check()
            self.check.setEnabled(True)
            self.report = None
            self.start.setEnabled(False)
            message = format_failure(text, stage='데이터 체크')
            self.scan_status.setText(message)
            self.error(message)
        cancel_event = self.scan_cancel
        selection = self.saved_area()
        background(lambda: scan(path, lambda *args: updates.put(args), cancel_event.is_set, selection), done, failed)

    def validation_signature(self):
        return (self.input_path.text(),self.output_path.text(),str(self.python),None,
                self.memory.value(),self.extra_cfg.toPlainText(),self.reference_date.currentData(),self.endstep.currentData(),json.dumps(self.saved_area(),sort_keys=True))

    def validate_mintpy(self):
        if not self.report or self.report.get('status') != 'READY' or not self.python or self.job.active or self.preparing or self.checking:
            return
        report, output = self.report, self.output_path.text()
        if not output.strip():
            self.error('Choose an output folder.')
            return
        coherence, memory, extra = None, self.memory.value(), self.extra_cfg.toPlainText()
        reference_date = self.reference_date.currentData()
        try:
            validate_reference_date(report, reference_date, extra)
        except ValueError as exc:
            self.error(format_failure(str(exc), stage='기준일 설정 확인', category='data'))
            return
        self.settings.setValue('reference_date', reference_date)
        end = self.endstep.currentData()
        signature=self.validation_signature()
        self.validated=None
        self.preparing = True
        self.refresh_buttons()
        self.progress.setRange(0, 0)
        self.progress.setFormat('Copying inputs and preparing configuration...')
        self.settings.setValue('output', output)
        def done(result):
            self.preparing = False
            self.validation_pending=True
            self.validation_candidate={**result,'signature':signature,'fingerprint':report['fingerprint'],'pairs':report['pairs']}
            self.run(RunRequest('smallbaselineApp.py', [result['config'], '--dir', result['cwd'], '--end', end], result['cwd'], True, True))
        def failed(text):
            self.preparing = False
            self.progress.setRange(0, 1)
            self.progress.setFormat('Preparation failed')
            self.refresh_buttons()
            self.error(format_failure(text, stage='MintPy 입력 작업복사·설정 준비'))
        background(lambda: stage(report, output, coherence, memory, extra, reference_date), done, failed)

    def start_workflow(self):
        if not self.validated or self.validated['signature']!=self.validation_signature():
            self.error('Inputs or settings changed. Validate in MintPy again.');return
        if self.job.active or self.preparing:return
        prepared=dict(self.validated);self.preparing=True;self.refresh_buttons()
        path=self.input_path.text();selection=self.saved_area();end=self.endstep.currentData()
        def checked(report):
            self.preparing=False
            if report['fingerprint']!=prepared['fingerprint'] or report['pairs']!=prepared['pairs'] or prepared['signature']!=self.validation_signature():
                self.validated=None;self.refresh_buttons();self.error('Source or settings changed. Check and validate again.');return
            self.run(RunRequest('smallbaselineApp.py',[prepared['config'],'--dir',prepared['cwd'],'--end',end],prepared['cwd'],True))
        def failed(message):
            self.preparing=False;self.refresh_buttons()
            self.error(format_failure(message, stage='분석 전 입력 재확인'))
        background(lambda:scan(path,selection=selection),checked,failed)

    def run(self, request):
        if self.python is None:
            self.error('Connect an engine first.')
            return
        if self.job.active or self.preparing:
            self.error('Wait for the current job to finish.')
            return
        try:
            self.last_run = request.cwd
            self._job_log_start = len(self.log.toPlainText())
            self.append_log(f'\nRunning: {request.tool}\nFolder: {request.cwd}\nArguments: {json.dumps(request.args, ensure_ascii=False)}\n')
            self.job.start(self.python, request)
            if self.job.active:
                self.progress.setRange(0, 0)
                self.progress.setFormat('Analysis running · See log for progress')
            self.refresh_buttons()
        except Exception as exc:
            if request.preflight:
                self.validation_pending=False
                self.validated=None
            self.progress.setRange(0,1)
            self.progress.setFormat('Could not start the engine')
            self.refresh_buttons()
            self.error(format_failure(str(exc), stage='MintPy 엔진 프로세스 시작'))

    def append_log(self, text):
        cursor = self.log.textCursor()
        cursor.movePosition(cursor.MoveOperation.End)
        cursor.insertText(text)
        self.log.setTextCursor(cursor)
        self.log.ensureCursorVisible()

    def finished(self, code, cancelled):
        validating = self.validation_pending
        failure = None
        if code != 0 and not cancelled:
            current_log = self.log.toPlainText()[getattr(self, '_job_log_start', 0):]
            failure = classify_failure(current_log[-12000:] or f'Engine exited with code {code}',
                                       stage='MintPy 검증' if validating else 'MintPy 분석')
        if self.validation_pending:
            self.validation_pending=False
            path=Path(self.validation_candidate['cwd'])/'mintpy_validation.json'
            try:
                result=json.loads(path.read_text(encoding='utf-8')) if path.exists() else {'status':'FAIL','stages':[]}
            except (OSError,ValueError):
                result={'status':'FAIL','stages':[],'error':'Validation report was incomplete; see engine log.'}
            if code==0 and not cancelled and result['status']=='PASS':
                self.validated=self.validation_candidate
                self.scan_status.setText('MintPy validation PASS: '+', '.join(s['name'] for s in result['stages'])+'\nLater analysis steps are not tested yet. Start Analysis continues in this working folder.')
            else:
                self.validated=None
                self.scan_status.setText('MintPy validation failed or stopped. See the original engine error in the log; settings were not changed.')
            if not cancelled and self.validated is None:
                if failure is None:
                    failure = classify_failure(result.get('error') or 'Validation report did not record PASS.', stage='MintPy 검증')
                result['error'] = format_failure(failure)
            if self.report:self.report['engine_validation']=result
        self.progress.setRange(0, 1)
        self.progress.setValue(1 if code == 0 and not cancelled else 0)
        state = 'Stopped · Results may be incomplete' if cancelled else 'Complete' if code == 0 else f'Failed (exit code {code}) · See log'
        if failure is not None:
            state = failure.label + f' · 종료 코드 {code}'
            self.progress.setValue(0)
            self.scan_status.setText(failure.summary)
            self.append_log('\n'+failure.summary+'\n')
        self.progress.setFormat(state)
        self.append_log('\n'+state+'\n')
        self.refresh_buttons()
        if self.last_run:
            self.load_results(self.last_run)

    def choose_results(self):
        path = choose_directory(self, 'Existing MintPy Results Folder')
        if path:
            self.last_run = path
            self.load_results(path)

    def load_results(self, path):
        self.settings.setValue('results', path)
        self.results_generation = getattr(self, 'results_generation', 0) + 1
        token = self.results_generation
        viewer_generation = self.viewer.generation
        def find():
            root = Path(path)
            return sorted(str(p) for p in root.rglob('*') if p.is_file() and p.suffix.lower() in
                          ('.h5', '.he5', '.hdf5', '.tif', '.tiff', '.png', '.pdf', '.csv', '.kmz', '.kml')
                          and 'inputs_source' not in p.parts)
        def done(paths):
            if token != self.results_generation:
                return
            self.results.clear()
            if self.viewer.generation == viewer_generation or (self.viewer.info and self.viewer.info.path in paths):
                self.viewer.set_result_files(paths, path)
            for p in paths:
                self.results.addItem(result_label(p) + '\n' + str(Path(p).relative_to(path)))
                self.results.item(self.results.count()-1).setData(Qt.ItemDataRole.UserRole, p)
                self.results.item(self.results.count()-1).setToolTip(p)
        background(find, done, self.error)

    def open_result(self, item):
        path = item.data(Qt.ItemDataRole.UserRole)
        if Path(path).suffix.lower() in ('.h5', '.he5', '.hdf5', '.tif', '.tiff'):
            self.viewer.open_file(path)
            self.nav.setCurrentRow(2)
        else:
            QDesktopServices.openUrl(QUrl.fromLocalFile(path))

    def open_run(self):
        from .result_folders import open_results_folder
        return open_results_folder(self)

    def install_engine(self):
        from .setup_engine import install
        if self.job.active or self.preparing:
            return
        self.preparing = True
        self.refresh_buttons()
        self.progress.setRange(0, 0)
        self.progress.setFormat('Installing MintPy engine (internet required)')
        def done(python):
            self.preparing = False
            self.progress.setRange(0, 1)
            self.progress.setValue(1)
            self.progress.setFormat('Installation complete')
            self.python_path.setText(str(python))
            self.refresh_buttons()
            self.connect_engine()
        def failed(text):
            self.preparing = False
            self.progress.setRange(0, 1)
            self.progress.setFormat('Installation failed')
            self.refresh_buttons()
            self.error(text)
        background(install, done, failed)

    def closeEvent(self, event):
        if self.checking:
            self.scan_cancel.set()
            self.scan_status.setText('Cancelling Data Check. Close again after it stops.')
            event.ignore()
            return
        if self.job.active or self.preparing:
            self.error('A job is running. Stop the analysis, or wait for preparation or installation to finish before closing.')
            event.ignore()
            return
        event.accept()
        self.viewer.terrain.shutdown()



def open_local_guide():
    from satellite_studio_v4.input.language import active_language
    lang = getattr(active_language(), 'lang', 'ko')
    url=QUrl.fromLocalFile(str(resource_root() / 'Guide-v11.html'))
    url.setQuery('lang='+lang)
    url.setFragment('guide')
    QDesktopServices.openUrl(url)
