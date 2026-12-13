"""Accept close immediately, cancel owned work, then drain bounded cleanup."""
import logging,os,time,subprocess
from PySide6.QtCore import QObject,QTimer,QThreadPool
from PySide6.QtWidgets import QApplication


def cancel_workspace(w):
    w.setEnabled(False)
    flow=getattr(w,'v4_spatial_workflow',None)
    if flow:flow.poll.stop();flow.draft_timer.stop()
    plates=getattr(w,'v3_plates',None)
    if plates:plates.cancel()
    job=getattr(w,'job',None)
    if job and getattr(job,'active',False):
        cancel=getattr(job,'cancel',None) or getattr(job,'stop',None)
        if callable(cancel):cancel()
    button=getattr(w,'cancel_check',None)
    if button and getattr(w,'checking',False):button.clicked.emit()
    for research in (getattr(w,'research',None),getattr(w,'v3_terrain_research',None)):
        if research is None:continue
        for pair in getattr(research,'downloading',{}).values():
            download=pair[0]
            if not download.isFinished():download.cancel()
        for download in getattr(research,'downloads',[]):
            if not download.isFinished():download.cancel()


def ready(w):
    return not (w.busy() or getattr(w.viewer,'v2_pending',0) or
                getattr(getattr(w,'v4_result_catalog',None),'pending_reads',0))


def terminate_owned_process(exit_code=70):
    # Reached only after an explicit application-close request. Non-cancellable
    # native computations must not keep the application alive indefinitely.
    # Kill descendants, never unrelated applications or other Studio windows.
    from .library_delete import _process_snapshot
    try:
        if os.name=='nt':
            for pid,parent,_ in _process_snapshot():
                if parent==os.getpid():
                    try:subprocess.run(['taskkill','/PID',str(pid),'/T','/F'],capture_output=True,
                        timeout=2,creationflags=subprocess.CREATE_NO_WINDOW)
                    except (OSError,subprocess.TimeoutExpired):pass
    finally:
        if os.name=='nt':
            import ctypes
            from ctypes import wintypes
            kernel=ctypes.WinDLL('kernel32',use_last_error=True)
            kernel.GetCurrentProcess.argtypes=[]
            kernel.GetCurrentProcess.restype=wintypes.HANDLE
            kernel.TerminateProcess.argtypes=[wintypes.HANDLE,wintypes.UINT]
            kernel.TerminateProcess.restype=wintypes.BOOL
            kernel.TerminateProcess(kernel.GetCurrentProcess(),exit_code)
        os._exit(exit_code)


def _has_pending_saves(w):
    flow = getattr(w, 'v4_spatial_workflow', None)
    return bool(flow and (getattr(flow, 'writer', None) is not None or getattr(flow, 'queue', ())))


class CloseRequest(QObject):
    def __init__(self,window):
        super().__init__(window);self.window=window;self.started=time.monotonic()
        self.timer=QTimer(self);self.timer.setInterval(100);self.timer.timeout.connect(self.poll)
        self.workspaces=list(dict.fromkeys([w for _,w in window.sessions.values()]+list(getattr(window,'_v4_closing_workspaces',{}).values())))
        QApplication.instance().setQuitOnLastWindowClosed(False)
        window.hide()
        # Late worker failures must not open a modal error dialog during exit.
        window.error=lambda message:logging.info('During close: %s',message)
        for w in self.workspaces:
            timer=getattr(w,'_v4_close_timer',None)
            if timer:timer.stop()
            w.error=lambda message:logging.info('Workspace during close: %s',message)
            try:cancel_workspace(w)
            except Exception:logging.exception('Cancellation during close')
        self.timer.start()

    def poll(self):
        from satellite_studio_v4.platform import persistence
        # Waiting for committed writes must never consume the cleanup deadline.
        # A writer may finish before its GUI-thread completion callback runs.
        saving = (persistence.pending() or bool(getattr(self.window, '_v4_deleting_projects', None))
                  or any(_has_pending_saves(w) for w in self.workspaces))
        if saving:
            self.started = time.monotonic()
            return
        if (not getattr(self.window,'_v4_deleting_projects',None) and
            all(ready(w) for w in self.workspaces) and
            QThreadPool.globalInstance().activeThreadCount()==0 and not persistence.pending()):
            self.timer.stop()
            for w in self.workspaces:
                try:w.shutdown()
                except Exception:logging.exception('Renderer cleanup during close')
            self.window.state.sync()
            QApplication.instance().quit()
        elif time.monotonic()-self.started>=8:
            # Recheck after evaluating readiness in case a callback scheduled a save.
            if persistence.pending() or any(_has_pending_saves(w) for w in self.workspaces):
                self.started = time.monotonic()
                return
            logging.error('Forced exit (70): non-cancellable work still running 8 s after final save')
            self.window.state.sync()
            terminate_owned_process()


def close_project(window):
    w=window.insar
    if w is None:return
    key=str(window.project.path).casefold()
    closing=getattr(window,'_v4_closing_workspaces',None)
    if closing is None:closing={};window._v4_closing_workspaces=closing
    closing[key]=w;window.sessions.pop(key,None)
    cancel_workspace(w)
    window.insar=window.project=None
    window.refresh_switcher();window.show_launcher()
    timer=QTimer(window);timer.setInterval(100)
    w._v4_close_timer=timer
    def release():
        if not ready(w):return
        try:w.shutdown()
        except Exception:logging.exception('Project cleanup');return
        timer.stop();timer.deleteLater();window.session_stack.removeWidget(w);w.deleteLater();closing.pop(key,None)
    timer.timeout.connect(release);timer.start()
