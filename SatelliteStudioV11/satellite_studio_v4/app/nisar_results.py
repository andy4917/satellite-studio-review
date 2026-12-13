"""NISAR uses the same result canvas, inspector and product browser as Sentinel-1."""
from satellite_studio_v4.core.form_scroll import FormScrollArea
from types import MethodType
from pathlib import Path
from datetime import datetime
import csv
import numpy as np
from PySide6.QtCore import QObject,Signal,Qt
from PySide6.QtWidgets import (QWidget,QVBoxLayout,QHBoxLayout,QTabWidget,QComboBox,
    QPushButton,QLabel,QPlainTextEdit,QFileDialog,QToolTip)
from PySide6.QtGui import QCursor
from satellite_studio_v4.analysis.results_view import UnifiedResults
from satellite_studio_v4.input.maps import MapView
from .results_ui import ResultsUI


class SingleGeometry(QObject):
    """Inactive shared-layout slot; no ASC/DESC calculation or source is exposed."""
    result_ready=Signal(object)
    def __init__(self,parent):
        super().__init__(parent)
        self.result=self.terrain=self.task=None
        self.paths={};self.fields={};self.tabs=QTabWidget();self.map=MapView()
        self.map_page=QWidget();QVBoxLayout(self.map_page).addWidget(self.map)
        self.terrain_page=QWidget();QVBoxLayout(self.terrain_page)
        self.tabs.addTab(self.map_page,'2D');self.tabs.addTab(self.terrain_page,'3D')
        self.open_saved=QPushButton();self.component=QComboBox();self.date_choice=QComboBox()
        self.audit=QPlainTextEdit();self.time_play=QPushButton();self.time_play.setCheckable(True)
    def separate_results(self,target):QVBoxLayout(target).addWidget(self.tabs)
    def open_result(self):return
    def save(self):return
    def shutdown(self):self.map.canvas.clear_data()


def moisture(viewer):
    info=viewer.info
    return bool(info and (info.attrs.get('FILE_TYPE')=='soilMoisture' or info.attrs.get('SOURCE')=='NISAR SME2'
        or str(info.attrs.get('UNIT','')).replace(' ','') in ('m^3/m^3','m3/m3','m³/m³')))


class NisarResults(UnifiedResults):
    def track_path(self,key):return None
    def refresh_sources(self):
        self.key='current';blocked=self.sources.blockSignals(True)
        self.sources.clear();self.sources.addItem('NISAR · 결과','current');self.sources.setCurrentIndex(0)
        self.sources.blockSignals(blocked);self.refresh_research_labels()
    def refresh_research_labels(self):
        if hasattr(self,'sources'):
            self.modes.setTabText(2,'지점 시계열')
            self.sources.setItemText(0,'NISAR · 표층수분' if moisture(self.viewer) else 'NISAR · LOS')
    def source_changed(self,*_):self.apply_mode()
    def on_legacy_opened(self,info):
        if info is None:return
        self.loading=False;self.key='current';self.refresh_sources();self.apply_mode()
    def apply_mode(self,*_):
        if moisture(self.viewer) and self.modes.currentIndex()==1:
            blocked=self.modes.blockSignals(True);self.modes.setCurrentIndex(0);self.modes.blockSignals(blocked)
        super().apply_mode()
        self.notice.setText('SME2 표층 체적수분율 · 변위가 아닙니다.' if moisture(self.viewer)
            else 'NISAR 단일 궤도 LOS · 원본 격자와 관측 날짜를 사용합니다.')
    def los_pick(self,row,col):
        from satellite_studio_v4.core import raster
        from satellite_studio_v4.core.jobs import background
        info=self.viewer.info
        if info is None:return
        ds=self.viewer.dataset.currentText();h,w=info.shapes[ds][-2:]
        if not 0<=row<h or not 0<=col<w:return
        self.viewer.v2_point=(row,col);self.row.setText(str(row));self.col.setText(str(col))
        self.viewer.v2_map.canvas.mark(row,col);self.los_request+=1;token=self.los_request;epoch=self.viewer.slider.value()
        component='soilMoisture' if moisture(self.viewer) else 'LOS'
        def done(result):
            if token!=self.los_request or self.viewer.info is not info:return
            value,values,series_info,series_ds=result
            if values is None:self.sample.setText('이 산출물에 연결된 시계열이 없습니다.');return
            unit=str(series_info.attrs.get('UNIT','m'))
            self.los_series=(tuple(series_info.dates),np.asarray(values),row,col,component,unit)
            self.los_series_metadata=dict(source=str(series_info.path),dataset=series_ds,
                quality_mask=series_info.mask_label,component=component,row=row,col=col,
                source_reference_date=str(series_info.attrs.get('REF_DATE','')))
            self.draw_series()
        background(lambda:raster.linked_pixel(info,ds,row,col,epoch),done,self.sample.setText)
    def draw_series(self):
        if not moisture(self.viewer) or self.los_series is None:
            super().draw_series();return
        self.figure.clear();ax=self.figure.add_subplot(111)
        dates,values,row,col,component,unit=self.los_series
        times=[datetime.strptime(d,'%Y%m%d') if len(d)==8 and d.isdigit()
            else datetime.fromisoformat(d.replace('Z','+00:00')) for d in dates]
        line,=ax.plot(times,values,'o-',lw=1.3,ms=4);ax.grid(True,alpha=.25)
        ax.set_xlabel('Acquisition time');ax.set_ylabel('Surface soil moisture ('+unit+')')
        ax.set_title(f'Surface soil moisture · row {row}, column {col}')
        import matplotlib.dates as md
        locator=md.AutoDateLocator(minticks=3,maxticks=8);ax.xaxis.set_major_locator(locator);ax.xaxis.set_major_formatter(md.ConciseDateFormatter(locator))
        self.series=(line,dates,values.copy(),row,col,component);self.export.setEnabled(True)
        self.sample.setText('결측 관측은 빈 구간으로 유지합니다. 저장된 표층수분 원본 격자값입니다.')
        self.canvas.draw_idle()
    def hover(self,event):
        if self.series is None or event.inaxes is None:QToolTip.hideText();return
        line,dates,values,*_=self.series;xy=line.get_transform().transform(line.get_xydata())
        distance=np.hypot(xy[:,0]-event.x,xy[:,1]-event.y);distance[~np.isfinite(distance)]=np.inf
        i=int(np.argmin(distance))
        if distance[i]<12:QToolTip.showText(QCursor.pos(),f'{dates[i]}\n{values[i]:.8g} {self.los_series[5]}',self.canvas)
        else:QToolTip.hideText()


