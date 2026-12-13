"""Editor navigation and context-aware actions, independent of scientific engines."""
from pathlib import Path
from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QAction, QDesktopServices
from PySide6.QtWidgets import QApplication, QMessageBox

class WorkspaceMenus:
    def build_menus(self):
        bar = self.menuBar()
        bar.setStyleSheet('QMenuBar::item {padding:5px 11px;}')
        self.project_actions = []
        def action(menu, title, fn, shortcut=None, project=False):
            item = QAction(title, self)
            item.triggered.connect(lambda checked=False: fn())
            if shortcut:
                item.setShortcut(shortcut)
            menu.addAction(item)
            if project:
                self.project_actions.append(item)
            return item
        file = bar.addMenu('&File')
        action(file, 'New Project…', self.new_project, 'Ctrl+N')
        action(file, 'Open Project…', self.open_project, 'Ctrl+O')
        file.addSeparator()
        action(file, 'Save Project', self.save, 'Ctrl+S', True)
        action(file, 'Save All Open Projects', self.save_all, 'Ctrl+Shift+S')
        action(file, 'Close Current Project', self.close_project, 'Ctrl+W', True)
        action(file, 'Open Project Folder', self.open_folder, project=True)
        file.addSeparator()
        self.return_to_main_action = action(file, 'Return to Main', self.show_launcher, 'Ctrl+Home')
        action(file, 'Exit', self.close, 'Alt+F4')
        edit = bar.addMenu('&Edit')
        self.edit_actions = {}
        for title, method, shortcut in [('Undo', 'undo', 'Ctrl+Z'), ('Redo', 'redo', 'Ctrl+Y'),
                                        ('Cut', 'cut', 'Ctrl+X'), ('Copy', 'copy', 'Ctrl+C'),
                                        ('Paste', 'paste', 'Ctrl+V'), ('Select All', 'selectAll', 'Ctrl+A')]:
            # The focused editor handles standard keys; menus dispatch without duplicate shortcuts.
            item = action(edit, title+'\t'+shortcut, lambda m=method: self.edit_focused(m))
            self.edit_actions[method] = item
        edit.aboutToShow.connect(self.refresh_edit_actions)
        insert = bar.addMenu('&Insert')
        action(insert, 'Input Data Folder…', self.import_folder, project=True)
        action(insert, 'Data File…', self.import_file, project=True)
        action(insert, 'Result Files…', self.register_results, project=True)
        view = bar.addMenu('&View')
        action(view, 'Data Research', self.show_research, 'Ctrl+0', True)
        for text, index, shortcut in [('Data Input', 0, 'Ctrl+1'), ('MintPy Tools', 1, 'Ctrl+2'),
                                      ('Results Viewer', 2, 'Ctrl+3'), ('Engine & Help', 3, None)]:
            action(view, text, lambda i=index: self.show_insar(i), shortcut, True)
        action(view, 'Project Assets & Run History', self.show_assets, 'Ctrl+4', True)
        action(view, 'Moran 공간분석', self.show_spatial, 'Ctrl+5', True)
        view.addSeparator()
        action(view, 'Expand Result View', self.expand_results, 'F11', True)
        action(view, 'Show / Hide Processing Log', lambda: self.insar.toggle_log(), project=True)
        action(view, 'Toggle Full Screen', self.toggle_fullscreen, 'Ctrl+Shift+F11')
        self.projects_menu = bar.addMenu('&Projects')
        self.projects_menu.aboutToShow.connect(self.refresh_projects_menu)
        help_menu = bar.addMenu('&Help')
        action(help_menu, 'InSAR User Guide', self.open_guide, 'F1')
        action(help_menu, 'Module Roadmap', self.show_roadmap)
        action(help_menu, 'About Satellite Studio', lambda: QMessageBox.information(self, 'Satellite Studio',
            'Satellite Studio 1.0\nInSAR and Moran spatial analysis.\n\nNISAR: 곧 출시 · Coming soon.\nImage: NASA/JPL-Caltech (artist’s concept).'))
        file.aboutToShow.connect(self.update_actions)
        insert.aboutToShow.connect(self.update_actions)
        view.aboutToShow.connect(self.update_actions)
        self.editor_menus=(file,edit,insert,view,self.projects_menu,help_menu)
        self.update_actions()

    def update_actions(self):
        editor_visible = self.shell.currentIndex() == 1
        self.menuBar().setVisible(editor_visible)
        self.statusBar().setVisible(editor_visible)
        active = bool(self.project and self.shell.currentIndex() == 1 and self.tabs.currentIndex() in (0, 1))
        for action in self.project_actions:
            action.setEnabled(active)

    def refresh_edit_actions(self):
        widget = QApplication.focusWidget()
        self.edit_target = widget
        for method, action in self.edit_actions.items():
            editable = callable(getattr(widget, method, None))
            if method in ('cut', 'paste', 'undo', 'redo') and callable(getattr(widget, 'isReadOnly', None)):
                editable = editable and not widget.isReadOnly()
            action.setEnabled(editable)

    def edit_focused(self, method):
        target = getattr(self, 'edit_target', None) or QApplication.focusWidget()
        fn = getattr(target, method, None)
        if callable(fn):
            fn()

    def refresh_projects_menu(self):
        menu = self.projects_menu
        menu.clear()
        title = menu.addAction('OPEN PROJECTS')
        title.setEnabled(False)
        for key, (project, workspace) in self.sessions.items():
            label = project.data['name']+'  ·  InSAR'+('  ·  Running' if workspace.job.active else '')
            item = menu.addAction(label)
            item.setCheckable(True)
            item.setChecked(workspace is self.insar and self.shell.currentIndex() == 1 and self.tabs.currentIndex() in (0, 1))
            item.setToolTip(str(project.path))
            item.triggered.connect(lambda checked=False, p=str(project.path): self.load_project(p))
        if not self.sessions:
            menu.addAction('No open projects').setEnabled(False)
        menu.addSeparator()
        title = menu.addAction('RECENT PROJECTS')
        title.setEnabled(False)
        for name, path, available in self.recent_entries():
            item = menu.addAction(name+'  ·  '+str(Path(path).parent))
            item.setEnabled(available)
            item.triggered.connect(lambda checked=False, p=path: self.load_project(p))
        menu.addSeparator()
        menu.addAction('Project Start Screen', self.show_launcher)

    def show_insar(self, page=None):
        if not self.project:
            self.show_launcher()
            return
        self.shell.setCurrentIndex(1)
        self.tabs.setCurrentIndex(1)
        if page is not None:
            self.insar.workflow_nav.setCurrentRow(page+1)
        self.project_label.setText('InSAR  /  '+self.project.data['name'])
        self.update_actions()

    def show_research(self):
        self.show_insar()
        if self.insar:self.insar.show_research()

    def show_assets(self):
        if not self.require_project(): return
        self.shell.setCurrentIndex(1)
        self.tabs.setCurrentIndex(0)
        self.project_label.setText('Project Assets  /  '+self.project.data['name'])
        self.refresh()
        self.update_actions()


    def show_roadmap(self):
        self.shell.setCurrentIndex(1)
        self.tabs.setCurrentIndex(2)
        self.project_label.setText('Module Roadmap')
        self.update_actions()

    def expand_results(self):
        active=getattr(self,'_studio_expansion',None)
        if active and active.active:active.restore();return
        self.show_insar(2)
        self.insar.viewer.expand_view()

    def show_spatial(self):
        if not self.require_project():return
        if self.project.data.get('module')!='insar':self.statusBar().showMessage('Spatial analysis uses existing InSAR results.');return
        self.show_insar();self.insar.workflow_nav.setCurrentRow(4)

    def toggle_fullscreen(self):
        active=getattr(self,'_studio_expansion',None)
        if active and active.active:active.restore();return
        if self.isFullScreen():
            self.setWindowState(getattr(self,'_normal_screen_state',Qt.WindowState.WindowNoState))
            if hasattr(self,'_normal_screen_geometry'):self.restoreGeometry(self._normal_screen_geometry)
        else:
            self._normal_screen_state=self.windowState();self._normal_screen_geometry=self.saveGeometry();self.showFullScreen()

    def open_guide(self):
        from satellite_studio_v4.core.engine import resource_root
        open_local_guide()



def open_local_guide():
    from satellite_studio_v4.core.engine import resource_root
    from satellite_studio_v4.input.language import active_language
    lang = getattr(active_language(), 'lang', 'ko')
    url=QUrl.fromLocalFile(str(resource_root() / 'Guide-v11.html'))
    url.setQuery('lang='+lang)
    url.setFragment('guide')
    QDesktopServices.openUrl(url)
