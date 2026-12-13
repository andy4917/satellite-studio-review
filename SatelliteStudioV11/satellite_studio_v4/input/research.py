"""Official ASF NISAR catalogue + Earthdata/Vertex browser downloads."""
import json
import math
from pathlib import Path
from urllib.parse import urlparse,urlencode
import requests
from PySide6.QtCore import Qt,Signal,QUrl,QDate,QStandardPaths
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QWidget,QVBoxLayout,QHBoxLayout,QFormLayout,QLineEdit,QComboBox,
    QPushButton,QLabel,QTabWidget,QTreeWidget,QTreeWidgetItem,QDateEdit,QSplitter,QFileDialog,QDialog,QDialogButtonBox)
from PySide6.QtWebEngineCore import QWebEngineProfile,QWebEnginePage
from PySide6.QtWebEngineWidgets import QWebEngineView
from satellite_studio_v4.core.jobs import background
from satellite_studio_v4.core.area_dialog import AreaMap,map_point,M,pen
from pyproj import Transformer

API='https://api.daac.asf.alaska.edu/services/search/param'

def catalog_size(properties):
    sizes = properties.get('bytes')
    if isinstance(sizes, dict):
        entry = sizes.get(properties.get('fileName'))
        if isinstance(entry, dict):
            sizes = entry.get('bytes')
    return sizes if type(sizes) is int and sizes > 0 else None

def bounds(text):
    a=[float(v.strip()) for v in text.split(',')]
    if len(a)!=4 or not all(math.isfinite(v) for v in a) or not (-180<=a[0]<a[2]<=180 and -85<=a[1]<a[3]<=85):
        raise ValueError('구역은 서, 남, 동, 북 경위도 순서로 입력하세요.')
    return a

def search(aoi,start,end,kind,track='',direction=''):
    w,s,e,n=bounds(aoi)
    if start>end:raise ValueError('시작일이 종료일보다 늦습니다.')
    params=dict(dataset='NISAR',processingLevel=kind,intersectsWith=f'POLYGON(({w} {s},{e} {s},{e} {n},{w} {n},{w} {s}))',
                start=start+'T00:00:00Z',end=end+'T23:59:59Z',maxResults=100,output='geojson')
    if track:params['relativeOrbit']=int(track)
    if direction:params['flightDirection']=direction
    response=requests.get(API,params=params,timeout=60);response.raise_for_status();data=response.json()
    if data.get('type')!='FeatureCollection':raise ValueError('ASF에서 올바른 검색 결과를 받지 못했습니다.')
    features=data['features']
    if any(f.get('properties',{}).get('platform')!='NISAR' or f['properties'].get('processingLevel')!=kind for f in features):
        raise ValueError('요청한 NISAR 제품과 다른 검색 응답입니다.')
    return dict(features=features,params=params)

def safe_url(url):
    u=urlparse(url);host=(u.hostname or '').lower()
    if u.scheme!='https' or u.username or u.password or not (host=='nisar.asf.earthdatacloud.nasa.gov' or host=='datapool.asf.alaska.edu' or host.endswith('.asf.alaska.edu')):
        raise ValueError('ASF 공식 HTTPS 다운로드 주소가 아닙니다.')
    return url

