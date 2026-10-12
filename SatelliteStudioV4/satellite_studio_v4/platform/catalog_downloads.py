"""Native catalog download queue using the existing authenticated Qt profile."""
import uuid
from pathlib import Path
from datetime import datetime,timezone
from PySide6.QtCore import QTimer,QUrl
from PySide6.QtWebEngineCore import QWebEnginePage
from . import asf_provider
from .hyp3_api import safe_result_url
from . import hyp3_transfer
from satellite_studio_v4.core.jobs import background
from .research_files import verify_file

def validate_task(task):
    return safe_result_url(task['catalog_url']) if task.get('source')=='hyp3' else asf_provider.safe_download_url(task['catalog_url'])

class CatalogDownloads:
    def queue_catalog(self,tasks):
        if not self.project:return
        try:
            folder=Path(self.folder.text())
            if not folder.is_absolute():raise ValueError('Choose an absolute download folder first.')
            folder.mkdir(parents=True,exist_ok=True)
            for task in tasks:validate_task(task)
            if any(t.get('source')!='hyp3' for t in tasks):
                current=self.tabs.currentIndex();self.connect_vertex();self.tabs.setCurrentIndex(current)
                if not getattr(self,'native_page',None):self.native_page=QWebEnginePage(self.profile,self)
            existing={r.get('catalog_url') for r in self.records if r.get('native') and r['status'] not in ('Failed','Cancelled','Interrupted','Missing','Interrupted — retry required')}
            count=0
            for task in tasks:
                if task.get('source')=='hyp3':
                    old=next((r for r in self.records if r.get('result_id')==task['result_id']),None)
                    if old:
                        old.pop('erased',None)
                        if old['status'] in ('Complete','Extracted'):
                            # Actual bytes, not an old PC's journal flag, determine completeness.
                            self.recheck_hyp3(old,task);continue
                        if old['status'] in ('Queued','Requesting','Downloading','Paused','Queue paused','Verifying'):continue
                        old.update(task,destination=str(folder),status='Queued',received=0,error='');count+=1;continue
                if task['catalog_url'] in existing:continue
                record={**task,'id':uuid.uuid4().hex,'native':True,'status':'Queued','received':0,'total':-1,
                    'path':str(folder/task['name']),'destination':str(folder),'started':datetime.now(timezone.utc).isoformat()}
                self.records.append(record);self.add_row(record);existing.add(task['catalog_url']);count+=1
            self.save();self.refresh_rows();self.pump_catalog()
            message=f'{count} files queued for download. Open Downloads for live progress, Pause / Resume and Refresh.'
            self.native.status.setText(message)
            if any(t.get('source')=='hyp3' for t in tasks):self.hyp3.status.setText(message)
            return True
        except Exception as exc:
            message='Download could not start: '+str(exc)
            self.native.status.setText(message)
            if any(t.get('source')=='hyp3' for t in tasks):self.hyp3.status.setText(message)
            return False

    def pump_catalog(self):
        if self.closed or getattr(self,'native_record',None):return
        record=next((r for r in self.records if r.get('native') and r['status']=='Queued'),None)
        if not record:return
        if record.get('source')=='hyp3':
            self.native_record=record;record['status']='Requesting'
            control=hyp3_transfer.Control();self.transfer_controls[record['id']]=control
            cookie=self._asf_session_cookie;generation=self.hyp3.generation
            def done(result):
                self.transfer_controls.pop(record['id'],None)
                record.update(result,status='Complete',error='');self.complete_catalog(record);self.save(deferred=True);self.refresh_rows();self.hyp3.request_render()
            def failed(error):
                self.transfer_controls.pop(record['id'],None)
                record.update(status='Cancelled' if control.cancelled else 'Failed',error=error)
                self.complete_catalog(record);self.save(deferred=True);self.refresh_rows();self.hyp3.request_render()
            background(lambda:hyp3_transfer.transfer(record,cookie,control),done,failed)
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
        def done(result):
            self.verifying.discard(record['id'])
            if record.get('sha256') and record['sha256']!=result['sha256']:failed('File checksum changed. Select Retry to download again.');return
            record.update(result,status=old_status);self.save(deferred=True);self.refresh_rows();self.hyp3.request_render()
        def failed(error):
            self.verifying.discard(record['id']);record.update(status='Missing' if not Path(record['path']).is_file() else 'Failed',error=error)
            if task:record.update(task)
            self.save(deferred=True);self.refresh_rows();self.hyp3.request_render()
        background(lambda:verify_file(record['path'],record.get('provider_size',-1),file_kind='zip'),done,failed)

    def refresh_downloads(self, *, deep=True):
        if getattr(self,'local_refreshing',False):return
        candidates=[(r,dict(r)) for r in self.records if r['status'] in ('Complete','Extracted') and r['id'] not in self.verifying]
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
                    if deep and r.get('source')=='hyp3':
                        result=verify_file(path,r.get('provider_size',-1),file_kind='zip')
                        if r.get('sha256') and r['sha256']!=result['sha256']:raise ValueError('File checksum changed. Retry the download.')
                    updates.append((r['id'],result))
                except Exception as exc:updates.append((r['id'],dict(status='Missing' if isinstance(exc,FileNotFoundError) else 'Failed',error=str(exc))))
            return dict(updates)
        def finish(updates):
            for record,snapshot in candidates:
                self.verifying.discard(record['id'])
                if record['status']==snapshot['status'] and record.get('path')==snapshot.get('path'):record.update(updates.get(record['id'],{}))
            self.local_refreshing=False
            if self.closed:return
            self.refresh_button.setEnabled(True);self.refresh_button.setText('Refresh Local Files')
            self.notice=('File verification finished.' if deep else 'Saved files located. Refresh Local Files runs a full integrity check.')
            self.save(deferred=True);self.refresh_rows();self.hyp3.request_render()
        def failed(error):
            finish({});self.notice='Local file check failed: '+error;self.refresh_rows()
        background(work,finish,failed)
