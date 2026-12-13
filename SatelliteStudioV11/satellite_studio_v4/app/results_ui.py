"""A large result canvas with a single collapsible inspector on its right."""
from types import MethodType
from PySide6.QtCore import Qt,QTimer,QObject,QEvent,QRect
from PySide6.QtWidgets import (QWidget,QVBoxLayout,QHBoxLayout,QFormLayout,QLabel,
    QPushButton,QScrollArea,QStackedWidget,QSizePolicy,QGroupBox,QRubberBand,QFileDialog)


def compact(widget):
    widget.setMinimumWidth(0)
    widget.setSizePolicy(QSizePolicy.Expanding,widget.sizePolicy().verticalPolicy())
    if hasattr(widget,'setSizeAdjustPolicy'):
        widget.setSizePolicy(QSizePolicy.Ignored,widget.sizePolicy().verticalPolicy())
        widget.setSizeAdjustPolicy(widget.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        widget.setMinimumContentsLength(10)


class RegionSelection(QObject):
    """Shift-drag captures a display rectangle; statistics read native pixels."""
    def __init__(self,canvas,callback):
        super().__init__(canvas);self.canvas=canvas;self.callback=callback;self.origin=None
        self.band=QRubberBand(QRubberBand.Rectangle,canvas.viewport());canvas.viewport().installEventFilter(self)
    def eventFilter(self,obj,event):
        if not isinstance(event, QEvent):
            return False
        if event.type()==QEvent.MouseButtonPress and event.button()==Qt.LeftButton and event.modifiers()&Qt.ShiftModifier:
            self.origin=event.position().toPoint();self.band.setGeometry(QRect(self.origin,self.origin));self.band.show();return True
        if self.origin is not None and event.type()==QEvent.MouseMove:
            self.band.setGeometry(QRect(self.origin,event.position().toPoint()).normalized());return True
        if self.origin is not None and event.type()==QEvent.MouseButtonRelease:
            rect=QRect(self.origin,event.position().toPoint()).normalized();self.origin=None;self.band.hide()
            if rect.width()>5 and rect.height()>5:self.callback(self.canvas,self.canvas.mapToScene(rect).boundingRect())
            return True
        return False


class ResultsUI(QObject):
    def __init__(self,w,window):
        super().__init__(w)
        from .results_layout import install
        install(self,w,window)

    def set_tools_visible(self,show):
        self.drawer.setVisible(show);self.toggle.setText('도구 닫기' if show else '도구 열기');self.refresh_mode()

    def open_point_series(self):
        from .results_layout import open_point_series
        open_point_series(self)

    def mask_description(self):
        if self.r.key in ('up','east'):return '결합 결과의 유효 영역'
        return getattr(self.w.viewer.info,'mask_label','원본 · 별도 표시 마스크 미적용')

    def invalidate_series(self,*_):
        r=self.r;r.los_request+=1;r.los_series=None;r.series=None;r._los_series_key=None;r.los_series_metadata={}
        self.w.viewer.v2_point=None;r.row.clear();r.col.clear();r.sample.clear()
        self._point_requested=False
        self.w.viewer.v2_map.canvas.color_limits=(None,None)
        for edit in (self.w.viewer.vmin,self.w.viewer.vmax):edit.clear()
        self._last_limits[False]=('','');self.color_error.clear();self.color_error.hide()
        self.roi_generation+=1
        self.selection_status.setText('Shift + 드래그 · 선택 영역 통계   |   클릭 · 지점 시계열   |   '+self.mask_description())
        if r.key not in ('up','east'):r.draw_series()

    def show_quality_record(self,path):
        from pathlib import Path
        from .library import _reference
        source=Path(path).resolve();message=''
        for run in self.w.project.data.get('runs',[]):
            folder=_reference(self.w.project.root,run.get('working_directory'))
            if folder and source.is_relative_to(folder):
                message=str(run.get('quality_warning') or run.get('note') or '')
                break
        self.quality_notice.setText(('저장된 품질 기록 · '+message+'\n' if message else '')+'현재 보기 · '+self.mask_description())
        self.quality_notice.setVisible(True)
        self.selection_status.setText('Shift + 드래그 · 선택 영역 통계   |   클릭 · 지점 시계열   |   '+self.mask_description())

    def refresh_mode(self,*_):
        from .results_layout import refresh
        refresh(self)

    def _late_terrain(self):
        if self.r.modes.currentIndex()==1 and self.w.v3_multi.terrain is not None:self.refresh_mode()

    def send_spatial(self):
        w=self.w;r=self.r
        path=w.v3_multi.paths.get(r.key) if r.key in ('up','east') and getattr(w.v3_multi,'paths',None) else str(w.viewer.info.path) if w.viewer.info else None
        if not path:self.selection_status.setText('결과를 먼저 여세요.');return
        if r.key not in ('up','east'):
            w.spatial.connect_view(w.viewer.info,w.viewer.dataset.currentText(),w.viewer.slider.value());w.v4_go('moran');return
        w.spatial.path.setText(str(path));w.spatial.mask.clear();w.spatial.quality.clear();w.spatial.probe();w.v4_go('moran')

    def save_png(self):
        r=self.r;combined=r.key in ('up','east');mode=r.modes.currentIndex()
        if getattr(getattr(self,'products',None),'companion',None):
            path,_=QFileDialog.getSaveFileName(self.w,'현재 산출물 보기 저장','','PNG (*.png)')
            if path:self.products.page.grab().save(path)
            return
        if mode==0:
            (self.w.v3_multi.map if combined else self.w.viewer.v2_map).save();return
        path,_=QFileDialog.getSaveFileName(self.w,'현재 결과 그림 저장','','PNG (*.png)')
        if not path:return
        try:
            if mode==2:r.figure.savefig(path,dpi=180)
            elif combined:self.w.v3_multi.terrain.save_png(path)
            else:self.w.viewer.terrain.save_png(path)
        except Exception as exc:self.window.error(str(exc))

    def save_series(self):
        r=self.r
        if r.series is None:self.window.error('먼저 지도에서 시계열 지점을 선택하세요.');return
        path,_=QFileDialog.getSaveFileName(self.w,'선택 지점 시계열 저장','','CSV (*.csv)')
        if not path:return
        import csv,numpy as np
        _,dates,values,row,col,component=r.series
        combined=r.key in ('up','east')
        unit='m' if combined else r.los_series[5]
        source=self.w.v3_multi.paths.get(r.key,'') if combined else self.w.viewer.info.path
        try:
            with open(path,'w',encoding='utf-8-sig',newline='') as f:
                writer=csv.writer(f);writer.writerow(['date','row','column','component','displacement','unit','view_source','quality_mask'])
                writer.writerows((date,row,col,r.key.upper() if combined else 'LOS',float(value) if np.isfinite(value) else '',unit,str(source),self.mask_description()) for date,value in zip(dates,values))
        except Exception as exc:self.window.error(str(exc))

    def save_tiff(self):
        if self.r.key not in ('up','east'):self.w.viewer.save_tiff();return
        source=self.w.v3_multi.paths.get(self.r.key)
        if not source:self.window.error('저장할 결합 결과를 먼저 여세요.');return
        path,_=QFileDialog.getSaveFileName(self.w,'현재 성분 원본 격자 저장','','GeoTIFF (*.tif)')
        if not path:return
        from satellite_studio_v4.core import raster
        from satellite_studio_v4.core.jobs import background
        epoch=max(0,self.w.v3_multi.date_choice.currentIndex())
        def work():
            info=raster.inspect(str(source));dataset='timeseries' if 'timeseries' in info.datasets else info.datasets[0]
            raster.export_tiff(info,dataset,epoch,path)
        def done(*_):
            from shiboken6 import isValid
            if isValid(self.selection_status):self.selection_status.setText('GeoTIFF 저장 완료 · '+path)
        background(work,done,self.window.error)

    def send_plate(self):
        r=self.r;w=self.w
        if r.series is None:r.sample.setText('먼저 지도에서 지점을 선택하세요.');return
        _,dates,values,row,col,component=r.series
        from pathlib import Path
        metadata={'row':row,'col':col}
        unit='m'
        if r.key in ('up','east'):
            result=w.v3_multi.result;transform=result.grid.affine() if callable(getattr(result.grid,'affine',None)) else __import__('affine').Affine(*result.grid.transform)
            crs=result.grid.crs;metadata['source']=str(w.v3_multi.paths.get(r.key,''))
        else:
            info=w.viewer.info;transform=info.transform;crs=info.crs;metadata['source']=str(info.path);unit=r.los_series[5] if r.los_series else str(info.attrs.get('UNIT','m'));component='LOS'
            metadata.update(getattr(r,'los_series_metadata',{}))
            from satellite_studio_v4.core import network_quality, raster
            try:
                source = metadata.get('source') or info.path
                series_info = info if str(info.path)==str(source) else raster.inspect(str(source))
                if info.view_mask is not None and not info.view_mask[row,col]:
                    r.sample.setText('선택 영역에 유효한 관측값이 없습니다.')
                    return
                if not network_quality.point_supported(series_info,row,col):
                    self.window.error('선택한 지점은 역산되지 않았거나 날짜 연결망이 끊겨 침하판과 비교할 수 없습니다.')
                    return
            except (OSError, IndexError, ValueError) as exc:
                self.window.error(str(exc))
                return
            geometry=Path(info.path).parent/'inputs/geometryGeo.h5'
            if geometry.is_file():
                import h5py,numpy as np
                with h5py.File(geometry,'r') as h:
                    if 'incidenceAngle' in h and 0<=row<h['incidenceAngle'].shape[0] and 0<=col<h['incidenceAngle'].shape[1]:
                        angle=float(h['incidenceAngle'][row,col])
                        if np.isfinite(angle):metadata['incidence']=angle
        if transform and crs:
            from pyproj import Transformer
            x,y=transform*(col+.5,row+.5);metadata['lon'],metadata['lat']=Transformer.from_crs(crs,4326,always_xy=True).transform(x,y)
        w.v4_plate_compare.set_insar(dates,values,unit=unit,component=component,metadata=metadata);w.v4_go('plate_compare')

    def send_skater(self):
        if hasattr(self.w,'v4_spatial_workflow'):
            self.w.v4_spatial_workflow.load_current();return
        from satellite_studio_v4.core.jobs import background
        import numpy as np
        w=self.w;r=self.r
        if w.v3_plates.worker is not None:self.window.error('실행 중인 SKATER 작업을 먼저 마치세요.');return
        if r.key in ('up','east') and w.v3_multi.result is not None:
            result=w.v3_multi.result
            w.v3_plates.set_grid(getattr(result,r.key),result.support_mask,result.grid.transform,result.grid.crs,result.dates,unit='m',source={'component':r.key})
            w.v4_go('plates');return
        info=w.viewer.info
        if info is None:self.window.error('누적 변위 시계열을 먼저 여세요.');return
        dataset=w.viewer.dataset.currentText()
        if len(info.shapes[dataset])!=3 or not info.transform or not info.crs:self.window.error('좌표가 있는 누적 변위 시계열을 선택하세요.');return
        if np.prod(info.shapes[dataset])*8>1024**3:self.window.error('이 시계열은 큽니다. 분석 영역을 줄인 프로젝트를 사용하세요.');return
        self.skater.setEnabled(False)
        source_generation=w.viewer.generation;source_path=str(info.path)
        def current():
            from shiboken6 import isValid
            return isValid(self) and isValid(w) and w.viewer.generation==source_generation and w.viewer.info is not None and str(w.viewer.info.path)==source_path
        def work():
            import h5py
            from satellite_studio_v4.core import raster, view_masks
            checked = view_masks.for_analysis(info)
            with h5py.File(info.path,'r') as h:values=raster.apply_view_mask(checked,raster._valid(h[dataset][...],raster.hdf_attrs(info,h[dataset])))
            return values,checked
        def done(payload):
            from shiboken6 import isValid
            if not isValid(self):return
            self.skater.setEnabled(True)
            if not current():return
            values,checked = payload
            w.v3_plates.set_grid(values,np.isfinite(values).any(axis=0),info.transform,str(info.crs),info.dates,unit=str(info.attrs.get('UNIT','m')),source={'component':'LOS','path':str(info.path),'quality_mask':checked.mask_label,'network_quality':checked.network_quality})
            w.v3_plates.input_status.setText(w.v3_plates.input_status.text()+' · '+checked.mask_label)
            w.v4_go('plates')
        def failed(error):
            from shiboken6 import isValid
            if isValid(self):
                self.skater.setEnabled(True)
                if current():self.window.error(str(error))
        background(work,done,failed)

    def region(self,canvas,rect):
        from satellite_studio_v4.core.jobs import background
        self.roi_generation+=1;token=self.roi_generation
        r=self.r;combined=r.key in ('up','east');viewer=self.w.viewer
        if not canvas.geo:self.selection_status.setText('좌표가 있는 결과를 먼저 여세요.');return
        from PySide6.QtCore import QPointF
        import numpy as np
        corners=[]
        for t in np.linspace(0,1,17):
            for point in (QPointF(rect.left()+t*rect.width(),rect.top()),QPointF(rect.right(),rect.top()+t*rect.height()),QPointF(rect.right()-t*rect.width(),rect.bottom()),QPointF(rect.left(),rect.bottom()-t*rect.height())):
                corners.append(canvas.source_cell(point))
        if combined:
            result=self.w.v3_multi.result
            if result is None:return
            values=getattr(result,r.key)[max(0,self.w.v3_multi.date_choice.currentIndex())];shape=values.shape;unit='m'
            info=None
        else:
            info=viewer.info
            if info is None:return
            if getattr(viewer,'v2_pending',0):self.selection_status.setText('지도 시점 갱신 후 영역을 다시 선택하세요.');return
            dataset=viewer.dataset.currentText();shape=info.shapes[dataset][-2:];epoch=viewer.slider.value();unit=str(info.attrs.get('UNIT',''))
        context=(r.key,self.w.v3_multi.date_choice.currentIndex(),viewer.generation,viewer.dataset.currentText(),viewer.slider.value(),str(viewer.info.path) if viewer.info else '')
        def current():
            from shiboken6 import isValid
            if not isValid(self) or not isValid(self.selection_status):return False
            return token==self.roi_generation and context==(r.key,self.w.v3_multi.date_choice.currentIndex(),viewer.generation,viewer.dataset.currentText(),viewer.slider.value(),str(viewer.info.path) if viewer.info else '')
        r0=max(0,min(p[0] for p in corners));r1=min(shape[0],max(p[0] for p in corners)+1)
        c0=max(0,min(p[1] for p in corners));c1=min(shape[1],max(p[1] for p in corners)+1)
        if r0>=r1 or c0>=c1:self.selection_status.setText('선택 영역에 데이터가 없습니다.');return
        if (r1-r0)*(c1-c0)>5_000_000:self.selection_status.setText('영역이 큽니다. 500만 격자 이하로 나눠 선택하세요.');return
        transform,crs=canvas.geo;bounds=(rect.left(),rect.top(),rect.right(),rect.bottom())
        self.selection_status.setText('선택 영역 원본 격자를 읽는 중…')
        def work():
            import numpy as np
            from pyproj import Transformer
            quality_label = None
            if combined:a=values[r0:r1,c0:c1].copy()
            elif str(info.path).lower().endswith(('.tif','.tiff')):
                import rasterio
                with rasterio.open(info.path) as f:a=f.read(int(dataset.split()[-1]),window=rasterio.windows.Window(c0,r0,c1-c0,r1-r0),masked=True).astype(float).filled(np.nan)
            else:
                import h5py
                from satellite_studio_v4.core import raster, view_masks
                checked = view_masks.for_analysis(info)
                quality_label = checked.mask_label
                with h5py.File(info.path) as f:
                    ds=f[dataset];index=(epoch,slice(r0,r1),slice(c0,c1)) if ds.ndim==3 else (slice(r0,r1),slice(c0,c1));a=raster.apply_view_mask(checked,raster._valid(ds[index],raster.hdf_attrs(info,ds)),slice(r0,r1),slice(c0,c1))
            rr,cc=np.indices(a.shape);xx,yy=transform*(cc+c0+.5,rr+r0+.5);xx,yy=Transformer.from_crs(crs,3857,always_xy=True).transform(xx,yy)
            left,top,right,bottom=bounds;inside=(xx>=left)&(xx<=right)&(-yy>=top)&(-yy<=bottom)
            valid=a[inside&np.isfinite(a)]
            return dict(n=int(valid.size),total=int(inside.sum()),mean=float(valid.mean()) if valid.size else None,min=float(valid.min()) if valid.size else None,max=float(valid.max()) if valid.size else None,quality_label=quality_label)
        def done(stats):
            if not current():return
            if not stats['n']:self.selection_status.setText('선택 영역에 유효한 관측값이 없습니다.');return
            self.selection_status.setText(f"선택 영역 · 유효 {stats['n']:,}/{stats['total']:,} 격자 · 평균 {stats['mean']:.5g} · 최소 {stats['min']:.5g} · 최대 {stats['max']:.5g} · 차이 {stats['max']-stats['min']:.5g} {unit} · "+(stats['quality_label'] or self.mask_description()))
        background(work,done,lambda error:self.selection_status.setText(str(error)) if current() else None)
