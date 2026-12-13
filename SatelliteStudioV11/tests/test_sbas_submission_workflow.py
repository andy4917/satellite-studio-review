"""Exercise the selection, credit review, submission and download with local fixtures."""
import copy
import hashlib
import json
import subprocess
import sys
import time
from pathlib import Path
import zipfile

from PySide6.QtCore import QDate
from PySide6.QtWidgets import QApplication
import pytest

from satellite_studio_v4.platform import asf_provider as asf, hyp3_api as api, catalog_downloads, hyp3_jobs, native_research
from satellite_studio_v4.platform.data_research import DataResearch
from satellite_studio_v4.platform.project import Project
from satellite_studio_v4.platform.sbas_workflow import outstanding_ids, reserved_definitions


def immediate(work, done, failed):
    try:
        value = work()
    except Exception as exc:
        failed(str(exc))
    else:
        done(value)


@pytest.fixture
def flow(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    signal_errors=[]
    monkeypatch.setattr(sys,'excepthook',lambda typ,value,tb:signal_errors.append(str(value)))
    monkeypatch.setenv('LOCALAPPDATA', str(tmp_path / 'private'))
    for module in (native_research, hyp3_jobs, catalog_downloads):
        monkeypatch.setattr(module, 'background', immediate)
    monkeypatch.setattr(api, 'request', lambda *a, **k: pytest.fail('External HyP3 request'))
    user = dict(user_id='fixture', remaining_credits=150)
    scenes = []
    for index, day in enumerate((1,13,25)):
        name = f'S1A_FIXTURE_{day:02d}'
        scenes.append(dict(geometry=dict(type='Polygon',coordinates=[[[0,0],[2,0],[2,2],[0,2],[0,0]]]),
            properties=dict(sceneName=name,fileID=name+'-SLC',processingLevel='SLC',pathNumber=127,
                            flightDirection='ASCENDING',beamModeType='IW',polarization='VV',
                            startTime=f'2025-01-{day:02d}T00:00:00Z',temporalBaseline=index*12,
                            perpendicularBaseline=index*10)))
    monkeypatch.setattr(asf,'request_json',lambda endpoint,params:copy.deepcopy(scenes))
    posted, remote, transfers = [], [], []
    monkeypatch.setattr(api, 'account', lambda cookie: user)
    monkeypatch.setattr(api, 'account_jobs', lambda *a, **k: copy.deepcopy(remote))
    monkeypatch.setattr(api, 'active_job_updates', lambda *a, **k: [])
    monkeypatch.setattr(api, 'preflight', lambda cookie,definitions: dict(user=user, cost=10*len(definitions)))
    def submit(cookie, definitions):
        posted.append(copy.deepcopy(definitions))
        jobs = [dict(**copy.deepcopy(item),job_id=f'accepted-{i}',user_id=user['user_id'],
                     status_code='PENDING',files=[]) for i,item in enumerate(definitions)]
        remote.extend(copy.deepcopy(jobs))
        return jobs
    monkeypatch.setattr(api, 'submit', submit)
    def fixture_transfer(record, cookie, control):
        transfers.append(record['job_id'])
        target=Path(record['path'])
        with zipfile.ZipFile(target,'w') as archive:
            archive.writestr('source.txt','fixture interferogram product')
        data=target.read_bytes()
        return dict(path=str(target),size=len(data),sha256=hashlib.sha256(data).hexdigest())
    monkeypatch.setattr(catalog_downloads.hyp3_transfer,'transfer',fixture_transfer)
    owner=DataResearch()
    project=Project.create(tmp_path/'project','SBAS fixture')
    owner.project=project
    owner.native.bind_project(project)
    owner.hyp3.bind_project(project)
    owner.folder.setText(str(project.root/'downloads'))
    owner._asf_session_cookie='fixture-session'
    monkeypatch.setattr(owner,'connect_vertex',lambda:None)
    owner.hyp3.timer.stop()
    native=owner.native
    native.area.setText('0.5,0.5,1.5,1.5')
    native.start.setDate(QDate(2025,1,1));native.end.setDate(QDate(2025,1,31))
    native.search_button.click()
    def wait_native():
        deadline=time.monotonic()+2
        while native.busy and time.monotonic()<deadline:
            app.processEvents()
            time.sleep(.002)
        assert not native.busy,native.status.text()
    wait_native()
    assert native.results.topLevelItemCount()==3,native.status.text()
    native.results.setCurrentItem(native.results.topLevelItem(0));native.stack_button.click()
    wait_native()
    assert native.stack_table.topLevelItemCount()==3,native.status.text()
    native.days.setText('13');native.metres.setText('100');native.channel.setCurrentText('VV')
    native.build_pairs(False)
    assert native.pairs.topLevelItemCount()==2
    native.pairs.setCurrentItem(native.pairs.topLevelItem(0))
    native.process_selected_button.click()
    yield owner,posted,remote,transfers
    owner.shutdown();owner.close();owner.deleteLater();app.processEvents()
    assert signal_errors==[]


def complete(job):
    job.update(status_code='SUCCEEDED',files=[dict(filename='result.zip',size=50,
               url='https://hyp3-output.s3.us-west-2.amazonaws.com/demo/result.zip')])


def test_selected_pair_to_confirmed_result_download_survives_restart_and_is_scoped(flow):
    owner,posts,remote,transfers=flow
    jobs=owner.hyp3
    assert jobs._reviewed and not posts
    assert len(jobs._reviewed['definitions'])==1 and jobs._reviewed['cost']==10
    jobs.review.with_download.click()
    assert len(posts)==1 and len(posts[0])==1 and not transfers
    assert posts[0][0]['job_parameters']['granules']==['S1A_FIXTURE_01','S1A_FIXTURE_13']
    run=jobs.runs[0];area=run['search_aoi']
    assert area.startswith('POLYGON') and run['auto_download']['accepted_ids']==['accepted-0']
    pj=owner.project.data['id']
    assert not outstanding_ids(run,'different-project','fixture')
    assert not outstanding_ids(run,pj,'different-account')
    assert outstanding_ids(run,pj,'fixture')=={'accepted-0'}
    # Restart the jobs panel from its persisted project journal before the result is ready.
    jobs.bind_project(owner.project)
    jobs.account_id='fixture'
    complete(remote[0])
    extras=[dict(remote[0],job_id='unrelated',name='another run'),
            dict(remote[0],job_id='unacknowledged-same-name'),
            dict(remote[0],job_id='other-account',user_id='another-account')]
    remote.extend(extras)
    # The user's workflow can be on a different tab when the result arrives.
    jobs.hide();jobs.auto_refresh()
    assert transfers==['accepted-0'] and len(owner.records)==1
    rec=owner.records[0]
    assert rec['status']=='Complete' and rec['search_aoi']==area
    assert zipfile.is_zipfile(rec['path'])
    jobs.bind_project(owner.project);jobs.refresh(full=True)
    assert transfers==['accepted-0']
    journal=json.loads((owner.project.root/'working/hyp3-jobs.json').read_text('utf8'))
    assert journal['runs'][0]['auto_download']['handled_ids']==['accepted-0']
    owner.native.process_selected_button.click()
    assert len(posts)==1 and jobs._reviewed is None


def test_cost_review_cancel_process_only_and_manual_download(flow):
    owner,posts,remote,transfers=flow
    jobs=owner.hyp3
    jobs.review.cancel.click()
    assert not posts and not jobs.runs
    owner.native.process_selected_button.click();jobs.review.only.click()
    assert len(posts)==1 and 'auto_download' not in jobs.runs[0]
    complete(remote[0]);jobs.refresh(full=True)
    assert not transfers
    jobs.table.selectAll();jobs.download_button.click()
    assert transfers==['accepted-0'] and owner.records[0]['search_aoi']==jobs.runs[0]['search_aoi']
    assert owner.tabs.currentWidget() is owner.downloads_page


@pytest.mark.parametrize('prior_status',['Cancelled','Failed','Interrupted — retry required','Missing','Complete'])
def test_auto_does_not_retry_an_existing_transfer(flow,prior_status):
    owner,posts,remote,transfers=flow
    jobs=owner.hyp3
    jobs.review.with_download.click();complete(remote[0])
    task=api.result_tasks(remote,'fixture')[0]
    owner.records.append(dict(task,status=prior_status,id='previous',path='fixture'))
    jobs.refresh(full=True)
    assert transfers==[]
    assert jobs.runs[0]['auto_download']['handled_ids']==['accepted-0']


def test_late_file_metadata_is_downloaded_when_published(flow):
    owner,posts,remote,transfers=flow
    jobs=owner.hyp3
    jobs.review.with_download.click()
    remote[0]['status_code']='SUCCEEDED'
    jobs.refresh(full=True)
    assert not transfers and not jobs.runs[0]['auto_download']['handled_ids']
    complete(remote[0]);jobs.refresh(full=True)
    assert transfers==['accepted-0']


def test_failed_server_job_is_never_queued_for_download(flow):
    owner,posts,remote,transfers=flow
    jobs=owner.hyp3
    jobs.review.with_download.click()
    remote[0]['status_code']='FAILED'
    jobs.refresh(full=True)
    assert not transfers and jobs.runs[0]['auto_download']['handled_ids']==['accepted-0']


def test_login_change_discards_review_before_paid_submission(flow):
    owner,posts,remote,transfers=flow
    jobs=owner.hyp3
    owner._asf_session_cookie=''
    jobs.session_changed()
    jobs.review.with_download.click()
    assert not posts and not jobs.runs and not jobs._reviewed


def batch_definitions(count):
    return [dict(job_type='INSAR_GAMMA',job_parameters=dict(granules=[f'first-{i}',f'second-{i}']))
            for i in range(count)]


@pytest.mark.parametrize('auto_download',[False,True])
def test_sync_observes_first_batch_before_post_callback(flow,monkeypatch,auto_download):
    owner,posts,remote,transfers=flow
    jobs=owner.hyp3
    definitions=batch_definitions(405)
    monkeypatch.setattr(api,'prepare_jobs',lambda *args:copy.deepcopy(definitions))
    owner.native.process_selected_button.click()
    pending=[]
    monkeypatch.setattr(hyp3_jobs,'background',lambda work,done,failed:pending.append((work,done)))
    def server_submit(cookie,chunk):
        start=len(remote)
        posts.append(len(chunk))
        rows=[dict(d,job_id=f'job-{i}',user_id='fixture',status_code='PENDING',files=[])
              for i,d in enumerate(chunk,start)]
        remote.extend(rows)
        return rows
    monkeypatch.setattr(api,'submit',server_submit)
    jobs.refresh(full=True)
    jobs.confirm_submission(auto_download)
    (refresh_work,refresh_done),(post_work,post_done)=pending
    pending.clear()
    accepted=post_work()
    refresh_done(refresh_work())
    run=jobs.runs[0]
    assert len(run['jobs'])==200
    post_done(accepted)
    while pending:
        work,done=pending.pop(0)
        done(work())
    assert posts==[200,200,5]
    assert len({j['job_id'] for j in run['jobs']})==405 and not run['uncertain']
    assert len(run.get('auto_download',run)['accepted_ids'])==405
    assert not transfers


def test_uncertain_batch_never_reposts_only_never_attempted_tail_can_be_selected(flow,monkeypatch):
    owner,posts,remote,transfers=flow
    jobs=owner.hyp3
    definitions=batch_definitions(405)
    monkeypatch.setattr(api,'prepare_jobs',lambda *args:copy.deepcopy(definitions))
    owner.native.process_selected_button.click()
    def ambiguous_response(cookie,chunk):
        posts.append(copy.deepcopy(chunk))
        raise OSError('connection lost after sending request')
    monkeypatch.setattr(api,'submit',ambiguous_response)
    jobs.review.with_download.click()
    assert len(posts)==1 and len(posts[0])==200
    assert jobs.runs[0]['uncertain'] and jobs.runs[0]['attempted_count']==200
    jobs.bind_project(owner.project)
    jobs.refresh(full=True)
    assert len(posts)==1 and not transfers
    owner.native.process_selected_button.click()
    assert jobs._reviewed['definitions']==definitions[200:]
    assert len(posts)==1


def test_duplicate_post_response_across_batches_is_still_uncertain(flow,monkeypatch):
    owner,posts,remote,transfers=flow
    jobs=owner.hyp3
    definitions=batch_definitions(405)
    monkeypatch.setattr(api,'prepare_jobs',lambda *args:copy.deepcopy(definitions))
    owner.native.process_selected_button.click()
    # The fixture returns IDs starting at zero again for the second POST.
    jobs.review.only.click()
    run=jobs.runs[0]
    assert len(posts)==2 and run['uncertain'] and len(run['accepted_ids'])==200
    assert run['attempted_count']==400
    owner.native.process_selected_button.click()
    assert jobs._reviewed['definitions']==definitions[400:]


@pytest.mark.parametrize(('intent','reserved'),[
    ({'attempted_count':0},0),({'attempted_offset':0},200),({'attempted_offset':200},400),
    ({'attempted_offset':400},405),({},405),({'attempted_offset':-1},405),
    ({'attempted_count':'0'},405)])
def test_legacy_and_new_journal_reserve_every_potentially_submitted_pair(intent,reserved):
    definitions=batch_definitions(405)
    assert reserved_definitions(dict(definitions=definitions,**intent))==definitions[:reserved]


def test_one_project_writer_readonly_sync_and_fresh_journal_after_reopen(flow,monkeypatch):
    first,posts,remote,transfers=flow
    project=first.project
    second=DataResearch()
    second.project=project
    second._asf_session_cookie='fixture'
    second.folder.setText(first.folder.text())
    jobs=second.hyp3
    jobs.bind_project(project)
    jobs.timer.stop()
    try:
        assert first.hyp3.journal_writable and not jobs.journal_writable
        assert not jobs.journal_notice.isHidden()
        # Verify the same lock with a separate Windows process, too.
        lock_path=project.root/'working/hyp3-jobs.lock'
        result=subprocess.run([sys.executable,'-c',
            'import sys; from PySide6.QtCore import QCoreApplication,QLockFile; '
            'app=QCoreApplication([]); lock=QLockFile(sys.argv[1]); lock.setStaleLockTime(0); '
            'sys.exit(1 if lock.tryLock(0) else 0)',str(lock_path)],timeout=15,check=False)
        assert result.returncode==0
        definitions=copy.deepcopy(first.hyp3._reviewed['definitions'])
        monkeypatch.setattr(api,'prepare_jobs',lambda *args:copy.deepcopy(definitions))
        first.hyp3.review.with_download.click()
        path=project.root/'working/hyp3-jobs.json'
        snapshot=path.read_bytes()
        complete(remote[0])
        jobs.refresh(full=True)
        assert jobs.table.topLevelItemCount()==1 and not jobs.runs
        jobs.table.selectAll();jobs.download();jobs.link_selected()
        jobs.submit_network({},[],{});jobs.save()
        assert not jobs._reviewed and len(posts)==1 and not transfers
        assert snapshot==path.read_bytes()
        # The readonly window never takes ownership behind the user's back.
        first.hyp3.shutdown()
        jobs.refresh(full=True);jobs.submit_network({},[],{})
        assert not jobs.journal_writable and not jobs._reviewed and not transfers
        jobs.bind_project(project)
        assert jobs.journal_writable and len(jobs.runs)==1
        jobs.submit_network({},[],{})
        assert not jobs._reviewed and len(posts)==1
        jobs.refresh(full=True)
        assert transfers==['accepted-0']
    finally:
        second.shutdown();second.close();second.deleteLater()


def test_different_projects_can_submit_same_pair(flow,monkeypatch,tmp_path):
    first,posts,remote,transfers=flow
    definitions=copy.deepcopy(first.hyp3._reviewed['definitions'])
    monkeypatch.setattr(api,'prepare_jobs',lambda *args:copy.deepcopy(definitions))
    second=DataResearch()
    second.project=Project.create(tmp_path/'another','Another project')
    second._asf_session_cookie='fixture'
    second.folder.setText(str(second.project.root/'downloads'))
    jobs=second.hyp3
    jobs.bind_project(second.project)
    try:
        assert jobs.journal_writable and first.hyp3.journal_writable
        first.hyp3.review.only.click()
        jobs.submit_network({},[],{});jobs.review.only.click()
        assert len(posts)==2 and posts[0][0]['name']!=posts[1][0]['name']
    finally:
        second.shutdown();second.close();second.deleteLater()
