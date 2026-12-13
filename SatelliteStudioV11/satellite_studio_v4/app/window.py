"""V8 application namespace with an observable, app-local agent connection."""
from pathlib import Path
from PySide6.QtCore import QSettings,QTimer,QUrl,Qt
from PySide6.QtGui import QDesktopServices,QAction,QKeySequence
from PySide6.QtWidgets import QLabel,QPushButton,QWidget
from satellite_studio_v4.input.window import Window as V2Window
from satellite_studio_v4.analysis.window import Window as V3Window
from .library import default_project_root
from . import __version__

STYLE='''
QListWidget#v4Navigation { background:transparent; border:0; padding:4px; outline:0; font-size:13px; }
QListWidget#v4Navigation::item { padding:12px 8px; margin:0; border:1px solid transparent; border-radius:4px; }
QListWidget#v4Navigation::item:selected { background:#21405c; color:#e4f3ff; border:1px solid transparent; }
QListWidget#cloudResults { padding:4px; outline:0; }
QListWidget#cloudResults::item { padding:10px; margin:0; border:1px solid transparent; border-radius:4px; }
QListWidget#cloudResults::item:selected { background:#203b5a; color:#e4edf8; border:1px solid transparent; }
QLabel#v4PageTitle { font-size:23px; font-weight:600; padding:4px 0; }
QLabel#v4InspectorTitle { font-size:16px; font-weight:600; }
QStackedWidget#v4Inspector { border:1px solid #294059; border-radius:8px; }
QPushButton#v4ToolsToggle { min-width:80px; }
QLabel#v4SelectionStatus { color:#80b9d5; padding:4px 8px; font-size:12px; }
QTabWidget#v4InputTabs::pane { border:0; }
'''