class NisarResultsUI(ResultsUI):
    def refresh_mode(self,*_):
        super().refresh_mode()
        wet=moisture(self.w.viewer)
        if hasattr(self,'skater'):self.skater.setEnabled(not wet)
        if hasattr(self,'compare_button'):self.compare_button.setEnabled(not wet)
        # A soil-moisture raster is not a displacement surface. Native SME2 has
        # its own DEM-backed display and must retain that physical meaning.
        self.r.modes.setTabEnabled(1,not wet)
        if wet and self.r.modes.currentIndex()==1:self.r.modes.setCurrentIndex(0)
        if wet and self.w.viewer.info:
            self.context.setText('SME2 · '+Path(self.w.viewer.info.path).name+' · '+self.mask_description())
    def send_skater(self):
        if moisture(self.w.viewer):self.selection_status.setText('표층수분은 침하 그룹화 입력이 아닙니다.');return
        super().send_skater()
    def send_plate(self):
        if moisture(self.w.viewer):self.selection_status.setText('표층수분은 실측값 데이터 변위 비교 대상이 아닙니다.');return
        super().send_plate()
    def save_series(self):
        if self.r.series is None:return
        path,_=QFileDialog.getSaveFileName(self.w,'선택 지점 시계열 저장','','CSV (*.csv)')
        if not path:return
        _,dates,values,row,col,component=self.r.series
        unit=self.r.los_series[5]
        with open(path,'w',encoding='utf-8-sig',newline='') as f:
            writer=csv.writer(f);writer.writerow(['date','row','column','component','value','unit','quality_mask'])
            writer.writerows((d,row,col,component,float(v) if np.isfinite(v) else '',unit,self.mask_description()) for d,v in zip(dates,values))