class AOIMap(QWidget):
    selected=Signal(object)
    def __init__(self,parent=None):
        super().__init__(parent);lay=QVBoxLayout(self);lay.setContentsMargins(0,0,0,0)
        bar=QHBoxLayout();move=QPushButton('이동');draw=QPushButton('구역 선택');move.setCheckable(True);draw.setCheckable(True)
        bar.addWidget(move);bar.addWidget(draw);self.status=QLabel();bar.addWidget(self.status,1);lay.addLayout(bar)
        self.map=AreaMap();self.map.setMinimumHeight(240);lay.addWidget(self.map,1)
        lay.addWidget(QLabel('© OpenStreetMap contributors · 드래그 이동 / 휠 확대'))
        from .language import set_label_text
        self.map.map_status.connect(lambda text:set_label_text(self.status,text));self.map.area_drawn.connect(self.drawn);self.outline=None
        def mode(select):self.map.set_selecting(select);draw.setChecked(select);move.setChecked(not select)
        move.clicked.connect(lambda:mode(False));draw.clicked.connect(lambda:mode(True));mode(False)
        self.map.scale(2,2);self.map.centerOn(128,128);self.map.schedule()
    def drawn(self,rect):
        if rect.width()<1e-10 or rect.height()<1e-10:return
        tr=Transformer.from_crs(3857,4326,always_xy=True)
        w,n=tr.transform(rect.left()/256*2*M-M,M-rect.top()/256*2*M)
        e,s=tr.transform(rect.right()/256*2*M-M,M-rect.bottom()/256*2*M)
        try:a=bounds(','.join(map(str,[w,s,e,n])))
        except ValueError as ex:self.status.setText(str(ex));return
        self.set_bounds(a,False);self.selected.emit(a)
    def set_bounds(self,a,fit=True):
        from PySide6.QtCore import QRectF
        tr=Transformer.from_crs(4326,3857,always_xy=True);w,s,e,n=a
        p=map_point(*tr.transform(w,n));q=map_point(*tr.transform(e,s));rect=QRectF(p,q).normalized()
        if self.outline:self.map.scene().removeItem(self.outline)
        self.outline=self.map.scene().addRect(rect,pen('#f5a623',2));self.outline.setZValue(30)
        if fit:self.map.fitInView(rect.adjusted(-rect.width()*.25,-rect.height()*.25,rect.width()*.25,rect.height()*.25),Qt.AspectRatioMode.KeepAspectRatio)
        self.map.schedule()
    def shutdown(self):self.map.shutdown()

class BrowserPage(QWebEnginePage):
    def createWindow(self,kind):
        # Earthdata sign-in popups stay inside this project's authenticated browser.
        return self

