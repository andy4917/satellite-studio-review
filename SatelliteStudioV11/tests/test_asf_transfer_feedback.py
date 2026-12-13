import io
import time
import zipfile
from pathlib import Path
from unittest.mock import patch

from PySide6.QtWidgets import QApplication
from satellite_studio_v4.platform import hyp3_api, hyp3_transfer
from satellite_studio_v4.platform.data_research import DataResearch
from satellite_studio_v4.platform.project import Project
from satellite_studio_v4.platform.transfer_progress import TransferTiming


def test_eta_uses_recent_measured_bytes_and_resets_on_pause():
    clock = TransferTiming(10)
    assert 'left' not in clock.describe('Requesting', 0, 100, 11, False)
    assert 'left' not in clock.describe('Downloading', 0, 100, 12, False)
    assert '~0:03 left' in clock.describe('Downloading', 25, 100, 13, False)
    assert '남음' not in clock.describe('Downloading', 25, -1, 14, True)
    assert '남음' not in clock.describe('Paused', 25, 100, 18, True)
    assert '남음' not in clock.describe('Downloading', 25, 100, 24, True)
    assert '남음' in clock.describe('Downloading', 50, 100, 25, True)
    assert '남음' not in clock.describe('Verifying', 100, 100, 27, True)
    assert clock.describe('Complete', 100, 100, 29, True) == '0:19'


def test_real_download_button_queues_before_network_and_verifies_fresh_file(tmp_path):
    app = QApplication.instance() or QApplication([])
    project = Project.create(tmp_path / 'project', 'Download test', 'insar')
    owner = DataResearch()
    owner.project = project
    owner.folder.setText(str(tmp_path / 'downloads'))
    owner._asf_session_cookie = 'test-only'
    panel = owner.hyp3
    panel.bind_project(project)
    panel.account_id = 'test-account'
    url = 'https://datapool.asf.alaska.edu/example.zip'
    payload = io.BytesIO()
    with zipfile.ZipFile(payload, 'w') as archive:
        archive.writestr('contents.txt', 'transfer test')
    data = payload.getvalue()
    job = dict(user_id=panel.account_id, status_code='SUCCEEDED', job_id='example', job_type='INSAR_GAMMA',
               files=[dict(filename='example.zip', size=len(data), url=url)])
    panel.account_records = [job]
    panel.render()
    panel.table.selectAll()
    workers = []
    class Response(io.BytesIO):
        headers = {'Content-Type':'application/zip'}
    response = Response(data)
    response.url = url + '?renewed=1'
    try:
        with patch('satellite_studio_v4.platform.catalog_downloads.background', lambda *args: workers.append(args)), \
             patch.object(hyp3_api, 'account', return_value={'user_id':panel.account_id}) as account, \
             patch.object(hyp3_api, 'get_job', return_value={**job, 'files': [{**job['files'][0], 'url':response.url}]}) as get_job, \
             patch.object(hyp3_transfer, 'build_opener') as opener:
            opener.return_value.open.return_value = response
            started = time.monotonic()
            panel.download_button.click()
            elapsed = time.monotonic() - started
            assert len(workers) == 1
            assert owner.tabs.currentWidget() is owner.downloads_page and owner.table.topLevelItemCount() == 1
            assert owner.records[0]['status'] == 'Requesting'
            assert owner.table.topLevelItem(0).text(4)
            assert elapsed < 1
            account.assert_not_called()
            get_job.assert_not_called()
            work, done, _ = workers[0]
            done(work())
            account.assert_called_once_with('test-only')
            get_job.assert_called_once_with('test-only','example')
            request = opener.return_value.open.call_args.args[0]
            assert request.full_url == response.url and not request.has_header('Cookie')
            assert owner.records[0]['status'] == 'Complete'
            assert Path(owner.records[0]['path']).read_bytes() == data
            print(f'Download button to visible queue: {elapsed * 1000:.1f} ms')
    finally:
        owner.shutdown()
        owner.close()
        owner.deleteLater()
        app.processEvents()
