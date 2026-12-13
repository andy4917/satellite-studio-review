"""Native catalog download queue using the existing authenticated Qt profile."""
import uuid
from pathlib import Path
from datetime import datetime,timezone
from PySide6.QtCore import QTimer,QUrl
from PySide6.QtWebEngineCore import QWebEnginePage
from . import asf_provider
from .hyp3_api import safe_result_url, Unauthorized
from . import hyp3_transfer
from satellite_studio_v4.core.jobs import background
from .research_files import verify_file, extracted_source

WAITING_FOR_ACCOUNT='Waiting for ASF sign-in'

def validate_task(task):
    return safe_result_url(task['catalog_url']) if task.get('source')=='hyp3' else asf_provider.safe_download_url(task['catalog_url'])

class CatalogDownloads:
    read_only_message='다른 창에서 같은 프로젝트의 자료를 관리하고 있습니다. 그 창에서 다운로드하거나 닫은 뒤 이 프로젝트를 다시 여세요.'

    def queue_catalog(self,tasks):
        if not self.project:return
        if getattr(self,'download_read_only',False):
            self.native.status.setText(self.read_only_message)
            self.hyp3.status.setText(self.read_only_message)
            return False
        try:
            folder=Path(self.folder.text())
            if not folder.is_absolute():raise ValueError('Choose an absolute download folder first.')
            folder.mkdir(parents=True,exist_ok=True)
            for task in tasks:validate_task(task)
            if any(t.get('source')!='hyp3' for t in tasks):
                current=self.tabs.currentIndex();self.connect_vertex();self.tabs.setCurrentIndex(current)
                if not getattr(self,'native_page',None):self.native_page=QWebEnginePage(self.profile,self)
            existing={r.get('catalog_url'):r for r in self.records if r.get('native') and r.get('source') != 'hyp3' and r['status'] not in ('Failed','Cancelled','Interrupted','Missing','Interrupted — retry required')}
            hyp3_records = {r['result_id']: r for r in self.records if r.get('result_id')}
            count=0
            saved_area=getattr(self.project,'data',{}).get('research',{}).get('search_aoi')
            # Prepare changes before publishing rows or starting asynchronous verification.
            new_records=[]
            changes={}
            rechecks={}
            forget_requests=set()
            def stage(record):
                ident=record['id']
                if ident not in changes:
                    changes[ident]=(record,dict(record),dict(record))
                return changes[ident][2]
            for task in tasks:
                if saved_area and 'search_aoi' not in task and task.get('source')!='hyp3':
                    task=dict(task,search_aoi=saved_area)
                if task.get('source')=='hyp3':
                    old=hyp3_records.get(task['result_id'])
                    if old:
                        old=stage(old)
                        old.pop('erased',None)
                        if old['status'] in ('Complete','Extracted'):
                            # Actual bytes, not an old PC's journal flag, determine completeness.
                            rechecks[old['id']]=task;continue
                        if old['status'] in ('Queued','Requesting','Downloading','Paused','Queue paused','Verifying',WAITING_FOR_ACCOUNT):continue
                        old.update(task,destination=str(folder),status='Queued',received=0,error='');count+=1;continue
                if task.get('source') != 'hyp3' and task['catalog_url'] in existing:
                    old=stage(existing[task['catalog_url']]);old.pop('erased',None)
                    if task.get('source')!='hyp3' and old['status'] in ('Complete','Extracted') and old['id'] not in self.verifying:
                        # A journal entry must not prevent replacing a missing local product.
                        path=Path(old['path']);expected=old.get('size',old.get('provider_size',old.get('total',-1)))
                        try:available=path.is_file() and (expected is None or expected<0 or path.stat().st_size==expected)
                        except OSError:available=False
                        if not available:
                            if not path.exists() and extracted_source(old):continue
                            old['previous_attempts']=[*old.get('previous_attempts',[]),old['path']]
                            forget_requests.add(old['id'])
                            old.update(task,destination=str(folder),status='Queued',received=0,total=-1,error='')
                            old.pop('extracted',None);count+=1
                    continue
                record={**task,'id':uuid.uuid4().hex,'native':True,'status':'Queued','received':0,'total':-1,
                    'path':str(folder/task['name']),'destination':str(folder),'started':datetime.now(timezone.utc).isoformat()}
                new_records.append(record);count+=1
                if task.get('source')=='hyp3':
                    hyp3_records[task['result_id']]=record
                else:
                    existing[task['catalog_url']]=record
            edits=[]
            for record,original,proposed in changes.values():
                for key in original.keys()|proposed.keys():
                    if key in original and key in proposed and original[key]==proposed[key]:continue
                    edits.append((record,key,key in original,original.get(key)))
                    if key in proposed:record[key]=proposed[key]
                    else:record.pop(key,None)
            self.records.extend(new_records)
            try:
                self.save()
            except Exception:
                if new_records:del self.records[-len(new_records):]
                for record,key,existed,value in edits:
                    if existed:record[key]=value
                    else:record.pop(key,None)
                raise
            for record in new_records:self.add_row(record)
            for ident in forget_requests:self.requests.pop(ident,None)
            for ident,task in rechecks.items():self.recheck_hyp3(changes[ident][0],task)
            self.refresh_rows();self.pump_catalog()
            message=f'{count} files queued for download. Open Downloads for live progress, Pause / Resume and Refresh.'
            self.native.status.setText(message)
            if any(t.get('source')=='hyp3' for t in tasks):
                self.hyp3.status.setText(message)
            elif count:
                self.tabs.setCurrentWidget(self.downloads_page)
            return True
        except Exception as exc:
            message='Download could not start: '+str(exc)
            self.native.status.setText(message)
            if any(t.get('source')=='hyp3' for t in tasks):self.hyp3.status.setText(message)
            return False

    def wait_for_asf_session(self):
        for control in self.transfer_controls.values():
            if not control.cancelled:
                control.session_changed=True
                control.cancelled=True
        changed=False
        for record in self.records:
            if record.get('source')=='hyp3' and record['status']=='Queued':
                record['status']=WAITING_FOR_ACCOUNT
                changed=True
        if changed:self.save(deferred=True);self.refresh_rows()

    def pump_catalog(self):
        if self.closed or getattr(self,'download_read_only',False) or getattr(self,'native_record',None):return
        record=None
        waiting=False
        for candidate in self.records:
            if not candidate.get('native') or candidate['status'] not in ('Queued',WAITING_FOR_ACCOUNT):continue
            if candidate.get('source')=='hyp3' and (not self._asf_session_cookie or not self.hyp3.account_id
                    or candidate.get('account_id')!=self.hyp3.account_id):
                if candidate['status']!=WAITING_FOR_ACCOUNT:
                    candidate['status']=WAITING_FOR_ACCOUNT;waiting=True
                continue
            record=candidate
            break
        if waiting:self.save(deferred=True);self.refresh_rows()
        if not record:return
        if record.get('source')=='hyp3':
            self.native_record=record;record['status']='Requesting'
            control=hyp3_transfer.Control();self.transfer_controls[record['id']]=control
            cookie=self._asf_session_cookie
            def transfer():
                try:return hyp3_transfer.transfer(record,cookie,control)
                except Unauthorized:return None
            def done(result):
                if result is None:
                    self.asf_session_rejected(cookie)
                    failed('ASF session expired.');return
                if control.cancelled:
                    failed('Download cancelled.');return
                record.update(result,status='Complete',error='')
                finish()
            def failed(error):
                status=WAITING_FOR_ACCOUNT if control.session_changed else ('Cancelled' if control.cancelled else 'Failed')
                record.update(status=status,error='' if control.session_changed else error)
                finish()
            def finish():
                self.transfer_controls.pop(record['id'],None)
                self.complete_catalog(record);self.save(deferred=True);self.refresh_rows();self.hyp3.request_render()
            background(transfer,done,failed)
            self.save();self.refresh_rows();return
        if not getattr(self,'native_page',None):
            current=self.tabs.currentIndex();self.connect_vertex();self.tabs.setCurrentIndex(current)
            self.native_page=QWebEnginePage(self.profile,self)
        self.native_record=record;record['status']='Requesting';self.save();self.refresh_rows()
        self.native_page.download(QUrl(record['catalog_url']),'__ss_'+record['id']+'_'+record['name'])
        def timeout():
            if getattr(self,'native_record',None) is record and record['status']=='Requesting':
                record['status']='Failed';record['error']='Download request timed out. Sign in via Search / Processing, then Retry.'
                self.complete_catalog(record);self.save();self.refresh_rows()
        from .qt_tasks import defer
        defer(self,45000,timeout)

    def complete_catalog(self,record):
        if getattr(self,'native_record',None) is record:
            from .qt_tasks import defer
            self.native_record=None;defer(self,0,self.pump_catalog)

    def retry_catalog(self,record):
        if record.get('source')!='hyp3':validate_task(record)
        if record.get('path'):record.setdefault('previous_attempts',[]).append(record['path'])
        self.requests.pop(record['id'],None);record.update(status='Queued',received=0,total=-1,error='')
        self.save();self.pump_catalog()

    def recheck_hyp3(self,record,task=None):
        if record['id'] in self.verifying:return
        self.verifying.add(record['id']);old_status=record['status'];record['status']='Verifying'
        snapshot=dict(record,status=old_status)
        def work():
            if not Path(snapshot['path']).exists() and extracted_source(snapshot):return None
            return verify_file(snapshot['path'],snapshot.get('provider_size',-1),file_kind='zip')
        def done(result):
            self.verifying.discard(record['id'])
            if result is not None and record.get('sha256') and record['sha256']!=result['sha256']:failed('File checksum changed. Select Retry to download again.');return
            record.update(result or {},status='Extracted' if result is None else old_status,error='')
            self.save(deferred=True);self.refresh_rows();self.hyp3.request_render()
        def failed(error):
            self.verifying.discard(record['id']);record.update(status='Missing' if not Path(record['path']).is_file() else 'Failed',error=error)
            if task:record.update(task)
            self.save(deferred=True);self.refresh_rows();self.hyp3.request_render()
        background(work,done,failed)

    def refresh_downloads(self, *, deep=True):
        if getattr(self,'local_refreshing',False):return
        candidates=[(r,dict(r)) for r in self.records if r['id'] not in self.verifying
                    and (r['status'] in ('Complete','Extracted') or (r['status']=='Missing' and r.get('extracted')))]
        if not candidates:return
        self.local_refreshing=True;self.refresh_button.setEnabled(False)
        self.refresh_button.setText('Verifying files…' if deep else 'Checking saved files…')
        self.verifying.update(r['id'] for r,_ in candidates)
        def work():
            updates=[]
            for _,r in candidates:
                try:
                    path=Path(r['path']);stat=path.stat()
                    if r.get('size') is not None and stat.st_size!=r['size']:raise ValueError('File size changed. Retry the download.')
                    result={}
                    if not path.is_file():raise ValueError('Saved product is not a regular file. Retry the download.')
                    if deep or r['status']=='Missing':
                        expected=r.get('provider_size',r.get('size',r.get('total',-1)))
                        result=verify_file(path,-1 if expected is None else expected,r.get('md5'),
                            'zip' if r.get('source')=='hyp3' else r.get('file_kind'))
                        if r.get('sha256') and r['sha256']!=result['sha256']:raise ValueError('File checksum changed. Retry the download.')
                        result['error']=''
                        if r['status']=='Missing':result['status']='Extracted' if extracted_source(r) else 'Complete'
                    updates.append((r['id'],result))
                except FileNotFoundError as exc:
                    if extracted_source(r):
                        updates.append((r['id'],dict(status='Extracted',error='ZIP 파일 없음 · 저장된 압축 해제 폴더 사용 가능')))
                    else:updates.append((r['id'],dict(status='Missing',error=str(exc))))
                except Exception as exc:updates.append((r['id'],dict(status='Failed',error=str(exc))))
            return dict(updates)
        def finish(updates):
            for record,snapshot in candidates:
                self.verifying.discard(record['id'])
                if record['status']==snapshot['status'] and record.get('path')==snapshot.get('path'):record.update(updates.get(record['id'],{}))
            self.local_refreshing=False
            if self.closed:return
            self.refresh_button.setEnabled(True);self.refresh_button.setText('Refresh Local Files')
            invalid=sum(u.get('status') in ('Missing','Failed') for u in updates.values())
            extracted=sum(u.get('status')=='Extracted' and bool(u.get('error')) for u in updates.values())
            self.notice=(f'File verification finished: {len(updates)-invalid-extracted} valid, {invalid} missing or invalid.' if deep
                else f'Saved files checked: {invalid} missing or invalid. Refresh Local Files runs a full integrity check.')
            if extracted:self.notice+=f' 압축 해제 폴더 {extracted}개 사용 가능 (원본 ZIP 없음).'
            self.save(deferred=True);self.refresh_rows();self.hyp3.request_render()
        def failed(error):
            finish({});self.notice='Local file check failed: '+error;self.refresh_rows()
        background(work,finish,failed)
