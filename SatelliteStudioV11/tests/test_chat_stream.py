from collections import deque
import json
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QCoreApplication, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QLabel

from test_codex_session import client
from satellite_studio_v4.app.codex_chat import ChatDock


@pytest.fixture
def dock(client, tmp_path, monkeypatch):
    monkeypatch.setenv('LOCALAPPDATA', str(tmp_path))
    session, _ = client
    session.window.project.root = tmp_path
    connection = SimpleNamespace(codex=session, window=session.window, text=session._tr,
                                 open_desktop_chat=lambda: None, in_workspace=lambda: True)
    dock = ChatDock(connection)
    session.window.addDockWidget(Qt.RightDockWidgetArea, dock)
    session.window.resize(520, 400)
    session.window.show()
    QCoreApplication.processEvents()
    yield dock
    dock.save_timer.stop()
    dock.text_flush.stop()
    session.window.hide()


def test_first_delta_and_burst_reach_one_document(dock):
    dock.append_delta('첫')
    body = dock.reply_body
    assert body.document().toPlainText() == '첫'
    chunks = [' 한글 ', 'e\u0301', '👩🏽‍💻', '\n'] * 40
    for text in chunks:
        dock.append_delta(text)
    assert body.document().toPlainText() == '첫' and dock.text_flush.isActive()
    dock.flush_text()
    assert body.toPlainText() == '첫' + ''.join(chunks)
    assert not dock.text_flush.isActive()


def test_reconcile_keeps_live_rows_and_restores_archive_order(dock):
    dock.input_committed(dock.project_key, '자료를 확인해줘')
    dock.show_progress('t/a', 'operation', '자료 검색', '', 'done')
    dock.show_progress('t/b', 'operation', '자료 검색', '', 'failed')
    dock.show_progress('t/c', 'operation', '자료 검색', '', 'done')
    dock.append_delta('찾았습니다.')
    dock.finish_turn()
    bodies = list(dock.displayed_rows.values())
    rows = {key: (body.row_kind, body.toPlainText())
            for key, body in zip(('t/user', 't/a', 't/b', 't/c', 't/answer'), bodies)}
    group = bodies[1].activity_group
    assert group.toggle.text() == '작업 내역 3개 · 1개 실패'
    assert '2개 완료' in group.toggle.toolTip()
    group.toggle.setChecked(True)
    dock.reconcile_history(dock.project_key, rows)
    assert list(dock.displayed_rows.values()) == bodies
    assert group.toggle.isChecked()
    assert list(dock.archive.load(dock.project_key)[0].items()) == list(rows.items())


def test_remote_reply_appends_and_then_finalizes_in_place(dock):
    history = dock.session.shared_history
    history.turns['t'] = {'id': 't', 'status': 'inProgress'}
    dock.reconcile_history(dock.project_key, {'t/msg': ('Codex', '자료를 ')})
    body = dock.displayed_rows['t/msg']
    dock.reconcile_history(dock.project_key, {'t/msg': ('Codex', '자료를 **확인**했습니다.')})
    assert body is dock.displayed_rows['t/msg'] and body.remote_stream
    history.turns['t']['status'] = 'completed'
    dock.reconcile_history(dock.project_key, {'t/msg': ('Codex', '자료를 **확인**했습니다.')})
    assert body.toPlainText() == '자료를 **확인**했습니다.'
    assert body.document().toPlainText() == '자료를 확인했습니다.' and not body.remote_stream


def test_follow_animation_releases_to_reader(dock):
    history = dock.history
    history.show()
    dock.resize(360, 300)
    for _ in range(12):
        label = QLabel('row')
        label.setFixedHeight(60)
        history.add_row(label)
    QTest.qWait(30)
    bar = history.verticalScrollBar()
    assert bar.maximum() and bar.value() == bar.maximum()
    history.streaming()
    label = QLabel('extra')
    label.setFixedHeight(26)
    history.add_row(label)
    QCoreApplication.processEvents()
    QTest.qWait(95)
    assert bar.value() == bar.maximum()
    history.streaming()
    label.setFixedHeight(49)
    QCoreApplication.processEvents()
    bar.setValue(50)
    QTest.qWait(95)
    assert bar.value() == 50 and not history.follow


def test_transport_yields_and_drains_buffer_in_order(client, monkeypatch):
    from satellite_studio_v4.app import codex_session
    session, _ = client
    lines = deque(json.dumps({'test': i}).encode() for i in range(90))
    pipe = SimpleNamespace(canReadLine=lambda: bool(lines), readLine=lines.popleft)
    times = iter(i * .004 for i in range(200))
    monkeypatch.setattr(codex_session, 'monotonic', lambda: next(times))
    received = []
    session.process = pipe
    session._handle = lambda message: received.append(message['test'])
    try:
        session._read(pipe)
        assert 0 < len(received) < 90
        for _ in range(100):
            QCoreApplication.processEvents()
        assert received == list(range(90))
    finally:
        session.process = None


def test_process_exit_flushes_remaining_complete_records(client, monkeypatch):
    session, _ = client
    lines = deque([b'{"final":true}'])
    pipe = SimpleNamespace(canReadLine=lambda: bool(lines), readLine=lines.popleft)
    callbacks = []
    session.process = session._queued_reader = pipe
    monkeypatch.setattr(session, '_handle', lambda message: callbacks.append(message['final']))
    monkeypatch.setattr(session, '_transport_lost', lambda reason: callbacks.append('closed'))
    try:
        session._finished_reading(pipe)
        assert callbacks == [True, 'closed'] and not lines
    finally:
        session.process = None
