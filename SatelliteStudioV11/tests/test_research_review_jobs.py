"""Review regressions through the SBAS project's normal Qt controls and persistent journals."""
import copy
from pathlib import Path

import pytest

from satellite_studio_v4.platform import hyp3_api as api
from satellite_studio_v4.platform.sbas_workflow import outstanding_ids, submission_reservations
from test_sbas_submission_workflow import complete, flow


@pytest.mark.parametrize('legacy', [False, True])
def test_auto_download_recovers_after_folder_unavailable(flow, tmp_path, legacy):
    owner, posts, remote, transfers = flow
    jobs = owner.hyp3
    jobs.review.with_download.click()
    run = jobs.runs[0]
    complete(remote[0])
    if legacy:
        run['auto_download'].update(queue_failed=True, handled_ids=['accepted-0'])
        jobs.save()
        jobs.bind_project(owner.project)

    invalid_folder = tmp_path / 'a-file'
    invalid_folder.touch()
    owner.folder.setText(str(invalid_folder))
    jobs.refresh(full=True)
    assert not owner.records and not transfers
    jobs.bind_project(owner.project)
    assert outstanding_ids(jobs.runs[0], owner.project.data['id'], 'fixture') == {'accepted-0'}
    owner.folder.setText(str(tmp_path / 'recovered'))
    jobs.refresh(full=True)
    jobs.refresh(full=True)
    assert transfers == ['accepted-0'] and Path(owner.records[0]['path']).is_file()
    assert len(posts) == 1


def test_slc_geometry_checkbox_requests_mintpy_look_vectors(flow):
    owner, _, _, _ = flow
    definition = owner.hyp3._reviewed['definitions'][0]
    assert definition['job_type'] == 'INSAR_GAMMA'
    assert all(definition['job_parameters'][flag] for flag in ('include_look_vectors','include_dem','include_inc_map'))
    owner.native.geometry.setChecked(False)
    owner.native.process_selected_button.click()
    assert 'include_look_vectors' not in owner.hyp3._reviewed['definitions'][0]['job_parameters']


def test_confirmed_failed_pair_can_be_reviewed_again_after_restart(flow, monkeypatch):
    owner, posts, remote, transfers = flow
    jobs = owner.hyp3
    jobs.review.with_download.click()
    remote[0].update(status_code='FAILED')
    remote[0]['job_parameters']['looks'] = '20x4'  # ASF may return populated defaults.
    jobs.refresh(full=True)
    jobs.bind_project(owner.project)
    owner.native.process_selected_button.click()
    assert len(posts) == 1 and not transfers and jobs._reviewed['cost'] == 10
    jobs.review.cancel.click()
    assert len(posts) == 1
    def retry(cookie, definitions):
        posts.append(copy.deepcopy(definitions))
        row = dict(definitions[0], job_id='accepted-retry', user_id='fixture', status_code='PENDING', files=[])
        remote.append(row)
        return [row]
    monkeypatch.setattr(api, 'submit', retry)
    owner.native.process_selected_button.click()
    jobs.review.only.click()
    owner.native.process_selected_button.click()
    assert len(posts) == 2 and jobs._reviewed is None


def test_failed_retry_requires_an_unambiguous_acknowledged_job():
    definition = dict(job_type='INSAR_GAMMA', job_parameters=dict(granules=['a','b']))
    job = dict(definition, job_id='id1', name='batch', user_id='owner', status_code='FAILED')
    run = dict(account='owner', name='batch', definitions=[definition], jobs=[job],
               accepted_ids=['id1'], attempted_count=1, uncertain=False)
    key = api.fingerprint(definition)
    assert key not in submission_reservations([run])['owner']
    legacy = dict(run)
    del legacy['accepted_ids']
    assert key not in submission_reservations([legacy])['owner']
    for override in (dict(uncertain=True), dict(accepted_ids=[]),
                     dict(jobs=[dict(job, status_code='PENDING')]), dict(jobs=[dict(job, user_id='other')]),
                     dict(jobs=[dict(job, name='another-batch')]), dict(jobs=[job,dict(job,job_id='id2')])):
        assert key in submission_reservations([dict(run, **override)])['owner']
    assert key in submission_reservations([run, dict(run, uncertain=True)])['owner']


def test_different_verified_account_has_its_own_review(flow, monkeypatch):
    owner, posts, remote, _ = flow
    jobs = owner.hyp3
    jobs.review.only.click()
    user = dict(user_id='second-account', remaining_credits=100)
    monkeypatch.setattr(api, 'account', lambda cookie: user)
    monkeypatch.setattr(api, 'preflight', lambda cookie, definitions: dict(user=user, cost=10))
    owner._asf_session_cookie = 'new-session'
    jobs.session_changed()
    owner.native.process_selected_button.click()
    assert jobs._reviewed['account'] == 'second-account' and len(posts) == 1


def test_late_zip_for_old_watched_job_appears_on_incremental_refresh(flow, monkeypatch):
    owner, _, remote, transfers = flow
    jobs = owner.hyp3
    jobs.review.with_download.click()
    remote[0].update(status_code='SUCCEEDED', request_time='2020-01-01T00:00:00Z')
    remote.extend(dict(remote[0], name='external', job_id=f'external-{i}') for i in range(45))
    jobs.refresh(full=True)
    complete(remote[0])
    queried = []
    def incremental(cookie, *, start, progress):
        assert start
        return []
    def active(cookie, jobs_to_read):
        queried.extend(j['job_id'] for j in jobs_to_read)
        return [copy.deepcopy(remote[0])]
    monkeypatch.setattr(api, 'account_jobs', incremental)
    monkeypatch.setattr(api, 'active_job_updates', active)
    jobs.refresh_button.click()
    assert queried == ['accepted-0'] and transfers == ['accepted-0']


def test_delayed_metadata_watch_rotates_through_large_batch(flow, monkeypatch):
    owner, _, remote, transfers = flow
    jobs = owner.hyp3
    jobs.review.with_download.click()
    remote[0].update(status_code='SUCCEEDED', request_time='2020-01-01T00:00:00Z')
    remote.extend(dict(remote[0], job_id=f'watched-{i}') for i in range(70))
    run = jobs.runs[0]
    run['auto_download']['accepted_ids'] = [job['job_id'] for job in remote]
    jobs.refresh(full=True)
    calls = []
    monkeypatch.setattr(api, 'account_jobs', lambda *a, **k: [])
    def read(cookie, jobs_to_read):
        calls.append({job['job_id'] for job in jobs_to_read})
        return []
    monkeypatch.setattr(api, 'active_job_updates', read)
    for _ in range(3):
        jobs.refresh_button.click()
    assert not transfers
    assert all(len(batch) == 32 for batch in calls)
    assert set.union(*calls) == set(run['auto_download']['accepted_ids'])
