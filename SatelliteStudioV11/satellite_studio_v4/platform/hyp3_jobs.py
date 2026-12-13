"""Persistent HyP3 submissions and server job status, separate from file transfers."""
import json
import uuid
import time
from datetime import datetime,timezone,timedelta
from collections import Counter
from PySide6.QtCore import Qt,QTimer,QItemSelection,QItemSelectionModel,Signal,QLockFile
from PySide6.QtWidgets import QWidget,QVBoxLayout,QHBoxLayout,QLabel,QPushButton,QTreeWidget,QTreeWidgetItem,QHeaderView,QComboBox,QLineEdit
from satellite_studio_v4.core.jobs import background
from . import hyp3_api as api
from . import hyp3_cache as cache
from .history_menu import install_history_menu
from .sbas_workflow import SUBMISSION_BATCH_SIZE, SubmissionReview, outstanding_ids, ready_for_run, submission_reservations
from satellite_studio_v4.analysis.research_hub import ResearchLabels

HEADERS=['Inputs','ASF status','Result availability','This PC / project','Job type','Batch','Created UTC','Job ID']
HEADERS_KO=['입력 장면','ASF 상태','결과 파일','이 PC / 프로젝트','작업 유형','배치','생성 시각 (UTC)','작업 ID']
STATE_KO={'PENDING':'대기','RUNNING':'진행 중','SUCCEEDED':'완료','FAILED':'실패','UNKNOWN':'알 수 없음',
          'No result':'결과 없음','Ready':'다운로드 가능','Expired':'만료','Invalid expiration':'만료 정보 오류',
          'Ready (some files blocked)':'일부 파일 다운로드 가능','Blocked / invalid result':'결과 파일 확인 필요',
          'Not downloaded':'미다운로드','Complete':'다운로드 완료','Extracted':'압축 해제 완료',
          'Downloading':'다운로드 중','Queued':'다운로드 대기','Failed':'실패','Paused':'일시 정지',
          'Cancelled':'취소','Missing':'파일 없음'}
HEADERS_JA=['入力シーン','ASF状態','結果ファイル','このPC・プロジェクト','ジョブ種別','バッチ','作成日時（UTC）','ジョブID']
STATE_JA={'PENDING':'待機中','RUNNING':'実行中','SUCCEEDED':'完了','FAILED':'失敗','UNKNOWN':'不明',
          'No result':'結果なし','Ready':'取得可能','Expired':'期限切れ','Invalid expiration':'期限情報エラー',
          'Ready (some files blocked)':'一部取得可能','Blocked / invalid result':'結果の確認が必要',
          'Not downloaded':'未取得','Complete':'取得完了','Extracted':'展開済み',
          'Downloading':'ダウンロード中','Queued':'取得待ち','Failed':'失敗','Paused':'一時停止',
          'Cancelled':'キャンセル済み','Missing':'ファイルなし'}
PHASES_JA={'account':'アカウント確認中','history':'全履歴を取得中','new':'新規ジョブを取得中','active':'進行状況を更新中'}
PHASES={'account':('계정 확인','Checking account'),'history':('전체 기록 조회','Reading all jobs'),
        'new':('신규 작업 조회','Reading new jobs'),'active':('진행 상태 확인','Updating active jobs')}

