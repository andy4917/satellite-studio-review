from __future__ import annotations
from satellite_studio_v4.core.folder_picker import choose_directory
import json
import sys
from pathlib import Path
from PySide6.QtCore import Qt, QSettings, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QLabel,
    QPushButton, QTabWidget, QSplitter, QTreeWidget, QTreeWidgetItem, QPlainTextEdit,
    QFileDialog, QMessageBox, QInputDialog, QFormLayout, QComboBox, QLineEdit, QGroupBox, QStackedWidget)
from .project import Project
from .inspector import inspect
from .modules import MODULES
from .insar_adapter import InSARWorkspace
from .project_hub import ProjectHub
from .workspace_menus import WorkspaceMenus
from satellite_studio_v4.core.jobs import background

from .presentation import VERSION, style_tables, configure_app, register_surface, apply_theme


class EarthPlatformWindow(WorkspaceMenus, QMainWindow):
    def __init__(self, project_parent=None, state=None):
        super().__init__()
        self.project = None
        self.insar = None
        self.sessions = {}
        self.inspecting = False
        self.state = state if state is not None else QSettings('SatelliteStudioPrototype', 'Platform')
        self.setWindowTitle('Satellite Studio · '+VERSION)
        self.resize(1440, 940)
        self.setMinimumSize(1080, 740)
        from PySide6.QtWidgets import QApplication
        configure_app(QApplication.instance(), self.state.value('appearance/theme', 'dark'))
        register_surface(self)
        self.shell = QStackedWidget()
        self.setCentralWidget(self.shell)
        parent_path = project_parent or self.state.value('project_parent', str(Path.home()/'Documents/SatelliteStudioPrototype/Projects'))
        self.hub = ProjectHub(parent_path)
        self.hub.create_requested.connect(self.create_project)
        self.hub.open_requested.connect(self.load_project)
        self.hub.browse_requested.connect(self.open_project)
        self.shell.addWidget(self.hub)
        central = QWidget()
        self.shell.addWidget(central)
        layout = QVBoxLayout(central)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        bar = QWidget()
        bar.setObjectName('workspaceHeader')
        header = QHBoxLayout(bar)
        header.setContentsMargins(12, 6, 12, 6)
        self.project_label = QLabel('Project Workspace')
        header.addWidget(self.project_label)
        header.addStretch()
        self.project_switcher = QComboBox()
        self.project_switcher.setMinimumWidth(250)
        self.project_switcher.setToolTip('Switch between open projects. Their workspaces stay in memory.')
        self.project_switcher.activated.connect(lambda index: self.load_project(self.project_switcher.itemData(index)))
        header.addWidget(self.project_switcher)
        self.button(header, 'Assets', self.show_assets)
        self.button(header, 'Start Screen', self.show_launcher)
        self.theme_picker = QComboBox(); self.theme_picker.setObjectName('themePicker')
        self.theme_picker.setAccessibleName('Appearance mode')
        self.theme_picker.addItem('Dark mode', 'dark'); self.theme_picker.addItem('White mode', 'light')
        self.theme_picker.setCurrentIndex(1 if self.state.value('appearance/theme', 'dark') == 'light' else 0)
        self.theme_picker.currentIndexChanged.connect(self.change_theme)
        header.addWidget(self.theme_picker)
        layout.addWidget(bar)
        self.tabs = QStackedWidget()
        layout.addWidget(self.tabs, 1)
        self.tabs.addWidget(self.home_page())
        self.session_stack = QStackedWidget()
        self.tabs.addWidget(self.session_stack)
        self.tabs.addWidget(self.modules_page())
        self.statusBar().showMessage('Create or open a project to begin.')
        self.build_menus()
        self.refresh_recent()
        style_tables(self)
        self.shell.setCurrentIndex(0)

    def change_theme(self, index):
        mode = self.theme_picker.itemData(index)
        apply_theme(self, mode)
        self.state.setValue('appearance/theme', mode)
        self.state.sync()

    def button(self, row, text, fn, primary=False):
        b = QPushButton(text)
        if primary:
            b.setObjectName('primary')
        b.clicked.connect(fn)
        row.addWidget(b)
        return b

    def home_page(self):
        page = QWidget()
        page.setObjectName('home')
        lay = QVBoxLayout(page)
        lay.setContentsMargins(24, 20, 24, 18)
        lay.setSpacing(12)
        title = QLabel('Project assets')
        title.setObjectName('heading')
        lay.addWidget(title)
        note = QLabel('Metadata inspection does not establish analysis readiness.')
        note.setWordWrap(True)
        note.setObjectName('muted')
        lay.addWidget(note)
        row = QHBoxLayout()
        self.button(row, 'New Project', self.new_project, True)
        self.button(row, 'Open Project', self.open_project)
        self.recent = QComboBox()
        self.recent.setMinimumWidth(220)
        row.addWidget(self.recent, 1)
        self.button(row, 'Open Recent', self.open_recent)
        self.button(row, 'Save Project', self.save)
        self.button(row, 'Project Folder', self.open_folder)
        lay.addLayout(row)
        row = QHBoxLayout()
        self.link_file = self.button(row, 'Link Data File', self.import_file)
        self.link_folder = self.button(row, 'Link Input Folder', self.import_folder)
        self.button(row, 'Reinspect Selected', self.reinspect)
        self.button(row, 'Locate Missing File', self.relocate)
        self.button(row, 'Open in InSAR', self.open_dataset, True)
        lay.addLayout(row)
        split = QSplitter(Qt.Orientation.Horizontal)
        self.datasets = QTreeWidget()
        self.datasets.setHeaderLabels(['Dataset / folder', 'Format', 'Metadata / file state'])
        self.datasets.itemSelectionChanged.connect(self.show_dataset)
        self.datasets.itemDoubleClicked.connect(lambda *_: self.open_dataset())
        split.addWidget(self.datasets)
        self.metadata = QPlainTextEdit()
        self.metadata.setReadOnly(True)
        self.metadata.setPlaceholderText('Select a dataset')
        split.addWidget(self.metadata)
        split.setSizes([720, 560])
        lay.addWidget(split, 3)
        bottom = QSplitter(Qt.Orientation.Horizontal)
        runbox = QGroupBox('Execution records')
        runlayout = QVBoxLayout(runbox)
        self.runs = QTreeWidget()
        from .history_menu import install_history_menu
        install_history_menu(self.runs,self.erasable_runs,self.erase_runs,self.restore_runs,
                             lambda:self.project and any(r.get('erased') for r in self.project.data['runs']))
        self.runs.setHeaderLabels(['Tool', 'State', 'Started (UTC)'])
        self.runs.itemSelectionChanged.connect(self.show_run)
        runlayout.addWidget(self.runs)
        bottom.addWidget(runbox)
        resultbox = QGroupBox('Results')
        resultlayout = QVBoxLayout(resultbox)
        self.result_tree = QTreeWidget()
        self.result_tree.setHeaderLabels(['Result', 'File state', 'Origin'])
        self.result_tree.itemDoubleClicked.connect(self.open_result)
        resultlayout.addWidget(self.result_tree)
        self.button(resultlayout, 'Register Result Files', self.register_results)
        bottom.addWidget(resultbox)
        lay.addWidget(bottom, 2)
        self.activity = QLabel('No project open')
        self.activity.setWordWrap(True)
        lay.addWidget(self.activity)
        return page


    def modules_page(self):
        page = QWidget()
        page.setObjectName('home')
        lay = QVBoxLayout(page)
        title = QLabel('Modules')
        title.setObjectName('heading')
        lay.addWidget(title)
        table = QTreeWidget()
        table.setHeaderLabels(['Module', 'State', 'Scope'])
        for module in MODULES:
            table.addTopLevelItem(QTreeWidgetItem([module.name, module.state, module.description]))
        table.setColumnWidth(0, 210)
        table.setColumnWidth(1, 140)
        table.setWordWrap(True)
        lay.addWidget(table)
        note = QLabel('Version 1.0 supports InSAR workflows and Moran spatial analysis.\nNISAR is coming soon; no NISAR data processing is available in this release.')
        note.setWordWrap(True)
        lay.addWidget(note)
        return page

    def error(self, exc):
        QMessageBox.warning(self, 'Satellite Studio', str(exc))

    def require_project(self):
        if self.project:
            return True
        self.show_launcher()
        return False

    def can_switch(self):
        if self.inspecting:
            self.error('Wait for metadata inspection to finish before changing projects.')
            return False
        return True

    def new_project(self):
        self.show_launcher()
        self.hub.name.setFocus()

    def show_launcher(self):
        try:
            if self.insar: self.insar.capture()
        except Exception as exc:
            self.error(exc)
            return
        self.refresh_recent()
        self.hub.validate()
        self.shell.setCurrentIndex(0)
        self.statusBar().showMessage('Create a project or double-click a recent project. Open workspaces stay available in Projects.')
        self.update_actions()

    def create_project(self, name, parent, module='insar'):
        if not self.can_switch(): return
        from .project import validate_project_name
        try:
            validate_project_name(name)
            parent = Path(parent)
            if not parent.is_absolute(): raise ValueError('Choose an absolute save location.')
            target = parent/name
            if target.exists(): raise ValueError('This folder already exists. Choose another name or open its project.json.')
            project = Project.create(target, name, module)
            self.bind(project)
            self.state.setValue('project_parent', str(parent))
            self.hub.name.clear()
        except Exception as exc:
            self.hub.message.setText(str(exc))
            if self.shell.currentIndex() != 0: self.error(exc)

    def open_project(self):
        if not self.can_switch(): return
        path, _ = QFileDialog.getOpenFileName(self, 'Open Project', '', 'Project (project.json)')
        if path: self.load_project(path)

    def open_recent(self):
        if self.can_switch() and self.recent.currentData():
            self.load_project(self.recent.currentData())

    def load_project(self, path):
        if not path or not self.can_switch(): return
        try:
            candidate = Path(path).resolve()
            if candidate.is_dir(): candidate = candidate/'project.json'
            existing = self.sessions.get(str(candidate).casefold())
            self.bind(existing[0] if existing else Project.open(candidate))
        except Exception as exc: self.error(exc)

    def bind(self, project):
        if project.data.get('module', 'insar') != 'insar':
            raise ValueError('This project module is not available in Version 1.0.')
        if self.insar:
            self.insar.capture()
            self.insar.viewer.animation.stop()
            self.insar.viewer.play.setChecked(False)
            if getattr(self.insar.viewer, 'large_dialog', None):
                self.insar.viewer.large_dialog.close()
        key = str(project.path).casefold()
        if key not in self.sessions:
            workspace = InSARWorkspace()
            workspace.setWindowFlags(Qt.WindowType.Widget)
            workspace.setMinimumSize(900, 560)
            brand = workspace.findChild(QLabel, 'brand')
            if brand: brand.setText('InSAR')
            workspace.bind_project(project)
            self.session_stack.addWidget(workspace)
            self.sessions[key] = (project, workspace)
            workspace.run_recorded.connect(self.refresh)
        project, workspace = self.sessions[key]
        self.project = project
        self.insar = workspace
        self.session_stack.setCurrentWidget(workspace)
        self.project_label.setText('InSAR  /  '+project.data['name'])
        self.project_label.setToolTip(str(project.path))
        recent = self.recent_paths()
        self.state.setValue('recent', json.dumps(([str(project.path)] + [p for p in recent if p != str(project.path)])[:12]))
        self.refresh_recent()
        self.refresh_switcher()
        self.refresh()
        self.activity.setText(f'Project: {project.root} · Linked external data is not copied automatically.')
        self.show_insar()
        self.statusBar().showMessage(str(project.root))

    def recent_paths(self):
        try:
            paths = json.loads(str(self.state.value('recent', '[]')))
            return [p for p in paths if isinstance(p, str) and p] if isinstance(paths, list) else []
        except ValueError:
            return []

    def recent_entries(self):
        entries = []
        for path in self.recent_paths():
            try:
                project = Project.open(path)
                entries.append((project.data['name'], path, True))
            except (OSError, ValueError, TypeError, KeyError):
                entries.append((Path(path).parent.name, path, False))
        return entries

    def refresh_recent(self):
        self.recent.clear()
        entries = self.recent_entries()
        for name, path, available in entries:
            self.recent.addItem(name+('' if available else ' (missing)'), path)
        self.hub.set_recent(entries)

    def refresh_switcher(self):
        self.project_switcher.blockSignals(True)
        self.project_switcher.clear()
        for project, workspace in self.sessions.values():
            self.project_switcher.addItem(project.data['name']+' · InSAR', str(project.path))
        if self.project:
            self.project_switcher.setCurrentIndex(self.project_switcher.findData(str(self.project.path)))
        self.project_switcher.blockSignals(False)

    def save_all(self):
        try:
            for project, workspace in self.sessions.values(): workspace.capture()
            self.statusBar().showMessage('All open projects saved.', 5000)
        except Exception as exc: self.error(exc)

    def close_project(self):
        if not self.project: return
        if self.inspecting or self.insar.busy():
            self.error('This project has background work. Stop the analysis or wait before closing it.')
            return
        self.insar.capture()
        key = str(self.project.path).casefold()
        workspace = self.insar
        if getattr(workspace.viewer, 'large_dialog', None): workspace.viewer.large_dialog.close()
        workspace.viewer.animation.stop()
        workspace.viewer.terrain.shutdown()
        workspace.research.shutdown()
        self.session_stack.removeWidget(workspace)
        del self.sessions[key]
        workspace.deleteLater()
        self.project = self.insar = None
        if self.sessions:
            self.bind(next(iter(self.sessions.values()))[0])
        else:
            self.refresh_switcher()
            self.show_launcher()

    def save(self):
        if self.require_project():
            try:
                self.insar.capture()
                self.activity.setText('Project saved. Scientific input files were not changed.')
                self.statusBar().showMessage('Project saved: '+self.project.data['name'], 5000)
            except Exception as exc: self.error(exc)

    def open_folder(self):
        if self.require_project():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.project.root)))

    def import_file(self):
        if not self.require_project(): return
        path, _ = QFileDialog.getOpenFileName(self, 'Link a data file (source remains unchanged)', '', 'All files (*)')
        if path: self.inspect_path(path)

    def import_folder(self):
        if not self.require_project(): return
        path = choose_directory(self, 'Link an input product folder')
        if path:
            self.insar.input_path.setText(path)
            self.insar.nav.setCurrentRow(0)
            self.tabs.setCurrentIndex(1)
            self.inspect_path(path)

    def inspect_path(self, path, replace_id=None):
        if self.inspecting: return
        self.inspecting = True
        self.activity.setText('Reading source metadata...')
        self.link_file.setEnabled(False)
        self.link_folder.setEnabled(False)
        project = self.project
        def done(report):
            try:
                if replace_id:
                    item = next(d for d in project.data['datasets'] if d['id'] == replace_id)
                    item['location'] = project.location(path)
                project.register_dataset(report)
                self.refresh()
                self.activity.setText('Metadata inspection completed. For analysis readiness use InSAR > Check Data > Validate in MintPy.')
            except Exception as exc: self.error(exc)
            finally: finish()
        def finish():
            self.inspecting = False
            self.link_file.setEnabled(True)
            self.link_folder.setEnabled(True)
        def failed(message):
            finish()
            self.activity.setText('Metadata inspection failed; no readiness was granted.')
            self.error(message)
        background(lambda: inspect(path), done, failed)

    def selected_dataset(self):
        item = self.datasets.currentItem()
        return item.data(0, Qt.ItemDataRole.UserRole) if item else None

    def reinspect(self):
        item = self.selected_dataset()
        if item: self.inspect_path(self.project.resolve(item['location']))

    def relocate(self):
        item = self.selected_dataset()
        if not item: return
        if item['inspection']['format'] == 'Folder':
            path = choose_directory(self, 'Locate input folder')
        else:
            path, _ = QFileDialog.getOpenFileName(self, 'Locate data file')
        if path: self.inspect_path(path, item['id'])

    def refresh(self):
        if not self.project: return
        self.datasets.clear()
        for record in self.project.data['datasets']:
            path = self.project.resolve(record['location'])
            report = record['inspection']
            row = QTreeWidgetItem([path.name, report['format'], report['status'] if path.exists() else 'MISSING — locate file'])
            row.setData(0, Qt.ItemDataRole.UserRole, record)
            row.setToolTip(0, str(path))
            self.datasets.addTopLevelItem(row)
        for col in range(3): self.datasets.resizeColumnToContents(col)
        self.runs.clear()
        for run in reversed(self.project.data['runs']):
            if run.get('erased'):continue
            state = run['state']
            if state == 'running' and run['id'] != self.insar.active_run_id:
                state = 'interrupted / status unknown'
            row = QTreeWidgetItem([run['tool'], state, run['started']])
            row.setData(0, Qt.ItemDataRole.UserRole, run)
            self.runs.addTopLevelItem(row)
        self.result_tree.clear()
        from satellite_studio_v4.core.result_labels import result_label
        for result in self.project.data['results']:
            path = self.project.resolve(result['location'])
            state = 'Present (not validated)' if path.is_file() else 'MISSING'
            if path.is_file() and (path.stat().st_size != result['size_bytes'] or path.stat().st_mtime_ns != result['modified_ns']):
                state = 'CHANGED since registration'
            row = QTreeWidgetItem([result_label(str(path)), state, 'Explicit registration' if not result['run_id'] else result['run_id']])
            row.setData(0, Qt.ItemDataRole.UserRole, result)
            row.setToolTip(0, str(path))
            self.result_tree.addTopLevelItem(row)
        self.result_tree.resizeColumnToContents(0)

    def show_dataset(self):
        item = self.selected_dataset()
        if item: self.metadata.setPlainText(json.dumps(item, indent=2, ensure_ascii=False))

    def show_run(self):
        item = self.runs.currentItem()
        if item: self.metadata.setPlainText(json.dumps(item.data(0, Qt.ItemDataRole.UserRole), indent=2, ensure_ascii=False))

    def erasable_runs(self):
        if not self.project:return []
        selected={item.data(0,Qt.ItemDataRole.UserRole)['id'] for item in self.runs.selectedItems()}
        return [r for r in self.project.data['runs'] if r['id'] in selected
                and r.get('state') in ('process_completed','failed','cancelled')]

    def erase_runs(self):
        if not self.project:return
        records=self.erasable_runs()
        for record in records:record['erased']=True
        self.project.save();self.refresh()
        self.metadata.clear()
        self.activity.setText(f'{len(records)} finished run records erased. Input and result files are kept. Right-click to restore.')

    def restore_runs(self):
        if not self.project:return
        for record in self.project.data['runs']:record.pop('erased',None)
        self.project.save();self.refresh()

    def open_dataset(self):
        item = self.selected_dataset()
        if not item or not self.can_switch(): return
        path = self.project.resolve(item['location'])
        if not path.exists(): self.error('Linked data is missing. Use Locate Missing File.'); return
        if path.is_dir():
            self.insar.input_path.setText(str(path))
            self.insar.nav.setCurrentRow(0)
        elif path.suffix.lower() in ('.h5', '.hdf5', '.he5', '.tif', '.tiff'):
            answer = QMessageBox.question(self, 'Open InSAR Viewer', 'The preserved viewer is for Earth / MintPy products.\nOnly continue if this is an appropriate Earth raster or MintPy result.\nOpen this file in the InSAR viewer?')
            if answer != QMessageBox.StandardButton.Yes: return
            self.insar.viewer.open_file(str(path))
            self.insar.nav.setCurrentRow(2)
        else:
            self.error('Use the InSAR tool library for this input type. No compatible viewer was assumed.'); return
        self.tabs.setCurrentIndex(1)

    def register_results(self):
        if not self.require_project(): return
        paths, _ = QFileDialog.getOpenFileNames(self, 'Register existing Earth / MintPy results', str(self.project.root/'analysis'), 'Results (*.h5 *.he5 *.hdf5 *.tif *.tiff *.csv *.png *.pdf *.kmz *.kml)')
        try:
            for path in paths: self.project.register_result(path)
            self.refresh()
        except Exception as exc: self.error(exc)

    def open_result(self, item, column=0):
        result = item.data(0, Qt.ItemDataRole.UserRole)
        path = self.project.resolve(result['location'])
        if not path.is_file(): self.error('The registered result file is missing.'); return
        if path.suffix.lower() in ('.h5', '.hdf5', '.he5', '.tif', '.tiff'):
            self.insar.viewer.open_file(str(path))
            self.insar.nav.setCurrentRow(2)
            self.tabs.setCurrentIndex(1)
        else:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))


    def closeEvent(self, event):
        if self.inspecting or any(workspace.busy() for project, workspace in self.sessions.values()):
            self.error('Wait for current background work or stop the active analysis before closing.')
            event.ignore()
            return
        try:
            for project, workspace in self.sessions.values(): workspace.capture()
        except Exception as exc:
            self.error(exc)
            event.ignore()
            return
        for project, workspace in self.sessions.values():
            if getattr(workspace.viewer, 'large_dialog', None): workspace.viewer.large_dialog.close()
            workspace.viewer.animation.stop()
            workspace.viewer.terrain.shutdown()
            workspace.research.shutdown()
        event.accept()



class PlatformWindow(EarthPlatformWindow):
    """Version 1.0 InSAR and Moran workspace."""
    pass
