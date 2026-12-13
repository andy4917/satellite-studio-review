"""Protocol regression tests use a real isolated Studio bridge and no model traffic."""
import os
import time
from types import SimpleNamespace

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import pytest
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication, QMainWindow

from satellite_studio_v4.app.codex_session import CodexSession, project_key
from satellite_studio_v4.app.live_control import start


@pytest.fixture
def client(tmp_path):
    app = QApplication.instance() or QApplication([])
    win = QMainWindow()
    win.insar = None
    win.project = SimpleNamespace(path=tmp_path/'alpha'/'project.json', data={'id': 'a'})
    win.state = QSettings(str(tmp_path/'state.ini'), QSettings.Format.IniFormat)
    win.shell = SimpleNamespace(currentIndex=lambda: 1)
    start(win, tmp_path / 'control', tmp_path / 'projects')
    session = CodexSession(win)
    sent = []
    session._write = sent.append
    session._account({'account': {'type': 'chatgpt'}})
    session._handle({'id': sent[-1]['id'], 'result': {'thread': {'id': 'example'}, 'model': 'base'}})
    assert sent[-1]['method'] == 'thread/name/set'
    session._handle({'id': sent[-1]['id'], 'result': {}})
    sent.clear()
    yield session, sent
    session.disconnect_agent()
    win._live_control.shutdown()
    win.deleteLater()
    app.processEvents()


def event(client, method, **payload):
    client._handle({'method': method, 'params': {'threadId': 'example', 'turnId': 'turn', **payload}})


def test_selected_model_and_default_apply_to_next_turn(client):
    c, sent = client
    c.models = [{'id': 'other'}]
    assert not c.set_model('invented')
    assert c.set_model('other')
    assert c.send('first')
    assert sent[-1]['params']['model'] == 'other'
    assert not c.send('duplicate')
    event(c, 'turn/completed', turn={'status': 'completed'})
    assert c.set_model('')
    c.send('second')
    assert sent[-1]['params']['model'] == 'base'


def test_home_only_allows_connection_and_rejects_late_tools(client):
    c, sent = client
    c.window.shell.currentIndex = lambda: 0
    assert not c.send('try from home') and c.state == 'ready'
    assert not sent
    c.window.shell.currentIndex = lambda: 1
    c.sync_project()
    assert sent[-1]['method'] == 'thread/read'
    c._handle({'id': sent[-1]['id'], 'result': {'thread': {'id': 'example'}, 'model': 'base'}})
    assert c.send('from editor')
    c.window.shell.currentIndex = lambda: 0
    c._tool(5, dict(threadId=c.thread, tool='studio_list_projects', arguments={}))
    assert not sent[-1]['result']['success']
    assert c.bridge.client_id == c.client_id
    c.window.shell.currentIndex = lambda: 1
    c.window.project = None
    c._tool(6, dict(threadId=c.thread, tool='studio_status', arguments={}))
    assert not sent[-1]['result']['success']


def test_catalog_paginates_and_deduplicates_whitelisted_models(client):
    c, sent = client
    c._model_page(None, {}, set())
    c._handle(dict(id=sent[-1]['id'], result=dict(data=[dict(model='one', hidden=False)],
                                                nextCursor='next')))
    assert sent[-1]['params']['cursor'] == 'next'
    c._handle(dict(id=sent[-1]['id'], result=dict(data=[dict(model='one'), dict(model='hide', hidden=True),
                                                       dict(model='two', displayName='Two', isDefault=True)])))
    assert [m['id'] for m in c.models] == ['one', 'two']
    assert c.models[-1]['isDefault']


def test_sleep_expiry_recovery_and_explicit_disconnect_cancel_retry(client):
    c, sent = client
    c.bridge.lease_deadline = time.monotonic() - 120
    c._heartbeat()
    assert c.bridge.client_id == c.client_id
    c._transport_lost('temporarily offline')
    assert c.state == 'connecting' and c.retry.isActive() and c.resume_id == 'example'
    assert not any(m.get('method') == 'turn/start' for m in sent)
    c.disconnect_agent()
    assert not c.retry.isActive() and not c.resume_id


