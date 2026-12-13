"""Drain an owned workspace before recycling it, without destroying live workers."""
from pathlib import Path
from PySide6.QtCore import QTimer
from .cloud_view import CloudView


def prepare(window, manifest):
    key=str(Path(manifest).resolve()).casefold()
    held=getattr(window,'_v4_delete_sessions',None)
    if held is None:held={};window._v4_delete_sessions=held
    if key not in held:
        session=next(((session_key,p,w) for session_key,(p,w) in window.sessions.items()
                      if str(Path(p.path).resolve()).casefold()==key),None)
        held[key]={'session':session,'started':False,'closed':False}
    state=held[key]
    # Copies cannot be interrupted halfway. Queuing the deletion keeps the UI
    # responsive and prevents a second click/confirmation after the copy ends.
    if (getattr(window,'_importing_project',False) or
        any(obj and obj.busy() for obj in (getattr(window,'v4_save_as',None),getattr(window,'v4_external_sync',None))) or
        getattr(getattr(window,'project_files',None),'job',None) is not None):return False
    from satellite_studio_v4.platform import persistence
    if state['session'] is None:return not persistence.pending()
    _,project,w=state['session']
    flow=getattr(w,'v4_spatial_workflow',None)
    if not state['started']:
        state['started']=True
        w.setEnabled(False)
        if flow:flow.poll.stop();flow.flush()
        panel=getattr(w,'v3_plates',None)
        if panel:panel.cancel()
        job=getattr(w,'job',None)
        if job and getattr(job,'active',False):
            cancel=getattr(job,'cancel',None) or getattr(job,'stop',None)
            if cancel:cancel()
            else:
                button=getattr(w,'stop',None)
                if button:button.clicked.emit()
        button=getattr(w,'cancel_check',None)
        if button and getattr(w,'checking',False):button.clicked.emit()
        for research in (getattr(w,'research',None),getattr(w,'v3_terrain_research',None)):
            if research is None:continue
            cancel=getattr(research,'cancel',None)
            if callable(cancel):cancel()
            for download in getattr(research,'downloads',[]):
                if not download.isFinished():download.cancel()
    # Includes engine completion callbacks, queued spatial saves and loading.
    # Non-cancellable computations finish normally; no QThread is terminated.
    if flow:flow.flush()
    if w.busy() or getattr(w.viewer,'v2_pending',0):return False
    if getattr(getattr(w,'v4_result_catalog',None),'pending_reads',0):return False
    for cloud in window.findChildren(CloudView):
        if cloud._scan is not None or cloud._inspect is not None:return False
    if not state['closed']:
        w.shutdown()
        state['closed']=True
        # Retain the QObject until CloudView's completion slot returns. The
        # initiating cloud page can be a child of this very workspace.
        window.sessions.pop(state['session'][0],None)
    # Project.save uses a separate JSON writer pool, beyond workspace.busy().
    # Never let a queued manifest write recreate the recycled folder.
    if persistence.pending():return False
    return True


def finished(window,manifest,success):
    key=str(Path(manifest).resolve()).casefold()
    state=getattr(window,'_v4_delete_sessions',{}).pop(key,None)
    if not state or state['session'] is None:return
    _,project,w=state['session']
    if not state['closed']:
        w.setEnabled(True)
        flow=getattr(w,'v4_spatial_workflow',None)
        if flow:flow.poll.start()
        return
    def release():
        current=window.insar is w
        window.session_stack.removeWidget(w);w.deleteLater()
        if current:window.insar=window.project=None
        window.refresh_switcher()
        if not success and project.path.is_file():window.bind(project)
        elif current:
            if window.sessions:window.bind(next(iter(window.sessions.values()))[0])
            else:window.show_launcher()
    QTimer.singleShot(0,release)
