"""Narrow integration boundary; original InSAR source remains unchanged."""
from pathlib import Path
import os
from PySide6.QtCore import QSettings, Signal
from satellite_studio_v4.core.main_window import MainWindow
from satellite_studio_v4.core.jobs import background
from .smooth_viewer import SmoothViewer, viewer_factory
from . import baseline_guard, phase_guard
from . import result_sync

class BootstrapSettings(QSettings):
    def value(self,key,*args,**kwargs):
        # Project restoration owns results. Suppress the legacy delayed global-folder load.
        if key=='results':return ''
        return super().value(key,*args,**kwargs)

class InSARWorkspace(MainWindow):
    run_recorded = Signal()
    _engine_install_owner = None

    @property
    def settings(self):
        return self._prototype_settings

    @settings.setter
    def settings(self, value):
        # Intercept the original constructor before its first read. Never access Next settings.
        self._prototype_settings = BootstrapSettings('SatelliteStudioPrototype', 'InSAR')

    def __init__(self):
        self.project = None
        self.active_run_id = None
        with viewer_factory():
            super().__init__()
        from PySide6.QtWidgets import QListWidget
        from .data_research import DataResearch
        self.research=DataResearch(self)
        self.research.input_ready.connect(self.research_input)
        self.pages.addWidget(self.research)
        from .spatial.workspace import SpatialWorkspace
        self.spatial = SpatialWorkspace(self)
        self.pages.addWidget(self.spatial)
        self.pages.currentChanged.connect(self.research_layout)
        self.workflow_nav=QListWidget(self.nav.parentWidget())
        self.workflow_nav.setObjectName('navigation')
        self.workflow_nav.addItems(['Data Research','Data Input','MintPy Tools','Results Viewer','Moran 공간분석','Engine & Help'])
        self.nav.parentWidget().layout().replaceWidget(self.nav,self.workflow_nav)
        self.nav.hide()
        self.workflow_nav.currentRowChanged.connect(self.navigate_workflow)
        self.nav.currentRowChanged.connect(self.sync_workflow_nav)
        self.sync_workflow_nav(self.nav.currentRow())
        from .presentation import present_insar
        present_insar(self)
        self.default_extra_config = self.extra_cfg.toPlainText()
        self.setWindowTitle('InSAR Workspace')
        self.output_path.setText(str(Path.home()/'Documents/SatelliteStudioPrototype/Analysis'))
        self.details.appendPlainText('\nSeparate engine installation: new engines install under LocalAppData/SatelliteStudioPrototype. Existing engines may be selected without upgrading them.')

    def busy(self):
        from satellite_studio_v4.core.jobs import _active_workers
        from .persistence import pending
        return pending() or self.job.active or self.preparing or self.checking or self.catalog_loading or bool(_active_workers) or (hasattr(self,'research') and self.research.busy())

    def navigate_workflow(self,index):
        if index==4:
            self.last_analysis_page=max(0,self.nav.currentRow())
            self.nav.blockSignals(True);self.nav.setCurrentRow(-1);self.nav.blockSignals(False)
            self.pages.setCurrentWidget(self.spatial);self.section_title.setText('Moran 공간분석');self.set_log_visible(False)
            return
        if index<0:return
        if index==0:
            self.last_analysis_page=max(0,self.nav.currentRow())
            self.nav.blockSignals(True);self.nav.setCurrentRow(-1);self.nav.blockSignals(False)
            self.pages.setCurrentWidget(self.research);self.section_title.setText('Data Research')
            self.set_log_visible(False)
        else:
            index=4 if index==5 else index
            self.nav.setCurrentRow(index-1)
            self.pages.setCurrentIndex(index-1)
            self.section_title.setText(['Data Input','MintPy Tool Library','Results Visualization','Engine & Help'][index-1])
            self.set_log_visible(index!=3)

    def sync_workflow_nav(self,index):
        self.workflow_nav.blockSignals(True);self.workflow_nav.setCurrentRow(5 if index==3 else index+1);self.workflow_nav.blockSignals(False)

    def show_research(self):
        self.workflow_nav.setCurrentRow(0)

    def research_layout(self,*args):
        if not hasattr(self,'research'):return
        research=self.pages.currentWidget() is self.research or self.pages.currentWidget() is getattr(self,'spatial',None)
        self.section_title.parentWidget().setVisible(not research)
        self.nav.parentWidget().setFixedWidth(190)
        whole=self.pages.parentWidget().layout()
        for i in range(whole.count()):
            row=whole.itemAt(i).layout()
            if row and any(row.itemAt(j).widget() is self.progress for j in range(row.count())):
                for j in range(row.count()):
                    widget=row.itemAt(j).widget()
                    if widget:widget.setVisible(not research or self.job.active or self.preparing)

    def research_input(self,path):
        self.input_path.setText(path);self.workflow_nav.setCurrentRow(1)
        self.scan_status.setText('Downloaded / extracted folder selected. Run Check Data before validation.')
        self.capture()

    def baseline_observations(self):
        return (self.report or {}).get('baseline_blockers',[]) or [dict(file=m.get('file',''),message=m['message'])
            for m in (self.report or {}).get('messages',[]) if m.get('code') in ('INVALID_METADATA','MISSING_METADATA') and 'Baseline' in m.get('message','')]

    def refresh_buttons(self):
        if phase_guard.block_empty_phase(getattr(self, 'report', None)):
            self.validated = None
        super().refresh_buttons()
        self.research_layout()
        if phase_guard.all_phase_windows_empty(getattr(self, 'report', None)):
            self.validate_button.setEnabled(False);self.start.setEnabled(False)
            self.scan_status.setText(self.report['area_check'])
        errors=self.baseline_observations()
        if errors:
            self.validate_button.setEnabled(False);self.start.setEnabled(False)
            self.scan_status.setText(baseline_guard.message(errors))

    def check_baselines(self,folder=None,metadata=True,record=True):
        try:
            errors=baseline_guard.metadata_errors(self.report) if metadata else []
            if folder:errors+=baseline_guard.stack_errors(folder)
        except Exception as exc:
            errors=[dict(file=str(folder or ''),message='Baseline check could not complete: '+str(exc))]
        if errors:
            if record:
                self.validated=None
                if self.report is not None:self.report['baseline_blockers']=errors
                self.refresh_buttons()
            else:self.error(baseline_guard.message(errors))
            self.append_log(baseline_guard.message(errors)+'\n')
            return False
        return True

    def validate_mintpy(self):
        if not self.check_baselines():return
        super().validate_mintpy()

    def start_workflow(self):
        if not self.check_baselines((self.validated or {}).get('cwd')):return
        super().start_workflow()

    def select_area(self):
        import json
        from .smooth_map import SmoothAreaDialog
        if not self.report or self.checking or self.preparing or self.job.active:return
        try:
            dialog=SmoothAreaDialog(self.report,self.saved_area(),self)
            if dialog.exec() and dialog.selection:
                self.settings.setValue(self.area_key(),json.dumps(dialog.selection));self.settings.sync()
                self.invalidate_scan();self.scan_status.setText('Area saved. Run Check Data again before starting analysis.')
            dialog.deleteLater()
        except Exception as exc:self.error(str(exc))

    def capture(self):
        if not self.project:
            return
        self.spatial.capture()
        self.project.data['insar_settings'] = dict(
            input=self.project.location(self.input_path.text()) if self.input_path.text() else None,
            output=self.project.location(self.output_path.text()),
            tool_working_folder=self.project.location(self.tools.cwd.text()) if self.tools.cwd.text().strip() else None,
            reference_date=self.reference_date.currentData(), endstep=self.endstep.currentData(),
            coherence_enabled=False,
            memory_gb=self.memory.value(), extra_config=self.extra_cfg.toPlainText(), area=self.saved_area())
        self.project.data['workspace_state'] = dict(page=self.nav.currentRow() if self.nav.currentRow()>=0 else getattr(self,'last_analysis_page',0),
            research=self.pages.currentWidget() is self.research,
            spatial=self.pages.currentWidget() is self.spatial,
            result_file=self.project.location(self.viewer.info.path) if self.viewer.info else None,
            results_folder=self.project.location(self.last_run) if self.last_run else None)
        self.project.save()

    def bind_project(self, project):
        import json
        old_viewer = self.viewer
        if getattr(old_viewer, 'large_dialog', None):
            old_viewer.large_dialog.close()
        old_viewer.animation.stop()
        old_viewer.terrain.shutdown()
        self.pages.removeWidget(old_viewer)
        self.viewer = SmoothViewer()
        self.pages.insertWidget(2, self.viewer)
        old_viewer.deleteLater()
        self.project = project
        self.tools.bind_project(project)
        self.research.bind_project(project)
        self.spatial.bind_project(project)
        # Per-project INI holds path-dependent AOI keys; portable semantic settings are in JSON.
        (project.root/'working').mkdir(exist_ok=True)
        self._prototype_settings = QSettings(str(project.root/'working/insar.ini'), QSettings.Format.IniFormat)
        values = project.data['insar_settings']
        self.input_path.setText(str(project.resolve(values['input'])) if values.get('input') else '')
        self.output_path.setText(str(project.resolve(values['output'])) if values.get('output') else str(project.root/'analysis'))
        self.memory.setValue(values.get('memory_gb', 4))
        self.extra_cfg.set_config(values.get('extra_config', self.default_extra_config),
            legacy_pair=values.get('coherence_enabled',False),legacy_threshold=values.get('coherence',.7),existing=bool(values))
        self.reference_date.clear()
        self.reference_date.addItem('Automatic (lowest residual error)', 'auto')
        self.reference_date.addItem('First acquisition date', 'no')
        ref = values.get('reference_date', 'auto')
        if self.reference_date.findData(ref) < 0:
            self.reference_date.addItem(f'{ref} (check data to validate)', ref)
        self.reference_date.setCurrentIndex(self.reference_date.findData(ref))
        self.endstep.setCurrentIndex(max(0, self.endstep.findData(values.get('endstep', 'velocity'))))
        if values.get('area'):
            self.settings.setValue(self.area_key(), json.dumps(values['area']))
        else:
            self.settings.remove(self.area_key())
        self.invalidate_scan()
        self.last_run = None
        self.results.clear()
        self.results_generation = getattr(self, 'results_generation', 0) + 1
        self.nav.setCurrentRow(0)
        latest = result_sync.sync_latest(project)
        if latest and self.spatial.follow_latest:
            run,folder,_=next(result_sync.completed_analysis_runs(project))
            self.spatial.connect_run(folder,run['id'])
        view = project.data.get('workspace_state', {})
        if isinstance(view, dict):
            try:
                saved_folder=project.resolve(view['results_folder']) if view.get('results_folder') else None
                folder=saved_folder if saved_folder and saved_folder.is_dir() else (latest[0] if latest else None)
                if folder and folder.is_dir():
                    self.last_run = str(folder)
                    self.load_results(str(folder))
                path = project.resolve(view['result_file']) if view.get('result_file') else None
                if not path or not path.is_file():path=result_sync.display_file(result_sync.outputs(folder)) if folder else None
                elif folder and path.parent!=folder:
                    folder=path.parent;self.last_run=str(folder);self.load_results(str(folder))
                if path and path.is_file() and path.suffix.lower() in ('.h5','.he5','.hdf5','.tif','.tiff'):
                    if folder:
                        self.viewer.set_result_files(result_sync.outputs(folder), folder, selected=path)
                    self.viewer.open_file(str(path))
                page = view.get('page', 0)
                self.nav.setCurrentRow(page if isinstance(page, int) and 0 <= page <= 3 else 0)
                if view.get('research'):self.show_research()
                if view.get('spatial'):self.workflow_nav.setCurrentRow(4)
            except (ValueError, KeyError, TypeError) as exc:
                self.append_log(f'Saved view could not be restored: {exc}\n')

    def auto_connect(self):
        isolated = Path(os.environ.get('LOCALAPPDATA', str(Path.home())))/'SatelliteStudioPrototype/engine/python.exe'
        if not self.python_path.text() and isolated.is_file():
            self.python_path.setText(str(isolated))
        super().auto_connect()

    def run(self, request):
        if not self.project:
            self.error('Create or open a Prototype project first.')
            return
        if self.python is None or self.job.active or self.preparing:
            return super().run(request)
        if request.tool in ('smallbaselineApp.py','ifgram_inversion.py'):
            target=request.cwd
            if request.tool=='ifgram_inversion.py' and request.args:
                candidate=Path(request.args[0]);target=candidate if candidate.is_absolute() else Path(request.cwd)/candidate
            if not self.check_baselines(target,metadata=request.hyp3_patch,record=request.hyp3_patch):
                self.validation_pending=False
                return
        self.capture()
        self.active_run_id = self.project.begin_run(request, self.python)
        super().run(request)
        if not self.job.active and self.active_run_id:
            self.project.end_run(self.active_run_id, None, False, started=False)
            self.active_run_id = None
            self.run_recorded.emit()

    def finished(self, code, cancelled):
        was_validation=self.validation_pending
        super().finished(code, cancelled)
        if was_validation and code==0 and not cancelled:
            folder=(self.validated or {}).get('cwd')
            if not self.check_baselines(folder):
                self.progress.setFormat('Analysis blocked: invalid baseline')
                if folder:
                    import json
                    path=Path(folder)/'mintpy_validation.json'
                    result=json.loads(path.read_text(encoding='utf-8'))
                    result['status']='BLOCKED';result['baseline_blockers']=self.baseline_observations()
                    path.write_text(json.dumps(result,indent=2),encoding='utf-8')
        if self.active_run_id and self.project:
            completed=next(r for r in self.project.data['runs'] if r['id']==self.active_run_id)
            self.project.end_run(self.active_run_id, code, cancelled)
            if not was_validation and code == 0 and not cancelled and completed['tool']=='smallbaselineApp.py':
                folder=self.project.resolve(completed['working_directory'])
                files=result_sync.outputs(folder)
                self.spatial.connect_run(folder,completed['id'])
                if files:
                    self.project.register_results(files,completed['id'])
                    chosen = result_sync.display_file(files)
                    self.last_run = str(folder)
                    if chosen:
                        self.viewer.set_result_files(files, folder, selected=chosen)
                        self.viewer.open_file(str(chosen))
                        self.nav.setCurrentRow(2)
                    self.capture()
            self.active_run_id = None
            self.run_recorded.emit()

    def install_engine(self):
        from .engine_setup import install
        if self.job.active or self.preparing:
            return
        if InSARWorkspace._engine_install_owner is not None:
            self.error('An engine installation is already running in another project. Wait for it to finish.')
            return
        InSARWorkspace._engine_install_owner = self
        self.preparing = True
        self.refresh_buttons()
        self.progress.setRange(0, 0)
        self.progress.setFormat('Installing isolated Prototype engine')
        self.append_log('Engine install log: '+str(Path(os.environ['LOCALAPPDATA'])/'SatelliteStudioPrototype/engine-install.log')+'\n')
        def done(python):
            InSARWorkspace._engine_install_owner = None
            self.preparing = False
            self.progress.setRange(0, 1)
            self.progress.setValue(1)
            self.progress.setFormat('Installation complete')
            self.python_path.setText(str(python))
            self.refresh_buttons()
            self.connect_engine()
        def failed(message):
            InSARWorkspace._engine_install_owner = None
            self.preparing = False
            self.progress.setRange(0, 1)
            self.progress.setFormat('Installation failed')
            self.refresh_buttons()
            self.error(message)
        background(install, done, failed)
