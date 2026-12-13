"""Official ASF Vertex, Earthdata sign-in and project-local download management."""
from satellite_studio_v4.core.folder_picker import choose_directory
import os
import hashlib
import time
from pathlib import Path
from datetime import datetime, timezone
from urllib.parse import urlencode, parse_qsl
from PySide6.QtCore import Qt, QUrl, Signal, QTimer
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QWidget,QVBoxLayout,QHBoxLayout,QLabel,QPushButton,QLineEdit,
    QFileDialog,QMessageBox,QTabWidget,QTreeWidget,QTreeWidgetItem,QHeaderView,QDialog,QGridLayout,QComboBox)
from PySide6.QtWebEngineCore import QWebEngineProfile,QWebEnginePage,QWebEngineDownloadRequest
from PySide6.QtWebEngineWidgets import QWebEngineView
from satellite_studio_v4.core.jobs import background
from .research_files import unique_file, verify_file, extract_products, read_download_journal
from .catalog_downloads import CatalogDownloads, WAITING_FOR_ACCOUNT
from .research_export_controls import ExportControls
from .transfer_progress import ACTIVE_STATES, TransferTiming
from .native_research import NativeResearch
from .hyp3_jobs import HyP3Jobs
from .hyp3_cache import public_metadata
from .history_menu import install_history_menu
from .asf_session import is_api_session_cookie, saved_session, valid_session_value

VERTEX='https://search.asf.alaska.edu/'

def research_url(mode,current=VERTEX):
    params=dict(parse_qsl(current.split('#',1)[-1].lstrip('/?'))) if '#' in current else {}
    params['resultsLoaded']='false'
    if mode=='Sentinel-1 SLC':params.update(dataset='SENTINEL-1',productTypes='SLC',searchType='Geographic Search')
    elif mode=='S1 Bursts':params.update(dataset='SENTINEL-1 BURSTS',productTypes='BURST',searchType='Geographic Search')
    elif mode=='SBAS Search':params['searchType']='SBAS Search'
    elif mode=='On Demand Jobs':params['searchType']='On Demand'
    else:return VERTEX
    return VERTEX+'#/?'+urlencode(params)

class ResearchPage(QWebEnginePage):
    def __init__(self,profile,owner,parent=None):
        super().__init__(profile,parent);self.owner=owner

    def createWindow(self,kind):
        dialog=QDialog(self.owner);dialog.resize(1000,760);dialog.setWindowTitle('ASF / Earthdata')
        layout=QVBoxLayout(dialog);view=QWebEngineView(dialog)
        page=ResearchPage(self.profile(),self.owner,view);view.setPage(page);layout.addWidget(view)
        page.windowCloseRequested.connect(dialog.close)
        self.owner.popups.append(dialog)
        dialog.finished.connect(lambda _:self.owner.close_popup(dialog,view))
        dialog.show()
        return page

