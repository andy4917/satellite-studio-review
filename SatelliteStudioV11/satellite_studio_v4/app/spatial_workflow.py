"""Bind palette, SKATER and durable result snapshots to one V4 project."""
from __future__ import annotations
from satellite_studio_v4.app.agent_files import open_data_file
from pathlib import Path
from types import MethodType
import uuid
import copy
import numpy as np
from PySide6.QtCore import QObject, QTimer, Signal, QThread
from PySide6.QtWidgets import QWidget,QHBoxLayout,QVBoxLayout,QLabel,QPushButton,QFileDialog
from satellite_studio_v4.analysis.plates import PlateGrid,load_grid
from .minimal_storage import SessionStore as SpatialStore
from .spatial_results import ResultCatalog


def snapshot_payload(value):
    """Freeze mutable editor state once per shared object in a save request.

    The same grouping/arrays appear both at record level and in panel_state.
    Reusing their frozen copies avoids copying them repeatedly on the GUI
    thread. PlateGrid already owns read-only observation arrays.
    """
    memo={}
    def snapshot(item):
        if isinstance(item,PlateGrid):return item
        ident=id(item)
        if ident in memo:return memo[ident]
        if isinstance(item,np.ndarray):
            saved=item.copy();memo[ident]=saved;return saved
        if isinstance(item,dict):
            saved={};memo[ident]=saved
            saved.update((key,snapshot(child)) for key,child in item.items());return saved
        if isinstance(item,(list,tuple)):
            saved=[];memo[ident]=saved;saved.extend(snapshot(child) for child in item);return saved
        return copy.deepcopy(item,memo)
    return snapshot(value)


class SaveWorker(QThread):
    done=Signal(object);failed=Signal(str)
    def __init__(self,store,job,parent):super().__init__(parent);self.store=store;self.job=job
    def run(self):
        try:
            kind,title,payload,rid=self.job
            if (kind=='draft' or rid.startswith('edit_')) and 'grid' in payload and self.store.project.data.get('module')=='nisar':
                from .palette_preparation import prepare_statistics_input
                grid=payload['grid']
                path=prepare_statistics_input(self.store,grid.fingerprint(),grid)
                payload['statistics_input']=str(path) if path else None
            if rid=='palette_current' or rid.startswith('edit_'):
                self.done.emit(self.store.save_palette_edit(title,payload,rid))
            else:self.done.emit(self.store.save(*self.job))
        except Exception as exc:self.failed.emit(str(exc))


