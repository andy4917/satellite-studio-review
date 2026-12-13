"""ASTER search and Earthdata access. Nothing downloads or submits on startup."""
from satellite_studio_v4.core.folder_picker import choose_directory
from pathlib import Path
import json
from PySide6.QtCore import Qt,QUrl,Signal,QThreadPool
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QWidget,QVBoxLayout,QHBoxLayout,QLabel,QLineEdit,QPushButton,
    QTreeWidget,QTreeWidgetItem,QTabWidget,QFileDialog,QPlainTextEdit)
from .multi_view import Task
from .acquisition import search_aster,earthdata_browser_url,asf_browser_url,write_manifest
from .research_hub import ResearchLabels


class TerrainResearch(QWidget):
    dem_selected=Signal(str)
    def __init__(self,project,parent=None):
        super().__init__(parent);self.project=project;self.task=None;self.web=None;self.downloads=[]
        self.labels=ResearchLabels(self);self._status_text=('','')
        layout=QVBoxLayout(self);title=self.labels.add(QLabel(),'setText','ASTER / Terrain Data','ASTER / 지형 자료');title.setObjectName('pageTitle');layout.addWidget(title)
        note=self.labels.add(QLabel(),'setText','ASTER GDEM V3 is terrain height in EGM96, a 2000–2013 composite. ASC / DESC displacement is processed independently in MintPy.','ASTER GDEM V3는 EGM96 기준의 지형 고도로, 2000–2013년 관측을 합성한 자료입니다. 상승·하강 변위는 MintPy에서 각각 처리합니다.');note.setWordWrap(True);layout.addWidget(note)
        row=QHBoxLayout();self.bbox=self.labels.add(QLineEdit(),'setPlaceholderText','West, South, East, North · WGS84','서, 남, 동, 북 · WGS84 경위도');row.addWidget(self.bbox,1)
        saved=project.data.get('v3',{}).get('terrain_bbox')
        if saved:self.bbox.setText(', '.join(map(str,saved)))
        self.bbox.editingFinished.connect(self.save_bbox)
        self.search=self.labels.add(QPushButton(),'setText','Find ASTER tiles','ASTER 타일 검색');self.search.clicked.connect(self.search_tiles);row.addWidget(self.search);layout.addLayout(row)
        row=QHBoxLayout()
        for english,korean,fn in [('Earthdata / Sign in','Earthdata / 로그인',self.open_earthdata),('Use local ASTER DEM','저장된 ASTER DEM 선택',self.choose_dem)]:
            button=self.labels.add(QPushButton(),'setText',english,korean);button.clicked.connect(fn);row.addWidget(button)
        layout.addLayout(row);self.tabs=QTabWidget();layout.addWidget(self.tabs,1)
        self.table=QTreeWidget();self.table.setHeaderLabels(['ASTER tile','Size MB','Download status']);self.tabs.addTab(self.table,'Tiles')
        self.table.itemDoubleClicked.connect(self.open_tile)
        self.record=QPlainTextEdit();self.record.setReadOnly(True);self.tabs.addTab(self.record,'Metadata / Downloads')
        self.status=QLabel();self.status.setProperty('localeKeep',True);self.status.setWordWrap(True);layout.addWidget(self.status)
        self.tabs.setProperty('localeKeep',True);self.table.setProperty('localeKeep',True)
        self.record.setProperty('localeKeep',True)
        self.set_status('Search is manual. Earthdata login is required to download protected ASTER files.','구역을 입력한 뒤 검색하세요. 보호된 ASTER 파일 다운로드에는 Earthdata 로그인이 필요합니다.')
        self.labels.refresh()

    def set_status(self,english,korean=None):
        self._status_text=(english,korean if korean is not None else english)
        self.status.setText(self.labels.text(*self._status_text))

    def refresh_research_labels(self):
        if not hasattr(self,'status'):return
        self.status.setText(self.labels.text(*self._status_text))
        self.tabs.setTabText(0,self.labels.text('Tiles','타일'))
        self.tabs.setTabText(1,self.labels.text('Metadata / Downloads','메타데이터 / 다운로드'))
        self.table.setHeaderLabels([self.labels.text('ASTER tile','ASTER 타일'),self.labels.text('Size MB','크기 MB'),self.labels.text('Download status','다운로드 상태')])
        for i in range(self.table.topLevelItemCount()):
            self.table.topLevelItem(i).setText(2,self.labels.text('Not downloaded','다운로드 전'))

    def set_bbox(self,values,persist=True):
        from .acquisition import bounds
        values=bounds(values);self.bbox.setText(', '.join(map(str,values)))
        if persist:self.save_bbox()

    def save_bbox(self):
        try:values=list(self.get_bbox())
        except ValueError:return
        state=self.project.data.setdefault('v3',{})
        if state.get('terrain_bbox')!=values:state['terrain_bbox']=values;self.project.save()

    def get_bbox(self):
        values=tuple(float(x.strip()) for x in self.bbox.text().split(','))
        from .acquisition import bounds
        return bounds(values)

    def search_tiles(self):
        if self.task:return
        try:bbox=self.get_bbox()
        except ValueError:self.set_status('Enter an ordered WGS84 box: west, south, east, north.','WGS84 경위도를 서, 남, 동, 북 순서로 입력하세요.');return
        self.save_bbox()
        self.search.setEnabled(False);self.set_status('Searching official NASA CMR tile metadata…','NASA CMR 공식 타일 정보를 검색하는 중…');self.task=Task(lambda report:search_aster(bbox))
        def done(result):
            self.task=None;self.search.setEnabled(True);self.table.clear()
            for tile in result['tiles']:
                item=QTreeWidgetItem([tile['name'],str(tile.get('size_mb','')),self.labels.text('Not downloaded','다운로드 전')]);item.setData(0,Qt.ItemDataRole.UserRole,tile);self.table.addTopLevelItem(item)
            self.table.resizeColumnToContents(0);self.record.setPlainText(json.dumps(result,indent=2,ensure_ascii=False))
            count=len(result['tiles']);write_manifest(self.project.root/'acquisition'/'aster-catalog.json',result);self.set_status(f'{count} tile(s). Double-click a tile to download after Earthdata sign-in.',f'타일 {count}개. Earthdata 로그인 후 타일을 두 번 클릭해 다운로드하세요.')
        def failed(message):self.task=None;self.search.setEnabled(True);self.set_status(message)
        self.task.signals.done.connect(done);self.task.signals.error.connect(failed);QThreadPool.globalInstance().start(self.task)

    def ensure_browser(self):
        if self.web:return
        from PySide6.QtWebEngineWidgets import QWebEngineView
        from PySide6.QtWebEngineCore import QWebEnginePage,QWebEngineProfile
        from PySide6.QtWidgets import QApplication
        app=QApplication.instance()
        if not hasattr(app,'_v3_earthdata_profile'):
            app._v3_earthdata_profile=QWebEngineProfile('SatelliteStudioV3Earthdata',app)
        self.profile=app._v3_earthdata_profile
        self.web=QWebEngineView();self.web.setPage(QWebEnginePage(self.profile,self.web));self.tabs.addTab(self.web,'Earthdata')
        self.profile.downloadRequested.connect(self.download_request)

    def open_earthdata(self):
        self.ensure_browser()
        try:bbox=self.get_bbox()
        except ValueError:bbox=None
        self.web.setUrl(QUrl(earthdata_browser_url(bbox)));self.tabs.setCurrentWidget(self.web)

    def open_tile(self,item,column):
        url=(item.data(0,Qt.ItemDataRole.UserRole) or {}).get('links',{}).get('dem')
        if url:self.ensure_browser();self.web.setUrl(QUrl(url));self.tabs.setCurrentWidget(self.web)

    def download_request(self,download):
        if self.web is None or download.page() is not self.web.page():return
        folder=choose_directory(self,self.labels.text('Save ASTER download','ASTER 다운로드 저장'),str(self.project.root/'downloads'/'aster'))
        if not folder:download.cancel();return
        download.setDownloadDirectory(folder);download.setDownloadFileName(Path(download.downloadFileName()).name);self.downloads.append(download)
        def update():
            self.set_status(f'{download.downloadFileName()} · {download.state().name} · {download.receivedBytes()/1e6:.1f} / {download.totalBytes()/1e6:.1f} MB')
        download.receivedBytesChanged.connect(update);download.stateChanged.connect(update);download.accept();update()

    def choose_dem(self):
        path,_=QFileDialog.getOpenFileName(self,self.labels.text('Use ASTER GDEM V3 elevation','ASTER GDEM V3 고도 선택'),'','GeoTIFF (*.tif *.tiff)')
        if path:self.dem_selected.emit(path);self.set_status('Selected terrain for Multi-Geometry: '+path,'멀티 지오메트리에 사용할 지형 선택: '+path)

    def busy(self):
        return self.task is not None or any(not d.isFinished() for d in self.downloads)

    def shutdown(self):
        if self.web is not None:
            self.web.stop()
            self.web.page().deleteLater()
            self.web.deleteLater();self.web=None