class DataResearch(CatalogDownloads,QWidget):
    input_ready=Signal(str)
    def __init__(self,parent=None):
        super().__init__(parent)
        self.project=None;self.profile=None;self.browser=None;self.popups=[]
        self.requests={};self.records=[];self.rows={};self.verifying=set();self.extracting=False
        self.download_read_only=False
        self.write_buttons=[]
        self.transfer_controls={}
        self._transfer_clocks = {}
        self._row_display = {}
        self._transfer_language = None
        self._transfer_locale = None
        self.loaded=False;self.session_names=set();self.closed=False;self.notice='';self.expanded=None
        self._asf_session_cookie=''
        self._rejected_session_digest=None
        self.session_restoring=False;self.session_recovery_blocked=False
        self.setStyleSheet('QPushButton {padding:5px 9px;} QLineEdit,QComboBox,QDateEdit,QSpinBox {padding:4px;}')
        layout=QVBoxLayout(self);layout.setContentsMargins(4,3,4,3);layout.setSpacing(10)
        bar=QHBoxLayout();self.connection=QLabel('ASF Vertex · Not connected');bar.addWidget(self.connection,1)
        self.connect_button=QPushButton('Connect / Sign In');self.connect_button.clicked.connect(self.connect_vertex);bar.addWidget(self.connect_button)
        self.reload_button=QPushButton('Reload');self.reload_button.clicked.connect(lambda:self.browser.reload() if self.browser else self.connect_vertex());bar.addWidget(self.reload_button)
        guide=QPushButton('SBAS Guide');guide.clicked.connect(lambda:QDesktopServices.openUrl(QUrl('https://docs.asf.alaska.edu/vertex/sbas/')));bar.addWidget(guide)
        expand=QPushButton('Expand Search');expand.clicked.connect(self.expand_search);bar.addWidget(expand)
        layout.addLayout(bar)
        self.account=QLabel('Use Sign In inside Vertex for Earthdata login.');layout.addWidget(self.account)
        presets=QHBoxLayout();presets.addWidget(QLabel('Research view'))
        self.mode=QComboBox();self.mode.addItems(['Sentinel-1 SLC','S1 Bursts','SBAS Search','On Demand Jobs','All Vertex Datasets']);presets.addWidget(self.mode)
        apply=QPushButton('Open View');apply.clicked.connect(self.open_preset);presets.addWidget(apply)
        presets.addStretch(1)
        self.presets_widget=QWidget();self.presets_widget.setLayout(presets);presets.setContentsMargins(0,0,0,0);layout.addWidget(self.presets_widget)
        self.tabs=QTabWidget();layout.addWidget(self.tabs,1)
        self.search_page=QWidget();search_layout=QVBoxLayout(self.search_page);search_layout.setContentsMargins(0,0,0,0)
        hint=QLabel('Area of Interest → Search for a Location or coordinates • Filters → dates, track, polarization • Search Type → SBAS / On Demand')
        hint.setWordWrap(True);hint.hide();self.search_page.setToolTip(hint.text())
        self.browser_box=QVBoxLayout();search_layout.addLayout(self.browser_box,1)
        self.placeholder=QLabel('ASF Vertex is not connected');self.placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter);self.browser_box.addWidget(self.placeholder)
        self.tabs.addTab(self.search_page,'Website connection')
        downloads=QWidget();dl=QVBoxLayout(downloads)
        text=QLabel('Local files · Raw SLC requires preprocessing before MintPy.');text.setWordWrap(True);dl.addWidget(text)
        refresh_row=QHBoxLayout();refresh_row.addWidget(QLabel('Transfers on this PC'),1)
        self.refresh_button=QPushButton('Refresh Local Files');self.refresh_button.clicked.connect(lambda:self.refresh_downloads());refresh_row.addWidget(self.refresh_button);dl.addLayout(refresh_row)
        self.table=QTreeWidget();self.table.setHeaderLabels(['File','Status','Received / Total','Saved to','Time / speed'])
        self.table.setUniformRowHeights(True)
        self.table.setProperty('localeKeep', True)
        self.table.setProperty('localeRawContent', True)
        self.table.header().setProperty('localeKeep', True)
        self.table.header().setProperty('localeRawContent', True)
        self.table.setSelectionMode(QTreeWidget.SelectionMode.ExtendedSelection)
        self.table.setRootIsDecorated(False)
        self.table.header().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        for i,width in enumerate((410,125,210,280)):self.table.setColumnWidth(i,width)
        self.table.header().moveSection(4, 3)
        self.table.setColumnWidth(4, 235)
        dl.addWidget(self.table,1)
        install_history_menu(self.table,self.erasable_downloads,self.erase_downloads,self.restore_downloads,
                             lambda:not self.download_read_only and any(r.get('erased') for r in self.records))
        buttons=QGridLayout()
        for i,(label,fn) in enumerate([('Pause',self.pause_selected),('Resume / Retry',self.resume_selected),('Cancel',self.cancel_selected),('Open Folder',self.open_folder),('Extract Completed ZIPs',self.extract_selected),('Use Extracted Folder',self.use_folder)]):
            button=QPushButton(label);button.clicked.connect(fn);buttons.addWidget(button,i//3,i%3)
            if fn in (self.pause_selected,self.resume_selected,self.cancel_selected,self.extract_selected):
                self.write_buttons.append(button)
        dl.addLayout(buttons)
        self.export_controls=ExportControls(self);dl.addWidget(self.export_controls)
        self.summary=QLabel('No downloads yet.');self.summary.setWordWrap(True);dl.addWidget(self.summary)
        self.downloads_page=downloads
        self.native=NativeResearch(self);self.native.download_requested.connect(self.queue_catalog)
        self.tabs.addTab(self.native.map_page,'Map search')
        self.tabs.addTab(self.native,'Search results')
        self.native.show_results_requested.connect(lambda:self.tabs.setCurrentWidget(self.native))
        self.hyp3=HyP3Jobs(self);self.native.processing_requested.connect(self.hyp3.submit_network)
        self.tabs.addTab(self.hyp3,'InSAR job status')
        self.tabs.addTab(downloads,'Downloads')
        self.tabs.currentChanged.connect(lambda i:(self.account.setVisible(i==0),self.presets_widget.setVisible(i==0)))
        self.tabs.currentChanged.connect(lambda i:self.hyp3.refresh() if self.tabs.widget(i) is self.hyp3 else None)
        pathrow=QHBoxLayout();pathrow.addWidget(QLabel('Download folder'))
        self.folder=QLineEdit();pathrow.addWidget(self.folder,1)
        choose=QPushButton('Choose…');choose.clicked.connect(self.choose_folder);pathrow.addWidget(choose);layout.addLayout(pathrow)
        self.write_buttons.append(choose)
        self.folder.editingFinished.connect(self.save)
        self.progress_timer=QTimer(self);self.progress_timer.setInterval(400)
        self.progress_timer.timeout.connect(self.tick_transfers);self.progress_timer.start()

    def bind_project(self,project):
        self.project=project
        self.native.bind_project(project)
        self.hyp3.bind_project(project)
        self.download_read_only=not self.hyp3.journal_writable
        self.native.project_writable=not self.download_read_only
        path=project.root/'working/research-downloads.json'
        self.read_only_message=CatalogDownloads.read_only_message
        try:
            self.records=read_download_journal(path)
        except (ValueError,OSError) as exc:
            self.records=[]
            self.download_read_only=True
            self.read_only_message=f'다운로드 기록을 읽을 수 없어 원본을 보존했습니다. 파일을 복구한 뒤 프로젝트를 다시 여세요. {path} ({exc})'
        self.folder.setReadOnly(self.download_read_only)
        for button in self.write_buttons:button.setEnabled(not self.download_read_only)
        if self.download_read_only:
            self.notice=self.read_only_message
        state=project.data.get('research',{})
        location=state.get('download_folder')
        chosen=project.resolve(location) if location else project.root/'downloads'
        # An imported project must not reuse another Windows user's absolute path.
        if not chosen.exists() or (str(chosen).lower().startswith('c:\\users\\') and not chosen.is_relative_to(Path.home()) and not chosen.is_relative_to(project.root)):
            chosen=project.root/'downloads'
        self.folder.setText(str(chosen))
        for record in self.records:
            if record['status'] not in ('Complete','Cancelled','Failed','Extracted','Missing',WAITING_FOR_ACCOUNT):
                record['status']='Interrupted — retry required'
            self.add_row(record)
        self.refresh_rows()
        self.refresh_downloads(deep=False)
        from .qt_tasks import defer
        defer(self,0,self.ensure_profile)

    def ensure_profile(self):
        if not self.project or self.profile or self.closed:return
        storage=Path(os.environ.get('LOCALAPPDATA',str(Path.home())))/'SatelliteStudioPrototype/asf-browser'/self.project.data['id']
        self.profile=QWebEngineProfile('asf-'+self.project.data['id'],self)
        self.profile.setPersistentStoragePath(str(storage/'storage'));self.profile.setCachePath(str(storage/'cache'))
        self.profile.setPersistentCookiesPolicy(QWebEngineProfile.PersistentCookiesPolicy.AllowPersistentCookies)
        self.profile.downloadRequested.connect(self.download_requested)
        self.profile.cookieStore().cookieAdded.connect(self.cookie_added)
        self.profile.cookieStore().cookieRemoved.connect(self.cookie_removed)
        self.profile.cookieStore().loadAllCookies()
        from .qt_tasks import defer
        defer(self,250,self.restore_asf_session)

    def restore_asf_session(self):
        if self.closed or self._asf_session_cookie or self.session_restoring:return
        if self.session_recovery_blocked:return
        self.ensure_profile()
        if not self.profile:return
        self.profile.cookieStore().loadAllCookies()
        self.session_restoring=True
        generation=self.hyp3.generation
        storage=self.profile.persistentStoragePath()
        self.hyp3.status.setText('Restoring saved ASF session…')
        def done(value):
            self.session_restoring=False
            if self.closed or self.session_recovery_blocked or generation!=self.hyp3.generation:return
            if self._asf_session_cookie:return
            if value:self.accept_asf_session(value)
            else:self.hyp3.status.setText('No active saved ASF session. Use Connect / Sign In, then Refresh Status.')
        def failed(_):
            self.session_restoring=False
            if not self.closed and not self.session_recovery_blocked and generation==self.hyp3.generation:
                self.hyp3.status.setText('Saved session could not be restored. Use Connect / Sign In.')
        background(lambda:saved_session(storage),done,failed)

    def accept_asf_session(self,value):
        if self.closed or not valid_session_value(value) or value==self._asf_session_cookie:return
        if self._rejected_session_digest==hashlib.sha256(value.encode('ascii')).digest():return
        self.wait_for_asf_session()
        self.session_recovery_blocked=False
        self._asf_session_cookie=value
        self.session_names.add('asf-urs');self.account.setText('Earthdata session detected · verifying account with ASF…')
        self.hyp3.session_changed()
        self.hyp3.try_pending()

    def asf_account_verified(self,cookie,user_id):
        if self.closed or not cookie or cookie!=self._asf_session_cookie:return
        self.account.setText(f'ASF 계정 확인됨 · {user_id}')
        self.pump_catalog()

    def asf_session_rejected(self,cookie):
        if self.closed or not cookie or cookie!=self._asf_session_cookie:return
        # Qt may replay a persisted cookie after HyP3 has rejected it. Keep only a
        # nonpersistent digest, and allow a fresh login cookie through immediately.
        self._rejected_session_digest=hashlib.sha256(cookie.encode('ascii')).digest()
        self._clear_asf_session('ASF 인증이 만료되었습니다. 연결 / 로그인에서 다시 로그인하세요.')

    def _clear_asf_session(self,message):
        self.session_recovery_blocked=True
        self._asf_session_cookie=''
        self.session_names.discard('asf-urs')
        self.wait_for_asf_session()
        self.hyp3.session_changed()
        self.account.setText(message)
        self.hyp3.status.setText(message)

    def connect_vertex(self):
        if not self.project or self.closed:return
        if self.browser:
            self.tabs.setCurrentIndex(0)
            if not self.loaded:self.browser.reload()
            return
        self.ensure_profile()
        self.browser=QWebEngineView(self)
        self.browser.setZoomFactor(.85)
        self.browser.setPage(ResearchPage(self.profile,self,self.browser))
        self.browser.loadStarted.connect(lambda:self.connection.setText('Connecting to ASF Vertex…'))
        self.browser.loadFinished.connect(self.load_finished)
        self.browser_box.removeWidget(self.placeholder);self.placeholder.hide()
        self.browser_box.addWidget(self.browser,1)
        self.browser.setUrl(QUrl(research_url(self.mode.currentText())));self.tabs.setCurrentIndex(0)

    def expand_search(self):
        self.connect_vertex()
        if not self.browser:return
        from .expanded_view import toggle_expanded
        self.tabs.setCurrentWidget(self.search_page);toggle_expanded(self.search_page);self.expanded=self.search_page._expansion

    def open_preset(self):
        if not self.browser:self.connect_vertex();return
        self.browser.setUrl(QUrl(research_url(self.mode.currentText(),self.browser.url().toString())))
        self.tabs.setCurrentIndex(0)

    def load_finished(self,ok):
        self.loaded=ok
        self.connection.setText('ASF Vertex · Connected' if ok else 'ASF Vertex · Connection failed — Reload to retry')
        if ok:self.restore_asf_session()

    def cookie_added(self,cookie):
        # Official API authentication; keep the cookie in memory, never in project files/logs.
        if self.closed or not is_api_session_cookie(cookie):return
        if not cookie.isSessionCookie() and cookie.expirationDate().toSecsSinceEpoch()<=int(datetime.now(timezone.utc).timestamp()):return
        value=bytes(cookie.value())
        if value.isascii():self.accept_asf_session(value.decode('ascii'))

    def cookie_removed(self,cookie):
        if self.closed or not is_api_session_cookie(cookie):return
        value=bytes(cookie.value())
        removed_active=bool(self._asf_session_cookie) and value==self._asf_session_cookie.encode('ascii')
        removed_during_restore=self.session_restoring and not self._asf_session_cookie and not self.session_recovery_blocked
        if removed_active or removed_during_restore:
            self._clear_asf_session('ASF에서 로그아웃했습니다. 연결 / 로그인에서 다시 로그인하세요.')

    def close_popup(self,dialog,view):
        if dialog in self.popups:self.popups.remove(dialog)
        view.stop();dialog.deleteLater()

    def choose_folder(self):
        path=choose_directory(self,'Download destination',self.folder.text())
        if path:self.folder.setText(path);self.save()

    def add_row(self,record):
        row=QTreeWidgetItem([record['name'],record['status'],'',record['path']]);row.setData(0,Qt.ItemDataRole.UserRole,record['id'])
        self.table.addTopLevelItem(row);self.rows[record['id']]=row

    def download_requested(self,request):
        import uuid
        if self.download_read_only:
            request.cancel();self.notice=self.read_only_message;self.summary.setText(self.notice)
            self.tabs.setCurrentWidget(self.downloads_page)
            return
        self.notice=''
        native=request.page() is getattr(self,'native_page',None) and getattr(self,'native_page',None) is not None
        record=next((r for r in self.records if request.downloadFileName().startswith('__ss_'+r['id']+'_')),None) if native else None
        if native and (not record or record['status']!='Requesting'):request.cancel();return
        try:
            if not Path(self.folder.text()).is_absolute():raise ValueError('Choose an absolute download folder first')
            path=unique_file(record['destination'] if native else self.folder.text(),record['name'] if native else request.downloadFileName())
            # Reserve the filename atomically, so simultaneous same-name requests cannot overwrite.
            path.touch(exist_ok=False)
            request.setDownloadDirectory(str(path.parent));request.setDownloadFileName(path.name)
            if not native:
                record=dict(id=uuid.uuid4().hex,name=path.name,path=str(path),status='Pending',received=0,total=-1,started=datetime.now(timezone.utc).isoformat())
                self.records.append(record);self.add_row(record)
            else:record.update(name=path.name,path=str(path),status='Pending')
            self.requests[record['id']]=request
            request.stateChanged.connect(lambda *_:self.request_changed(record))
            request.isFinishedChanged.connect(lambda:self.request_changed(record))
            request.accept()
            if not native:self.tabs.setCurrentWidget(self.downloads_page)
            self.save()
        except Exception as exc:
            request.cancel();self.notice=str(exc);self.summary.setText(self.notice)
            if native:record.update(status='Failed',error=str(exc));self.complete_catalog(record);self.save()

    def request_changed(self,record):
        request=self.requests.get(record['id'])
        if request is None:return
        state=request.state();S=QWebEngineDownloadRequest.DownloadState
        record['received']=request.receivedBytes();record['total']=request.totalBytes()
        if state==S.DownloadCompleted:
            if record['status'] not in ('Verifying','Complete','Extracted','Failed','Missing'):
                record['status']='Verifying';self.verifying.add(record['id'])
                def done(result):
                    self.verifying.discard(record['id']);record.update(result);record['status']='Complete';self.save();self.refresh_rows();self.complete_catalog(record)
                def failed(error):
                    self.verifying.discard(record['id']);record['status']='Failed';record['error']=error;self.save();self.refresh_rows();self.complete_catalog(record)
                background(lambda:verify_file(record['path'],record.get('provider_size',record['total']),record.get('md5'),record.get('file_kind')),done,failed)
        elif state==S.DownloadCancelled:record['status']='Cancelled';self.complete_catalog(record)
        elif state==S.DownloadInterrupted:
            record['status']='Interrupted';record['error']=request.interruptReasonString();self.complete_catalog(record)
        elif state==S.DownloadInProgress:record['status']='Paused' if request.isPaused() else 'Downloading'
        self.save(deferred=True)

    def tick_transfers(self):
        if self.table.isVisible() and any(r['status'] in ACTIVE_STATES for r in self.records):
            self.refresh_rows(tick_only=True)

    def transfer_language_changed(self, *_):
        self.refresh_rows()

    def refresh_rows(self, *, tick_only=False):
        from satellite_studio_v4.input.language import active_language
        language = active_language()
        if language is not None and language is not self._transfer_language:
            language.changed.connect(self.transfer_language_changed)
            self._transfer_language = language
        korean = language is not None and language.lang == 'ko'
        if self._transfer_locale != korean:
            self._transfer_locale = korean
            self._row_display.clear()
            self.table.setHeaderLabels(['파일', '상태', '받은 용량 / 전체', '저장 위치', '시간 / 속도'] if korean
                                       else ['File', 'Status', 'Received / Total', 'Saved to', 'Time / speed'])
        now = time.monotonic()
        for record in self.records:
            ident = record['id']
            if tick_only and record['status'] not in ACTIVE_STATES and ident in self._row_display:
                continue
            request=self.requests.get(ident)
            if request and not request.isFinished():
                record['received']=request.receivedBytes();record['total']=request.totalBytes()
                record['status']='Paused' if request.isPaused() else 'Downloading'
            received=record.get('received',0);total=record.get('total',-1)
            timing = self._transfer_clocks.get(ident)
            if timing is None and record['status'] in ACTIVE_STATES:
                timing = self._transfer_clocks[ident] = TransferTiming(now)
            elapsed = timing.describe(record['status'], received, total, now, korean) if timing else ''
            amount = f'{received/1048576:.1f} MiB'
            if total > 0:
                amount += f' / {total/1048576:.1f} MiB ({received/total*100:.0f}%)'
            error = record.get('error','')
            hidden = bool(record.get('erased'))
            status = language.text(record['status']) if language else record['status']
            if korean and record['status'] == 'Requesting' and record.get('source') == 'hyp3':
                status = '결과 링크 확인 중'
            elif korean and record['status']==WAITING_FOR_ACCOUNT:
                status = f"ASF 계정 로그인 대기 · {record.get('account_id','')}"
            values = (record['name'], status, amount, record['path'], elapsed)
            display = (values, hidden, error)
            previous = self._row_display.get(ident)
            if previous == display:
                continue
            row = self.rows[ident]
            for column, value in enumerate(values):
                if previous is None or previous[0][column] != value:
                    row.setText(column, value)
            if previous is None or previous[1] != hidden:
                row.setHidden(hidden)
            if previous is None or previous[2] != error:
                row.setToolTip(1,error)
            if previous is None or previous[0][0] != values[0]:
                row.setToolTip(0, values[0])
            if previous is None or previous[0][3] != values[3]:
                row.setToolTip(3, values[3])
            self._row_display[ident] = display
        visible=[r for r in self.records if not r.get('erased')]
        complete=sum(r['status'] in ('Complete','Extracted') for r in visible)
        active=sum(r['status'] in ('Queued','Requesting','Pending','Downloading','Paused','Verifying') for r in self.records)
        self.tabs.setTabText(self.tabs.indexOf(self.downloads_page),f'Downloads ({active} active)' if active else 'Downloads')
        if not self.extracting:self.summary.setText(self.notice or f'{complete} / {len(visible)} files complete and verified. '+('All downloads complete.' if visible and complete==len(visible) else ''))

    def erasable_downloads(self):
        if self.extracting or self.download_read_only:return []
        terminal={'Complete','Extracted','Failed','Cancelled','Missing','Interrupted','Interrupted — retry required'}
        return [r for r in self.selected() if r['status'] in terminal and r['id'] not in self.verifying
                and r['id'] not in self.transfer_controls
                and (r['id'] not in self.requests or self.requests[r['id']].isFinished())]

    def erase_downloads(self):
        records=self.erasable_downloads()
        for record in records:record['erased']=True
        self.table.clearSelection();self.save();self.refresh_rows()
        self.summary.setText(f'{len(records)} records erased from this list. Saved files are kept. Right-click to restore.')

    def restore_downloads(self):
        if self.download_read_only:return
        for record in self.records:record.pop('erased',None)
        self.save();self.refresh_rows()

    def selected(self):
        ids={row.data(0,Qt.ItemDataRole.UserRole) for row in self.table.selectedItems()}
        return [record for record in self.records if record['id'] in ids]

    def pause_selected(self):
        for record in self.selected():
            if record['id'] in self.transfer_controls:
                self.transfer_controls[record['id']].paused=True;record['status']='Paused';continue
            request=self.requests.get(record['id'])
            if request and not request.isFinished():request.pause()
            elif record.get('native') and record['status'] in ('Queued',WAITING_FOR_ACCOUNT):record['status']='Queue paused'
        self.save();self.refresh_rows()

    def resume_selected(self):
        for record in self.selected():
            if record['id'] in self.transfer_controls:
                self.transfer_controls[record['id']].paused=False;record['status']='Downloading';continue
            request=self.requests.get(record['id'])
            if record.get('native') and record['status'] in ('Failed','Cancelled','Missing','Interrupted — retry required'):
                self.retry_catalog(record);continue
            if record['status']==WAITING_FOR_ACCOUNT:
                self.pump_catalog();continue
            if record['status']=='Queue paused':record['status']='Queued';self.pump_catalog();continue
            if request and (request.isPaused() or request.state()==QWebEngineDownloadRequest.DownloadState.DownloadInterrupted):request.resume()
            elif record['status'] not in ('Complete','Extracted'):
                QMessageBox.information(self,'Retry download','Select the product in Vertex and download it again. Expired authenticated URLs are not stored.');break

    def cancel_selected(self):
        for record in self.selected():
            if record['id'] in self.transfer_controls:
                control=self.transfer_controls[record['id']]
                control.session_changed=False
                control.cancelled=True
                continue
            request=self.requests.get(record['id'])
            if request and not request.isFinished():request.cancel()
            elif record.get('native') and record['status'] in ('Queued','Queue paused',WAITING_FOR_ACCOUNT):record['status']='Cancelled'
            elif record.get('native') and record['status']=='Requesting':record['status']='Cancelled';self.complete_catalog(record)
        self.save();self.refresh_rows()

    def open_folder(self):
        QDesktopServices.openUrl(QUrl.fromLocalFile(self.folder.text()))

    def extract_selected(self):
        if self.extracting:return
        self.notice=''
        records=self.selected()
        records=[r for r in records if r['status'] in ('Complete','Extracted') and Path(r['path']).suffix.lower()=='.zip']
        if not records:self.notice='Select completed ZIP products first.';self.summary.setText(self.notice);return
        destination=choose_directory(self,'Place extracted products in',str(self.project.root/'working'))
        if not destination:return
        self.extracting=True;self.summary.setText('Extracting verified products…')
        def done(outputs):
            self.extracting=False
            for record,folder in zip(records,outputs):record['status']='Extracted';record['extracted']=folder
            self.save();self.refresh_rows()
            QMessageBox.information(self,'Extraction complete','Products are extracted. Choose Use Extracted Folder to send them to Data Input, then run Check Data.')
        def failed(error):self.extracting=False;self.notice='Extraction failed: '+error;self.summary.setText(self.notice)
        background(lambda:extract_products([r['path'] for r in records],destination),done,failed)

    def use_folder(self):
        path=choose_directory(self,'Choose extracted InSAR input folder',str(self.project.root/'working'))
        if path:self.input_ready.emit(path)

    def save(self, *, deferred=False):
        if not self.project or self.closed or self.download_read_only:return
        folder=self.folder.text()
        if Path(folder).is_absolute():self.project.data.setdefault('research',{})['download_folder']=self.project.location(folder)
        from .persistence import write_json
        path=self.project.root/'working/research-downloads.json'
        saved=[public_metadata(r) if r.get('source')=='hyp3' else r for r in self.records]
        self.project.save(deferred=deferred)
        write_json(path,saved,deferred=deferred)

    def busy(self):
        return self.hyp3.submitting or bool(self.transfer_controls) or self.native.busy or self.export_controls.running or self.extracting or bool(self.verifying) or any(r['status'] in ('Queued','Requesting','Queue paused') for r in self.records) or any(not r.isFinished() for r in self.requests.values())

    def shutdown(self):
        self.export_controls.stop.set()
        for control in self.transfer_controls.values():control.cancelled=True
        self.save()
        self.closed=True;self.progress_timer.stop();self.hyp3.shutdown();self._asf_session_cookie=''
        if self.expanded:self.expanded.restore()
        if getattr(self,'native_page',None):self.native_page.deleteLater()
        for dialog in list(self.popups):dialog.close()
        if self.browser:self.browser.stop();self.browser.page().deleteLater();self.browser.deleteLater()
