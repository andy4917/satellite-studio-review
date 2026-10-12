"""Bind palette, SKATER and durable result snapshots to one V4 project."""
from __future__ import annotations
from pathlib import Path
from types import MethodType
import uuid
import copy
import numpy as np
from PySide6.QtCore import QObject, QTimer, Signal, QThread
from PySide6.QtWidgets import QWidget,QHBoxLayout,QLabel,QPushButton,QFileDialog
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
        try:self.done.emit(self.store.save(*self.job))
        except Exception as exc:self.failed.emit(str(exc))


class SpatialWorkflow(QObject):
    def __init__(self,w,window,old_plates):
        super().__init__(w);self.w=w;self.window=window;self.lang='ko'
        self.store=SpatialStore(w.project.root,w.project);self.queue=[];self.writer=None;self.loading=False
        self._last_moran=None;self._last_grouping=None;self.group_id=None;self.plate_id=None
        self._manual_record=None;self._manual_failed=False;self._automatic_record=None
        self._external_sync_active=False
        self._checkpoint_restore_pending=True;self._checkpoint_restore_failed=False
        self.catalog=ResultCatalog(w.v4_spatial_results,self.store);w.v4_result_catalog=self.catalog
        self.catalog.load_record=self.load_recovery
        self.catalog.restore_requested.connect(self.restore_result)
        self.catalog.records_deleted.connect(lambda _:w.spatial.refresh_history())
        self.bar=QWidget();bar=QHBoxLayout(self.bar);bar.setContentsMargins(4,2,4,2)
        self.current=QPushButton();self.open=QPushButton();self.status=QLabel();self.status.setWordWrap(True)
        bar.addWidget(self.current);bar.addWidget(self.open);bar.addWidget(self.status,1)
        w.v4_palette.layout().insertWidget(0,self.bar)
        self.current.clicked.connect(self.load_current);self.open.clicked.connect(self.choose_file)
        w.v4_palette.applied.connect(self.apply_regions);w.v4_palette.changed.connect(self.draft_changed)
        w.v4_palette.analysis_save_button.clicked.connect(self.save_regions)
        w.v3_plates.analysis_save_button.clicked.connect(self.save_skater)
        w.v4_plate_compare.analysis_save_requested.connect(self.save_comparison)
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
        self.lang=code;self.current.setText(self.text('현재 InSAR 결과 불러오기','Load current InSAR result'))
        self.open.setText(self.text('시계열 파일 열기…','Open time-series file…'))
        self.w.spatial.save_button.setText(self.text('분석결과 저장','Save analysis result'))
        self.moran_export.setText(self.text('분석 파일 내보내기','Export analysis files'))
        self.catalog.set_language(code)

    def busy(self):return self._checkpoint_restore_pending or self.loading or self.writer is not None or bool(self.queue) or self._external_sync_active

    def enqueue(self,kind,title,payload,record_id=None):
        # Each click is a new immutable result, including saves after restoring
        # an older result. Freeze before allowing the editor to change again.
        record_id=uuid.uuid4().hex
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

    def saved(self,header):
        self.catalog.refresh(select_id=header['id'])
        self.status.setText(self.text('분석결과 저장 완료 · 공간분석 결과에서 선택할 수 있습니다.',
            'Analysis result saved · select it in Spatial results.'))
        self.window.statusBar().showMessage(self.status.text(),10000)

    def save_error(self,error):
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
        path,_=QFileDialog.getOpenFileName(self.w,self.text('변위 시계열 선택','Choose displacement time series'),'','Time series (*.h5 *.he5 *.hdf5 *.npz)')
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
        self.load_file(str(info.path),w.viewer.dataset.currentText())

    def load_file(self,path,dataset=None):
        if self.loading or self.w.v3_plates.worker is not None:
            self.status.setText(self.text('현재 불러오기·분석이 끝난 뒤 다시 시도하세요.','Wait for loading / analysis to finish.'));return
        self.loading=True;self.current.setEnabled(False);self.open.setEnabled(False)
        self.status.setText(self.text('원본 시계열과 좌표를 읽는 중…','Reading native time series and coordinates…'))
        from satellite_studio_v4.core.jobs import background
        def work():
            if str(path).lower().endswith('.npz'):return load_grid(path)[0]
            import h5py
            from satellite_studio_v4.core import raster
            info=raster.inspect(str(path))
            choice=dataset if dataset in info.datasets and len(info.shapes[dataset])==3 else 'timeseries'
            if choice not in info.datasets or len(info.shapes[choice])!=3:
                raise ValueError(self.text('누적 변위 시계열 파일을 선택하세요. 속도(m/년)는 구역 시계열 입력이 아닙니다.','Choose cumulative displacement time series, not a velocity (m/year) raster.'))
            if info.transform is None or not info.crs:raise ValueError('A georeferenced native grid is required.')
            if np.prod(info.shapes[choice])*8>1024**3:raise ValueError('Time series exceeds 1 GiB; use a cropped analysis project.')
            with h5py.File(path,'r') as h:
                attrs=raster.hdf_attrs(info,h[choice]);values=raster._valid(h[choice][...],attrs)
                unit=attrs.get('UNIT',info.attrs.get('UNIT',''))
            if isinstance(unit,bytes):unit=unit.decode()
            factors={'m':1.,'mm':.001,'cm':.01}
            if unit not in factors:raise ValueError('Displacement unit must explicitly be m, cm or mm; found '+str(unit))
            values=np.asarray(values,float)*factors[unit]
            return PlateGrid(values,np.isfinite(values).any(axis=0),tuple(info.transform)[:6],str(info.crs),
                info.dates,'m',source={'path':str(Path(path).resolve()),'dataset':choice,'component':str(info.attrs.get('V3_COMPONENT','LOS')),
                'original_unit':unit,'scale_to_m':factors[unit],'quality_mask':'finite source samples only; no added quality mask'})
        def done(grid):
            self.loading=False;self.current.setEnabled(True);self.open.setEnabled(True);self.accept_grid(grid)
        def failed(error):
            self.loading=False;self.current.setEnabled(True);self.open.setEnabled(True);self.status.setText(str(error))
        background(work,done,failed)

    def accept_grid(self,grid):
        self.draft_timer.stop();self.save_draft();self.w.v4_palette.set_grid(grid)
        self.w.v4_go('palette');self.status.setText(self.text('초록 경계를 칠해 구역을 만드세요.','Paint green boundaries to define closed regions.'))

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

    def save_regions(self):
        panel=self.w.v4_palette
        if panel.model is None:return
        try:payload=panel.model.apply_payload()
        except Exception as exc:self.save_error(str(exc));return
        grid=payload['grid']
        applied=PlateGrid(grid.values,grid.valid_mask,grid.transform,grid.crs,grid.dates,grid.unit,
            payload['sectors'],grid.source,grid.distance_crs)
        state=dict(payload,grid=applied,palette_grid=grid,palette_state=panel.export_state())
        return self.enqueue('regions','Regions',state)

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
        if not payload.get('comparison'):return
        return self.enqueue('comparison','Plate comparison',payload)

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
