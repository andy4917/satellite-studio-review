from pathlib import Path
from datetime import datetime
import csv
import numpy as np
from PySide6.QtCore import Qt,QTimer,Signal
from PySide6.QtWidgets import QWidget,QVBoxLayout,QHBoxLayout,QComboBox,QLabel,QPushButton,QTabWidget,QPlainTextEdit,QFileDialog,QCheckBox,QLineEdit,QSizePolicy
from matplotlib.figure import Figure
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg,NavigationToolbar2QT
from satellite_studio_v4.core.jobs import background
from .maps import MapView,SurfaceView
from .products import read,point
from .analysis import dem_on_grid

class Viewer(QWidget):
    def __init__(self):
        super().__init__();self.products=[];self.generation=0;self.pending=0;self.aoi=None;self.payload=None;self.series=[];self.selected=None
        self.animation=QTimer(self);self.play=QPushButton();self.large_dialog=None
        lay=QVBoxLayout(self);lay.setContentsMargins(4,4,4,4);lay.setSpacing(4)
        row=QHBoxLayout();self.filename=QLabel('NISAR 원본');row.addWidget(self.filename,1)
        self.filename.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Preferred)
        expand=QPushButton('Expand View');expand.clicked.connect(self.expand_view);row.addWidget(expand);lay.addLayout(row)
        row=QHBoxLayout();row.addWidget(QLabel('Result File'));self.files=QComboBox();self.files.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon);self.files.setMinimumContentsLength(30);row.addWidget(self.files,1);lay.addLayout(row)
        row=QHBoxLayout();row.addWidget(QLabel('Dataset'));self.layers=QComboBox();row.addWidget(self.layers,1)
        self.quality=QCheckBox('권장 품질만');self.quality.setChecked(True);row.addWidget(self.quality);lay.addLayout(row)
        self.tabs=QTabWidget();self.map=MapView();self.tabs.addTab(self.map,'2D Map')
        graph=QWidget();gl=QVBoxLayout(graph);gl.setContentsMargins(0,0,0,0);self.figure=Figure(layout='constrained');self.canvas=FigureCanvasQTAgg(self.figure)
        gl.addWidget(NavigationToolbar2QT(self.canvas,graph));gl.addWidget(self.canvas,1);self.tabs.addTab(graph,'Pixel Time Series')
        self.terrain=SurfaceView();self.tabs.addTab(self.terrain,'3D Terrain · GPU');self.metadata=QPlainTextEdit();self.metadata.setReadOnly(True);self.tabs.addTab(self.metadata,'Metadata');lay.addWidget(self.tabs,1)
        row=QHBoxLayout();row.addWidget(QLabel('지점 (0부터)'));self.row=QLineEdit();self.col=QLineEdit();self.row.setPlaceholderText('행');self.col.setPlaceholderText('열');self.row.setMaximumWidth(90);self.col.setMaximumWidth(90);row.addWidget(self.row);row.addWidget(self.col)
        at=QPushButton('값 보기');at.clicked.connect(self.enter_point);row.addWidget(at)
        series=QPushButton('시계열 보기');series.clicked.connect(lambda:self.tabs.setCurrentIndex(1));row.addWidget(series)
        export=QPushButton('지점 CSV');export.clicked.connect(self.export_point);row.addWidget(export);row.addStretch();lay.addLayout(row)
        self.status=QLabel('파일 검사 후 원본 지도를 표시합니다.');self.status.setWordWrap(True);lay.addWidget(self.status)
        self.files.currentIndexChanged.connect(self.file_changed);self.layers.currentIndexChanged.connect(self.load);self.quality.toggled.connect(self.load)
        self.map.point.connect(self.pick);self.terrain.point.connect(self.pick);self.tabs.currentChanged.connect(self.tab_changed)
        self.dem='';self.canvas.mpl_connect('motion_notify_event',self.graph_hover);self.graph_points=[]
    def expand_view(self):
        from satellite_studio_v4.platform.expanded_view import toggle_expanded
        toggle_expanded(self)
    def set_products(self,products):
        self.products=products;self.files.blockSignals(True);self.files.clear()
        for p in products:self.files.addItem((p.date or Path(p.file).name)+' · '+p.kind)
        self.files.blockSignals(False);self.file_changed()
    def file_changed(self,*_):
        self.layers.blockSignals(True);self.layers.clear()
        if 0<=self.files.currentIndex()<len(self.products):
            p=self.products[self.files.currentIndex()]
            self.filename.setText(Path(p.file).name);self.filename.setToolTip(p.file)
            self.quality.setEnabled(p.kind=='SME2');self.quality.setText('권장 품질만' if p.kind=='SME2' else '유효 연결 성분 적용')
            for l in p.layers:self.layers.addItem(l.name+' ['+l.unit+']')
            import json
            self.metadata.setPlainText(json.dumps(p.record(),indent=2,ensure_ascii=False))
        self.layers.blockSignals(False);self.load()
    def current(self):
        i,j=self.files.currentIndex(),self.layers.currentIndex()
        if i<0 or j<0 or i>=len(self.products):return None,None
        p=self.products[i];return p,p.layers[j]
    def load(self,*_):
        p,l=self.current()
        self.selected=None;self.series=[];self.graph_points=[];self.figure.clear();self.canvas.draw_idle()
        if p is None:
            self.generation+=1;self.payload=None;self.map.payload=None;self.map.canvas.clear_data()
            self.metadata.clear();self.status.setText('파일을 선택하세요.');return
        self.generation+=1;token=self.generation;self.pending+=1;quality=self.quality.isChecked();aoi=self.aoi
        self.status.setText('원본 격자를 읽는 중…')
        def done(payload):
            self.pending-=1
            if token!=self.generation:return
            self.payload=payload;self.map.show_data(payload,p.date+' · '+l.name,l.unit)
            self.status.setText(f'EPSG:{l.epsg} · 원본 {l.shape[1]:,} × {l.shape[0]:,} · 간격 {abs(l.transform.a):g} × {abs(l.transform.e):g} m · 클릭하면 원본 지점 값을 표시합니다.')
            self.terrain_token=None
            if not np.isfinite(payload['values']).any():self.status.setText('선택 영역에 표시 가능한 값이 없습니다. 구역·품질 플래그·결측값을 파일 정보에서 확인하세요.')
            if self.tabs.currentIndex()==2:self.tab_changed(2)
        def failed(e):self.pending-=1;self.status.setText(str(e)) if token==self.generation else None
        background(lambda:read(p,l,aoi,quality,1200),done,failed)
    def tab_changed(self,index):
        if index!=2 or self.payload is None or getattr(self,'terrain_token',None)==(self.generation,self.dem):return
        payload=self.payload;p,l=self.current();token=(self.generation,self.dem)
        def install(dem):
            if token!=(self.generation,self.dem):return
            self.terrain.show_data(payload,p.date+' · '+l.name,l.unit,dem);self.terrain_token=token
        if self.dem:
            self.pending+=1
            def done(dem):self.pending-=1;install(dem)
            def failed(e):self.pending-=1;self.status.setText(str(e))
            dem_path=self.dem
            background(lambda:dem_on_grid(dem_path,payload),done,failed)
        else:install(None)
    def enter_point(self):
        try:self.pick(int(self.row.text()),int(self.col.text()))
        except ValueError:self.status.setText('행과 열은 정수로 입력하세요.')
    def pick(self,row,col):
        p,l=self.current()
        if p is None or not (0<=row<l.shape[0] and 0<=col<l.shape[1]):return
        self.row.setText(str(row));self.col.setText(str(col));self.selected=(row,col);self.map.canvas.mark(row,col)
        token=self.generation;quality=self.quality.isChecked();products=list(self.products);self.pending+=1
        def work():
            current=point(p,l,row,col,quality);series=[]
            for source in sorted(products,key=lambda s:s.date):
                other=next((a for a in source.layers if a.path==l.path and l.same_grid(a)),None)
                if other:
                    sample=point(source,other,row,col,quality);series.append(dict(date=source.date,file=source.file,**sample))
            return current,series
        def done(result):
            self.pending-=1
            if token!=self.generation or self.selected!=(row,col):return
            v,self.series=result
            self.status.setText(f'행 {row}, 열 {col} · X {v["x"]:.3f}, Y {v["y"]:.3f} · {v["value"]:.10g} {v["unit"]}'+(' · 품질 제외/결측' if not v['valid'] else '')+(' · 불확실도 '+format(v['uncertainty'],'.6g') if 'uncertainty' in v else ''))
            self.figure.clear();ax=self.figure.add_subplot(111)
            x=[datetime.fromisoformat(s['date'].replace('Z','+00:00')) for s in self.series];y=[s['value'] if s['valid'] else np.nan for s in self.series]
            line,=ax.plot(x,y,'o-',linewidth=1.2,markersize=4);self.graph_points=[(line,s) for s in self.series]
            ax.set_xlabel('Acquisition time');ax.set_ylabel(l.unit);ax.set_title(f'{l.name} · row {row}, col {col}')
            if p.kind=='GUNW':ax.set_title(f'Pair phase (not displacement time series) · row {row}, col {col}')
            ax.grid(alpha=.25);self.figure.autofmt_xdate();self.canvas.draw_idle()
        def failed(e):self.pending-=1;self.status.setText(str(e))
        background(work,done,failed)
    def graph_hover(self,event):
        from PySide6.QtWidgets import QToolTip
        from PySide6.QtGui import QCursor
        if event.inaxes is None or not self.graph_points:QToolTip.hideText();return
        line=self.graph_points[0][0];xy=line.get_transform().transform(line.get_xydata());dist=np.hypot(xy[:,0]-event.x,xy[:,1]-event.y);dist[~np.isfinite(dist)]=np.inf
        i=int(np.argmin(dist))
        if dist[i]<=10:
            s=self.series[i];QToolTip.showText(QCursor.pos(),f'{s["date"]}\n{s["value"]:.10g} {s["unit"]}',self.canvas)
        else:QToolTip.hideText()
    def export_point(self):
        if not self.series:self.status.setText('지도에서 지점을 선택하세요.');return
        path,_=QFileDialog.getSaveFileName(self,'지점 시계열 저장','','CSV (*.csv)')
        if path:
            fields=list(dict.fromkeys(k for s in self.series for k in s))
            with open(path,'w',encoding='utf-8-sig',newline='') as f:w=csv.DictWriter(f,fieldnames=fields);w.writeheader();w.writerows(self.series)