class Research(QWidget):
    input_ready=Signal(str)
    aoi_changed=Signal(object)
    def __init__(self,project):
        super().__init__();self.project=project;self.downloading={};self.pending=[];self.closed=False;self.searching=False
        self.features=[];self.aoi=None;self.profile=None
        self.search_revision = 0
        self.pending_searches = 0
        self.verifying_browser = set()
        self.verified_browser = set()
        lay=QVBoxLayout(self);lay.setContentsMargins(4,3,4,3);lay.setSpacing(10)
        row=QHBoxLayout();row.addWidget(QLabel('ASF Vertex · NISAR'),1)
        connect=QPushButton('Connect / Sign In');connect.clicked.connect(self.connect_vertex);row.addWidget(connect)
        reload=QPushButton('Reload');reload.clicked.connect(lambda:self.web.reload() if self.web.url().toString() else self.connect_vertex());row.addWidget(reload)
        guide=QPushButton('NISAR Guide');guide.clicked.connect(lambda:QDesktopServices.openUrl(QUrl('https://nisar-docs.asf.alaska.edu/')));row.addWidget(guide)
        expand=QPushButton('Expand Search');expand.clicked.connect(self.expand_search);row.addWidget(expand);lay.addLayout(row)
        self.tabs=QTabWidget();lay.addWidget(self.tabs)
        native=QWidget();nl=QVBoxLayout(native);self.tabs.addTab(native,'Data Search')
        row=QHBoxLayout();self.kind=QComboBox();self.kind.addItems(['GUNW','SME2']);row.addWidget(self.kind)
        self.start=QDateEdit(QDate.currentDate().addYears(-1));self.end=QDateEdit(QDate.currentDate())
        for field in (self.start,self.end):field.setCalendarPopup(True);field.setDisplayFormat('yyyy-MM-dd');row.addWidget(field)
        self.track=QLineEdit();self.track.setPlaceholderText('Track (선택)');self.track.setMaximumWidth(120);row.addWidget(self.track)
        self.direction=QComboBox();self.direction.addItem('방향 전체','');self.direction.addItem('상승','ASCENDING');self.direction.addItem('하강','DESCENDING');row.addWidget(self.direction)
        self.find=QPushButton('검색');self.find.setObjectName('primary');row.addWidget(self.find);nl.addLayout(row)
        row=QHBoxLayout();self.area=QLineEdit();self.area.setPlaceholderText('서, 남, 동, 북 경위도 — 지도에서 구역 선택');row.addWidget(self.area,1)
        apply=QPushButton('구역 적용');apply.clicked.connect(self.apply_area);row.addWidget(apply);nl.addLayout(row)
        split=QSplitter(Qt.Orientation.Vertical);self.map=AOIMap();split.addWidget(self.map)
        self.table=QTreeWidget();self.table.setHeaderLabels(['제품 / 날짜','Track / Frame','방향','제품 버전','크기 (MB)'])
        self.table.setSelectionMode(QTreeWidget.SelectionMode.ExtendedSelection);self.table.setRootIsDecorated(False);split.addWidget(self.table);split.setSizes([330,230]);nl.addWidget(split,1)
        row=QHBoxLayout();self.status=QLabel('지도에서 구역을 선택하고 검색하세요.');self.status.setWordWrap(True);row.addWidget(self.status,1)
        self.download=QPushButton('선택 다운로드');self.download.clicked.connect(self.queue);row.addWidget(self.download);nl.addLayout(row)
        self.download.setEnabled(False)
        self.table.itemSelectionChanged.connect(self.update_download_button)
        browser=QWidget();bl=QVBoxLayout(browser);self.tabs.addTab(browser,'ASF Vertex')
        self.web=QWebEngineView();bl.addWidget(self.web,1)
        transfers=QWidget();tl=QVBoxLayout(transfers);self.tabs.addTab(transfers,'Downloads')
        self.transfers=QTreeWidget();self.transfers.setHeaderLabels(['파일','상태','진행']);self.transfers.setRootIsDecorated(False);tl.addWidget(self.transfers,1)
        row=QHBoxLayout()
        for label,callback in [('일시정지',self.pause),('계속',self.resume),('취소',self.cancel),('선택 파일 입력',self.use_download)]:
            b=QPushButton(label);b.clicked.connect(callback);row.addWidget(b)
        tl.addLayout(row);self.map.selected.connect(self.set_aoi);self.find.clicked.connect(self.search)
        old=project.data.get('nisar',{}).get('aoi')
        if old:self.set_aoi(old);self.map.set_bounds(old)
        for signal in (self.area.textChanged, self.kind.currentIndexChanged, self.start.dateChanged,
                       self.end.dateChanged, self.track.textChanged, self.direction.currentIndexChanged):
            signal.connect(self.invalidate_search)

    def update_download_button(self):
        self.download.setEnabled(bool(self.table.selectedItems()) and not self.searching)

    def invalidate_search(self, *_):
        had_results = self.searching or bool(self.features)
        self.search_revision += 1
        self.searching = False
        self.features = []
        self.table.clear()
        self.download.setEnabled(False)
        self.find.setEnabled(True)
        if had_results:
            self.status.setText('조건이 바뀌었습니다. 다시 검색하세요.')

    def set_aoi(self,a):
        self.aoi=a;self.area.setText(', '.join(f'{v:.7f}' for v in a));self.aoi_changed.emit(a)
    def expand_search(self):
        from satellite_studio_v4.platform.expanded_view import toggle_expanded
        toggle_expanded(self)
    def apply_area(self):
        try:a=bounds(self.area.text());self.set_aoi(a);self.map.set_bounds(a)
        except Exception as e:self.status.setText(str(e))
    def search(self):
        if self.searching:return
        try:self.apply_area();bounds(self.area.text())
        except Exception as e:self.status.setText(str(e));return
        args=(self.area.text(),self.start.date().toString('yyyy-MM-dd'),self.end.date().toString('yyyy-MM-dd'),self.kind.currentText(),self.track.text(),self.direction.currentData())
        self.invalidate_search()
        revision = self.search_revision
        self.pending_searches += 1
        self.searching=True;self.find.setEnabled(False);self.status.setText('ASF 검색 중…')
        def finish():
            self.pending_searches -= 1
            if self.closed or revision != self.search_revision:
                return False
            self.searching = False
            self.find.setEnabled(True)
            return True
        def done(result):
            if not finish():return
            self.features=result['features'];self.table.clear()
            for f in self.features:
                p=f['properties'];size=catalog_size(p)
                item=QTreeWidgetItem([p.get('fileName') or p.get('sceneName'),f'{p.get("pathNumber")} / {p.get("frameNumber")}',p.get('flightDirection',''),p.get('collectionName',''),f'{size/1e6:.1f}' if size else '—'])
                item.setData(0,Qt.ItemDataRole.UserRole,f);item.setToolTip(0,p.get('startTime',''));self.table.addTopLevelItem(item)
            self.table.resizeColumnToContents(0);self.status.setText(f'{len(self.features)}개 조회'+(' · 최대 100개, 기간/구역을 줄이면 나머지도 조회할 수 있습니다.' if len(self.features)==100 else ''))
            target=self.project.root/'logs'/'nisar-search.json';target.parent.mkdir(exist_ok=True);target.write_text(json.dumps(result,indent=2),encoding='utf-8')
        def failed(e):
            if finish():self.status.setText(str(e))
        background(lambda:search(*args),done,failed)
    def connect_vertex(self):
        if self.profile is None:
            root=Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppLocalDataLocation))/'nisar-asf-browser'
            root.mkdir(parents=True,exist_ok=True);self.profile=QWebEngineProfile('NISAR-V2',self)
            self.profile.setPersistentStoragePath(str(root));self.profile.setCachePath(str(root/'cache'))
            self.profile.setPersistentCookiesPolicy(QWebEngineProfile.PersistentCookiesPolicy.ForcePersistentCookies)
            self.profile.downloadRequested.connect(self.requested);self.page=BrowserPage(self.profile,self.web);self.web.setPage(self.page)
        if not self.web.url().isValid() or not self.web.url().toString():self.web.setUrl(QUrl('https://search.asf.alaska.edu/#/?dataset=NISAR'))
        self.tabs.setCurrentIndex(1)
    def queue(self):
        selected=[item.data(0,Qt.ItemDataRole.UserRole)['properties'] for item in self.table.selectedItems()]
        if not selected:self.status.setText('다운로드할 행을 선택하세요.');return
        revision = self.search_revision
        dialog=QDialog(self);dialog.setWindowTitle('NASA Earthdata 로그인');form=QFormLayout(dialog)
        user=QLineEdit();password=QLineEdit();password.setEchoMode(QLineEdit.EchoMode.Password)
        form.addRow('아이디',user);form.addRow('비밀번호',password);form.addRow(QLabel('인증 후 선택한 파일을 다운로드합니다. 비밀번호는 저장하지 않습니다.'))
        buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Ok|QDialogButtonBox.StandardButton.Cancel);form.addRow(buttons)
        buttons.accepted.connect(dialog.accept);buttons.rejected.connect(dialog.reject)
        if dialog.exec()!=QDialog.DialogCode.Accepted:
            password.clear();dialog.deleteLater();return
        if revision != self.search_revision or self.closed:
            password.clear();dialog.deleteLater();return
        from .download import Download
        for p in selected:
            try:
                url=safe_url(p['url']);name=Path(urlparse(url).path).name
                if not name.lower().endswith('.h5'):raise ValueError('HDF5 과학 제품이 아닙니다.')
                folder=self.project.root/'downloads';folder.mkdir(exist_ok=True)
                target=folder/name
                if str(target) in self.downloading and not self.downloading[str(target)][0].isFinished():continue
                d=Download(url,target,user.text().strip(),password.text(),self,
                           expected_size=catalog_size(p),expected_kind=p.get('processingLevel'))
                row=QTreeWidgetItem([name,'인증 / 다운로드 중','0']);row.setData(0,Qt.ItemDataRole.UserRole,str(target));self.transfers.addTopLevelItem(row)
                self.downloading[str(target)]=(d,row)
                def update(d=d,row=row):
                    row.setText(2,f'{d.receivedBytes()/1e6:.1f} / {d.totalBytes()/1e6:.1f} MB')
                    row.setText(1,'완료 — 선택 파일 입력' if d.state()==d.DownloadState.DownloadCompleted else d.interruptReasonString() if d.isFinished() else '일시정지' if d.isPaused() else '다운로드 중')
                    if d.state()==d.DownloadState.DownloadCompleted:
                        row.setToolTip(0, str(d.saved_path))
                d.changed.connect(update);d.finished.connect(self.start_next);self.pending.append(d);row.setText(1,'대기')
            except Exception as ex:self.status.setText(str(ex))
        password.clear();user.clear();dialog.deleteLater()
        self.tabs.setCurrentIndex(2)
        self.start_next()
    def start_next(self):
        if self.closed:return
        slots=2-sum(d.isRunning() for d,row in self.downloading.values() if hasattr(d,'isRunning'))
        for _ in range(max(0,slots)):
            if self.pending:self.pending.pop(0).start()
    def requested(self,d):
        name=Path(d.downloadFileName()).name
        if name!=d.downloadFileName() or not name.lower().endswith(('.h5','.zip','.tif','.tiff','.xml','.json')):
            d.cancel();self.status.setText('지원하지 않는 다운로드 형식입니다. Earthdata 로그인 상태를 확인하세요.');return
        target=self.project.root/'downloads'/name
        if target.exists():d.cancel();self.status.setText('동일한 파일이 이미 있습니다: '+name);return
        active = self.downloading.get(str(target))
        if active and (not active[0].isFinished() or active[0] in self.verifying_browser):
            d.cancel();self.status.setText('같은 파일이 다운로드 또는 검사 중입니다.');return
        d.setDownloadDirectory(str(target.parent));d.setDownloadFileName(name)
        row=QTreeWidgetItem([name,'다운로드 중','0']);row.setData(0,Qt.ItemDataRole.UserRole,str(target));self.transfers.addTopLevelItem(row)
        self.downloading[str(target)]=(d,row)
        checked = False
        def update():
            nonlocal checked
            if checked:return
            row.setText(2,f'{d.receivedBytes()/1e6:.1f} / {d.totalBytes()/1e6:.1f} MB')
            row.setText(1,'일시정지' if d.isPaused() else str(d.state()).split('.')[-1])
            if d.isFinished():
                checked = True
                if d.state()!=d.DownloadState.DownloadCompleted:
                    row.setText(1,d.interruptReasonString());return
                if target.suffix.lower() != '.h5':
                    row.setText(1,'완료 — 선택 파일 입력');return
                from .download import check_product
                size = d.totalBytes()
                self.verifying_browser.add(d)
                row.setText(1, 'HDF5 검사 중')
                def validated(_):
                    self.verifying_browser.discard(d)
                    self.verified_browser.add(d)
                    row.setText(1, '완료 — 선택 파일 입력')
                def invalid(error):
                    self.verifying_browser.discard(d)
                    row.setText(1, '입력 불가 · '+error)
                background(lambda:check_product(target, size if size > 0 else None), validated, invalid)
        d.receivedBytesChanged.connect(update);d.stateChanged.connect(update);d.isPausedChanged.connect(update);d.accept()
    def selected_transfer(self):
        row=self.transfers.currentItem()
        pair = self.downloading.get(row.data(0,Qt.ItemDataRole.UserRole)) if row else None
        return pair if pair and pair[1] is row else None
    def pause(self):
        pair=self.selected_transfer()
        if pair:pair[0].pause()
    def resume(self):
        pair=self.selected_transfer()
        if pair:pair[0].resume()
    def cancel(self):
        pair=self.selected_transfer()
        if pair:pair[0].cancel()
    def use_download(self):
        pair=self.selected_transfer()
        if pair and pair[0].state()==pair[0].DownloadState.DownloadCompleted:
            transfer, row = pair
            path = Path(row.data(0,Qt.ItemDataRole.UserRole))
            if hasattr(transfer, 'saved_path'):
                path = transfer.saved_path
            elif path.suffix.lower() == '.h5' and transfer not in self.verified_browser:
                return
            self.input_ready.emit(str(path))
    def busy(self):return bool(self.pending_searches or self.pending or self.verifying_browser) or any(d.isRunning() if hasattr(d,'isRunning') else not d.isFinished() for d,r in self.downloading.values())
    def shutdown(self):
        self.closed=True;self.map.shutdown()
        for d,row in self.downloading.values():
            if not d.isFinished():d.cancel()
        if self.profile:self.web.setPage(QWebEnginePage(self.web));self.page.deleteLater()
