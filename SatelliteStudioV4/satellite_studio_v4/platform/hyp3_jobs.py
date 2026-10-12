"""Persistent HyP3 submissions and server job status, separate from file transfers."""
import json
import uuid
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime,timezone
from PySide6.QtCore import Qt,QTimer,QItemSelection,QItemSelectionModel,Signal
from PySide6.QtWidgets import QWidget,QVBoxLayout,QHBoxLayout,QLabel,QPushButton,QTreeWidget,QTreeWidgetItem,QHeaderView,QComboBox,QLineEdit
from satellite_studio_v4.core.jobs import background
from . import hyp3_api as api
from . import hyp3_cache as cache
from .history_menu import install_history_menu

class HyP3Jobs(QWidget):
    cached=Signal(object)
    def __init__(self,owner):
        super().__init__(owner);self.owner=owner;self.project=None;self.runs=[];self.pending=None
        self.submitting=False;self.refreshing=False;self.closed=False
        self.account_id='';self.account_records=[];self.generation=0;self.last_sync='Never';self.links={};self.download_refresh=False
        self.erased=set()
        self.cached.connect(self.show_cached)
        self._shown={};self._rows={};self._full_sync_at=0
        self.render_timer=QTimer(self);self.render_timer.setSingleShot(True);self.render_timer.setInterval(150);self.render_timer.timeout.connect(self.render)
        layout=QVBoxLayout(self);layout.setContentsMargins(4,4,4,4)
        self.account_label=QLabel('HyP3 Basic · Sign in through Search / Processing.');layout.addWidget(self.account_label)
        hint=QLabel('Processing uses ASF credits. Server jobs continue after closing the app.')
        hint.setWordWrap(True);layout.addWidget(hint)
        row=QHBoxLayout()
        login=QPushButton('Connect / Sign In');login.clicked.connect(owner.connect_vertex);row.addWidget(login)
        self.refresh_button=QPushButton('Refresh Status');self.refresh_button.clicked.connect(lambda:self.refresh(full=False));row.addWidget(self.refresh_button)
        self.full_refresh_button=QPushButton('Sync All History');self.full_refresh_button.clicked.connect(lambda:self.refresh());row.addWidget(self.full_refresh_button)
        vertex=QPushButton('View Jobs in Vertex');vertex.clicked.connect(self.open_vertex);row.addWidget(vertex)
        layout.addLayout(row)
        row=QHBoxLayout();self.scope=QComboBox();self.scope.addItems(['All account InSAR jobs','Current project']);row.addWidget(self.scope)
        self.search=QLineEdit();self.search.setPlaceholderText('Filter batch, scene, status or job ID');row.addWidget(self.search,1)
        layout.addLayout(row);self.scope.currentIndexChanged.connect(self.render);self.search.textChanged.connect(lambda *_:self.request_render())
        self.table=QTreeWidget();self.table.setHeaderLabels(['Inputs','ASF status','Result availability','This PC / project','Job type','Batch','Created UTC','Job ID'])
        self.table.setRootIsDecorated(False);self.table.setSelectionMode(QTreeWidget.SelectionMode.ExtendedSelection)
        self.table.setUniformRowHeights(True)
        self.table.header().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        for column,width in enumerate((275,95,180,130,155,130,155,210)):self.table.setColumnWidth(column,width)
        layout.addWidget(self.table,1)
        install_history_menu(self.table,self.erasable_jobs,self.erase_jobs,self.restore_jobs,lambda:self.erased)
        row=QHBoxLayout();self.select_button=QPushButton('Select All Shown');self.select_button.clicked.connect(self.table.selectAll);row.addWidget(self.select_button)
        link=QPushButton('Link Selected to Project');link.clicked.connect(self.link_selected);row.addWidget(link)
        self.download_button=QPushButton('Download Completed Interferograms');self.download_button.clicked.connect(self.download);row.addWidget(self.download_button)
        layout.addLayout(row)
        self.status=QLabel('Sign in to sync account jobs, including jobs from Vertex and other PCs.');self.status.setWordWrap(True);layout.addWidget(self.status)
        self.table.itemSelectionChanged.connect(self.buttons)
        self.timer=QTimer(self);self.timer.setInterval(30000);self.timer.timeout.connect(self.auto_refresh);self.timer.start()
        self.buttons()

    def cookie(self):return self.owner._asf_session_cookie

    def show_cached(self,value):
        generation,cookie,account,stored,erased=value
        if self.closed or generation!=self.generation or cookie!=self.cookie():return
        if self.account_records:return
        self.account_id=account;self.account_records=stored['jobs'];self.last_sync=stored['updated'];self.erased=erased
        self.account_label.setText(f'ASF account: {account} · Saved history · Updating from ASF…')
        self.render()

    def bind_project(self,project):
        self.generation+=1
        self.refreshing=False;self.download_refresh=False
        self.project=project;path=project.root/'working/hyp3-jobs.json'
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
        if not self.project:return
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
        if not self.account_id:return
        self.links[self.account_id]=sorted(set(self.links.get(self.account_id,[]))|{j['job_id'] for j in self.selected_jobs()})
        if self.persist_or_stop():self.status.setText('Selected account jobs linked to this project. No processing or download started.')

    def session_changed(self):
        self.generation+=1;self.refreshing=False;self.download_refresh=False
        self.account_id='';self.account_records=[];self.erased=set();self.last_sync='Never';self.render()
        self.account_label.setText('Verifying ASF account…' if self.cookie() else 'HyP3 · Sign in required')
        if self.cookie():self.refresh()

    def persist_or_stop(self):
        try:self.save();return True
        except OSError as exc:
            self.closed=True;self.timer.stop();self.lock(False)
            self.status.setText('Job records could not be saved. Submission stopped to prevent duplicates. Check Vertex before resubmitting. '+str(exc))
            return False

    def selected_jobs(self):
        return [self._shown[key] for i in self.table.selectedItems()
                if (key:=i.data(0,Qt.ItemDataRole.UserRole)) in self._shown]

    def erasable_jobs(self):
        if self.submitting or self.download_refresh:return []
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
        if not self.account_id:return
        try:cache.save_erased_jobs(self.account_id,set())
        except OSError:
            self.status.setText('Could not restore history. Try again.');return
        self.erased=set();self.render();self.status.setText('Erased account records restored to this list.')

    def buttons(self):
        count=sum(api.ready(j) for j in self.selected_jobs())
        self.download_button.setText(f'Download Selected Ready Jobs ({count})')
        self.download_button.setEnabled(bool(self.cookie()) and not self.submitting and not self.refreshing and not self.download_refresh and count>0)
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
        self.table.setUpdatesEnabled(False);self.table.blockSignals(True)
        try:
            if rebuild:self.table.clear();self._rows={}
            for job in jobs:
                key=job['job_id'];result=api.availability(job)
                values=[' / '.join(job.get('job_parameters',{}).get('granules',[])),job.get('status_code','UNKNOWN'),result['state'],', '.join(sorted(local.get(key,()))) or 'Not downloaded',job.get('job_type',''),job.get('name') or '(unnamed)',job.get('request_time',''),key]
                row=self._rows.get(key)
                if row is None:row=QTreeWidgetItem();row.setData(0,Qt.ItemDataRole.UserRole,key);self._rows[key]=row
                for column,value in enumerate(values):
                    if row.text(column)!=value:row.setText(column,value);row.setToolTip(column,value)
                row.setToolTip(2,'\n'.join(result['rejected']) or result['state'])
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
        try:
            definitions=api.prepare_jobs(network,features,options)
            existing={api.fingerprint(j) for run in self.runs for j in run.get('definitions',[])}
            definitions=[j for j in definitions if api.fingerprint(j) not in existing]
            if not definitions:
                self.status.setText('These pairs/options are already recorded. Refresh Status to inspect their server jobs. No duplicate request was sent.')
                self.owner.tabs.setCurrentWidget(self);return
            self.pending=definitions
            current=self.owner.tabs.currentIndex();self.owner.connect_vertex();self.owner.tabs.setCurrentIndex(current)
            self.owner.tabs.setCurrentWidget(self)
            self.try_pending()
        except Exception as exc:self.status.setText(str(exc))

    def try_pending(self):
        if not self.pending or self.submitting or self.closed:return
        if not self.cookie():
            self.status.setText(f'{len(self.pending)} pairs prepared. Sign in through Search / Processing; submission will continue after login.');return
        definitions=self.pending;self.pending=None;cookie=self.cookie();generation=self.generation;self.lock(True)
        self.status.setText(f'Checking HyP3 account, credit cost and {len(definitions)} job definitions…')
        def done(result):
            if self.closed or generation!=self.generation or cookie!=self.cookie():
                self.lock(False);self.status.setText('Account changed during validation. Nothing submitted. Build pairs again after signing in.');return
            user=result['user'];self.account_label.setText(f"HyP3 Basic · {user['user_id']} · {user['remaining_credits']:g} credits available · this submission: {result['cost']:g}")
            run=dict(name='SatelliteStudio-'+uuid.uuid4().hex[:16],created=datetime.now(timezone.utc).isoformat(),
                     definitions=definitions,jobs=[],uncertain=False,error='',cost=result['cost'])
            for job in definitions:job['name']=run['name']
            self.runs.append(run)
            if self.persist_or_stop():self.submit_batch(run,0,cookie)
        def failed(error):self.lock(False);self.status.setText('Nothing submitted: '+error)
        background(lambda:api.preflight(cookie,definitions),done,failed)

    def submit_batch(self,run,offset,cookie):
        if self.closed or cookie!=self.cookie():
            self.lock(False);self.status.setText('Account session changed. Further submission stopped; refresh ASF status before continuing.');return
        chunk=run['definitions'][offset:offset+200]
        if not chunk:
            self.lock(False);self.status.setText(f"{len(run['jobs'])} InSAR jobs submitted to ASF. Status refreshes every 30 seconds. Download is enabled when result ZIPs are ready.");self.render();return
        # Journal the intent before POST. Never automatically repeat an uncertain POST.
        run['uncertain']=True;run['attempted_offset']=offset
        if not self.persist_or_stop():return
        self.status.setText(f"Submitting pairs {offset+1}–{offset+len(chunk)} of {len(run['definitions'])} to ASF…")
        def done(jobs):
            valid=list({j['job_id']:j for j in jobs if isinstance(j,dict) and isinstance(j.get('job_id'),str) and j['job_id']}.values())
            old={j['job_id'] for j in run['jobs']};run['jobs'].extend(j for j in valid if j['job_id'] not in old)
            if len(valid)!=len(chunk) or any(j['job_id'] in old for j in valid):
                run['error']='Unexpected submission response. Refresh Status / check Vertex before another submission.'
                if not self.persist_or_stop():return
                self.lock(False);self.render();self.status.setText(run['error']);return
            run['uncertain']=False
            if not self.persist_or_stop():return
            self.render();self.submit_batch(run,offset+len(chunk),cookie)
        def failed(error):
            run['error']=error
            if not self.persist_or_stop():return
            self.lock(False);self.render()
            self.status.setText('Submission stopped; some jobs may have been accepted. Refresh Status / check Vertex. No automatic repeat was sent. '+error)
        background(lambda:api.submit(cookie,chunk),done,failed)

    def auto_refresh(self):
        if self.cookie() and self.isVisible():self.refresh(full=False)

    def refresh(self,full=True):
        if self.submitting or self.refreshing or self.closed:return
        if not self.cookie():
            if hasattr(self.owner,'restore_asf_session'):self.owner.restore_asf_session()
            else:self.status.setText('Sign in through Search / Processing. Account jobs will sync after login.')
            return
        cookie=self.cookie();generation=self.generation;self.refreshing=True;self.buttons()
        # A manual refresh discovers external/new jobs; automatic polls update active jobs.
        full=bool(full) or not self.account_id or time.monotonic()-self._full_sync_at>600
        known=list(self.account_records);account=self.account_id
        self.status.setText('Syncing all account history…' if full else 'Updating active InSAR jobs…')
        def valid():return not self.closed and generation==self.generation and cookie==self.cookie()
        def work():
            user=api.account(cookie)
            if not known:self.cached.emit((generation,cookie,user['user_id'],cache.load(user['user_id']),cache.erased_jobs(user['user_id'])))
            try:
                if full or user['user_id']!=account:jobs=api.account_jobs(cookie)
                else:
                    active=[j for j in known if j.get('status_code') not in ('SUCCEEDED','FAILED')]
                    changed=api.active_job_updates(cookie,active)
                    by_id={j['job_id']:j for j in known};by_id.update({j['job_id']:j for j in changed});jobs=list(by_id.values())
                stamp=datetime.now(timezone.utc).isoformat(timespec='seconds')
                warning=''
                try:cache.save(user['user_id'],jobs,stamp)
                except OSError:warning=' Local account cache could not be saved.'
                return dict(user=user,jobs=jobs,stamp=stamp,warning=warning)
            except Exception as exc:return dict(user=user,error=str(exc))
        def done(result):
            if not valid():return
            self.refreshing=False;user=result['user'];self.account_id=user['user_id']
            self.erased=cache.erased_jobs(self.account_id)
            if hasattr(self.owner,'connection'):self.owner.connection.setText('ASF account · Connected')
            if 'error' in result:
                if not self.account_records:
                    stored=cache.load(self.account_id);self.account_records=stored['jobs'];self.last_sync=stored['updated']
                self.account_label.setText(f'ASF account: {self.account_id} · Cached history · Last successful sync: {self.last_sync}')
                self.timer.setInterval(min(300000,self.timer.interval()*2));self.render()
                self.status.setText('Account verified; job sync failed. Previous results retained: '+result['error']);return
            self.account_records=[j for j in result['jobs'] if j.get('user_id',self.account_id)==self.account_id]
            self.last_sync=result['stamp']
            if full:self._full_sync_at=time.monotonic()
            self.account_label.setText(f"ASF account: {self.account_id} · All available InSAR history · Last sync: {self.last_sync}")
            # Preserve local submission intent and uncertainty. Remote jobs are never new submissions.
            for run in self.runs:
                by_id={j['job_id']:j for j in run.get('jobs',[])}
                by_id.update({j['job_id']:j for j in self.account_records if j.get('name')==run['name'] or j['job_id'] in by_id})
                run['jobs']=list(by_id.values())
            self.save(deferred=True)
            self.timer.setInterval(30000);self.render()
            jobs=self.visible_jobs();count=sum(api.ready(j) for j in jobs)
            warning=' A prior submission was interrupted; inspect Vertex before repeating.' if any(r.get('uncertain') for r in self.runs) else ''
            self.status.setText(f'{count} / {len(jobs)} shown jobs have available ZIPs. Refresh Status updates active jobs; Sync All History finds jobs from Vertex and other PCs.'+warning+result.get('warning',''))
        def failed(error):
            if not valid():return
            self.refreshing=False;self.timer.setInterval(min(300000,self.timer.interval()*2));self.buttons()
            self.status.setText('Account sync failed; previous results retained. '+error)
        background(work,done,failed)

    def download(self):
        jobs=[j for j in self.selected_jobs() if api.ready(j)]
        if not jobs or not self.account_id or self.download_refresh:return
        cookie=self.cookie();generation=self.generation;account=self.account_id
        self.download_refresh=True;self.buttons();self.status.setText('Refreshing selected result links before download…')
        def work():
            if api.account(cookie)['user_id']!=account:raise ValueError('ASF account changed. Refresh Status first.')
            with ThreadPoolExecutor(max_workers=4) as pool:
                return list(pool.map(lambda j:api.get_job(cookie,j['job_id']),jobs))
        def done(values):
            if self.closed or generation!=self.generation or cookie!=self.cookie():return
            self.download_refresh=False
            updated={j['job_id']:j for j in self.account_records};updated.update({j['job_id']:j for j in values});self.account_records=list(updated.values());self.render()
            tasks=api.result_tasks(values,account)
            rejected=[f"{j['job_id']}: {r}" for j in values for r in api.availability(j)['rejected']]
            unavailable=[j['job_id']+': '+api.availability(j)['state'] for j in values if not api.ready(j)]
            if tasks and self.owner.queue_catalog(tasks):
                self.links[account]=sorted(set(self.links.get(account,[]))|{t['job_id'] for t in tasks});self.persist_or_stop()
                self.owner.tabs.setCurrentIndex(1)
            if rejected or unavailable:self.status.setText(f'{len(tasks)} valid ZIPs queued. Skipped: '+'; '.join(rejected+unavailable))
            elif not tasks:self.status.setText('No selected results are currently downloadable. No processing request was sent.')
            self.buttons()
        def failed(error):
            if self.closed or generation!=self.generation:return
            self.download_refresh=False;self.buttons();self.status.setText('Result link refresh failed: '+error)
        background(work,done,failed)

    def open_vertex(self):
        self.owner.mode.setCurrentText('On Demand Jobs');self.owner.open_preset()

    def shutdown(self):self.generation+=1;self.closed=True;self.timer.stop();self.render_timer.stop();self.pending=None
