"""Periodic project persistence; one replaceable spatial recovery record per project."""
from datetime import datetime
from PySide6.QtCore import QObject,QTimer
from PySide6.QtGui import QActionGroup
from .library import default_project_root


class AutoSave(QObject):
    def __init__(self,window):
        super().__init__(window);self.window=window;self.timer=QTimer(self)
        self.timer.timeout.connect(self.tick);self.actions={};self.last_error=''
        self.menu=window.editor_menus[0].addMenu('자동 저장')
        self.group=QActionGroup(self);self.group.setExclusive(True)
        for seconds,text in ((60,'1분마다 (기본)'),(30,'30초마다'),(0,'끄기')):
            action=self.menu.addAction(text);action.setCheckable(True);self.group.addAction(action)
            action.triggered.connect(lambda checked=False,value=seconds:self.set_interval(value))
            self.actions[seconds]=action
        try:seconds=int(window.state.value('v4/autosaveSeconds',60))
        except (ValueError,TypeError):seconds=60
        self.set_interval(seconds if seconds in self.actions else 60)

    def set_interval(self,seconds):
        if seconds not in self.actions:raise ValueError('Unsupported autosave interval')
        self.seconds=seconds;self.actions[seconds].setChecked(True)
        self.window.state.setValue('v4/autosaveSeconds',seconds)
        self.timer.stop()
        if seconds:self.timer.start(seconds*1000)

    def tick(self):
        window=self.window
        copying=getattr(window,'v4_save_as',None)
        if getattr(window,'_importing_project',False) or (copying and copying.busy()):return
        if getattr(getattr(window,'project_files',None),'job',None) is not None:return
        for project,workspace in list(window.sessions.values()):
            if str(project.path.resolve()).casefold() in getattr(window,'_v4_deleting_projects',set()):continue
            external=getattr(window,'v4_external_sync',None)
            if external and external.busy(project):continue
            # Workspaces imported from older versions cannot write those originals.
            if not project.root.resolve().is_relative_to(default_project_root().resolve()):continue
            if workspace.busy() or getattr(workspace.viewer,'v2_pending',0):continue
            flow=getattr(workspace,'v4_spatial_workflow',None)
            if flow and (getattr(workspace.spatial,'running',False) or flow._manual_record):continue
            if flow and (flow._checkpoint_restore_pending or flow._checkpoint_restore_failed):continue
            try:
                workspace.capture();project.save()
                record=flow.save_workspace(automatic=True) if flow else None
                self.last_error=''
                if record is None:
                    language=getattr(getattr(window,'language',None),'lang','ko')
                    window.statusBar().showMessage(('자동 저장 완료 · ' if language=='ko' else 'Autosaved · ')+datetime.now().strftime('%H:%M:%S'),5000)
            except Exception as exc:
                self.last_error=str(exc)
                window.statusBar().showMessage('자동 저장 실패 · '+str(exc))


def install(window):
    window.v4_autosave=AutoSave(window)
