"""One result selector and three view modes, with separate scientific readers."""
from pathlib import Path
from datetime import datetime
import csv
import numpy as np
from PySide6.QtCore import Qt,QTimer
from PySide6.QtGui import QCursor
from PySide6.QtWidgets import (QWidget,QVBoxLayout,QHBoxLayout,QComboBox,QTabBar,
    QStackedWidget,QPushButton,QLabel,QLineEdit,QFileDialog,QToolTip,QDialog,QPlainTextEdit)
from matplotlib.figure import Figure
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg,NavigationToolbar2QT
from .research_hub import ResearchLabels


class UnifiedResults(QWidget):
    def __init__(self,workspace,multi,viewer):
        super().__init__();self.workspace=workspace;self.multi=multi;self.viewer=viewer
        self.key=None;self.loading=False;self.routing=False;self.pending=None;self.point=None;self.series=None;self.los_series=None;self.los_request=0
        self.labels=ResearchLabels(self);root=QVBoxLayout(self);root.setContentsMargins(0,0,0,0)
        bar=QHBoxLayout();root.addLayout(bar)
        self.modes=QTabBar();self.modes.setProperty('localeKeep',True)
        for title in ('2D','3D','Time series'):self.modes.addTab(title)
        bar.addWidget(self.modes,1);self.sources=QComboBox();self.sources.setMinimumWidth(230);self.sources.setProperty('localeKeep',True);bar.addWidget(self.sources)
        self.component=QComboBox();self.component.setProperty('localeKeep',True);self.component.addItem('Vertical U','up');self.component.addItem('East–West E','east');bar.addWidget(self.component);self.component.hide()
        self.open=QPushButton();self.labels.add(self.open,'setText','Open combined result…','멀티 결과 열기…');bar.addWidget(self.open);self.open.clicked.connect(multi.open_result)
        self.record=QPushButton();self.labels.add(self.record,'setText','Processing record','처리 기록');bar.addWidget(self.record);self.record.clicked.connect(self.show_record)
        self.stack=QStackedWidget();root.addWidget(self.stack,1);self.stack.addWidget(viewer)
        self.fusion=QWidget();multi.separate_results(self.fusion);self.stack.addWidget(self.fusion)
        multi.tabs.tabBar().hide();multi.open_saved.hide();multi.component.hide()
        viewer.tabs.tabBar().hide()
        self.curve=QWidget();self.stack.addWidget(self.curve);cl=QVBoxLayout(self.curve)
        row=QHBoxLayout();cl.addLayout(row);self.row=QLineEdit();self.col=QLineEdit()
        for edit in (self.row,self.col):edit.setMaximumWidth(100)
        self.labels.add(self.row,'setPlaceholderText','Row (0-based)','행 (0부터)');self.labels.add(self.col,'setPlaceholderText','Column (0-based)','열 (0부터)')
        row.addWidget(self.row);row.addWidget(self.col);self.at=QPushButton();self.labels.add(self.at,'setText','View point','지점 보기');row.addWidget(self.at);self.at.clicked.connect(self.enter_point)
        self.export=QPushButton();self.labels.add(self.export,'setText','Export CSV','CSV 저장');row.addWidget(self.export);self.export.clicked.connect(self.export_series);row.addStretch()
        self.figure=Figure(tight_layout=True);
        self.canvas=FigureCanvasQTAgg(self.figure);cl.addWidget(NavigationToolbar2QT(self.canvas,self));cl.addWidget(self.canvas,1)
        self.sample=QLabel();self.sample.setWordWrap(True);cl.addWidget(self.sample)
        self.canvas.mpl_connect('motion_notify_event',self.hover)
        self.notice=QLabel();self.notice.setWordWrap(True);self.notice.setProperty('localeKeep',True);root.addWidget(self.notice)
        self.component.currentIndexChanged.connect(self.source_changed)
        self.modes.currentChanged.connect(self.apply_mode);self.sources.currentIndexChanged.connect(self.source_changed)
        viewer.tabs.currentChanged.connect(self.legacy_tab_changed)
        viewer.v2_map.point.connect(self.los_pick)
        viewer.terrain.pixelSelected.connect(self.los_pick)
        viewer.terrain.timeSeriesRequested.connect(lambda:self.setCurrentIndex(2))
        for button in viewer.v2_map.parentWidget().findChildren(QPushButton):
            if '시계열' in button.text() or 'time series' in button.text().lower():
                button.clicked.disconnect();button.clicked.connect(lambda:self.setCurrentIndex(2))
        multi.map.point.connect(self.select_point)
        multi.result_ready.connect(self.fusion_ready)
        multi.tabs.currentChanged.connect(self.fusion_tab_changed)
        self.refresh_sources();self.refresh_research_labels();self.draw_series()

    def refresh_research_labels(self):
        if not hasattr(self,'sources'):return
        self.modes.setTabText(2,self.labels.text('Time series','시계열'))
        titles={'ASC':'ASC · LOS','DESC':'DESC · LOS','combined':self.labels.text('Combined · ASC + DESC','합산 · ASC + DESC'),'current':self.labels.text('Opened LOS result','열린 LOS 결과')}
        self.component.setItemText(0,self.labels.text('Vertical (U)','수직변위 (U)'));self.component.setItemText(1,self.labels.text('East–West (E)','동서변위 (E)'))
        for i in range(self.sources.count()):self.sources.setItemText(i,titles[self.sources.itemData(i)])

    def track_path(self,key):
        state=self.workspace.v3_tracks.state.get(key,{})
        return state.get('linked_files',{}).get('series') or self.multi.fields[key+'_series'].text()

    def track_results(self,key):
        from satellite_studio_v4.core.result_files import discover_results
        path=self.track_path(key)
        return discover_results(path) if path and Path(path).is_file() else (None,[])

    def refresh_sources(self):
        selected=self.key;blocked=self.sources.blockSignals(True);self.sources.clear()
        for key in ('ASC','DESC'):
            path=self.track_path(key)
            if path and Path(path).is_file():self.sources.addItem(key,key)
        last=self.workspace.project.data.get('v3',{}).get('last_fusion',{})
        if self.multi.result is not None or (last.get('folder') and (Path(last['folder'])/'provenance.json').is_file()):
            self.sources.addItem('Combined','combined')
        if selected=='current':self.sources.addItem('LOS','current')
        self.sources.setCurrentIndex(self.sources.findData('combined' if selected in ('up','east') else selected));self.sources.blockSignals(blocked);self.refresh_research_labels()

    def select_source(self,key):
        self.refresh_sources();index=self.sources.findData('combined' if key in ('up','east') else key)
        if key in ('up','east'):
            blocked=self.component.blockSignals(True);self.component.setCurrentIndex(self.component.findData(key));self.component.blockSignals(blocked)
        if index<0:return
        blocked=self.sources.blockSignals(True);self.sources.setCurrentIndex(index);self.sources.blockSignals(blocked)
        self.source_changed()

    def activate(self):
        self.refresh_sources()
        if self.key is None and self.sources.count():
            saved=self.workspace.project.data.get('v3',{}).get('view_source')
            preferred=saved if self.sources.findData('combined' if saved in ('up','east') else saved)>=0 else ('up' if self.sources.findData('combined')>=0 else self.sources.itemData(0))
            self.select_source(preferred)
        else:self.apply_mode()

    def source_changed(self,*_):
        key=self.sources.currentData()
        if key is None:return
        if key=='combined':key=self.component.currentData()
        self.component.setVisible(key in ('up','east'))
        previous=self.key;self.key=key
        self.workspace.project.data.setdefault('v3',{})['view_source']=key
        if key in ('up','east'):
            if self.multi.result is None:
                self.pending=key;self.pending_mode=self.modes.currentIndex()
                folder=self.workspace.project.data.get('v3',{}).get('last_fusion',{}).get('folder')
                if folder and not self.multi.task:self.multi.load_result(folder)
                self.notice.setText(self.labels.text('Loading combined result…','멀티 결과를 불러오는 중…'));return
            self.multi.component.setCurrentIndex(0 if key=='up' else 1);self.draw_series()
        elif key in ('ASC','DESC') and key!=previous:
            path=self.track_path(key)
            if path and Path(path).is_file():
                self.viewer.v2_point=None
                self.viewer.ts_figure.clear();self.viewer.ts_canvas.draw_idle()
                self.viewer.series=None;self.los_series=None;self.los_request+=1;self._los_series_key=None
                self.routing=True
                try:
                    self.loading=True
                    root,files=self.track_results(key)
                    self.viewer.set_result_files(files,root,selected=Path(path))
                    self.viewer.open_file(str(path))
                finally:self.routing=False
        self.apply_mode()

    def on_legacy_opened(self,info):
        if info is None:return
        self.loading=False
        component=str(info.attrs.get('V3_COMPONENT',''))
        if component in ('up','east'):
            if self.key is None:self.select_source(component)
            return
        if self.key in ('up','east'):return
        path=Path(info.path).resolve()
        # A velocity, mask or geometry in the same run retains its track context.
        # Prefer the selected track if both tracks share a folder.
        tracks=list(dict.fromkeys([self.key,'ASC','DESC']))
        matching=next((t for t in tracks if t in ('ASC','DESC') and path in self.track_results(t)[1]),None)
        self.key=matching or 'current';self.refresh_sources()
        self.sources.setCurrentIndex(self.sources.findData(self.key));self.apply_mode()

    def apply_mode(self,*_):
        if self.routing:return
        self.routing=True
        try:
            mode=self.modes.currentIndex();combined=self.key in ('up','east')
            if self.multi.terrain and (not combined or mode!=1):self.multi.terrain.play.setChecked(False)
            if combined:
                self.viewer.play_dates(False)
                if self.multi.result is None:return
                self.multi.time_play.setChecked(False)
                self.stack.setCurrentWidget(self.curve if mode==2 else self.fusion)
                if mode!=2:
                    page=self.multi.map_page if mode==0 else self.multi.terrain_page
                    self.multi.tabs.setCurrentWidget(page)
                    if mode==1:
                        self.multi.show_terrain(self.multi.tabs.indexOf(page))
                        terrain=self.multi.terrain
                        if terrain:
                            terrain.set_component(self.key)
                            if not getattr(terrain,'_unified_point_connected',False):
                                terrain.point.connect(self.select_point);terrain.timeSeriesRequested.connect(lambda:self.setCurrentIndex(2));terrain._unified_point_connected=True
                else:self.draw_series()
                if mode!=1 and self.multi.terrain:self.multi.terrain.play.setChecked(False)
                self.notice.setText(self.labels.text('ASC + DESC · physical E/U (N=0). 3D height = original DEM + U; colour follows the selected component.',
                    'ASC + DESC 결합 · N=0 가정. 3D 높이 = 기존 기준고도 + U · 색상은 선택한 변위 성분입니다.'))
            else:
                self.stack.setCurrentWidget(self.curve if mode==2 else self.viewer)
                if mode!=2:self.viewer.tabs.setCurrentIndex((4,2)[mode])
                else:
                    if self.los_series is None and self.viewer.v2_point is not None:self.los_pick(*self.viewer.v2_point)
                    self.draw_series()
                self.notice.setText(self.labels.text('Single-track LOS. 3D vertical motion uses the existing horizontal-motion-zero assumption. Select a map cell for its time series.',
                    '단일 궤도 LOS 결과 · 3D 수직환산은 수평변위 0 가정입니다. 지도에서 지점을 선택하면 해당 격자의 시계열을 확인합니다.'))
        finally:self.routing=False

    def legacy_tab_changed(self,index):
        if self.routing or self.loading or self.key in ('up','east'):return
        mode={0:0,4:0,2:1,1:2}.get(index)
        if mode is not None:self.modes.setCurrentIndex(mode)

    def fusion_tab_changed(self,index):
        if self.routing or self.key not in ('up','east'):return
        page=self.multi.tabs.widget(index)
        mode=0 if page is self.multi.map_page else 1 if page is self.multi.terrain_page else None
        if mode is not None:self.modes.setCurrentIndex(mode)

    def fusion_ready(self,payload):
        self.point=None;self.row.clear();self.col.clear()
        key=self.pending or (self.key if self.key in ('up','east') else 'up');self.pending=None
        self.select_source(key)
        if hasattr(self,'pending_mode'):
            self.modes.setCurrentIndex(self.pending_mode);del self.pending_mode

    def select_point(self,row,col):
        result=self.multi.result
        if result is None or not (0<=row<result.grid.shape[0] and 0<=col<result.grid.shape[1]):return
        self.point=(row,col);self.row.setText(str(row));self.col.setText(str(col));self.multi.map.canvas.mark(row,col)
        self.draw_series()

    def enter_point(self):
        try:
            fn=self.select_point if self.key in ('up','east') else self.los_pick
            fn(int(self.row.text()),int(self.col.text()))
        except ValueError:self.sample.setText(self.labels.text('Enter integer row and column.','행과 열을 정수로 입력하세요.'))

    def los_pick(self,row,col):
        from satellite_studio_v4.core import raster
        from satellite_studio_v4.core.jobs import background
        info=self.viewer.info
        if info is None or self.key in ('up','east'):return
        ds=self.viewer.dataset.currentText();h,w=info.shapes[ds][-2:]
        if not 0<=row<h or not 0<=col<w:return
        self.viewer.v2_point=(row,col);self.row.setText(str(row));self.col.setText(str(col))
        self.viewer.v2_map.canvas.mark(row,col);self.los_request+=1;token=self.los_request;key=self.key;epoch=self.viewer.slider.value()
        def done(result):
            if token!=self.los_request or key!=self.key:return
            value,values,series_info,series_ds=result
            if values is None:self.sample.setText('No time series for this result.');return
            self.los_series=(tuple(series_info.dates),np.asarray(values),row,col,key,str(series_info.attrs.get('UNIT','m')))
            self.los_series_metadata=dict(source=str(series_info.path),dataset=series_ds,
                quality_mask=series_info.mask_label,
                source_reference_date=str(series_info.attrs.get('REF_DATE','')),
                orbit_direction=str(series_info.attrs.get('ORBIT_DIRECTION','')),
                component='LOS',row=row,col=col)
            self.draw_series()
        background(lambda:raster.linked_pixel(info,ds,row,col,epoch),done,self.sample.setText)

    def draw_series(self):
        self.figure.clear();self.series=None;ax=self.figure.add_subplot(111)
        combined=self.key in ('up','east')
        data=None
        if combined and self.point is not None and self.multi.result is not None:
            r,c=self.point;result=self.multi.result;component=self.key
            data=(result.dates,getattr(result,component)[:,r,c],r,c,component,'m')
        elif not combined:data=self.los_series
        if data is None:
            ax.text(.5,.5,self.labels.text('Select a point on the 2D / 3D map','2D / 3D 지도에서 지점을 선택하세요'),ha='center',va='center',transform=ax.transAxes)
            self.sample.setText('');self.export.setEnabled(False)
        else:
            dates,values,r,c,component,unit=data
            times=[datetime.strptime(d[:8],'%Y%m%d') for d in dates]
            line,=ax.plot(times,values,'o-',lw=1.3,ms=4);ax.axhline(0,color='#74869a',lw=.7);ax.grid(True,alpha=.25)
            ax.set_xlabel('Date');ax.set_ylabel(component.upper()+' displacement ('+unit+')')
            ax.set_title(f'{component.upper()} · row {r}, column {c}')
            import matplotlib.dates as md
            locator=md.AutoDateLocator(minticks=3,maxticks=8);ax.xaxis.set_major_locator(locator);ax.xaxis.set_major_formatter(md.ConciseDateFormatter(locator))
            self.series=(line,dates,values.copy(),r,c,component);self.export.setEnabled(True)
            self.sample.setText(self.labels.text('Missing observations remain gaps. Values are the saved component samples.', '결측 관측은 빈 구간으로 유지합니다. 저장된 결과의 원본 격자값입니다.'))
        self.canvas.draw_idle()

    def hover(self,event):
        if self.series is None or event.inaxes is None:QToolTip.hideText();return
        line,dates,values,*_=self.series;xy=line.get_transform().transform(line.get_xydata());distance=np.hypot(xy[:,0]-event.x,xy[:,1]-event.y);distance[~np.isfinite(distance)]=np.inf
        i=int(np.argmin(distance))
        if distance[i]<12:QToolTip.showText(QCursor.pos(),f'{dates[i]}\n{values[i]:.8g} m',self.canvas)
        else:QToolTip.hideText()

    def export_series(self):
        if self.series is None:return
        path,_=QFileDialog.getSaveFileName(self,'CSV','','CSV (*.csv)')
        if not path:return
        _,dates,values,r,c,component=self.series
        with open(path,'w',newline='',encoding='utf-8-sig') as f:
            writer=csv.writer(f);writer.writerow(['date','row','column','component','displacement_m'])
            writer.writerows((d,r,c,component,float(v) if np.isfinite(v) else '') for d,v in zip(dates,values))

    def show_record(self):
        dialog=QDialog(self);dialog.resize(900,600);layout=QVBoxLayout(dialog);text=QPlainTextEdit();text.setReadOnly(True)
        text.setPlainText(self.multi.audit.toPlainText() if self.key in ('up','east') else self.viewer.metadata.toPlainText());layout.addWidget(text);dialog.exec()

    def currentIndex(self):return self.modes.currentIndex()
    def setCurrentIndex(self,index):self.modes.setCurrentIndex(index)
