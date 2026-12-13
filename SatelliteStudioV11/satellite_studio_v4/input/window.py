from pathlib import Path
from types import MethodType
import json
from PySide6.QtCore import Qt,QSettings,QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QLabel,QPushButton
from satellite_studio_v4.platform.window import EarthPlatformWindow
from satellite_studio_v4.platform.project import Project,validate_project_name
from satellite_studio_v4.platform import presentation
from .workspace import Workspace
from .engine import resources
from .insar_view import install

class Window(EarthPlatformWindow):
    def __init__(self,state=None):
        presentation.VERSION='2.0.0'
        super().__init__(project_parent=str(Path.home()/'Documents/SatelliteStudioV2/Projects'),state=state or QSettings('SatelliteStudioV2','Platform'))
        self.setWindowTitle('Satellite Studio · Version 2.0');self.hub.nisar_mode.setEnabled(True);self.hub.nisar_mode.setText('NISAR')
        self.hub.nisar_mode.setToolTip('GUNW 변위 · SME2 표층수분');self.hub.nisar_mode.clicked.connect(lambda:self.select_nisar())
        self.hub.nisar_mode.setCheckable(True);self.hub.mode_group.addButton(self.hub.nisar_mode)
        old_validate=self.hub.validate;old_submit=self.hub.submit
        def validate(h):
            mode=h.module
            if mode=='nisar':h.module='insar'
            try:old_validate()
            finally:h.module=mode
        self.hub.validate=MethodType(validate,self.hub)
        self.hub.name.textChanged.connect(self.hub.validate)
        self.hub.location.textChanged.connect(self.hub.validate)
        self.hub.create.clicked.disconnect()
        self.hub.create.clicked.connect(lambda:self.create_project(self.hub.name.text(),self.hub.location.text(),self.hub.module))
        self.hub.name.returnPressed.disconnect();self.hub.name.returnPressed.connect(lambda:self.hub.create.click())
        for label in self.hub.findChildren(QLabel):
            if label.text().strip() in ('Coming soon','곧 출시','준비 중'):label.setText('GUNW · SME2')
        self.refresh_recent()
        from .project_files import ProjectFiles
        self.project_files=ProjectFiles(self)
        self.project_files.refresh()
        from .language import install as install_language
        install_language(self)
    def select_nisar(self):
        self.hub.module='nisar';self.hub.nisar_mode.setChecked(True);self.hub.hero=self.hub.nisar_hero;self.hub.scene_label.setText('NISAR');self.hub.name.setPlaceholderText('NISAR Monitoring');self.hub.validate();self.hub.update()
    def create_project(self,name,parent,module='insar'):
        if module!='nisar':
            super().create_project(name,parent,module)
            if self.project:self.project.data['application_version']='2.0.0';self.project.save()
            return
        try:
            if not self.can_switch():return
            validate_project_name(name);parent=Path(parent)
            if not parent.is_absolute():raise ValueError('프로젝트 저장 폴더를 선택하세요.')
            target=parent/name
            if target.exists():raise ValueError('이미 있는 프로젝트 폴더입니다. 다른 이름을 사용하세요.')
            project=Project.create(target,name,'insar');project.data.update(module='nisar',application_version='2.0.0');project.save();self.bind(project);self.hub.name.clear()
        except Exception as e:self.hub.message.setText(str(e));self.hub.message.show()
    def load_project(self,path):
        if not path or not self.can_switch():return
        try:
            p=Path(path).resolve();p=p/'project.json' if p.is_dir() else p
            data=json.loads(p.read_text(encoding='utf-8'))
            if data.get('module')=='nisar':
                if data.get('schema_version')!=1 or any(k not in data for k in ('id','name','datasets','runs','results','insar_settings')):raise ValueError('잘못된 프로젝트 파일입니다.')
                self.bind(self.sessions[str(p).casefold()][0] if str(p).casefold() in self.sessions else Project(p,data))
            else:super().load_project(path)
        except Exception as e:self.error(e)
    def bind(self,project):
        if project.data.get('module')!='nisar':
            super().bind(project);install(self.insar.viewer)
            from .spatial_view import install as install_spatial
            install_spatial(self.insar.spatial)
            for button in self.insar.findChildren(QPushButton):
                if button.text()=='User Guide' and not button.property('v2Guide'):
                    button.clicked.disconnect();button.clicked.connect(self.open_guide);button.setProperty('v2Guide',True)
            return
        if self.insar:
            self.insar.capture();self.insar.viewer.animation.stop();self.insar.viewer.play.setChecked(False)
        key=str(project.path).casefold()
        if key not in self.sessions:
            workspace=Workspace(project);self.session_stack.addWidget(workspace);self.sessions[key]=(project,workspace);workspace.run_recorded.connect(self.refresh)
        self.project,self.insar=self.sessions[key];self.session_stack.setCurrentWidget(self.insar)
        self.state.setValue('recent',json.dumps(([str(project.path)]+[p for p in self.recent_paths() if p!=str(project.path)])[:12]))
        self.refresh_recent();self.refresh_switcher();self.refresh();self.show_insar();self.statusBar().showMessage(str(project.root))
    def recent_entries(self):
        if hasattr(self,'project_files'):return self.project_files.index.entries(self.recent_paths())
        entries=[]
        for path in self.recent_paths():
            try:
                data=json.loads(Path(path).read_text(encoding='utf-8'));entries.append((data['name'],path,data.get('module') in ('nisar','insar','moran')))
            except Exception:entries.append((Path(path).parent.name,path,False))
        return entries
    def refresh_recent(self):
        super().refresh_recent()
        for i in range(self.hub.recent.count()):
            item=self.hub.recent.item(i)
            try:
                data=json.loads(Path(item.data(Qt.ItemDataRole.UserRole)).read_text(encoding='utf-8'))
                if data.get('module')=='nisar':item.setText(item.text().replace('\nInSAR','\nNISAR'))
            except (OSError,ValueError,TypeError):pass
    def refresh_switcher(self):
        self.project_switcher.blockSignals(True);self.project_switcher.clear()
        for p,w in self.sessions.values():self.project_switcher.addItem(p.data['name']+' · '+p.data.get('module','insar').upper(),str(p.path))
        if self.project:self.project_switcher.setCurrentIndex(self.project_switcher.findData(str(self.project.path)))
        self.project_switcher.blockSignals(False)
    def show_insar(self,page=None):
        if not self.project or self.project.data.get('module')!='nisar':return super().show_insar(page)
        self.shell.setCurrentIndex(1);self.tabs.setCurrentIndex(1);self.project_label.setText('NISAR / '+self.project.data['name'])
        if page is not None:self.insar.workflow_nav.setCurrentRow(5 if page==3 else page+1)
        self.update_actions()
    def show_spatial(self):
        if self.project and self.project.data.get('module')=='nisar':self.show_insar();self.insar.workflow_nav.setCurrentRow(4)
        else:super().show_spatial()
    def expand_results(self):
        if self.project and self.project.data.get('module')=='nisar':
            self.show_insar();self.insar.workflow_nav.setCurrentRow(3)
            (self.insar.native if self.insar.result_tabs.currentIndex()==0 else self.insar.viewer).expand_view()
        else:super().expand_results()
    def open_result(self,item,column=0):
        if not self.project or self.project.data.get('module')!='nisar':return super().open_result(item,column)
        record=item.data(0,Qt.ItemDataRole.UserRole);path=self.project.resolve(record['location'])
        if not path.is_file():self.error('The registered result file is missing.');return
        if path.suffix.lower() in ('.h5','.hdf5','.he5','.tif','.tiff'):
            try:self.insar.load_results(path);self.show_insar()
            except Exception as e:self.error(e)
        else:QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))
    def import_file(self):
        if self.project and self.project.data.get('module')=='nisar':self.insar.choose_files()
        else:super().import_file()
    def import_folder(self):
        if self.project and self.project.data.get('module')=='nisar':self.insar.choose_folder()
        else:super().import_folder()
    def open_guide(self):
        url=QUrl.fromLocalFile(str(resources()/'SatelliteStudio-v2.0-Guide.html'))
        url.setQuery('lang='+getattr(getattr(self,'language',None),'lang','ko'));QDesktopServices.openUrl(url)
    def change_theme(self,index):
        super().change_theme(index)
        from .maps import RasterCanvas
        for canvas in self.findChildren(RasterCanvas):canvas.update_theme()
    def close_project(self):
        if self.project and self.project.data.get('module')=='nisar':
            if self.insar.busy():self.error('실행 중인 작업을 완료하거나 중지하세요.');return
            key=str(self.project.path).casefold();self.insar.capture();self.insar.shutdown();self.session_stack.removeWidget(self.insar);self.insar.deleteLater();del self.sessions[key];self.insar=self.project=None
            if self.sessions:self.bind(next(iter(self.sessions.values()))[0])
            else:self.refresh_switcher();self.show_launcher()
        else:super().close_project()
    def closeEvent(self,event):
        if hasattr(self,'project_files') and self.project_files.job is not None:
            self.error('다른 이름으로 저장이 끝난 뒤 닫으세요.');event.ignore();return
        if any(w.busy() or getattr(w.viewer,'v2_pending',0) for p,w in self.sessions.values()):self.error('진행 중인 작업을 완료하거나 중지하세요.');event.ignore();return
        for p,w in self.sessions.values():
            if isinstance(w,Workspace):w.native.terrain.shutdown()
        super().closeEvent(event)
