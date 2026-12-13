"""Download persistence, session transitions and ZIP verification with local fixtures."""
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QApplication

from satellite_studio_v4.platform import catalog_downloads as catalog, hyp3_transfer, qt_tasks, research_files
from satellite_studio_v4.platform.data_research import DataResearch
from satellite_studio_v4.platform.project import Project
from satellite_studio_v4.platform.research_export_controls import export_selection, verified_sources


@pytest.fixture
def panel(monkeypatch):
    app=QApplication.instance() or QApplication([])
    widget=DataResearch()
    monkeypatch.setattr(qt_tasks,'defer',lambda *args:None)
    monkeypatch.setattr(widget.hyp3,'refresh',lambda *args,**kw:None)
    yield widget
    widget.shutdown()
    widget.deleteLater()
    app.processEvents()


@pytest.mark.parametrize('bad',[b'{"incomplete"',b'{}',b'[{}]',
    b'[{"id":"a","name":"n","path":"p","status":"Complete","received":"bad"}]'])
def test_unreadable_journal_survives_open_save_and_close(panel,tmp_path,bad):
    project=Project.create(tmp_path/'project','Downloads','insar')
    path=project.root/'working/research-downloads.json'
    path.write_bytes(bad)
    panel.bind_project(project)
    assert panel.download_read_only and str(path) in panel.summary.text()
    assert not panel.queue_catalog([{}])
    panel.save()
    panel.shutdown()
    assert path.read_bytes()==bad


def immediate(work,done,failed):
    try:result=work()
    except Exception as exc:failed(str(exc))
    else:done(result)


def test_verified_zip_removed_after_extraction_can_still_be_exported(panel,tmp_path,monkeypatch):
    monkeypatch.setattr(catalog,'background',immediate)
    project=Project.create(tmp_path/'project','Extracted','insar')
    path=project.root/'downloads'/'pair.zip'
    with zipfile.ZipFile(path,'w') as archive:archive.writestr('tile.dat','tile')
    source=Path(research_files.extract_products([path],tmp_path/'extracted')[0])
    record=dict(id='d',name='pair.zip',path=str(path),status='Missing',extracted=str(source),
                **research_files.verify_file(path))
    from satellite_studio_v4.platform.persistence import write_json
    write_json(project.root/'working/research-downloads.json',[record])
    path.unlink()
    panel.bind_project(project)
    for deep in (False,True):
        panel.refresh_downloads(deep=deep)
        assert panel.records[0]['status']=='Extracted'
        assert verified_sources(export_selection(panel.records),lambda:False,lambda *_:None)==[source]
    (source/'tile.dat').unlink()
    panel.refresh_downloads(deep=True)
    assert panel.records[0]['status']=='Missing'


def test_rejected_expired_session_defers_all_rows_until_owner_is_verified(panel,monkeypatch):
    rows=[dict(id=str(i),name=f'{i}.zip',path=f'{i}.zip',status='Queued',source='hyp3',native=True,account_id='owner')
          for i in range(3)]
    panel.records.extend(rows)
    for r in rows:panel.add_row(r)
    panel._asf_session_cookie='old-cookie'
    panel.hyp3.account_id='owner'
    calls=[]
    def fake(record,cookie,control):
        calls.append((record['id'],cookie))
        if cookie=='old-cookie':raise catalog.Unauthorized('expired')
        return dict(sha256='ok')
    monkeypatch.setattr(catalog.hyp3_transfer,'transfer',fake)
    monkeypatch.setattr(catalog,'background',immediate)
    panel.pump_catalog()
    assert calls==[('0','old-cookie')]
    assert all(r['status']==catalog.WAITING_FOR_ACCOUNT for r in rows)
    panel._asf_session_cookie='other-cookie'
    panel.hyp3.account_id='other-account'
    panel.asf_account_verified('other-cookie','other-account')
    assert len(calls)==1
    panel._asf_session_cookie='new-cookie'
    panel.hyp3.account_id='owner'
    panel.asf_account_verified('new-cookie','owner')
    panel.pump_catalog()
    panel.pump_catalog()
    assert all(r['status']=='Complete' for r in rows)
    assert calls[1:]==[(r['id'],'new-cookie') for r in rows]


def test_cancel_after_verification_before_gui_callback_wins(panel,monkeypatch):
    r=dict(id='active',name='a.zip',path='a.zip',status='Queued',source='hyp3',native=True,account_id='owner')
    panel.records.append(r)
    panel.add_row(r)
    panel._asf_session_cookie='c'
    panel.hyp3.account_id='owner'
    callbacks=[]
    monkeypatch.setattr(catalog,'background',lambda work,done,failed:callbacks.append(done))
    panel.pump_catalog()
    monkeypatch.setattr(panel,'selected',lambda:[r])
    panel.cancel_selected()
    callbacks[0]({'sha256':'ignored'})
    assert r['status']=='Cancelled' and 'sha256' not in r


def test_cancel_during_zip_crc_stops_before_next_member(tmp_path,monkeypatch):
    path=tmp_path/'a.zip'
    with zipfile.ZipFile(path,'w') as archive:
        archive.writestr('large',b'0'*(3*1024*1024))
        archive.writestr('next',b'1')
    seen=[]
    open_member=zipfile.ZipFile.open
    def trace(archive,name,*args,**kw):
        seen.append(name.filename)
        return open_member(archive,name,*args,**kw)
    monkeypatch.setattr(zipfile.ZipFile,'open',trace)
    control=hyp3_transfer.Control()
    def check():
        if seen:control.cancelled=True
        control.check()
    with pytest.raises(hyp3_transfer.Cancelled):research_files.verify_file(path,file_kind='zip',check=check)
    assert seen==['large']


def test_catalog_queue_save_failure_does_not_publish_or_reuse_unwritten_rows(panel,tmp_path,monkeypatch):
    panel.project=SimpleNamespace(data={})
    panel.folder.setText(str(tmp_path))
    old=dict(id='old',result_id='result1',status='Failed',path='old.zip',name='old.zip',erased=True)
    panel.records.append(old)
    panel.add_row(old)
    before=dict(old)
    tasks=[dict(source='hyp3',name='a.zip',result_id='result1',catalog_url='https://datapool.asf.alaska.edu/a.zip'),
           dict(source='hyp3',name='b.zip',result_id='result2',catalog_url='https://datapool.asf.alaska.edu/b.zip')]
    pumped=[]
    monkeypatch.setattr(panel,'pump_catalog',lambda:pumped.append(True))
    def disk_full():raise OSError('disk full')
    monkeypatch.setattr(panel,'save',disk_full)
    assert panel.queue_catalog(tasks) is False
    assert panel.records==[before] and panel.table.topLevelItemCount()==1 and not pumped
    monkeypatch.setattr(panel,'save',lambda:None)
    assert panel.queue_catalog(tasks) is True
    assert [r['result_id'] for r in panel.records]==['result1','result2'] and len(pumped)==1
    panel.project=None
