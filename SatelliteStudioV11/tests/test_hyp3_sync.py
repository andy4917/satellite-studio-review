"""Job synchronization across the account, query and Qt visible rows."""
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QApplication,QWidget
from satellite_studio_v4.platform import hyp3_jobs as module


class Owner(QWidget):
    def __init__(self):
        super().__init__()
        self._asf_session_cookie='session'
        self.records=[]
        self.verified=[];self.rejected=[]
    def connect_vertex(self):raise AssertionError('unexpected login')
    def asf_account_verified(self,cookie,user_id):self.verified.append(user_id)
    def asf_session_rejected(self,cookie):
        self.rejected.append(cookie);self._asf_session_cookie='';self.jobs.session_changed()


@pytest.fixture
def panel(tmp_path,monkeypatch):
    app=QApplication.instance() or QApplication([])
    monkeypatch.setenv('LOCALAPPDATA',str(tmp_path))
    (tmp_path/'working').mkdir()
    owner=Owner();jobs=module.HyP3Jobs(owner);owner.jobs=jobs;jobs.timer.stop()
    jobs.bind_project(SimpleNamespace(root=tmp_path))
    monkeypatch.setattr(module,'background',lambda work,done,failed:done(work()))
    yield jobs,owner
    jobs.shutdown();owner.close();app.processEvents()


def job(ident,status='RUNNING',user_id='first'):
    return dict(job_id=ident,job_type='INSAR_GAMMA',status_code=status,user_id=user_id,
                job_parameters={'granules':['S1_example']},files=[])


def test_new_and_old_jobs_and_credits_visible_without_full_history(panel,monkeypatch):
    jobs,owner=panel
    monkeypatch.setattr(module.api,'account',lambda cookie:dict(user_id='first',remaining_credits=0))
    queries=[]
    def account_jobs(cookie,*,start=None,progress):
        queries.append(start)
        result=[job('older')] if not start else [job('new','PENDING')]
        progress(1,len(result));return result
    monkeypatch.setattr(module.api,'account_jobs',account_jobs)
    monkeypatch.setattr(module.api,'active_job_updates',lambda cookie,old:[job('older','SUCCEEDED')])
    jobs.refresh()
    assert owner.verified and '0 credits remaining' in jobs.account_label.text()
    jobs.refresh()
    assert queries[0] is None and queries[1]
    assert jobs._shown['older']['status_code']=='SUCCEEDED'
    assert jobs._shown['new']['status_code']=='PENDING'
    assert jobs._status_counts=={'SUCCEEDED':1,'PENDING':1}
    assert jobs.table.property('localeKeep') and jobs.table.property('localeRawContent')
    # A new active account may read its own history if the job service fails.
    monkeypatch.setattr(module.api,'account',lambda cookie:dict(user_id='second',remaining_credits=5))
    def unavailable(*args,**kwargs):raise ValueError('job service unavailable')
    monkeypatch.setattr(module.api,'account_jobs',unavailable)
    jobs.refresh()
    assert jobs.account_id=='second' and not jobs._shown
    assert '5 credits remaining' in jobs.account_label.text()
    assert not owner.rejected


def test_only_account_endpoint_401_invalidates_session(panel,monkeypatch):
    jobs,owner=panel
    def unauthorized(*args,**kwargs):raise module.api.Unauthorized('test 401')
    monkeypatch.setattr(module.api,'account',lambda cookie:dict(user_id='first',remaining_credits=1))
    monkeypatch.setattr(module.api,'account_jobs',unauthorized)
    jobs.refresh()
    assert owner.verified and not owner.rejected
    monkeypatch.setattr(module.api,'account',unauthorized)
    jobs.refresh()
    assert owner.rejected==['session'] and not jobs.account_id and jobs.table.topLevelItemCount()==0


def test_no_old_session_result_after_rebind(panel,monkeypatch,tmp_path):
    jobs,owner=panel;pending=[]
    monkeypatch.setattr(module,'background',lambda work,done,failed:pending.append((work,done,failed)))
    monkeypatch.setattr(module.api,'account',lambda cookie:dict(user_id='old',remaining_credits=1))
    monkeypatch.setattr(module.api,'account_jobs',lambda cookie,progress:[job('old',user_id='old')])
    jobs.refresh()
    jobs.bind_project(SimpleNamespace(root=tmp_path))
    work,done,_=pending[0];done(work())
    assert not owner.verified and not jobs.account_id and not jobs._shown


def test_cached_list_usable_before_slow_history_completes(panel,monkeypatch):
    jobs,owner=panel
    cached=job('cached','SUCCEEDED')
    cached['files']=[dict(url='https://d3gm2hf49xd6jj.cloudfront.net/test.zip',filename='test.zip',size=64)]
    module.cache.save('first',[cached],'2020-01-01T00:00:00+00:00')
    monkeypatch.setattr(module.api,'account',lambda cookie:dict(user_id='first',remaining_credits=7))
    def history(cookie,progress):
        assert 'cached' in jobs._shown and jobs.refreshing
        jobs._rows['cached'].setSelected(True)
        assert jobs.download_button.isEnabled()
        return [cached]
    monkeypatch.setattr(module.api,'account_jobs',history)
    jobs.refresh()
    assert 'failed' not in jobs.status.text().lower().split(' · ')[0]
    assert jobs._ready_count==1