class SpatialWorkflow(QObject):
    def __init__(self,w,window,old_plates):
        super().__init__(w);self.w=w;self.window=window;self.lang='ko'
        self.store=SpatialStore(w.project.root,w.project);self.queue=[];self.writer=None;self.loading=False
        self._project_measurements=None
        self._saved_editor_geometry=None
        self._last_moran=None;self._last_grouping=None;self.group_id=None;self.plate_id=None
        self._manual_record=None;self._manual_failed=False;self._automatic_record=None
        self._external_sync_active=False
        self._checkpoint_restore_pending=True;self._checkpoint_restore_failed=False
        self.catalog=ResultCatalog(w.v4_spatial_results,self.store);w.v4_result_catalog=self.catalog
        self.catalog.load_record=self.load_recovery
        self.catalog.restore_requested.connect(self.restore_result)
        self.catalog.records_deleted.connect(lambda _:w.spatial.refresh_history())
        self.catalog.spatial.analysis_save_requested.connect(self.save_result_view)
        self.bar=QWidget();bar=QVBoxLayout(self.bar);bar.setContentsMargins(4,2,4,2)
        self.current=QPushButton();self.open=QPushButton();self.status=QLabel();self.status.setWordWrap(True)
        bar.addWidget(self.current);bar.addWidget(self.open);bar.addWidget(self.status,1)
        w.v4_palette.tools_form.insertRow(0,self.bar)
        self.current.clicked.connect(self.load_current);self.open.clicked.connect(self.choose_file)
        w.v4_palette.applied.connect(self.apply_regions);w.v4_palette.changed.connect(self.draft_changed)
        w.v4_palette.changed.connect(self.sync_plate_overlay)
        w.v4_palette.analysis_save_button.clicked.connect(self.save_regions)
        w.v3_plates.analysis_save_button.clicked.connect(self.save_skater)
        w.v4_plate_compare.analysis_save_requested.connect(self.save_comparison)
        w.v4_plate_compare.apply_to_palette_requested.connect(self.apply_settlement)
        w.v4_palette.results_apply_requested.connect(self.apply_palette_result)
        self._navigate_result_ids=set()
        # The analysis save action has the same meaning in every editor.
        # The existing Moran bundle export remains available separately.
        w.spatial.save_button.clicked.disconnect()
        w.spatial.save_button.clicked.connect(self.capture_moran)
        self.moran_export=QPushButton()
        w.spatial.save_button.parentWidget().layout().addWidget(self.moran_export)
        w.spatial.analysis_export_button=self.moran_export
        self.moran_export.clicked.connect(w.spatial.save_result)
        self.moran_export.setEnabled(False)
        w.spatial.result_ready.connect(lambda:self.moran_export.setEnabled(not w.spatial.running and w.spatial.result is not None))
        # V3's E/U callbacks close over their original panel. Keep that object
        # alive and redirect data, rather than leaving an invisible stale planner.
        old_plates.set_grid=MethodType(lambda old,*a,**kw:self.receive_grid(*a,**kw),old_plates)
        self.draft_timer=QTimer(self);self.draft_timer.setSingleShot(True);self.draft_timer.setInterval(900)
        self.draft_timer.timeout.connect(self.save_draft)
        # Kept for the existing lifecycle hooks; results are never polled/saved.
        self.poll=QTimer(self)
        self.set_language('ko')
        QTimer.singleShot(0,self.restore_draft)

    def text(self,ko,en):return ko if self.lang=='ko' else en

    def set_language(self,code):
        from satellite_studio_v4.core.network_quality import summary
        quality = getattr(self, '_last_network_quality', {})
        if quality and self.status.text() in {summary(quality, lang) for lang in ('ko','en','ja')}:
            self.status.setText(summary(quality, code))
        self.lang=code;self.current.setText(self.text('현재 InSAR 결과 불러오기','Load current InSAR result'))
        self.open.setText(self.text('시계열 파일 열기…','Open time-series file…'))
        self.w.spatial.save_button.setText(self.text('분석결과 저장','Save analysis result'))
        self.moran_export.setText(self.text('분석 파일 내보내기','Export analysis files'))
        self.catalog.set_language(code)

    def busy(self):return self._checkpoint_restore_pending or self.loading or self.writer is not None or bool(self.queue) or self._external_sync_active

    def enqueue(self,kind,title,payload,record_id=None):
        # Each click is a new immutable result, including saves after restoring
        # an older result. Freeze before allowing the editor to change again.
        record_id='palette_current' if kind=='draft' else record_id or uuid.uuid4().hex
        try:self.queue.append((kind,title,snapshot_payload(payload),record_id))
        except Exception as exc:self.save_error(str(exc));return None
        self.start_write()
        return record_id

    def start_write(self):
        if self._external_sync_active or self.writer is not None or not self.queue:return
        job=self.queue.pop(0);self.writer=SaveWorker(self.store,job,self)
        self.writer.done.connect(self.saved);self.writer.failed.connect(self.save_error)
        self.writer.finished.connect(self.write_finished);self.writer.start()
        self.status.setText(self.text('프로젝트에 저장 중…','Saving to project…'))
        self.window.statusBar().showMessage(self.status.text())

    def publish_settlement(self, state):
        self._project_measurements=state
        self.w.v4_palette.set_settlement_state(state)
        self.w.v3_plates.map.show_measured_plates(state)
        studio = getattr(self.w, 'v10_studio', None)
        comparison = studio.comparison_page if studio is not None else getattr(self.w,'plate_comparison',None)
        if studio is not None:studio.set_format_measurements(state)
        if comparison is not None and comparison.isVisible():
            comparison.prepare_inputs()
        if studio is None:
            return
        studio._draw_measured()
        if studio.fn == 'skater' and studio.skater and studio.grid is not None:
            studio._skater_figure(studio._labels_for(studio.skater)[0])
        if studio.fn == 'moran' and studio.grid is not None:
            studio._moran_settings_changed()

    def saved(self,header):
        if header['id']=='palette_current' or header['id'].startswith('edit_'):
            try:
                self.apply_current(header,self.writer.job[2])
                if header['id'].startswith('edit_'):self.catalog.refresh(select_id=header['id'])
            except Exception as exc:
                self.save_error(str(exc))
            return
        if header['kind']=='regions' and hasattr(self.w,'preparation'):
            self.w.preparation.saved_id=header['id']
            self.w.preparation.open_button.setEnabled(True)
            self.w.preparation.feedback.setText('형식 저장 완료 · '+header.get('created','')[:19].replace('T',' '))
            if hasattr(self.w,'v10_studio'):self.w.v10_studio.refresh_region_sets()
            if hasattr(self.w,'refresh_format_choices'):self.w.refresh_format_choices()
        if header['kind'] == 'comparison' and self.writer is not None:
            state = self.writer.job[2].get('settlement_state', {})
            if state.get('data', {}).get('plates'):
                self.w.project.data['active_settlement_record'] = header['id']
                self.w.project.save()
                self.publish_settlement(state)
        self.catalog.refresh(select_id=header['id'])
        if header['id'] in self._navigate_result_ids:
            self._navigate_result_ids.discard(header['id'])
            self.w.v4_go('spatial_results')
        self.status.setText(self.text('분석결과 저장 완료 · 공간분석 화면의 실행 기록에서 다시 열 수 있습니다.',
            'Analysis result saved · reopen it from the run history.'))
        self.window.statusBar().showMessage(self.status.text(),10000)

    def save_error(self,error):
        if hasattr(self.w,'preparation'):self.w.preparation.feedback.setText('저장 실패 · '+str(error))
        self.status.setText(self.text('저장 실패 · ','Save failed · ')+str(error))
        self._save_error=str(error)
        self._manual_failed=True
        self.window.statusBar().showMessage(self.text('작업 저장 실패 · ','Save work failed · ')+str(error))
        self._automatic_record=None

    def write_finished(self):
        worker=self.writer;self.writer=None
        if worker:worker.deleteLater()
        self.start_write()

    def palette_snapshot(self):
        panel=self.w.v4_palette
        if panel.grid is None:return {}
        return {'palette_grid':panel.grid,'palette_state':panel.export_state()}

    def save_workspace(self,automatic=False):return None

    def draft_changed(self,*_):return

    def save_draft(self):return

    def restore_draft(self):
        try:
            if (self.store.root/'palette_current.npz').is_file():
                self.load_format('palette_current',restore_editor=True)
                return
            record_id = self.w.project.data.get('active_settlement_record')
            if record_id:
                header, payload = self.store.load(record_id)
                if header['kind'] == 'comparison':
                    self.w.v4_plate_compare.restore_state(payload)
                    self.publish_settlement(payload['settlement_state'])
        except (ValueError, OSError, KeyError) as exc:
            self.status.setText(self.text('실측값 데이터 복원 실패 · ', 'Plate restore failed · ') + str(exc))
        finally:
            self._checkpoint_restore_pending=False

    def load_recovery(self,record_id):
        header,payload=self.store.load(record_id)
        if record_id!='workspace':return header,payload
        checkpoint=self.store.root/'workspace.npz'
        grid=payload.get('palette_grid',payload.get('grid'))
        if grid is not None:
            # Boundary drafts commit sooner than the periodic full save.
            # Recover newer edits on the same source without discarding
            # the checkpoint's groups, stations or current controls.
            paths=sorted(self.store.root.glob('draft_*.npz'),key=lambda p:p.stat().st_mtime_ns,reverse=True)
            for draft in paths:
                if draft.stat().st_mtime_ns<=checkpoint.stat().st_mtime_ns:continue
                try:
                    _,newer=self.store.load(draft.stem)
                    if newer['grid'].fingerprint()!=grid.fingerprint():continue
                    payload=dict(payload,palette_grid=newer['grid'],palette_state=newer['palette_state'])
                    break
                except (OSError,ValueError,KeyError):continue
        return header,payload

    def restore_editors(self,payload):
        grid=payload.get('palette_grid',payload.get('grid'))
        if payload.get('palette_state') and grid is not None:
            self.w.v4_palette.set_grid(grid);self.w.v4_palette.restore_state(payload['palette_state'])
        settlement=payload.get('settlement_state') or payload.get('palette_state',{}).get('settlement_state')
        if settlement:
            self.w.v4_palette.set_settlement_state(settlement)
            self.w.v4_plate_compare.restore_state({'settlement_state':settlement})
        if payload.get('panel_state'):
            self.w.v3_plates.restore_state(payload['panel_state'])
            self._last_grouping=self.w.v3_plates.grouping

    def receive_grid(self,values,valid_mask,transform,crs,dates,unit='m',sector_ids=None,initial_labels=None,source=None):
        grid=PlateGrid(values,valid_mask,tuple(transform)[:6],crs,dates,unit,sector_ids,source or {})
        if getattr(self.w.v4_palette,'grid',None) is None:self.w.v4_palette.set_grid(grid)
        # Existing explicit E/U feeds remain usable, while green-region work is
        # entered through the palette and never inferred from an old image.
        self.w.v3_plates.set_grid_object(grid,initial_labels)

    def choose_file(self):
        path,_=open_data_file(self.w,self.text('변위 시계열 선택','Choose displacement time series'),'','Time series (*.h5 *.he5 *.hdf5 *.npz)')
        if path:self.load_file(path)

    def load_current(self):
        w=self.w;r=w.v3_results
        if r.key in ('up','east') and w.v3_multi.result is not None:
            result=w.v3_multi.result
            self.accept_grid(PlateGrid(getattr(result,r.key),result.support_mask,result.grid.transform,
                result.grid.crs,result.dates,'m',source={'component':r.key,'path':w.v3_multi.paths.get(r.key,'')}));return
        info=w.viewer.info
        if info is None:
            self.status.setText(self.text('결과보기에서 시계열을 열거나 파일을 선택하세요.','Open a time series in Results or choose a file.'));return
        self.load_file(str(info.path),w.viewer.dataset.currentText(),view_info=info)

    def load_file(self,path,dataset=None,view_info=None):
        if self.loading or self.w.v3_plates.worker is not None:
            self.status.setText(self.text('현재 불러오기·분석이 끝난 뒤 다시 시도하세요.','Wait for loading / analysis to finish.'));return
        from .replace_guard import palette_edit_token,confirm_palette_replacement
        approved_token=palette_edit_token(self.w.v4_palette)
        if not confirm_palette_replacement(self.w,self.w.v4_palette,self.lang=='en'):
            self.status.setText(self.text('불러오기를 취소했습니다. 기존 구역 작업을 유지합니다.','Load cancelled. Existing region work is kept.'));return
        self.loading=True;self.current.setEnabled(False);self.open.setEnabled(False)
        self.status.setText(self.text('원본 시계열과 좌표를 읽는 중…','Reading native time series and coordinates…'))
        from satellite_studio_v4.core.jobs import background
        def work():
            if str(path).lower().endswith('.npz'):return load_grid(path)[0]
            import h5py
            from satellite_studio_v4.core import raster
            from satellite_studio_v4.core.view_masks import for_analysis
            info=view_info or raster.inspect(str(path))
            choice=dataset if dataset in info.datasets and len(info.shapes[dataset])==3 else 'timeseries'
            if choice not in info.datasets or len(info.shapes[choice])!=3:
                raise ValueError(self.text('누적 변위 시계열 파일을 선택하세요. 속도(m/년)는 구역 시계열 입력이 아닙니다.','Choose cumulative displacement time series, not a velocity (m/year) raster.'))
            if info.transform is None or not info.crs:raise ValueError('A georeferenced native grid is required.')
            if np.prod(info.shapes[choice])*8>1024**3:raise ValueError('Time series exceeds 1 GiB; use a cropped analysis project.')
            info=for_analysis(info)
            with h5py.File(path,'r') as h:
                attrs=raster.hdf_attrs(info,h[choice]);values=raster.apply_view_mask(info,raster._valid(h[choice][...],attrs))
                unit=attrs.get('UNIT',info.attrs.get('UNIT',''))
            if isinstance(unit,bytes):unit=unit.decode()
            factors={'m':1.,'mm':.001,'cm':.01}
            if unit not in factors:raise ValueError('Displacement unit must explicitly be m, cm or mm; found '+str(unit))
            values=np.asarray(values,float)*factors[unit]
            return PlateGrid(values,np.isfinite(values).any(axis=0),tuple(info.transform)[:6],str(info.crs),
                info.dates,'m',source={'path':str(Path(path).resolve()),'dataset':choice,'component':str(info.attrs.get('V3_COMPONENT','LOS')),
                'orbit_direction':info.attrs.get('ORBIT_DIRECTION',info.attrs.get('orbitDirection')),
                'reference_date':info.attrs.get('REF_DATE'),'vertical_conversion':False,
                'original_unit':unit,'scale_to_m':factors[unit],'quality_mask':info.mask_label,
                'network_quality':info.network_quality})
        def done(grid):
            self.loading=False;self.current.setEnabled(True);self.open.setEnabled(True);self.accept_grid(grid,approved_token)
        def failed(error):
            self.loading=False;self.current.setEnabled(True);self.open.setEnabled(True);self.status.setText(str(error))
        background(work,done,failed)

    def accept_grid(self,grid,approved_token=None):
        from .replace_guard import palette_edit_token,confirm_palette_replacement
        token=palette_edit_token(self.w.v4_palette)
        # A new edit made while the file was loading needs a new decision.
        if token is not None and token!=approved_token and not confirm_palette_replacement(self.w,self.w.v4_palette,self.lang=='en'):
            self.status.setText(self.text('불러오기를 취소했습니다. 기존 구역 작업을 유지합니다.','Load cancelled. Existing region work is kept.'));return False
        self.draft_timer.stop();self.save_draft();self.w.v4_palette.set_grid(grid)
        self.w.v4_go('palette');self.status.setText(self.text('초록 경계를 칠해 구역을 만드세요.','Paint green boundaries to define closed regions.'))
        self._last_network_quality=grid.source.get('network_quality')
        if self._last_network_quality:
            from satellite_studio_v4.core.network_quality import summary
            from satellite_studio_v4.input.language import active_language
            lang = getattr(active_language(), 'lang', self.lang)
            self.status.setText(summary(self._last_network_quality, lang))
        return True

    def apply_regions(self,payload):
        w=self.w
        if w.v3_plates.worker is not None:
            self.status.setText(self.text('SKATER 작업이 끝난 뒤 적용하세요.','Wait for SKATER to finish before applying.'));return
        grid=payload['grid'];sectors=np.asarray(payload['sectors'])
        if not np.any(sectors>0):return
        self.draft_timer.stop();self.save_draft()
        applied=PlateGrid(grid.values,grid.valid_mask,grid.transform,grid.crs,grid.dates,grid.unit,
            sectors,grid.source,grid.distance_crs)
        w.v3_plates.set_grid_object(applied)
        w.v3_plates.set_region_context(payload['boundary'],payload['names'])
        self.save_regions()
        self._last_grouping=None;self.group_id=None;self.plate_id=None;w.v4_go('plates')
        QTimer.singleShot(0,lambda:w.v3_plates.map.fit_labels(sectors))

    def project_measurements(self):
        if self._project_measurements is not None:return self._project_measurements
        return self.w.v4_palette.settlement_state or {}

    def geometry_unchanged(self):
        old=self._saved_editor_geometry
        model=self.w.v4_palette.model
        if model is None:return old is None
        return (old is not None and model.fingerprint==old['palette_state']['grid_fingerprint']
                and dict(model.names)=={int(k):v for k,v in old['names'].items()}
                and np.array_equal(model.boundary,old['boundary'])
                and np.array_equal(model.sectors,old['sectors']))

    def apply_current(self,header,payload):
        from .palette_preparation import apply_format
        self._project_measurements=payload.get('settlement_state',{})
        if 'palette_state' in payload:
            self._saved_editor_geometry={k:payload[k] for k in ('names','boundary','sectors','palette_state')}
        if payload.get('measurements_only'):
            self.publish_settlement(self._project_measurements)
            self.w.analysis_format_state=self._project_measurements
            self.w.active_format_id=payload.get('selected_region_id') or header['id']
            if hasattr(self.w,'v10_studio'):self.w.v10_studio.comparison_page.prepare_inputs()
        elif payload.get('grid') is not None:
            apply_format(self.w,header,payload)
        else:
            state=payload['settlement_state']
            studio=getattr(self.w,'v10_studio',None)
            if studio is not None:
                studio.set_format_measurements(state)
                studio.comparison_page.prepare_inputs()
                studio._draw_measured()
            self.w.analysis_format_state=state
            self.w.v3_plates.map.show_measured_plates(state)
            self.w.active_format_id=header['id']
        if hasattr(self.w,'v10_studio'):self.w.v10_studio.refresh_region_sets()
        if hasattr(self.w,'refresh_format_choices'):self.w.refresh_format_choices()
        prep=self.w.preparation
        prep.saved_id=self.w.active_format_id
        prep.open_button.setEnabled(True)
        prep.feedback.setText('편집 저장 완료 · 공간분석에 적용했습니다.')
        self.status.setText(prep.feedback.text())

    def save_edit(self,name,payload):
        payload['editor_name']=name or self.w.preparation.edit_name.text().strip()
        if self.w.preparation.tabs.currentIndex()==1 and self.geometry_unchanged():
            payload['measurements_only']=True
            payload['selected_region_id']=getattr(self.w,'active_format_id',None)
            name=''
        if name and 'grid' in payload:
            return self.enqueue('regions',name,payload,'edit_'+uuid.uuid4().hex)
        return self.enqueue('draft','편집 저장',payload)

    def save_format(self,current=False,name=''):
        panel=self.w.v4_palette
        if self.busy() or any(getattr(getattr(self.w,'v10_studio',None),'_busy',{}).values()):
            raise ValueError('진행 중인 작업이 끝난 뒤 저장하세요.')
        editor=self.w.v4_plate_compare.export_settlement_state()
        if not isinstance(name,str) or len(name.strip())>80:
            raise ValueError('편집본 이름은 80자까지 입력할 수 있습니다.')
        name=name.strip()
        if current:
            if self.w.preparation.tabs.currentIndex()==1 or not panel.settlement_state.get('data',{}).get('plates'):
                panel.set_settlement_state(editor)
            if panel.grid is None and not panel.settlement_state.get('data',{}).get('plates'):
                raise ValueError('저장할 구역 또는 실측값 데이터가 없습니다.')
            self.w.preparation.feedback.setText('프로젝트에 저장 중…')
            if panel.grid is None:
                return self.save_edit(name,dict(settlement_state=panel.settlement_state))
            return self.save_regions(as_format=True,current=True,name=name)
        if panel.grid is None:
            raise ValueError('먼저 InSAR 시계열 격자를 불러오세요.')
        if editor.get('data',{}).get('plates') or not panel.settlement_state.get('data',{}).get('plates'):
            panel.set_settlement_state(editor)
        return self.save_regions(as_format=True)

    def load_format(self,rid,restore_editor=False):
        if (self.busy() and not restore_editor) or any(getattr(getattr(self.w,'v10_studio',None),'_busy',{}).values()):
            self.window.statusBar().showMessage('다른 작업이 진행 중입니다.');return False
        from satellite_studio_v4.core.jobs import background
        from .palette_preparation import apply_format
        self.loading=True
        def failed(exc):
            self.loading=False
            self.w.window().statusBar().showMessage(str(exc))
            studio=getattr(self.w,'v10_studio',None)
            if studio:studio.set_status(str(exc))
        def done(result):
            self.loading=False
            header,payload=result
            try:
                if restore_editor:
                    self.restore_editors(payload)
                    self.w.preparation.edit_name.setText(payload.get('editor_name',''))
                    selection=payload.pop('_selected_region',None)
                    self.apply_current(header,payload)
                    if selection:
                        selected,geometry=selection
                        apply_format(self.w,selected,dict(geometry,settlement_state=self.project_measurements()))
                        self.w.preparation.saved_id=selected['id']
                else:
                    if 'grid' not in payload:raise ValueError('저장된 격자가 없습니다.')
                    apply_format(self.w,header,dict(payload,settlement_state=self.project_measurements()))
                if hasattr(self.w,'v10_studio'):self.w.v10_studio.refresh_region_sets()
                if hasattr(self.w,'refresh_format_choices'):self.w.refresh_format_choices()
            except Exception as exc:failed(exc)
        nisar=self.w.project.data.get('module')=='nisar'
        def read():
            header,payload=self.store.load(rid)
            if restore_editor:
                reference=payload.get('measurement_record')
                if reference:
                    _,survey=self.store.load(reference)
                    payload['settlement_state']=survey['settlement_state']
                selected=payload.get('selected_region_id')
                if selected and selected!=rid and self.store._path(selected).is_file():
                    sh,sp=self.store.load(selected)
                    if sh['kind']=='regions' and 'grid' in sp:
                        if nisar:
                            from .palette_preparation import prepare_statistics_input
                            sp['statistics_input']=prepare_statistics_input(self.store,selected,sp['grid'])
                        payload['_selected_region']=(sh,sp)
            if nisar and 'grid' in payload and (header['kind']=='regions' or rid=='palette_current'):
                from .palette_preparation import prepare_statistics_input
                payload['statistics_input']=prepare_statistics_input(self.store,payload['grid'].fingerprint() if rid=='palette_current' else rid,payload['grid'])
            return header,payload
        background(read,done,failed)
        return True

    def save_regions(self,as_format=False,current=False,name=''):
        panel=self.w.v4_palette
        if panel.model is None:return
        palette_state=panel.export_state()
        settlement=palette_state.get('settlement_state') or {}
        has_plates=bool(settlement.get('data',{}).get('plates'))
        try:
            if panel.model.names:
                payload=panel.model.apply_payload()
            elif has_plates or as_format:
                payload=dict(grid=panel.grid,boundary=panel.model.boundary.copy(),
                    sectors=panel.model.sectors.copy(),names=dict(panel.model.names))
            else:
                payload=panel.model.apply_payload()
        except Exception as exc:self.save_error(str(exc));return
        grid=payload['grid']
        applied=PlateGrid(grid.values,grid.valid_mask,grid.transform,grid.crs,grid.dates,grid.unit,
            payload['sectors'],grid.source,grid.distance_crs)
        state=dict(payload,grid=applied,palette_grid=grid,palette_state=palette_state,
                   settlement_state=snapshot_payload(settlement))
        if current:return self.save_edit(name,state)
        if as_format:
            state.pop('settlement_state',None)
            state['palette_state']={k:v for k,v in palette_state.items() if k!='settlement_state'}
        return self.enqueue('regions','구역팔레트 형식' if as_format else 'Regions',state)

    def apply_settlement(self,state):
        """Measured locations are a display layer, never planner stations/sectors."""
        self.w.v4_palette.set_settlement_state(snapshot_payload(state))
        self.w.v4_go('palette')
        self.status.setText(self.text('실측값 데이터를 적용했습니다. InSAR 자료를 불러온 뒤 분석결과 적용을 누르세요.',
            'Measured plates applied. Load InSAR data, then apply to analysis results.'))

    def sync_plate_overlay(self,state):
        self.w.v4_plate_compare.sync_overlay_state(state.get('settlement_state',{}))

    def apply_palette_result(self):
        ident=self.save_regions()
        if ident:self._navigate_result_ids.add(ident)

    def result_ready(self,payload):
        # Compatibility with callers that announce editor changes. Saving is
        # explicit and reads the current editor, including manual edits.
        return

    def save_skater(self):
        panel=self.w.v3_plates
        if panel.worker is not None or panel.grouping is None:return
        try:state=panel.export_state()
        except Exception as exc:self.save_error(str(exc));return
        record={key:state[key] for key in ('grid','grouping','plan','stations','boundary','names')}
        record['panel_state']=state;record.update(self.palette_snapshot())
        return self.enqueue('skater','SKATER',record)

    def save_comparison(self,payload):
        if not payload.get('comparison') and not payload.get('settlement_state',{}).get('data',{}).get('plates'):return
        return self.enqueue('comparison','Plate comparison',payload)

    def save_result_view(self,payload):
        header=self.catalog.spatial.header
        if header:
            return self.enqueue(header['kind'],header['title'],payload)

    def capture_moran(self):
        s=self.w.spatial;result=getattr(s,'result',None);layer=getattr(s,'layer',None)
        if getattr(s,'running',False) or result is None or layer is None:return
        if not isinstance(result,dict) or not (result.get('arrays') or result.get('report')):return
        names={str(s.map_choice.itemData(i)):s.map_choice.itemText(i) for i in range(s.map_choice.count())}
        saved_layer={key:getattr(layer,key) for key in ('values','valid','unit','grid','report','extras','intrinsic') if hasattr(layer,key)}
        return self.enqueue('moran',str(result.get('report',{}).get('method','Moran')),
            {'layer':saved_layer,'result':result,'map_names':names})

    def restore_result(self,header,payload):
        if self.w.v3_plates.worker is not None or self.loading:
            self.catalog.status.setText(self.text('분석이 끝난 뒤 복원하세요.','Wait for analysis before restoring.'));self.catalog.status.show();return
        try:
            # The result view keeps its own saved snapshot while an independent
            # copy becomes editable. Continuing a run must not change its view.
            payload=snapshot_payload(payload)
            if header['kind']=='comparison':
                self.w.v4_plate_compare.restore_state(payload);self.w.v4_go('plate_compare');return
            if header['kind']=='regions' and (not payload.get('palette_state') or payload.get('palette_grid',payload.get('grid')) is None):
                raise ValueError('Saved region record has no source grid or palette state.')
            if header['kind'] in ('regions','skater','plates'):
                survey=self.project_measurements()
                payload['settlement_state']=survey
                if payload.get('palette_state'):payload['palette_state']['settlement_state']=survey
            self.restore_editors(payload)
            self._checkpoint_restore_failed=False
            if header['kind']=='regions':
                self.w.v4_go('palette')
            else:
                self._last_grouping=self.w.v3_plates.grouping
                self.group_id=header['id'] if header['kind']=='skater' else None
                self.plate_id=header['id'] if header['kind']=='plates' else None;self.w.v4_go('plates')
        except Exception as exc:self.status.setText(str(exc))

    def flush(self):
        self.draft_timer.stop();self.start_write()