def test_public_progress_is_ordered_distinct_from_answer_and_redacts_private_events(client):
    c, sent = client
    progress, answer = [], []
    c.progress.connect(lambda *row: progress.append(row))
    c.message_delta.connect(answer.append)
    c.send('inspect')
    event(c, 'turn/started', turn={'id': 'turn'})
    event(c, 'item/started', item={'type': 'agentMessage', 'phase': 'commentary', 'id': 'intro'})
    event(c, 'item/agentMessage/delta', itemId='intro', delta='Looking')
    event(c, 'item/agentMessage/delta', itemId='intro', delta=' now')
    event(c, 'item/completed', item={'type': 'agentMessage', 'phase': 'commentary', 'id': 'intro', 'text': 'Looking now'})
    event(c, 'item/completed', item={'type': 'reasoning', 'id': 'internal', 'content': ['private']})
    event(c, 'turn/plan/updated', plan=[{'step': 'Inspect', 'status': 'inProgress'}])
    event(c, 'item/started', item={'id': 'tool', 'type': 'dynamicToolCall', 'tool': 'studio_status'})
    c._tool(42, dict(threadId=c.thread, callId='tool', tool='studio_status', arguments={}))
    assert sent[-1]['result']['success']
    event(c, 'item/completed', item={'id': 'tool', 'type': 'dynamicToolCall',
                                     'tool': 'studio_status', 'success': True})
    event(c, 'item/completed', item={'id': 'cmd', 'type': 'commandExecution',
                                     'command': 'tool --token sensitive', 'aggregatedOutput': 'fixture output', 'exitCode': 0})
    event(c, 'item/agentMessage/delta', itemId='reply', delta='home')
    event(c, 'item/completed', item={'type': 'agentMessage', 'phase': 'final_answer', 'id': 'reply', 'text': 'home'})
    event(c, 'turn/completed', turn={'status': 'completed'})
    assert answer == ['home']
    assert 'private' not in repr(progress)
    assert 'fixture output' in repr(progress)
    assert 'sensitive' not in repr(progress) and 'tool --token [redacted]' in repr(progress)
    assert [e[-1] for e in progress if e[0] == 'turn/tool'] == ['running', 'done']
    assert [e[3] for e in progress if e[0] == 'turn/intro'] == ['', 'Looking', 'Looking now', 'Looking now']
    assert [e[-1] for e in progress if e[1] == 'plan'] == ['running', 'done']


def test_foreign_tool_and_interrupt_never_escape_selected_thread(client):
    c, sent = client
    c.send('inspect')
    c._tool(3, dict(threadId='foreign', callId='test', tool='studio_status', arguments={}))
    assert not sent[-1]['result']['success']
    c._tool(4, dict(threadId='example', callId='test', tool='shell', arguments={}))
    assert not sent[-1]['result']['success']
    c.interrupt()
    assert not any(m.get('method') == 'turn/interrupt' for m in sent)
    c._turn_started({'turn': {'id': 'turn'}})
    assert sent[-1]['method'] == 'turn/interrupt'
    c.interrupt()
    assert len([m for m in sent if m.get('method') == 'turn/interrupt']) == 1


def test_project_switch_interrupts_then_changes_thread_and_rejects_late_work(client, tmp_path):
    c, sent = client
    a = c.window.project
    b = SimpleNamespace(path=tmp_path/'beta'/'project.json', data={'id': 'b'})
    assert c.send('first')
    c._handle({'id': sent[-1]['id'], 'result': {'turn': {'id': 'turn'}}})
    c.window.project = b
    c.sync_project()
    assert sent[-1]['method'] == 'turn/interrupt'
    answers = []
    c.message_delta.connect(answers.append)
    event(c, 'item/agentMessage/delta', itemId='late', delta='A only')
    c._tool(42, dict(threadId='example', tool='studio_open_project', arguments={'name': 'other'}))
    assert not sent[-1]['result']['success'] and answers == []
    event(c, 'turn/completed', turn={'status': 'interrupted'})
    assert sent[-1]['method'] == 'thread/start'
    c._handle({'id': sent[-1]['id'], 'result': {'thread': {'id': 'thread-b'}}})
    c._handle({'id': sent[-1]['id'], 'result': {}})
    assert c.state == 'ready' and c.thread == 'thread-b'
    c.window.project = a
    c.sync_project()
    assert sent[-1]['method'] == 'thread/read' and sent[-1]['params']['threadId'] == 'example'