class HyP3Jobs(QWidget):
    cached=Signal(object)
    def __init__(self,owner):
        super().__init__(owner);self.owner=owner;self.project=None;self.runs=[];self.pending=None
        self.submitting=False;self.refreshing=False;self.closed=False
        self._journal_lock=None
        self.account_id='';self.account_records=[];self.generation=0;self.last_sync='Never';self.links={}
        self.erased=set()
        self.cached.connect(self.show_cached)
        self._shown={};self._rows={};self._full_stamp=None;self._metadata_offset=0
        self._sync_started=0.;self._sync_progress=('account',0,0);self.lang='en'
        self._account_info=None;self._summary=None
        self._reviewed=None
        self._pending_area=''
        self._status_counts=Counter();self._ready_count=0;self._next_expiration=float('inf')
        self.render_timer=QTimer(self);self.render_timer.setSingleShot(True);self.render_timer.setInterval(150);self.render_timer.timeout.connect(self.render)
        layout=QVBoxLayout(self);layout.setContentsMargins(4,4,4,4)
        self.account_label=QLabel('HyP3 Basic · Sign in through Search / Processing.');layout.addWidget(self.account_label)
        hint=QLabel('Processing uses ASF credits. Server jobs continue after closing the app.')
        hint.setWordWrap(True);layout.addWidget(hint)
        self.journal_notice=QLabel()
        self.journal_notice.setWordWrap(True);layout.addWidget(self.journal_notice);self.journal_notice.hide()
        self.review=SubmissionReview(self)
        self.review.confirmed.connect(self.confirm_submission)
        self.review.cancelled.connect(self.cancel_review)
        layout.addWidget(self.review)
        row=QHBoxLayout()
        login=QPushButton('Connect / Sign In');login.clicked.connect(owner.connect_vertex);row.addWidget(login)
        self.refresh_button=QPushButton('Refresh Status');self.refresh_button.clicked.connect(lambda:self.refresh(full=False));row.addWidget(self.refresh_button)
        self.full_refresh_button=QPushButton('Sync All History');self.full_refresh_button.clicked.connect(lambda:self.refresh(full=True));row.addWidget(self.full_refresh_button)
        vertex=QPushButton('View Jobs in Vertex');vertex.clicked.connect(self.open_vertex);row.addWidget(vertex)
        layout.addLayout(row)
        row=QHBoxLayout();self.scope=QComboBox();self.scope.addItems(['All account InSAR jobs','Current project']);row.addWidget(self.scope)
        self.search=QLineEdit();self.search.setPlaceholderText('Filter batch, scene, status or job ID');row.addWidget(self.search,1)
        layout.addLayout(row);self.scope.currentIndexChanged.connect(self.render);self.search.textChanged.connect(lambda *_:self.request_render())
        self.table=QTreeWidget();self.table.setHeaderLabels(HEADERS)
        for view in (self.table,self.table.header()):
            view.setProperty('localeKeep',True);view.setProperty('localeRawContent',True)
        self.table.setRootIsDecorated(False);self.table.setSelectionMode(QTreeWidget.SelectionMode.ExtendedSelection)
        self.table.setUniformRowHeights(True)
        self.table.header().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        for column,width in enumerate((275,95,180,130,155,130,155,210)):self.table.setColumnWidth(column,width)
        layout.addWidget(self.table,1)
        install_history_menu(self.table,self.erasable_jobs,self.erase_jobs,self.restore_jobs,lambda:self.erased)
        row=QHBoxLayout();self.select_button=QPushButton('Select All Shown');self.select_button.clicked.connect(self.table.selectAll);row.addWidget(self.select_button)
        self.link_button=QPushButton('Link Selected to Project');self.link_button.clicked.connect(self.link_selected);row.addWidget(self.link_button)
        self.download_button=QPushButton('Download Completed Interferograms');self.download_button.clicked.connect(self.download);row.addWidget(self.download_button)
        layout.addLayout(row)
        self.status=QLabel('Sign in to sync account jobs, including jobs from Vertex and other PCs.');self.status.setWordWrap(True);layout.addWidget(self.status)
        self.sync_progress=QLabel();layout.addWidget(self.sync_progress);self.sync_progress.hide()
        self.progress_timer=QTimer(self);self.progress_timer.setInterval(250);self.progress_timer.timeout.connect(self.update_progress)
        self.table.itemSelectionChanged.connect(self.buttons)
        self.timer=QTimer(self);self.timer.setInterval(30000);self.timer.timeout.connect(self.auto_refresh);self.timer.start()
        for widget in (self.account_label,self.sync_progress):
            widget.setProperty('localeKeep',True);widget.setProperty('localeRawContent',True)
        self.labels=ResearchLabels(self);self.refresh_research_labels()
        self.buttons()

    def cookie(self):return self.owner._asf_session_cookie

    @property
    def journal_writable(self):
        return self._journal_lock is not None and self._journal_lock.isLocked()

    def release_journal(self):
        if self.journal_writable:
            # Wait for every queued write before another window can read or replace it.
            from .persistence import flush
            flush()
            self._journal_lock.unlock()
        self._journal_lock=None

    def update_journal_notice(self):
        self.journal_notice.setText(
            '이 창의 ASF 작업과 다운로드는 조회 전용입니다. 편집하려면 같은 프로젝트의 다른 창을 닫고 프로젝트를 다시 여세요.'
            if self.lang=='ko' else 'ASF jobs and downloads are read-only in this window. Close the other window for this project, then reopen the project to submit or download.')
        self.journal_notice.setVisible(self.project is not None and not self.journal_writable)

    def refresh_research_labels(self):
        if not hasattr(self,'labels'):return
        language=self.labels.code()
        if self.lang==language:return
        self.lang=language
        self.update_journal_notice()
        self.table.setHeaderLabels({'ko':HEADERS_KO,'ja':HEADERS_JA}.get(language,HEADERS))
        self.render()
        if self._account_info:
            self.show_account(self._account_info)
        elif self.cookie():
            self.account_label.setText(self.labels.text('Verifying ASF account…', 'ASF 계정 확인 중…'))
        else:
            self.account_label.setText(self.labels.text('HyP3 Basic · Sign in through Search / Processing.',
                                                          'HyP3 기본 · 검색 / 처리에서 로그인하세요.'))
        if self._reviewed:
            review=self._reviewed
            self.review.present(language,review['definitions'],review['user'],review['cost'],self.owner.folder.text())
        if self._summary and self.status.text()==self._last_summary_text:self.show_sync_summary(*self._summary)
        if self.refreshing:self.update_progress()

    def show_cached(self,value):
        generation,cookie,user,stored,erased=value
        if self.closed or not self.refreshing or generation!=self.generation or cookie!=self.cookie():return
        self.account_id=user['user_id']
        self.owner.asf_account_verified(cookie,self.account_id)
        if stored is not None:
            self.account_records=stored['jobs'];self.last_sync=stored['updated'];self.erased=erased
            self.render()
        self.show_account(user)

    def show_account(self,user):
        self._account_info={k:user.get(k) for k in ('user_id','remaining_credits')}
        credits=user.get('remaining_credits')
        amount=f'{credits:g}' if isinstance(credits,(int,float)) else '—'
        if self.lang=='ko':info=f'잔여 크레딧 {amount} · 마지막 동기화 {self.last_sync if self.last_sync!="Never" else "기록 없음"}'
        elif self.lang=='ja':info=f'残りクレジット {amount}・最終同期 {self.last_sync if self.last_sync!="Never" else "記録なし"}'
        else:info=f'{amount} credits remaining · Last sync {self.last_sync}'
        self.account_label.setText(f"HyP3 Basic · {user['user_id']} · {info}")

    def show_sync_summary(self,elapsed,warning):
        self._summary=(elapsed,warning);counts=self._status_counts
        order=('PENDING','RUNNING','SUCCEEDED','FAILED')
        if self.lang=='ko':
            parts=[f'{STATE_KO[name]} {counts[name]:,}' for name in order]
            parts.extend((f'다운로드 가능 {self._ready_count:,}',f'동기화 {elapsed:.1f}초'))
        elif self.lang=='ja':
            parts=[f'{STATE_JA[name]} {counts[name]:,}' for name in order]
            parts.extend((f'取得可能 {self._ready_count:,}',f'同期 {elapsed:.1f}秒'))
        else:
            parts=[f'{name.title()} {counts[name]:,}' for name in order]
            parts.extend((f'Ready to download {self._ready_count:,}',f'Synced in {elapsed:.1f}s'))
        self._last_summary_text=' · '.join(parts)+warning
        self.status.setText(self._last_summary_text)

    def update_progress(self):
        stage,pages,received=self._sync_progress
        elapsed=int(time.monotonic()-self._sync_started)
        if self.lang=='ko':
            label=f'{PHASES[stage][0]} · 경과 {elapsed}초'
            if pages:label+=f' · {pages}페이지 · {received:,}건 조회'
        elif self.lang=='ja':
            label=f'{PHASES_JA[stage]}・経過 {elapsed}秒'
            if pages:label+=f'・{pages}ページ・{received:,}件取得'
        else:
            label=f'{PHASES[stage][1]} · {elapsed}s elapsed'
            if pages:label+=f' · {pages} pages · {received:,} jobs'
        if self.sync_progress.text()!=label:self.sync_progress.setText(label)

    def finish_progress(self):
        self.progress_timer.stop();self.sync_progress.hide();self.refreshing=False

    def bind_project(self,project):
        if self.submitting:
            raise RuntimeError('현재 제출한 작업의 응답을 기다린 후 프로젝트를 전환하세요.')
        self.cancel_review();self.pending=None
        self.generation+=1
        self.finish_progress()
        self.account_id='';self.account_records=[];self.last_sync='Never';self._full_stamp=None;self.erased=set()
        self._account_info=None;self._summary=None
        self.release_journal()
        self.project=project;path=project.root/'working/hyp3-jobs.json'
        self._journal_lock=QLockFile(str(path.with_suffix('.lock')))
        # A live writer owns the journal as long as its project remains open.
        self._journal_lock.setStaleLockTime(0)
        self._journal_lock.tryLock(0)
        self.update_journal_notice()
        try:
            data=json.loads(path.read_text(encoding='utf-8')) if path.exists() else dict(api=api.API,runs=[])
            if data.get('api')!=api.API or not isinstance(data.get('runs'),list):raise ValueError('Invalid job journal')
            self.runs=data['runs']
            self.links=data.get('linked_jobs',{})
            for run in self.runs:
                if not isinstance(run.get('name'),str) or not isinstance(run.get('jobs'),list):raise ValueError('Invalid job journal')
                for definition in run['definitions']:api.fingerprint(definition)
                for job in run['jobs']:
                    if not isinstance(job.get('job_id'),str):raise ValueError('Invalid job record')
        except (OSError,ValueError,KeyError,TypeError,AttributeError):self.status.setText('Could not read saved HyP3 jobs. Check working/hyp3-jobs.json before submitting again.');self.runs=[];self.closed=True
        self.render()

    def save(self, *, deferred=False):
        if not self.project or not self.journal_writable:return
        from .persistence import write_json
        write_json(self.project.root/'working/hyp3-jobs.json',cache.public_metadata(dict(api=api.API,runs=self.runs,linked_jobs=self.links)),deferred=deferred)

    def all_jobs(self):return [job for run in self.runs for job in run.get('jobs',[])]

    def visible_jobs(self):
        if not self.account_id:return []
        jobs={j['job_id']:j for j in self.all_jobs() if j.get('user_id')==self.account_id}
        jobs.update({j['job_id']:j for j in self.account_records})
        jobs={k:v for k,v in jobs.items() if k not in self.erased}
        if self.scope.currentIndex()==1:
            linked=set(self.links.get(self.account_id,[]))
            linked.update(j['job_id'] for j in self.all_jobs() if j.get('user_id')==self.account_id)
            jobs={k:v for k,v in jobs.items() if k in linked}
        term=self.search.text().strip().casefold()
        return [j for j in jobs.values() if not term or term in json.dumps(j.get('job_parameters',{})).casefold() or any(term in str(j.get(k,'')).casefold() for k in ('name','status_code','job_id','job_type'))]

    def link_selected(self):
        if not self.account_id or not self.journal_writable:return
        self.links[self.account_id]=sorted(set(self.links.get(self.account_id,[]))|{j['job_id'] for j in self.selected_jobs()})
        if self.persist_or_stop():self.status.setText('Selected account jobs linked to this project. No processing or download started.')

    def session_changed(self):
        self.cancel_review()
        self.generation+=1;self.finish_progress();self._full_stamp=None
        self.account_id='';self.account_records=[];self.erased=set();self.last_sync='Never'
        self._account_info=None;self._summary=None;self.render()
        if self.cookie():
            self.account_label.setText(self.labels.text('Verifying ASF account…', 'ASF 계정 확인 중…'))
        else:self.account_label.setText(self.labels.text('HyP3 · Sign in required', 'HyP3 · 로그인 필요'))
        if self.cookie():self.refresh()

    def persist_or_stop(self):
        if not self.journal_writable:return False
        try:self.save();return True
        except OSError as exc:
            self.closed=True;self.timer.stop();self.lock(False)
            self.status.setText('Job records could not be saved. Submission stopped to prevent duplicates. Check Vertex before resubmitting. '+str(exc))
            return False

    def selected_jobs(self):
        return [self._shown[key] for i in self.table.selectedItems()
                if (key:=i.data(0,Qt.ItemDataRole.UserRole)) in self._shown]

    def erasable_jobs(self):
        if self.submitting or not self.journal_writable:return []
        return [j for j in self.selected_jobs() if j.get('status_code') in ('SUCCEEDED','FAILED')]

    def erase_jobs(self):
        if not self.account_id:return
        selected={j['job_id'] for j in self.erasable_jobs()}
        if not selected:return
        erased=cache.erased_jobs(self.account_id)|selected
        try:cache.save_erased_jobs(self.account_id,erased)
        except OSError:
            self.status.setText('Could not save history changes. Records were kept.');return
        self.erased=erased;self.render()
        self.status.setText(f'{len(selected)} finished records erased from this PC list. ASF jobs and saved files are kept. Right-click to restore.')

    def restore_jobs(self):
        if not self.account_id or not self.journal_writable:return
        try:cache.save_erased_jobs(self.account_id,set())
        except OSError:
            self.status.setText('Could not restore history. Try again.');return
        self.erased=set();self.render();self.status.setText('Erased account records restored to this list.')

    def buttons(self):
        count=sum(api.ready(j) for j in self.selected_jobs())
        self.download_button.setText(f'Download Selected Ready Jobs ({count})')
        self.download_button.setEnabled(self.journal_writable and bool(self.cookie() and self.account_id) and not self.submitting and count>0)
        self.link_button.setEnabled(self.journal_writable and bool(self.account_id) and not self.submitting)
        self.refresh_button.setEnabled(not self.submitting and not self.refreshing and not self.closed)
        self.full_refresh_button.setEnabled(self.refresh_button.isEnabled())

    def lock(self,on):
        self.submitting=on;self.owner.native.setEnabled(not on);self.buttons()

    def request_render(self):
        if not self.closed and not self.render_timer.isActive():self.render_timer.start()

    def render(self):
        if not hasattr(self,'table'):return
        self.render_timer.stop()
        selected={i.data(0,Qt.ItemDataRole.UserRole) for i in self.table.selectedItems()}
        scroll=self.table.verticalScrollBar().value()
        jobs=self.visible_jobs();self._shown={j['job_id']:j for j in jobs}
        rebuild=list(self._shown)!=list(self._rows)
        local={}
        for record in getattr(self.owner,'records',[]):
            if record.get('account_id')==self.account_id and record.get('api')==api.API:
                local.setdefault(record.get('job_id'),set()).add(record['status'])
        self._status_counts=Counter(j.get('status_code','UNKNOWN') for j in jobs)
        self._ready_count=0;self._next_expiration=float('inf')
        self.table.setUpdatesEnabled(False);self.table.blockSignals(True)
        try:
            if rebuild:self.table.clear();self._rows={}
            for job in jobs:
                key=job['job_id'];result=api.availability(job)
                if result['files']:
                    self._ready_count+=1
                    if job.get('expiration_time'):
                        expires=datetime.fromisoformat(job['expiration_time'].replace('Z','+00:00')).timestamp()
                        self._next_expiration=min(self._next_expiration,expires)
                state=job.get('status_code','UNKNOWN')
                result_label=result['state'];transfers=sorted(local.get(key,())) or ['Not downloaded']
                if self.lang in ('ko','ja'):
                    names=STATE_KO if self.lang=='ko' else STATE_JA
                    state=names.get(state,state);result_label=names.get(result_label,result_label)
                    transfers=[names.get(s,s) for s in transfers]
                values=[' / '.join(job.get('job_parameters',{}).get('granules',[])),state,result_label,', '.join(transfers),job.get('job_type',''),job.get('name') or '(unnamed)',job.get('request_time',''),key]
                row=self._rows.get(key)
                if row is None:row=QTreeWidgetItem();row.setData(0,Qt.ItemDataRole.UserRole,key);self._rows[key]=row
                for column,value in enumerate(values):
                    if row.text(column)!=value:row.setText(column,value);row.setToolTip(column,value)
                row.setToolTip(2,'\n'.join(result['rejected']) or result_label)
            if rebuild:
                self.table.addTopLevelItems(list(self._rows.values()))
                # Restore ranges once, after all rows exist. Per-row selection forces Qt layout.
                selection=QItemSelection();model=self.table.model();start=None
                keys=list(self._rows)
                for index in range(len(keys)+1):
                    chosen=index<len(keys) and keys[index] in selected
                    if chosen and start is None:start=index
                    if not chosen and start is not None:
                        selection.select(model.index(start,0),model.index(index-1,7));start=None
                self.table.selectionModel().select(selection,QItemSelectionModel.SelectionFlag.ClearAndSelect|QItemSelectionModel.SelectionFlag.Rows)
        finally:
            self.table.blockSignals(False);self.table.setUpdatesEnabled(True)
        self.table.verticalScrollBar().setValue(scroll)
        self.select_button.setText(f'Select All Shown ({self.table.topLevelItemCount()})');self.buttons()

    def submit_network(self,network,features,options):
        if self.submitting or self.closed:return
        if not self.journal_writable:
            self.owner.tabs.setCurrentWidget(self);self.status.setText(self.journal_notice.text());return
        self.cancel_review()
        self.pending=None
        try:
            definitions=api.prepare_jobs(network,features,options)
            self.pending=definitions
            selection=self.owner.native.stack_result or self.owner.native.search_result or {}
            self._pending_area=(selection.get('filters') or {}).get('area') or ''
            if self.cookie():self.owner.tabs.setCurrentWidget(self)
            else:self.owner.connect_vertex()
            self.try_pending()
        except Exception as exc:
            self.owner.tabs.setCurrentWidget(self)
            self.status.setText(str(exc))

    def try_pending(self):
        if not self.pending or self.submitting or self.closed or not self.journal_writable:return
        if not self.cookie():
            self.status.setText(f'{len(self.pending)} pairs prepared. Sign in through Search / Processing; submission will continue after login.');return
        definitions=self.pending;self.pending=None;cookie=self.cookie();generation=self.generation;self.lock(True)
        area=self._pending_area
        known_account=self.account_id
        reservations=submission_reservations(self.runs)
        self.status.setText(f'Checking HyP3 account, credit cost and {len(definitions)} job definitions…')
        def work():
            account=known_account
            if reservations and not account:
                account=api.account(cookie)['user_id']
            blocked=reservations.get('',set()) | reservations.get(account,set())
            selected=[job for job in definitions if api.fingerprint(job) not in blocked]
            if not selected:return None
            result=api.preflight(cookie,selected)
            if account and result['user']['user_id']!=account:
                raise ValueError('Account changed during validation. Refresh Status and select the pairs again.')
            return dict(result,definitions=selected)
        def done(result):
            if self.closed or generation!=self.generation or cookie!=self.cookie():
                self.lock(False);self.status.setText('Account changed during validation. Nothing submitted. Build pairs again after signing in.');return
            if result is None:
                self.lock(False)
                self.status.setText('These pairs/options are already recorded. Refresh Status to inspect their server jobs. No duplicate request was sent.')
                return
            user=result['user']
            self._reviewed=dict(definitions=result['definitions'],account=user['user_id'],cost=result['cost'],
                                user=user,project=self.project,generation=generation,cookie=cookie,area=area)
            self.lock(False)
            self.owner.tabs.setCurrentWidget(self)
            self.review.present(self.lang,result['definitions'],user,result['cost'],self.owner.folder.text())
            self.status.setText('간섭쌍과 비용을 확인하고 제출 방법을 선택하세요.' if self.lang=='ko'
                                else 'Review the pairs and credit cost, then choose how to submit.')
        def failed(error):self.lock(False);self.status.setText('Nothing submitted: '+error)
        background(work,done,failed)

    def cancel_review(self):
        if self._reviewed is None:return
        self._reviewed=None
        self.review.hide()
        self.review.details.clear()
        self.review.summary.clear()
        self.status.setText('제출을 취소했습니다.' if self.lang=='ko' else 'Submission cancelled.')

    def confirm_submission(self,download_when_ready):
        reviewed=self._reviewed
        if not reviewed or self.closed or self.submitting or not self.journal_writable:return
        self.cancel_review()
        cookie=self.cookie()
        if (reviewed['project'] is not self.project or self.generation!=reviewed['generation']
                or cookie!=reviewed['cookie'] or not cookie
                or self.account_id and reviewed['account']!=self.account_id):
            self.status.setText('계정이나 프로젝트가 변경되었습니다. 간섭쌍을 다시 선택하세요.');return
        definitions=reviewed['definitions']
        run=dict(name='SatelliteStudio-'+uuid.uuid4().hex[:16],created=datetime.now(timezone.utc).isoformat(),
                 definitions=definitions,jobs=[],uncertain=False,attempted_count=0,error='',cost=reviewed['cost'],
                 account=reviewed['account'],search_aoi=reviewed['area'])
        if download_when_ready:
            run['auto_download']=dict(account=reviewed['account'],project_id=self.project.data['id'],
                                      accepted_ids=[],handled_ids=[])
        for job in definitions:job['name']=run['name']
        self.runs.append(run)
        self.lock(True)
        if self.persist_or_stop():self.submit_batch(run,0,cookie)

    def submit_batch(self,run,offset,cookie):
        if not self.journal_writable:return
        if self.closed or cookie!=self.cookie():
            self.lock(False);self.status.setText('Account session changed. Further submission stopped; refresh ASF status before continuing.');return
        chunk=run['definitions'][offset:offset+SUBMISSION_BATCH_SIZE]
        if not chunk:
            self.lock(False);self.status.setText(f"{len(run['jobs'])} InSAR jobs submitted to ASF. Status refreshes every 30 seconds. Download is enabled when result ZIPs are ready.");self.render();return
        # Journal the intent before POST. Never automatically repeat an uncertain POST.
        run['uncertain']=True;run['attempted_count']=offset+len(chunk)
        if not self.persist_or_stop():return
        self.status.setText(f"Submitting pairs {offset+1}–{offset+len(chunk)} of {len(run['definitions'])} to ASF…")
        def done(jobs):
            if self.closed or not self.journal_writable:return
            returned={j['job_id']:j for j in jobs if isinstance(j,dict) and isinstance(j.get('job_id'),str) and j['job_id']}
            # An in-flight GET may already have seen this POST. A duplicate is an ID
            # acknowledged by an earlier POST, not a row already visible in the UI.
            acknowledged=run.get('auto_download',run).setdefault('accepted_ids',[])
            known={j['job_id'] for j in run['jobs']}
            run['jobs'].extend(job for job_id,job in returned.items() if job_id not in known)
            if len(jobs)!=len(chunk) or len(returned)!=len(chunk) or set(acknowledged).intersection(returned):
                run['error']='Unexpected submission response. Refresh Status / check Vertex before another submission.'
                if not self.persist_or_stop():return
                self.lock(False);self.render();self.status.setText(run['error']);return
            acknowledged.extend(returned)
            run['uncertain']=False
            if not self.persist_or_stop():return
            self.render();self.submit_batch(run,offset+len(chunk),cookie)
        def failed(error):
            if self.closed or not self.journal_writable:return
            run['error']=error
            if not self.persist_or_stop():return
            self.lock(False);self.render()
            self.status.setText('Submission stopped; some jobs may have been accepted. Refresh Status / check Vertex. No automatic repeat was sent. '+error)
        background(lambda:api.submit(cookie,chunk),done,failed)

    def auto_refresh(self):
        if not self.cookie() or not self.project:return
        pending_download=self.journal_writable and any(outstanding_ids(run,self.project.data['id'],self.account_id) for run in self.runs)
        if self.isVisible() or pending_download:self.refresh(full=False)

    def queue_completed_submissions(self):
        if not self.project or not self.account_id or not self.cookie() or not self.journal_writable:return
        waiting=[(run, ids) for run in self.runs
                 if (ids:=outstanding_ids(run,self.project.data['id'],self.account_id))]
        if not waiting:return
        verified={job['job_id']:job for job in self.account_records if job.get('user_id')==self.account_id}
        recorded={record.get('result_id') for record in self.owner.records}
        changed=False
        for run,ids in waiting:
            policy=run['auto_download']
            if policy.pop('queue_failed',False):
                # Reconcile a legacy failed queue attempt against actual transfer records.
                policy['handled_ids']=[]
                changed=True
            tasks,handled=ready_for_run(run,ids,verified,recorded)
            if not handled:continue
            # The transfer queue writes its durable file identities before this journal.
            # On restart even Failed/Cancelled/Missing records need an explicit retry.
            if tasks:
                if self.owner.queue_catalog(tasks):
                    recorded.update(task['result_id'] for task in tasks)
                else:
                    handled.difference_update(task['job_id'] for task in tasks)
            if handled:
                policy['handled_ids']=sorted(set(policy.get('handled_ids',[]))|handled)
                changed=True
        if changed:self.persist_or_stop()

    def refresh(self,full=False):
        if self.submitting or self.refreshing or self.closed:return
        if not self.cookie():
            self.owner.restore_asf_session()
            return
        cookie=self.cookie();generation=self.generation
        can_write_cache=self.journal_writable
        self.refreshing=True;self._sync_started=time.monotonic()
        self._sync_progress=('account',0,0);self.update_progress()
        self.sync_progress.show();self.progress_timer.start();self.buttons()
        known=list(self.account_records);account=self.account_id
        project_id=getattr(self.project,'data',{}).get('id')
        watched={job['job_id'] for job in self.selected_jobs()}
        for run in self.runs:
            watched.update(outstanding_ids(run,project_id,account))
        checkpoint=self.last_sync;last_full=self._full_stamp
        metadata_offset=self._metadata_offset
        started_at=datetime.now(timezone.utc)
        stamp=started_at.isoformat(timespec='seconds')

        def valid():
            return not self.closed and generation==self.generation and cookie==self.cookie()
        def progress(stage,pages=0,count=0):
            if valid():self._sync_progress=(stage,pages,count)
        def work():
            next_metadata_offset=0
            try:user=api.account(cookie)
            except api.Unauthorized:return {'unauthorized':True}
            user_id=user['user_id'];stored=None;erased=None
            baseline=known;since=checkpoint;full_stamp=last_full
            if user_id!=account or not known:
                stored=cache.load(user_id)
                baseline=[job for job in stored['jobs'] if job.get('user_id')==user_id]
                stored={**stored,'jobs':baseline}
                since=stored['updated'];full_stamp=stored.get('full_sync')
                erased=cache.erased_jobs(user_id)
            self.cached.emit((generation,cookie,user,stored,erased))
            try:
                try:
                    last_scan=datetime.fromisoformat(full_stamp)
                    last_update=datetime.fromisoformat(since)
                    age=(started_at-last_scan).total_seconds()
                    scan=bool(full) or not 0<=age<600
                except (ValueError,TypeError):
                    scan=True
                if scan:
                    progress('history')
                    jobs=api.account_jobs(cookie,progress=lambda p,n:progress('history',p,n))
                    full_stamp=stamp
                else:
                    # Use the start of the previous request, with overlap for
                    # slightly delayed catalog visibility. Older running jobs
                    # still require their latest status regardless of their date.
                    progress('new')
                    recent=api.account_jobs(cookie,start=(last_update-timedelta(minutes=5)).isoformat(),
                                            progress=lambda p,n:progress('new',p,n))
                    received={job['job_id'] for job in recent}
                    active=[job for job in baseline if job.get('status_code') in ('PENDING','RUNNING')
                            and job['job_id'] not in received]
                    # A completed job may publish its ZIP later. Only poll watched jobs here;
                    # the full reconciliation still covers the entire history every ten minutes.
                    late=[job for job in baseline if job['job_id'] in watched and job['job_id'] not in received
                          and job.get('status_code')=='SUCCEEDED' and api.availability(job)['state']=='No result']
                    if late:
                        start=metadata_offset % len(late)
                        active.extend((late[start:]+late[:start])[:32])
                        next_metadata_offset=(start+32) % len(late)
                    changed=[]
                    if active:
                        progress('active',0,len(active))
                        changed=api.active_job_updates(cookie,active)
                    merged={j['job_id']:j for j in baseline}
                    merged.update({j['job_id']:j for j in recent+changed})
                    jobs=list(merged.values())
                jobs=[job for job in jobs if job.get('user_id')==user_id]
                changed=jobs!=baseline
                warning=''
                if valid() and can_write_cache and (changed or scan):
                    try:cache.save(user_id,jobs,stamp,full_sync=full_stamp)
                    except OSError:warning=' Local account cache could not be saved.'
                return dict(user=user,jobs=jobs,changed=changed,stamp=stamp,full_stamp=full_stamp,warning=warning,
                            metadata_offset=next_metadata_offset)
            except Exception as exc:return dict(user=user,error=str(exc))
        def done(result):
            if not valid():return
            self.finish_progress()
            if result.get('unauthorized'):
                self.owner.asf_session_rejected(cookie)
                return
            user=result['user'];current=user['user_id']
            if self.account_id!=current:
                self.account_records=[];self.last_sync='Never';self.erased=set();self._full_stamp=None
                self.account_id=current;self.render()
            self.owner.asf_account_verified(cookie,current)
            if 'error' in result:
                self.show_account(user);self.timer.setInterval(min(300000,self.timer.interval()*2));self.buttons()
                self.status.setText('Account verified; job sync failed. '+result['error'])
                return
            self.account_records=result['jobs'];self.last_sync=result['stamp'];self._full_stamp=result['full_stamp']
            self._metadata_offset=result['metadata_offset']
            self.show_account(user)
            journal_changed=False
            for run in self.runs:
                by_id={j['job_id']:j for j in run.get('jobs',[])}
                by_id.update({j['job_id']:j for j in self.account_records if j.get('name')==run['name'] or j['job_id'] in by_id})
                values=list(by_id.values())
                if values!=run.get('jobs',[]):run['jobs']=values;journal_changed=True
            if journal_changed:self.save(deferred=True)
            self.timer.setInterval(30000)
            if result['changed'] or journal_changed or time.time()>=self._next_expiration:self.render()
            else:self.buttons()
            self.show_sync_summary(time.monotonic()-self._sync_started,result.get('warning',''))
            self.queue_completed_submissions()
        def failed(error):
            if not valid():return
            self.finish_progress();self.timer.setInterval(min(300000,self.timer.interval()*2));self.buttons()
            self.status.setText('Account sync failed; previous results retained. '+error)
        background(work,done,failed)

    def download(self):
        account = self.account_id
        if self.closed or not account or not self.cookie() or not self.journal_writable:
            return
        selected = self.selected_jobs()
        tasks = api.result_tasks(selected, account)
        if tasks:
            saved_areas={job['job_id']:run['search_aoi'] for run in self.runs
                         if run.get('account')==account and run.get('search_aoi')
                         for job in run['jobs']}
            for task in tasks:
                if task['job_id'] in saved_areas:task['search_aoi']=saved_areas[task['job_id']]
        if not tasks:
            self.status.setText('No selected results are currently downloadable.')
            return
        # Queue known file identities now. The transfer worker verifies the account
        # and fetches the current signed link for each file immediately before use.
        if self.owner.queue_catalog(tasks):
            self.links[account] = sorted(set(self.links.get(account, [])) | {task['job_id'] for task in tasks})
            self.save(deferred=True)
            self.owner.tabs.setCurrentWidget(self.owner.downloads_page)
            self.request_render()

    def open_vertex(self):
        self.owner.mode.setCurrentText('On Demand Jobs');self.owner.open_preset()

    def shutdown(self):
        self.generation+=1;self.closed=True;self.timer.stop();self.render_timer.stop()
        self.finish_progress();self.pending=None;self.cancel_review()
        self.release_journal()
