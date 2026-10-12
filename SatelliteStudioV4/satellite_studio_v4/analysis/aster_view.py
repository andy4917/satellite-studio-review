"""Independent ASTER inspection; never changes the primary terrain or E/U."""
from pathlib import Path
import numpy as np
from PySide6.QtCore import QThreadPool
from PySide6.QtWidgets import QWidget,QVBoxLayout,QHBoxLayout,QLabel,QPushButton,QLineEdit
from satellite_studio_v4.input.maps import MapView
from .multi_view import path_row,Task
from .research_hub import ResearchLabels


class AsterPanel(QWidget):
    def __init__(self,project,multi):
        super().__init__();self.project=project;self.multi=multi;self.task=None
        root=QVBoxLayout(self);self.labels=ResearchLabels(self)
        self.labels.add(QLabel(self),'setText','ASTER terrain · independent reference','ASTER 지형 · 별도 참고 자료')
        title=self.findChildren(QLabel)[0];root.addWidget(title)
        note=QLabel();note.setWordWrap(True);root.addWidget(note)
        self.labels.add(note,'setText','ASTER GDEM V3 · EGM96 heights, 2000–2013 composite. This page does not replace the main 3D terrain or change displacement results.','ASTER GDEM V3 · EGM96 고도, 2000–2013 합성 자료. 기본 3D 지형과 변위 계산 결과에는 적용하지 않습니다.')
        self.path=QLineEdit(project.data.get('v3',{}).get('aster_dem',project.data.get('v3',{}).get('fusion',{}).get('dem','')));root.addWidget(path_row(self.path,'ASTER GDEM'))
        row=QHBoxLayout();root.addLayout(row);self.research=QPushButton();row.addWidget(self.research)
        self.labels.add(self.research,'setText','Search / download ASTER','ASTER 검색 / 다운로드')
        self.open=QPushButton();row.addWidget(self.open);self.labels.add(self.open,'setText','View ASTER elevation','ASTER 고도 보기');self.open.clicked.connect(self.load)
        self.map=MapView();root.addWidget(self.map,1);self.status=QLabel();self.status.setWordWrap(True);root.addWidget(self.status)

    def set_path(self,path):
        self.path.setText(path);self.project.data.setdefault('v3',{})['aster_dem']=path;self.project.save()

    def load(self):
        if self.task:return
        path=self.path.text();self.set_path(path)
        grid=self.multi.result.grid if self.multi.result is not None else None
        def work(report):
            import rasterio
            from affine import Affine
            if grid is not None:
                from .multigeometry import align_dem
                values,_,meta=align_dem(path,grid,vertical_datum='EGM96 orthometric',product='ASTER_GDEM_V3')
                transform=Affine(*grid.transform);crs=grid.crs
            else:
                with rasterio.open(path) as ds:
                    if not ds.crs:raise ValueError('ASTER CRS is missing.')
                    stride=max(1,int(np.ceil(max(ds.height,ds.width)/1200)))
                    h=int(np.ceil(ds.height/stride));w=int(np.ceil(ds.width/stride))
                    values=ds.read(1,out_shape=(h,w),masked=True).astype(float).filled(np.nan)
                    values[values==-9999]=np.nan
                    transform=ds.transform*Affine.scale(ds.width/w,ds.height/h);crs=ds.crs.to_string()
            h,w=values.shape
            return dict(values=values,transform=transform,crs=crs,stride=1,row_offset=0,col_offset=0,x=np.arange(w),y=np.arange(h))
        self.open.setEnabled(False);self.status.setText('Reading ASTER…');self.task=Task(work)
        def done(data):
            self.task=None;self.open.setEnabled(True)
            self.map.show_data(data,'ASTER GDEM V3 · EGM96 elevation','m',False)
            self.status.setText(str(Path(path)))
        def error(message):
            self.task=None;self.open.setEnabled(True);self.status.setText(message)
        self.task.signals.done.connect(done);self.task.signals.error.connect(error);QThreadPool.globalInstance().start(self.task)

    def shutdown(self):
        if self.task:raise RuntimeError('Wait for ASTER loading before closing the project.')