def test_project_identity_survives_rename_and_distinguishes_copied_folder(client, tmp_path):
    c, _ = client
    original = tmp_path/'original'
    original.mkdir()
    c.window.project = SimpleNamespace(path=original/'project.json', data={'id': 'same-guid'})
    key = project_key(c.window)
    renamed = tmp_path/'renamed'
    original.rename(renamed)
    c.window.project.path = renamed/'project.json'
    assert project_key(c.window) == key
    original.mkdir()
    c.window.project.path = original/'project.json'
    assert project_key(c.window) != key


def test_desktop_writer_holds_message_locally_until_studio_claims_same_thread(client):
    c, sent = client
    c.owns_writer = False
    c.process = object()
    committed = []
    c.input_committed.connect(lambda key, text: committed.append((key, text)))
    try:
        assert c.send('studio request')
        c._handle(dict(id=sent[-1]['id'], error=dict(code=-32600, message='already has an active writer')))
        assert c.waiting_for_writer and c.submission and not committed
        assert not any(m['method'] == 'thread/queue/add' for m in sent)
        c._claim_submission()
        req = sent[-1]
        assert req['method'] == 'thread/resume'
        c._handle(dict(id=req['id'], result=dict(thread={'id':'example'})))
        run = sent[-1]
        assert run['method'] == 'turn/start' and not committed
        c._handle(dict(id=run['id'], result=dict(turn={'id':'active'})))
        assert committed == [(c.current_project_key,'studio request')] and c.can_steer()
        assert c.steer('add one more file')
        steer = sent[-1]
        assert steer['method'] == 'turn/steer' and steer['params']['expectedTurnId'] == 'active'
        assert not c.steer('duplicate') and len(committed) == 1
        c._handle(dict(id=steer['id'], result=dict(turnId='active')))
        assert committed[-1][1] == 'add one more file'
    finally:
        c.process = None


def test_cancel_held_message_never_dispatches(client):
    c, sent = client
    c.owns_writer = False
    assert c.send('keep in draft')
    c._handle(dict(id=sent[-1]['id'], error=dict(code=-32600, message='already has an active writer')))
    c.interrupt()
    c._claim_submission()
    assert c.state == 'ready' and not c.writer_retry.isActive()
    assert not any(m['method'] in ('turn/start','turn/steer','thread/queue/add') for m in sent)


def test_old_dynamic_tool_cannot_act_while_another_writer_owns_the_turn(client):
    c, sent = client
    c.owns_writer = False
    c.send('wait here')
    c._tool(64, dict(threadId=c.thread, tool='studio_status', arguments={}))
    assert sent[-1]['id'] == 64 and not sent[-1]['result']['success']


def test_delegated_desktop_messages_are_distinct_from_user_input_and_shell_output():
    from satellite_studio_v4.app.codex_shared import transcript_rows
    envelope = ('<codex_delegation><source_thread_id>01a22a6a-d1b2-7313-b859-3907905eb050'
                '</source_thread_id><input>Inspect A &amp; B</input></codex_delegation>')
    command = dict(id='i', type='functionCallOutput', name='send_message_to_thread',
                   namespace='codex_app', output=envelope)
    items = [command, dict(command, id='j', namespace='arbitrary'), dict(command, id='k', output='raw'),
             dict(command, id='l', output='<!DOCTYPE payload>'+envelope),
             dict(id='user', type='userMessage', content=[dict(type='text', text='typed')])]
    rows = transcript_rows([dict(id='t',items=items)], lambda ko,en:en, {}, {})
    assert list(rows.values()) == [('delegated','Forwarded from another Codex chat\nInspect A & B'),('user','typed')]