def native_layout(native):
    """Keep native readers and product controls, give their map a full viewport."""
    from .results_layout import hide_layout,form_layout
    from .results_ui import compact
    root=native.layout();retained=[]
    # Move referenced controls out first, then retain/hide their empty old rows.
    bar=QWidget();row=QHBoxLayout(bar);row.setContentsMargins(0,0,0,0)
    for label,field in (('원본 제품',native.files),('데이터셋',native.layers)):
        row.addWidget(QLabel(label));compact(field);row.addWidget(field,1)
    tools=QPushButton('도구 열기');tools.setCheckable(True);row.addWidget(tools)
    from .panel_splitter import PanelSplitter
    root.removeWidget(native.tabs)
    drawer=FormScrollArea();drawer.setWidgetResizable(True)
    body=PanelSplitter(native.tabs, drawer, 300)
    panel=QWidget();form=form_layout(panel);drawer.setWidget(panel);drawer.hide()
    map_=native.map
    buttons=QHBoxLayout();buttons.addWidget(map_.fit_button);buttons.addWidget(map_.save_button);form.addRow(buttons)
    for label,widget in (('배경지도',map_.provider_controls),('',map_.basemap),('',map_.grid),
                         ('불투명도',map_.opacity),('색상',map_.cmap),('품질',native.quality),
                         ('행',native.row),('열',native.col)):
        form.addRow(label,widget);widget.show()
    point=QPushButton('지점 시계열');point.clicked.connect(lambda:(native.enter_point(),native.tabs.setCurrentIndex(1)));form.addRow(point)
    export=QPushButton('지점 CSV 저장');export.clicked.connect(native.export_point);form.addRow(export)
    form.addRow(map_.coordinates);map_.coordinates.setWordWrap(True)
    keep={map_.canvas,map_.map_status,map_.attribution,map_.scale_label}
    for i in reversed(range(map_.layout().count())):
        item=map_.layout().itemAt(i)
        if item.widget() in keep:continue
        item=map_.layout().takeAt(i);hide_layout(item);retained.append(item)
    while root.count():
        item=root.takeAt(0);hide_layout(item);retained.append(item)
    root.addWidget(bar);root.addWidget(body,1);root.addWidget(native.status)
    native.status.setMaximumHeight(40);native.status.show();native.tabs.show()
    for label in (map_.map_status,map_.attribution,map_.scale_label):
        label.setWordWrap(True);label.setMaximumHeight(34);label.setStyleSheet('font-size:11px;')
    root.setContentsMargins(0,0,0,0);root.setSpacing(3)
    native.tabs.setTabText(0,'2D');native.tabs.setTabText(1,'지점 시계열');native.tabs.setTabText(2,'3D');native.tabs.setTabText(3,'메타데이터')
    tools.toggled.connect(lambda show:(drawer.setVisible(show),tools.setText('도구 닫기' if show else '도구 열기')))
    native._v6_retained=retained;native.v6_tools=tools;native.v6_drawer=drawer


def install_results(w,window):
    if hasattr(w,'v4_result_ui'):return w.v6_result_page
    v=w.viewer
    # Native NISAR's legacy wrapper originally accepted one positional path;
    # the shared product browser also passes explicit display mask settings.
    from satellite_studio_v4.platform.smooth_viewer import SmoothViewer
    def open_file(current,path,*args,**kwargs):
        w.result_context(path);return SmoothViewer.open_file(current,path,*args,**kwargs)
    v.open_file=MethodType(open_file,v)
    index=w.result_tabs.indexOf(v)
    if index>=0:w.result_tabs.removeTab(index)
    w.v3_multi=SingleGeometry(w)
    w.v3_results=NisarResults(w,w.v3_multi,v)
    w.result_tabs.insertTab(1,w.v3_results,'분석 결과')
    old_opened=v.opened
    def opened(current,info,token):
        old_opened(info,token)
        if current.info is info:w.v3_results.on_legacy_opened(info)
    v.opened=MethodType(opened,v)
    w.v4_result_ui=NisarResultsUI(w,window)
    for label in w.v4_result_ui.products.bar.findChildren(QLabel):
        if label.text()=='MintPy 산출물':
            label.setText('NISAR 산출물');label.setProperty('localeKeep',True)
    w.v4_result_ui.actions['combined'].setVisible(False)
    w.v3_results.component.hide();w.v3_results.sources.hide()
    native_layout(w.native)
    page=QWidget();layout=QVBoxLayout(page);layout.setContentsMargins(0,0,0,0);layout.setSpacing(3)
    row=QHBoxLayout();w.v6_result_caption=QLabel('NISAR 자료');row.addWidget(w.v6_result_caption);row.addWidget(w.result_mode);row.addStretch()
    w.result_tabs.setCornerWidget(None)
    row.addWidget(w.result_choice);layout.addLayout(row);layout.addWidget(w.result_tabs,1)
    w.result_mode.show();w.result_tabs.show();w.result_tabs.tabBar().hide()
    w.result_tabs.setCurrentIndex(1);w.result_mode.setCurrentIndex(1)
    w.v6_result_page=page
    from .nisar_result_kind import install_result_routing
    install_result_routing(w)
    return page
