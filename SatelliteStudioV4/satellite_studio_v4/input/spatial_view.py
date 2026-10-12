"""Free viewport of the exact masked array already drawn by the V1 workbench."""
import math
import numpy as np
from PySide6.QtWidgets import QWidget,QVBoxLayout,QLabel
from .maps import MapView

def install(workspace):
    if hasattr(workspace,'v2_map'):return
    page=QWidget();layout=QVBoxLayout(page);layout.setContentsMargins(0,0,0,0)
    view=MapView();status=QLabel('드래그 이동 · 휠 확대 · 클릭 지점 값');layout.addWidget(view,1);layout.addWidget(status)
    workspace.detail.addTab(page,'2D 자유 보기');workspace.v2_map=view;state={}
    def sync(event):
        axes=[a for a in workspace.figure.axes if a.images]
        if not axes:return
        artist=axes[0].images[0];array=np.ma.asarray(artist.get_array()).astype(float).filled(np.nan)
        if array.ndim!=2:return
        identity=(id(workspace.layer),workspace.map_choice.currentData(),workspace.display.currentIndex())
        stride=max(1,math.ceil(max(array.shape)/1200));state.update(array=array,extent=artist.get_extent())
        low,high=artist.get_clim();bar=workspace.figure.axes[-1]
        labels=' · '.join(label.get_text() for label in bar.get_yticklabels())
        legend=f'원본 지도 색상/범례 유지 · {low:.6g} ~ {high:.6g} · {labels} · 표시 간격 {stride}'
        rgba=artist.to_rgba(artist.get_array(),bytes=True)[::stride,::stride]
        from affine import Affine
        left,right,bottom,top=artist.get_extent();h,w=array.shape
        grid=getattr(workspace.layer,'grid',{}) or {}
        transform=Affine((right-left)/w,0,left,0,(bottom-top)/h,top) if grid.get('transform') else None
        view.show_data(dict(values=array[::stride,::stride],stride=stride,row_offset=0,col_offset=0,rendered_rgba=rgba,color_range=(low,high),legend=legend,transform=transform,crs=grid.get('crs')),
            axes[0].get_title(),workspace.figure.axes[-1].get_ylabel() if len(workspace.figure.axes)>1 else '',state.get('identity')!=identity)
        state['identity']=identity
    def point(row,col):
        a=state.get('array')
        if a is None or not (0<=row<a.shape[0] and 0<=col<a.shape[1]):return
        left,right,bottom,top=state['extent'];x=left+(col+.5)*(right-left)/a.shape[1];y=top+(row+.5)*(bottom-top)/a.shape[0]
        status.setText(f'행 {row}, 열 {col} · X {x:.6g}, Y {y:.6g} · {a[row,col]:.10g} {view.unit}');view.canvas.mark(row,col)
    workspace.canvas.mpl_connect('draw_event',sync);view.point.connect(point)