def test_external_reader_marks_uncertain_live_turn_and_real_approval(client):
    c,sent = client
    c.owns_writer = False
    c.process = object()
    try:
        seen = []
        c.external_status_changed.connect(lambda: seen.append(c.shared_history.external_status))
        def poll(turn, status):
            c.shared_history.poll()
            req = sent[-1]
            assert req['method']=='thread/turns/list'
            c._handle(dict(id=req['id'],result=dict(data=[turn],nextCursor=None)))
            if status:
                assert sent[-1]['method']=='thread/read'
                c._handle(dict(id=sent[-1]['id'],result=dict(thread={'status':status})))
        # Real cross-process Codex snapshots represent an active foreign turn this way.
        turn=dict(id='turn',status='interrupted',completedAt=None,error=None,items=[])
        poll(turn, {'type':'notLoaded'})
        assert seen[-1] == 'unconfirmed'
        poll(turn, {'type':'active','activeFlags':['waitingOnApproval']})
        assert seen[-1] == 'approval'
        poll(dict(turn,status='inProgress'), {'type':'active','activeFlags':['waitingOnUserInput']})
        assert seen[-1] == 'input'
        poll(dict(turn,completedAt=123), None)
        assert seen[-1] == ''
    finally:
        c.process = None


@pytest.mark.parametrize("marker", ["", "example"])
def test_legacy_thread_upgrades_context_in_place_once(client, marker):
    c, sent = client
    key = c.current_project_key
    c.settings.setValue(f'codex/projects/{key}/workspace_context', marker)
    c.thread = c.bound_project_key = ''
    c.owns_writer = False
    c._start_thread()
    request = sent[-1]
    assert request['method'] == 'thread/resume' and request['params']['threadId'] == 'example'
    assert request['params']['sandbox'] == 'workspace-write'
    c._handle(dict(id=request['id'], result=dict(thread={'id': 'example'})))
    update = sent[-1]
    assert update['method'] == 'thread/inject_items' and update['params']['items'][0]['role'] == 'developer'
    c._handle(dict(id=update['id'], result={}))
    assert c._current_context(key, 'example')
    c.thread = c.bound_project_key = ''
    c.owns_writer = False
    c._start_thread()
    assert sent[-1]['method'] == 'thread/read'
    assert not any(m['method'] in ('turn/start', 'thread/start') for m in sent)

@pytest.mark.parametrize('during_send', [False, True])
def test_recover_missing_empty_chat(client, tmp_path, monkeypatch, during_send):
    c, sent = client
    monkeypatch.setenv('LOCALAPPDATA', str(tmp_path))
    c.owns_writer = False
    if during_send:
        assert c.send('first message')
        assert sent[-1]['method'] == 'thread/resume'
    else:
        c.thread = ''
        c._start_thread()
        assert sent[-1]['method'] == 'thread/read'
    c._handle(dict(id=sent[-1]['id'], error=dict(message='no rollout found for thread id example')))
    assert sent[-1]['method'] == 'thread/start'
    c._handle(dict(id=sent[-1]['id'], result=dict(thread=dict(id='replacement'))))
    c._handle(dict(id=sent[-1]['id'], result={}))
    if not during_send:
        assert c.send('first message')
    turns = [m['params'] for m in sent if m.get('method') == 'turn/start']
    assert len(turns) == 1 and turns[0]['threadId'] == 'replacement'
    assert turns[0]['input'][0]['text'] == 'first message'


def test_missing_chat_with_existing_history_is_preserved(client, tmp_path, monkeypatch):
    from satellite_studio_v4.app.chat_archive import ChatArchive
    c, sent = client
    monkeypatch.setenv('LOCALAPPDATA', str(tmp_path))
    assert ChatArchive().reconcile(c.current_project_key, [], {'answer': ('Codex', 'previous reply')})
    c.owns_writer = False
    assert c.send('continue')
    c._handle(dict(id=sent[-1]['id'], error=dict(message='no rollout found for thread id example')))
    assert c.thread == 'example'
    assert not any(m['method'] == 'thread/start' for m in sent)
