"""Opt-in local protocol/GUI diagnostic. No real HyP3 submissions or account use."""
import io,json,time,threading,uuid,zipfile
from datetime import datetime,timedelta,timezone
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse
from PySide6.QtCore import QTimer,QSettings,QThreadPool
from .window import PlatformWindow
from . import hyp3_api as api
from . import catalog_downloads
from .hyp3_jobs import HyP3Jobs

def start(app,output):
    out=Path(output).resolve();out.mkdir(parents=True,exist_ok=True)
    buf=io.BytesIO()
    with zipfile.ZipFile(buf,'w') as archive:archive.writestr('TEST_ONLY.txt','Controlled test payload; not a scientific result.')
    payload=buf.getvalue();state=dict(jobs=[],status='PENDING',posts=0,validations=0)
    schema={'oneOf':[{'properties':{'job_type':{'enum':['INSAR_GAMMA']},'job_parameters':{'properties':{'looks':{'default':'20x4'}}}}}]}
    for key in reversed(['paths','/jobs','post','requestBody','content','application/json','schema','properties','jobs','items']):schema={key:schema}
    class Handler(BaseHTTPRequestHandler):
        def reply(self,data,status=200):
            body=json.dumps(data).encode();self.send_response(status);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body)
        def do_GET(self):
            path=urlparse(self.path).path
            if path=='/result.zip':
                self.send_response(200);self.send_header('Content-Type','application/zip');self.send_header('Content-Length',str(len(payload)));self.end_headers();self.wfile.write(payload);return
            if path in ('/user','/jobs') and self.headers.get('Cookie')!='asf-urs=RUNTIME_TEST_SESSION':self.reply({},401);return
            if path=='/user':self.reply(dict(user_id='RUNTIME_TEST',remaining_credits=1000,application_status='APPROVED'))
            elif path=='/costs':self.reply({'INSAR_GAMMA':{'cost':10}})
            elif path=='/openapi.json':self.reply(schema)
            elif path=='/jobs' or path.startswith('/jobs/'):
                for job in state['jobs']:
                    job['status_code']=state['status']
                    if state['status']=='SUCCEEDED':job['files']=[dict(filename='TEST_interferogram.zip',size=len(payload),url=base+'/result.zip')]
                self.reply(state['jobs'][0] if path.startswith('/jobs/') else dict(jobs=state['jobs']))
            else:self.reply({},404)
        def do_POST(self):
            if self.headers.get('Cookie')!='asf-urs=RUNTIME_TEST_SESSION':self.reply({},401);return
            body=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            if body.get('validate_only'):state['validations']+=1;self.reply(dict(jobs=[]));return
            state['posts']+=1
            state['jobs']=[dict(**j,job_id=str(uuid.uuid4()),user_id='RUNTIME_TEST',status_code='PENDING',files=[],expiration_time=(datetime.now(timezone.utc)+timedelta(days=1)).isoformat()) for j in body['jobs']]
            self.reply(dict(jobs=state['jobs']))
        def log_message(self,*args):pass
    server=ThreadingHTTPServer(('127.0.0.1',0),Handler);base=f'http://127.0.0.1:{server.server_port}'
    threading.Thread(target=server.serve_forever,daemon=True).start()
    original_api=api.API;original_url=api.safe_result_url;original_catalog=catalog_downloads.safe_result_url
    def test_url(url):
        if url==base+'/result.zip':return url
        return original_url(url)
    api.API=base;api.safe_result_url=test_url;catalog_downloads.safe_result_url=test_url
    window=PlatformWindow(state=QSettings(str(out/'settings.ini'),QSettings.Format.IniFormat))
    window.create_project('HyP3 test '+str(time.time_ns()),str(out));window.show_research();window.show();app.hyp3_check=window
    owner=window.insar.research;owner._asf_session_cookie='RUNTIME_TEST_SESSION';native=owner.native;panel=owner.hyp3
    names=['S1A_IW_SLC__1SDV_20200110T172104_20200110T172123_030741_03864E_A996','S1A_IW_SLC__1SDV_20200203T172103_20200203T172122_031091_03929B_3048']
    features=[dict(type='Feature',geometry=dict(type='Polygon',coordinates=[[[0,0],[1,0],[1,1],[0,1],[0,0]]]),
                   properties=dict(fileID=n+'-SLC',sceneName=n,startTime=t,processingLevel='SLC',polarization='VV',temporalBaseline=i*24,perpendicularBaseline=i*45))
              for i,(n,t) in enumerate(zip(names,['2020-01-10T17:21:04Z','2020-02-03T17:21:03Z']))]
    native.stack_result=dict(features=features,observations=[]);native.fill_products(native.stack_table,features,True)
    native.stack_table.selectAll();native.days.setText('30');native.metres.setText('100');native.channel.setCurrentText('VV')
    owner.tabs.setCurrentWidget(native);native.pages.setCurrentWidget(native.stack_page);native.pair_toggle.setChecked(True)
    checks={};phase={'value':0};began=time.monotonic()
    def finish(code):
        timer.stop();panel.shutdown();owner.shutdown();window.insar.viewer.terrain.shutdown()
        api.API=original_api;api.safe_result_url=original_url;catalog_downloads.safe_result_url=original_catalog
        (out/'checks.json').write_text(json.dumps(checks,indent=2),encoding='utf-8')
        if code:(out/'failure.json').write_text(json.dumps(dict(status=panel.status.text(),native=native.status.text(),state=state),indent=2),encoding='utf-8')
        def drain():
            if QThreadPool.globalInstance().activeThreadCount():QTimer.singleShot(200,drain)
            else:app.exit(code)
        QTimer.singleShot(400,drain)
    def tick():
        p=phase['value']
        if p==0 and panel._reviewed is not None:
            checks['credit_review_precedes_submission']=state['posts']==0 and state['validations']==1
            panel.review.only.click()
        if p==0 and panel.all_jobs() and not panel.submitting:
            checks['build_submitted_real_protocol']=state['posts']==1 and state['validations']==1
            checks['pending_not_downloadable']=not panel.download_button.isEnabled()
            checks['provider_scene_ids']=state['jobs'][0]['job_parameters']['granules']==names
            window.grab().save(str(out/'pending.png'))
            panel.submit_network(native.network,features,native.processing_parameters());checks['no_duplicate_post']=state['posts']==1
            state['status']='RUNNING';panel.refresh();phase['value']=1
        elif p==1 and not panel.refreshing and panel.all_jobs()[0]['status_code']=='RUNNING':
            checks['running_not_downloadable']=not panel.download_button.isEnabled()
            panel.table.selectAll();panel.erase_jobs()
            checks['running_history_cannot_be_erased']=panel.table.topLevelItemCount()==1
            panel.table.clearSelection()
            state['status']='SUCCEEDED';panel.refresh();phase['value']=2
        elif p==2 and not panel.refreshing and panel.all_jobs()[0]['status_code']=='SUCCEEDED':
            checks['no_selection_no_download']=not panel.download_button.isEnabled()
            panel.table.selectAll();checks['complete_enables_result_download']=panel.download_button.isEnabled()
            window.grab().save(str(out/'completed.png'));panel.download_button.click();phase['value']=3
        elif p==3 and owner.records and all(r['status']=='Complete' for r in owner.records):
            checks['interferogram_zip_verified']=Path(owner.records[0]['path']).read_bytes()==payload and owner.records[0]['source']=='hyp3'
            checks['provider_size_verified']=owner.records[0]['provider_size']==len(payload)
            restored=HyP3Jobs(owner);restored.bind_project(owner.project)
            checks['jobs_restore']=len(restored.all_jobs())==1 and not restored.download_button.isEnabled();restored.shutdown()
            checks['credentials_not_persisted']='RUNTIME_TEST_SESSION' not in (owner.project.root/'working/hyp3-jobs.json').read_text()
            panel.table.selectAll();panel.erase_jobs()
            checks['finished_history_erased']=panel.table.topLevelItemCount()==0
            panel.restore_jobs();checks['finished_history_restored']=panel.table.topLevelItemCount()==1
            owner.table.selectAll();owner.erase_downloads()
            checks['download_record_erased_file_preserved']=owner.rows[owner.records[0]['id']].isHidden() and Path(owner.records[0]['path']).read_bytes()==payload
            owner.restore_downloads()
            window.grab().save(str(out/'result-download.png'));finish(0 if all(checks.values()) else 1)
        if time.monotonic()-began>85:checks['timeout']=True;finish(1)
    timer=QTimer(window);timer.timeout.connect(tick);timer.start(100)
    native.pair_button.click()
