"""Add a full viewport map to the preserved V1 viewer without changing its readers."""
import math
from types import MethodType,SimpleNamespace
import numpy as np
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QWidget,QVBoxLayout,QHBoxLayout,QLabel,QPushButton,QLineEdit
from satellite_studio_v4.core.jobs import background
from satellite_studio_v4.core import raster
from .maps import MapView
from shiboken6 import isValid

def install(viewer):
    if getattr(viewer,'v2_map',None):return
    page=QWidget();lay=QVBoxLayout(page);lay.setContentsMargins(0,0,0,0)
    map_=MapView();map_.cmap.setCurrentText('RdBu_r');lay.addWidget(map_,1)
    row=QHBoxLayout();rr=QLineEdit();cc=QLineEdit();rr.setMaximumWidth(90);cc.setMaximumWidth(90);rr.setPlaceholderText('행');cc.setPlaceholderText('열')
    row.addWidget(rr);row.addWidget(cc);at=QPushButton('지점 값');series=QPushButton('지점 시계열');row.addWidget(at);row.addWidget(series);row.addStretch();lay.addLayout(row)
    status=QLabel('지도 전체에서 드래그 이동 · 휠 확대 · 클릭 지점 값');status.setWordWrap(True);lay.addWidget(status)
    index=viewer.tabs.addTab(page,'2D 자유 보기');viewer.v2_map=map_;viewer.v2_point=None;viewer.v2_pending=0
    old_loaded=viewer.loaded
    def loaded(self,data,token):
        if not isValid(self) or not isValid(map_):return
        old_loaded(data,token)
        if token!=self.generation or self.info is None:return
        info=self.info;ds=self.dataset.currentText();h,w=info.shapes[ds][-2:]
        # V1 raster.preview uses independent row/column strides. Read a bounded
        # equal-stride preview for this viewport, with exact original coordinates.
        stride=max(1,math.ceil(max(h,w)/1200));generation=self.generation;epoch=self.slider.value();self.v2_pending+=1
        def work():
            from satellite_studio_v4.app.reference_pixel import reference_pixel
            if (not str(info.path).lower().endswith(('.tif','.tiff'))
                    and max(1,math.ceil(h/1000))==stride and max(1,math.ceil(w/1000))==stride):
                a=data
            elif str(info.path).lower().endswith(('.tif','.tiff')):
                import rasterio
                with rasterio.open(info.path) as f:
                    # Native cell sampling avoids a misleading source-point offset.
                    if h*w<=20_000_000:a=f.read(int(ds.split()[-1]),masked=True)[::stride,::stride].astype(float).filled(np.nan)
                    else:
                        from rasterio.windows import Window
                        a=np.full((math.ceil(h/stride),math.ceil(w/stride)),np.nan)
                        for r in range(0,h,stride):a[r//stride]=f.read(int(ds.split()[-1]),window=Window(0,r,w,1),masked=True)[0,::stride].astype(float).filled(np.nan)
            else:
                import h5py
                with h5py.File(info.path) as f:
                    d=f[ds];sel=(epoch,slice(None,None,stride),slice(None,None,stride)) if len(d.shape)==3 else (slice(None,None,stride),slice(None,None,stride))
                    a=raster._valid(d[sel],raster.hdf_attrs(info,d))
            a=raster.apply_view_mask(info,a,slice(None,None,stride),slice(None,None,stride))
            return dict(values=a,row_offset=0,col_offset=0,stride=stride,x=np.arange(0,w,stride),y=np.arange(0,h,stride),transform=info.transform,crs=info.crs,reference_pixel=reference_pixel(info,ds))
        def done(payload):
            self.v2_pending-=1
            if not isValid(self) or not isValid(map_) or not isValid(self.date):return
            if generation!=self.generation:return
            identity=(info.path,ds,info.mask_label)
            map_.show_data(payload,ds+' · '+self.date.text(),str(info.attrs.get('UNIT','')),getattr(self,'v2_identity',None)!=identity);self.v2_identity=identity
            if self.tabs.currentIndex()==0:self.tabs.setCurrentIndex(index)
        def failed(e):
            self.v2_pending-=1
            if isValid(status):status.setText(str(e))
        background(work,done,failed)
    viewer.loaded=MethodType(loaded,viewer)
    def pick(r,c):
        info=viewer.info
        if info is None:return
        ds=viewer.dataset.currentText();h,w=info.shapes[ds][-2:]
        if not (0<=r<h and 0<=c<w):return
        viewer.v2_point=(r,c);rr.setText(str(r));cc.setText(str(c));map_.canvas.mark(r,c);generation=viewer.generation;epoch=viewer.slider.value();viewer.v2_pending+=1
        def done(result):
            viewer.v2_pending-=1
            if not isValid(viewer) or not isValid(status):return
            if generation!=viewer.generation or viewer.v2_point!=(r,c):return
            value,ts,_,_=result;xy=info.transform*(c+.5,r+.5) if info.transform else None
            status.setText(f'행 {r}, 열 {c} · {value:.10g} {info.attrs.get("UNIT", "")}'+(f' · X {xy[0]:.3f}, Y {xy[1]:.3f}' if xy else '')+f' · 시계열 {len(ts) if ts is not None else 0}개 관측')
        def failed(e):
            viewer.v2_pending-=1
            if isValid(status):status.setText(str(e))
        background(lambda:raster.linked_pixel(info,ds,r,c,epoch),done,failed)
    def enter():
        try:pick(int(rr.text()),int(cc.text()))
        except ValueError:status.setText('행과 열을 정수로 입력하세요.')
    def series_click():
        if viewer.v2_point is None:return
        r,c=viewer.v2_point
        if viewer.map_canvas.toolbar.mode:
            viewer.map_canvas.toolbar.pan() if str(viewer.map_canvas.toolbar.mode)=='pan/zoom' else viewer.map_canvas.toolbar.zoom()
        viewer.clicked(SimpleNamespace(inaxes=viewer.ax,button=1,ydata=float(r),xdata=float(c)))
    map_.point.connect(pick);at.clicked.connect(enter);series.clicked.connect(series_click)
    # The preserved InSAR plot accepts YYYYMMDD. SME2 uses ISO acquisition
    # timestamps; format only its plotted date axis, keeping source dates/CSV.
    axis_state={}
    def soil_dates(event):
        info=getattr(viewer,'series_info',None)
        if info is None or getattr(viewer,'series_ds',None)!='soilMoisture':return
        axes=viewer.ts_figure.axes
        if not axes or not axes[0].lines or viewer.series is None:return
        ax=axes[0];line=ax.lines[0];identity=(id(ax),id(line),tuple(info.dates))
        if axis_state.get('identity')==identity or len(info.dates)!=len(viewer.series):return
        from datetime import datetime
        import matplotlib.dates as mdates
        try:dates=[datetime.fromisoformat(d.replace('Z','+00:00')) for d in info.dates]
        except ValueError:return
        axis_state['identity']=identity;line.set_xdata(dates)
        locator=mdates.AutoDateLocator(minticks=3,maxticks=7);ax.xaxis.set_major_locator(locator);ax.xaxis.set_major_formatter(mdates.ConciseDateFormatter(locator))
        ax.set_xlabel('Acquisition time');ax.relim();ax.autoscale_view();viewer.ts_canvas.draw_idle()
    viewer.ts_canvas.mpl_connect('draw_event',soil_dates)