class Window(V3Window):
    def __init__(self,state=None):
        from .theme import install as install_theme
        install_theme()
        from .lifecycle_guard import apply as apply_lifecycle_guard
        apply_lifecycle_guard()
        from .engine_install import apply
        apply()
        from satellite_studio_v4.platform import insar_adapter
        if not getattr(insar_adapter.BootstrapSettings,'_v4_namespace',False):
            class V4Settings(insar_adapter.BootstrapSettings):
                _v4_namespace=True
                def __init__(self,*args,**kwargs):super().__init__('SatelliteStudioV11','InSAR')
            insar_adapter.BootstrapSettings=V4Settings
        V2Window.__init__(self,state or QSettings('SatelliteStudioV11','Platform'))
        self.setMinimumHeight(680)
        self.setWindowTitle('Satellite Studio · Version 11.0.0')
        self.hub.location.setText(str(default_project_root()));self.hub.location.setReadOnly(True)
        parent=self.hub.location.parentWidget()
        for button in parent.findChildren(QPushButton):
            if button.text().strip() in ('…','...','Browse','Browse…','찾아보기'):button.hide()
        version=self.hub.findChild(QLabel,'hubVersion')
        if version:version.setText('Version 11.0.0');version.setProperty('localeKeep',True)
        from .theme import style as theme_style
        self.setStyleSheet(self.styleSheet()+theme_style(STYLE))
        self._focus=False;self._focus_widgets=[]
        action=QAction('집중 보기 종료',self);action.setShortcut(QKeySequence('Escape'));action.triggered.connect(lambda:self.set_focus_view(False));self.addAction(action)
        cloud=QPushButton('최근 작업물');cloud.setMinimumHeight(40);cloud.clicked.connect(self.show_cloud)
        content=self.hub.findChild(QWidget,'hubContent')
        if content and content.layout():content.layout().addWidget(cloud)
        else:
            cloud.setParent(self.hub);cloud.setGeometry(40,78,260,40)
        self.v4_cloud_button=cloud
        self._v4_deferred_save=0
        self._v4_deleting_projects=set()
        from .minimal_storage import hide_project_save_actions
        hide_project_save_actions(self)
        from .localization import install as install_localization
        install_localization(self)
        from .selector_popups import install as install_selector_popups
        install_selector_popups(self)
        self.engine_connection_badge = QLabel(self)
        self.engine_connection_badge.setObjectName('engineConnectionBadge')
        self.engine_connection_badge.setProperty('localeKeep', True)
        self.engine_connection_badge.setProperty('localeRawContent', True)
        self.engine_connection_badge.setTextFormat(Qt.TextFormat.RichText)
        self.engine_connection_badge.setStyleSheet('font-size:11px;padding:3px 12px;background:transparent;')
        self.menuBar().setCornerWidget(self.engine_connection_badge, Qt.Corner.TopRightCorner)
        self._engine_badge_timer = QTimer(self)
        self._engine_badge_timer.setInterval(500)
        self._engine_badge_timer.timeout.connect(self.refresh_engine_connection_badge)
        self._engine_badge_timer.start()
        self.language.changed.connect(self.refresh_engine_connection_badge)
        self.update_actions()
        from .agent_optional import install_for_window as install_agent_connection
        self.agent_connection = install_agent_connection(self)
        from .panel_splitter import protect_central_viewport
        protect_central_viewport(self)

    def update_actions(self):
        super().update_actions()
        if hasattr(self, 'engine_connection_badge'):
            editor_visible = self.shell.currentIndex() == 1
            for action in self.menuBar().actions():
                action.setVisible(editor_visible)
            self.menuBar().setVisible(editor_visible)
            self.refresh_engine_connection_badge()

    def refresh_engine_connection_badge(self):
        from satellite_studio_v4.platform.insar_adapter import InSARWorkspace
        workspace = self.insar if self.project and self.shell.currentIndex() == 1 else None
        state = 'disconnected'
        if workspace is not None:
            if InSARWorkspace._engine_install_owner is workspace:
                state = 'installing'
            elif getattr(workspace, 'catalog_loading', False):
                state = 'connecting'
            elif getattr(workspace, 'python', None):
                state = 'connected'
        labels = {
            'disconnected': ('미연결', 'Disconnected', '未接続', '#808080'),
            'connecting': ('연결 중', 'Connecting', '接続中', '#a5742f'),
            'installing': ('설치 중', 'Installing', 'インストール中', '#a5742f'),
            'connected': ('연결됨', 'Connected', '接続済み', '#248272'),
        }
        korean, english, japanese, color = labels[state]
        code = getattr(getattr(self, 'language', None), 'lang', 'ko')
        text = 'MintPy ' + (japanese if code == 'ja' else self._save_text(korean, english))
        badge = self.engine_connection_badge
        badge.setProperty('connectionState', state)
        badge.setText(f'<span style="color:{color}">●</span> {text}')
        badge.setAccessibleName(text)
        selected = getattr(workspace, 'python', None)
        field = getattr(workspace, 'python_path', None)
        if not selected and field is not None:
            selected = field.text().strip()
        tooltip = text + '\n' + str(selected) if selected else text
        badge.setToolTip(tooltip)
        connection = getattr(self, 'agent_connection', None)
        if connection and hasattr(connection, 'fit_badges'):
            connection.fit_badges()

    def create_project(self,name,parent=None,module='insar'):
        if self._cloud_delete_busy():return
        fixed=default_project_root();fixed.mkdir(parents=True,exist_ok=True)
        V2Window.create_project(self,name,str(fixed),module)
        if self.project:
            self.project.data['application_version']=__version__;self.project.save()

    def bind(self,project):
        if self._cloud_delete_busy():return
        if str(project.path).casefold() in getattr(self,'_v4_closing_workspaces',{}):
            self.statusBar().showMessage(self._save_text('이 프로젝트의 작업을 중단하는 중입니다.','Stopping this project’s work.'));return
        # The preserved V2/V3 adapters reparent pages before V11 installs its
        # final shell. Do not paint those intermediate layouts on a live window.
        updates=self.updatesEnabled();self.setUpdatesEnabled(False)
        try:
            self.set_focus_view(False)
            V3Window.bind(self,project)
            from .engine_install import decorate_help
            decorate_help(self.insar)
            if project.data.get('module') in ('insar','moran'):
                from .workflow import install
                install(self.insar,self)
            elif project.data.get('module')=='nisar':
                from .nisar_workflow import install
                install(self.insar,self)
            self.setWindowTitle('Satellite Studio · Version 11.0.0 · '+project.data['name'])
            from .theme import style as theme_style
            style=self.styleSheet().split('QListWidget#v4Navigation')[0].rstrip()+theme_style(STYLE)
            if self.styleSheet()!=style:self.setStyleSheet(style)
            self.v4_localization.refresh()
        finally:self.setUpdatesEnabled(updates)

    def theme_extension(self):
        from .theme import style
        return style(STYLE)

    def change_theme(self,index):
        super().change_theme(index)
        from .theme import style as theme_style,apply_list_style
        for widget in self.findChildren(QWidget):
            if widget.property('v4ListStyle'):apply_list_style(widget,widget.property('v4ListStyle')=='navigation')

        connection = getattr(self, 'agent_connection', None)
        for chat in (getattr(connection, 'chat', None), getattr(connection, 'claude_chat', None)):
            if chat is not None:
                chat.update_title()

    def load_project(self,path):
        if not path:return
        if self._cloud_delete_busy():return
        selected=Path(path).resolve()
        if selected.is_dir():selected=selected/'project.json'
        return V2Window.load_project(self,str(selected))

    def can_switch(self):
        return not self._cloud_delete_busy()

    def save(self):
        # Project metadata is captured by the analysis workflow itself.
        return

    def save_all(self):return

    def sync_external_saved(self,*_):return False

    def _save_text(self,ko,en):
        code = getattr(getattr(self, 'language', None), 'lang', 'ko')
        if code == 'ja':
            from .localization import translate
            return translate(ko, 'ja')
        return en if code == 'en' else ko

    def closeEvent(self,event):
        event.ignore()
        if getattr(self,'_v4_close_request',None) is None:
            from .shutdown import CloseRequest
            self._v4_close_request=CloseRequest(self)

    def close_project(self):
        from .shutdown import close_project
        close_project(self)

    def show_cloud(self):
        if self.insar and hasattr(self.insar,'v4_go'):
            self.show_insar();self.insar.v4_go('cloud');return
        from .cloud_view import CloudView
        from PySide6.QtWidgets import QDialog,QVBoxLayout
        dialog=QDialog(self);dialog.setWindowTitle('최근 작업물');dialog.resize(1300,820);layout=QVBoxLayout(dialog)
        cloud=CloudView(default_project_root());self._configure_cloud_view(cloud,connect_resume=False);layout.addWidget(cloud)
        def opened(project,result):dialog.accept();QTimer.singleShot(0,lambda:self.open_cloud_result(project,result))
        def resumed(project,result):dialog.accept();QTimer.singleShot(0,lambda:self.open_cloud_project(project,result))
        cloud.open_result.connect(opened);cloud.resume_project.connect(resumed);dialog.exec()

    def _configure_cloud_view(self,cloud,connect_resume=True):
        cloud.delete_guard=self._cloud_delete_guard
        from .delete_session import prepare
        cloud.prepare_delete=lambda manifest:prepare(self,manifest)
        cloud.project_delete_started.connect(self._cloud_delete_started)
        cloud.project_delete_finished.connect(self._cloud_delete_finished)
        if connect_resume:cloud.resume_project.connect(self.open_cloud_project, Qt.ConnectionType.QueuedConnection)

    def _cloud_delete_started(self,manifest):
        self._v4_deleting_projects.add(str(Path(manifest).resolve()).casefold())

    def _cloud_delete_finished(self,manifest,success):
        self._v4_deleting_projects.discard(str(Path(manifest).resolve()).casefold())
        from .delete_session import finished
        finished(self,manifest,success)
        if success:self.refresh_recent()

    def _cloud_delete_busy(self):
        if not getattr(self,'_v4_deleting_projects',None):return False
        self.statusBar().showMessage(self._save_text('프로젝트 삭제가 끝난 뒤 전환하거나 닫으세요.',
                                                    'Wait for project deletion before switching or closing.'))
        return True

    def _cloud_delete_guard(self,project_path,target,scope):
        """Validate before confirmation; owned work is drained after approval."""
        if getattr(self,'_v4_deleting_projects',None):
            return self._save_text('진행 중인 프로젝트 삭제가 끝날 때까지 기다리세요.',
                                   'Wait for the current project deletion to finish.')
        try:
            manifest=Path(project_path).resolve();folder=Path(target).resolve()
        except (OSError,ValueError):return self._save_text('프로젝트 경로를 확인할 수 없습니다.','The project path could not be verified.')
        if scope!='project' or manifest.name!='project.json' or folder!=manifest.parent:
            return self._save_text('프로젝트 삭제 경로가 일치하지 않습니다.','The project deletion paths do not match.')
        from .library_delete import other_v4_instances
        try:other_instances=other_v4_instances()
        except OSError:
            return self._save_text('다른 V11 실행 상태를 확인할 수 없습니다. 다른 창을 닫고 다시 시도하세요.',
                                   'Unable to verify other V11 processes. Close other windows and try again.')
        if other_instances:
            return self._save_text('다른 V11 창을 닫은 뒤 프로젝트를 삭제하세요.',
                                   'Close the other V11 window before deleting a project.')
        return ''

    def open_cloud_project(self,project_path,result_path=''):
        """Resume one project without replacing edits in an open workspace."""
        if not project_path or not self.can_switch():return
        manifest=Path(project_path).resolve()
        session=next(((project,workspace) for project,workspace in self.sessions.values()
                      if Path(project.path).resolve()==manifest),None)
        if session is None:
            # A fresh workspace restores the saved checkpoint (and newer draft)
            # through the same verified result loader as explicit result opens.
            self.open_cloud_result(str(manifest),result_path);return
        project,workspace=session
        if self.insar is not workspace:self.bind(project)
        if self.insar is not workspace:return
        self.show_insar()
        if not hasattr(workspace,'v4_go'):return
        panel=getattr(workspace,'v3_plates',None)
        palette=getattr(workspace,'v4_palette',None)
        catalog=getattr(workspace,'v4_result_catalog',None)
        if getattr(panel,'grid',None) is not None and getattr(panel,'grouping',None) is not None:
            workspace.v4_go('plates')
        elif getattr(palette,'grid',None) is not None:
            workspace.v4_go('palette')
        elif getattr(catalog,'_loaded',None) is not None:
            workspace.v4_go('spatial_results')
        elif getattr(getattr(workspace,'viewer',None),'info',None) is not None:
            key='soil_results' if hasattr(workspace,'v7_show_result_kind') and getattr(workspace,'viewing_moisture',False) else 'results'
            workspace.v4_go(key)
        else:workspace.v4_go('input')

    def open_cloud_result(self,project_path,result_path):
        if not self.can_switch():return
        manifest=Path(project_path).resolve()
        if not self.project or self.insar is None or self.project.path.resolve()!=manifest:
            self.load_project(project_path)
        else:
            self.show_insar()
        if not self.project or str(self.project.path.resolve()).casefold()!=str(Path(project_path).resolve()).casefold():return
        if not result_path:return
        path=Path(result_path)
        if not path.is_file():self.error('결과 파일을 찾을 수 없습니다. 클라우드를 새로고침하세요.');return
        w=self.insar
        try:
            if path.suffix.lower()=='.npz' and hasattr(w,'v4_result_catalog'):
                store=w.v4_spatial_workflow.store
                if path.resolve().parent!=store.root.resolve():raise ValueError('이 프로젝트의 공간분석 저장 파일이 아닙니다.')
                store.header(path.stem)
                catalog=w.v4_result_catalog;catalog.refresh()
                index=catalog.choice.findData(path.stem)
                if index<0:raise ValueError('저장 결과 목록에서 해당 작업을 찾을 수 없습니다.')
                if catalog.choice.currentIndex()==index:catalog.selected()
                else:catalog.choice.setCurrentIndex(index)
                w.v4_go('spatial_results');return
            if hasattr(w,'v3_results'):
                import h5py
                component=''
                if path.suffix.lower() in ('.h5','.he5','.hdf5'):
                    with h5py.File(path,'r') as f:
                        raw=f.attrs.get('V3_COMPONENT','');component=raw.decode() if isinstance(raw,bytes) else str(raw)
                if component in ('up','east'):
                    w.v3_multi.load_result(path.parent);w.v3_results.pending=component
                else:
                    # Keep the explicitly chosen run; automatic preferred-source
                    # restoration must not replace it with the latest track.
                    from satellite_studio_v4.core.result_files import discover_results
                    root,files=discover_results(path)
                    w.v4_result_ui.invalidate_series();w.v3_results.key='current';w.viewer.set_result_files(files,root,selected=path);w.viewer.open_file(str(path))
                if hasattr(w,'v4_result_catalog'):w.v4_result_catalog.select_basic()
                key='soil_results' if hasattr(w,'v7_show_result_kind') and getattr(w,'_v7_opening_kind','')=='soil' else 'results'
                w.v4_go(key)
            else:w.load_results(path);self.show_insar(2)
        except Exception as exc:self.error(str(exc))

    def show_spatial(self):
        if self.insar and hasattr(self.insar,'v4_go'):self.show_insar();self.insar.v4_go('spatial')
        else:V2Window.show_spatial(self)

    def set_focus_view(self,enabled):
        if not hasattr(self,'_focus'):return
        enabled=bool(enabled)
        if enabled==self._focus:return
        self._focus=enabled
        if enabled:
            widgets=[self.menuBar(),self.statusBar(),self.project_label.parentWidget()]
            if self.insar and hasattr(self.insar,'v4_sidebar'):widgets.append(self.insar.v4_sidebar)
            if self.insar and hasattr(self.insar,'v4_result_catalog'):
                widgets.extend([self.insar.v4_result_catalog.toolbar,self.insar.v4_result_ui.context])
            self._focus_widgets=[(widget,widget.isVisible()) for widget in widgets]
            for widget,_ in self._focus_widgets:widget.hide()
        else:
            for widget,visible in self._focus_widgets:widget.setVisible(visible)
            self._focus_widgets=[]
        if self.insar and hasattr(self.insar,'v4_result_ui'):
            button=self.insar.v4_result_ui.focus;blocked=button.blockSignals(True);button.setChecked(enabled);button.setText('집중 보기 종료' if enabled else '집중 보기');button.blockSignals(blocked)

    def open_guide(self):
        import sys
        root=Path(sys._MEIPASS) if getattr(sys,'frozen',False) else Path(__file__).resolve().parents[2]
        url = QUrl.fromLocalFile(str(root/'Guide-v11.html'))
        url.setQuery('lang=' + self.language.lang)
        # Qt's Windows backend sends local URLs with a fragment directly to the browser.
        url.setFragment('guide')
        QDesktopServices.openUrl(url)
