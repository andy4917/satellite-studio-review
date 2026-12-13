"""V3 inherits V2 shell, NISAR features and compiled baseline without replacing them."""
from pathlib import Path
from PySide6.QtCore import QSettings,QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QLabel
from satellite_studio_v4.input.window import Window as V2Window
from satellite_studio_v4.input.engine import resources


class Window(V2Window):
    def __init__(self,state=None):
        from .engine_install import apply
        apply()
        super().__init__(state or QSettings('SatelliteStudioV3','Platform'))
        self.setWindowTitle('Satellite Studio · Version 3.0')
        version=self.hub.findChild(QLabel,'hubVersion')
        if version:version.setText('Version 3.0')
        self.hub.location.setText(str(Path.home()/'Documents/SatelliteStudioV3/Projects'))

    def bind(self,project):
        previous=getattr(self,'insar',None)
        multi=getattr(previous,'v3_multi',None)
        if multi:
            multi.save()
            if multi.terrain:multi.terrain.play.setChecked(False)
        super().bind(project)
        from .engine_install import decorate_help
        decorate_help(self.insar)
        if project.data.get('module') in ('insar','moran'):
            from .integration import install
            install(self.insar,project)
        self.setWindowTitle('Satellite Studio · Version 3.0')

    def create_project(self,name,parent,module='insar'):
        super().create_project(name,parent,module)
        if self.project:self.project.data['application_version']='3.0.0';self.project.save()

    def open_guide(self):
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(resources()/'SatelliteStudio-v3.0-VisualScripting.html')))

    def show_insar(self,page=None):
        workspace=getattr(self,'insar',None)
        if workspace is not None and hasattr(workspace,'v3_go'):
            super().show_insar()
            if page is not None:
                key={0:'input',1:'tools',2:'results',3:'help'}.get(page)
                if key:workspace.v3_go(key,legacy=True)
            return
        super().show_insar(page)

    def close_project(self):
        w=getattr(self,'insar',None)
        if w is not None and getattr(w,'v3_multi',None):
            if w.busy():self.error('Wait for the current task before closing this project.');return
            w.v3_multi.save();w.v3_multi.shutdown()
            if getattr(w,'v3_terrain_research',None):w.v3_terrain_research.shutdown()
        super().close_project()

    def closeEvent(self,event):
        if any(getattr(w,'v3_multi',None) and w.v3_multi.task for _,w in self.sessions.values()):
            self.error('Multi-geometry calculation is still running. Wait for completion before closing.');event.ignore();return
        super().closeEvent(event)
        if event.isAccepted():
            for _,w in self.sessions.values():
                if getattr(w,'v3_multi',None):w.v3_multi.shutdown()
                if getattr(w,'v3_terrain_research',None):w.v3_terrain_research.shutdown()
