"""Explicit live Codex acceptance test, contained in the supplied QA folder."""
import hashlib
import json
import os
from pathlib import Path
import sys
import time
import traceback


def isolate(out):
    out.mkdir(parents=True, exist_ok=True)
    for folder in ('local', 'projects'):
        (out / folder).mkdir(exist_ok=True)
    os.environ['LOCALAPPDATA'] = str(out / 'local')
    os.environ['SATELLITE_STUDIO_PROJECT_ROOT'] = str(out / 'projects')


def isolate_bootstrap_settings(out):
    from PySide6.QtCore import QSettings
    from satellite_studio_v4.platform import insar_adapter

    class TestSettings(QSettings):
        def __init__(self, *_):
            super().__init__(str(out / 'bootstrap.ini'), QSettings.Format.IniFormat)

        def value(self, key, *args, **kwargs):
            if key == 'results':
                return ''
            return super().value(key, *args, **kwargs)

    insar_adapter.BootstrapSettings = TestSettings


def start(app, window, out):
    from PySide6.QtCore import QPoint, Qt, QTimer
    from PySide6.QtTest import QTest

    connection = window.agent_connection
    report = {'frozen': bool(getattr(sys, 'frozen', False)), 'checks': []}

    def require(condition, message):
        if not condition:
            raise AssertionError(message)

    def wait(predicate, description, seconds=90):
        deadline = time.monotonic() + seconds
        while not predicate():
            if time.monotonic() >= deadline:
                raise TimeoutError(description + ' (' + connection.codex.state + ')')
            QTest.qWait(30)

    def click(widget):
        require(widget.isVisible() and widget.isEnabled(), 'Control unavailable: ' + widget.text())
        QTest.mouseClick(widget, Qt.MouseButton.LeftButton)

    def capture(widget, name):
        require(widget.grab().save(str(out / (name + '.png'))), 'Could not capture ' + name)

    reopen = '--verify-chat-reopen' in sys.argv
    checkpoint = out / 'chat-fixture.json'
    projects = (out / 'projects').resolve()

    def verify_hub():
        require(window.shell.currentWidget() is window.hub, 'Expected project hub')
        require(not window.menuBar().isVisible(), 'Empty workspace menu row visible on hub')
        require(not connection.badge.isVisible() and not window.engine_connection_badge.isVisible(),
                'Workspace badges visible on hub')
        require(not connection.picker or not connection.picker.isVisible(), 'Picker visible on hub')
        require(not connection.chat or not connection.chat.isVisible(), 'Chat visible on hub')

    def open_fixture(name, *, create):
        folder = (projects / name).resolve()
        require(folder.parent == projects, 'Fixture outside private library')
        if create:
            window.hub.name.setText(name)
            click(window.hub.create)
        else:
            require((folder / 'project.json').is_file(), 'Fixture project missing')
            window.load_project(str(folder / 'project.json'))
        wait(lambda: connection.in_workspace() and window.project.root.resolve() == folder, 'Open QA project')
        require(connection.badge.isVisible() and window.engine_connection_badge.isVisible(), 'Missing workspace badges')

    def open_chat():
        click(connection.badge)
        picker = connection.picker
        wait(lambda: picker.chat.isEnabled(), 'Workspace chat available')
        click(picker.chat)
        dock = connection.chat
        require(dock.isFloating() and dock.isVisible(), 'Chat did not open as a separate window')
        return dock

    def history_digest(dock):
        return hashlib.sha256(dock.history.toPlainText().strip().encode('utf-8')).hexdigest()

    try:
        require(Path(window.state.fileName()).resolve() == (out / 'ui.ini').resolve(), 'QA settings are not isolated')
        require(window.project is None, 'Expected fresh startup')
        window.resize(1420, 880)
        QTest.qWait(130)
        verify_hub()
        capture(window, '01-home')
        report['checks'].append('Hub has no agent control, engine badge, chat or empty header')
        saved = json.loads(checkpoint.read_text(encoding='utf-8')) if reopen else {}
        run = saved['run'] if reopen else str(time.time_ns())
        require(isinstance(run, str) and run.isdecimal() and len(run) < 24, 'Invalid QA fixture')
        name = 'Studio QA A ' + run
        second_name = 'Studio QA B ' + run
        marker_a, marker_b = 'ALPHA-' + run[-8:], 'BRAVO-' + run[-8:]
        draft_a = '저장할 초안 ' + marker_a
        open_fixture(name, create=not reopen)
        QTest.qWait(150)
        capture(window, '02-workspace')
        click(connection.badge)
        picker = connection.picker
        click(picker.search)
        require(bool(picker.path), 'Codex executable was not discovered')
        click(picker.row)
        session = connection.codex
        wait(lambda: session.state == 'login_required' or (session.state == 'ready' and session.thread),
             'Codex authentication and project thread')
        require(session.state == 'ready' and not picker.row.icon().isNull(), 'Codex must already be signed in')
        require(picker.chat.isEnabled(), 'Expected enabled chat action on workspace')
        capture(picker, '02a-workspace-connected')
        click(picker.chat)
        dock = connection.chat
        require(dock.isFloating(), 'Chat did not open in a separate window')
        wait(lambda: bool(session.models) and dock.model_button.isEnabled(), 'Model list')
        selected = next((m for m in session.models if m['isDefault']), session.models[0])
        selection = []

        def choose_model():
            for action in dock.model_menu.actions()[1:]:
                if action.text() == selected['displayName']:
                    QTest.mouseClick(dock.model_menu, Qt.MouseButton.LeftButton,
                                     pos=dock.model_menu.actionGeometry(action).center())
                    selection.append(action.text())
                    return
            dock.model_menu.close()

        QTimer.singleShot(150, choose_model)
        click(dock.model_button)
        wait(lambda: bool(selection) and session.model == selected['id'], 'Select model', 10)
        report['model'] = session.model
        capture(dock, '02-new-chat')
        report['checks'].append('Workspace active, chat floated, installed model selected')
        replies, activity, completed = [], [], []
        session.message_delta.connect(replies.append)
        session.progress.connect(lambda _, kind, label, detail, state: activity.append((kind, state)))
        session.turn_finished.connect(lambda: completed.append(True))
        def ask(message):
            activity.clear()
            replies.clear()
            completed.clear()
            dock.input.setPlainText(message)
            QTest.keyClick(dock.input, Qt.Key.Key_Return)
            require(message in dock.history.toPlainText(), 'Submitted message missing')

        if reopen:
            require(session.thread == saved['thread'], 'Fresh process did not resume original Codex thread')
            require(history_digest(dock) == saved['transcript'], 'Cold-restored transcript differs')
            require(dock.input.toPlainText() == draft_a, 'Cold-restored draft differs')
            capture(dock, '09-restarted')
            ask('이 프로젝트의 첫 번째 메시지에 적힌 A 확인 코드를 그대로 답해 주세요.')
            wait(lambda: bool(completed), 'History follow-up', 120)
            require(marker_a in ''.join(replies) and marker_b not in ''.join(replies),
                    'Codex did not recall the project-specific verification code')
            capture(dock, '10-recalled')
            report['checks'].append('Fresh process restored the same server thread and exact transcript; model recalled A code')
            report['status'] = 'passed'
            return

        prompt = f'A 확인 코드는 {marker_a}입니다. Studio 상태 도구로 현재 프로젝트 이름을 확인하고 이름만 답해 주세요.'
        started = time.monotonic()
        ask(prompt)
        report['local_echo_s'] = round(time.monotonic()-started, 3)
        wait(lambda: bool(activity) or bool(completed), 'Streaming response')
        report['first_event_s'] = round(time.monotonic()-started, 3)
        capture(dock, '03-progress')
        wait(lambda: bool(completed), 'Final response', 120)
        require(any(kind == 'tool' for kind, _ in activity), 'No Studio tool event')
        require(name in ''.join(replies), 'Response missing the actual project name')
        report['turn_complete_s'] = round(time.monotonic()-started, 3)
        QTest.qWait(180)
        capture(dock, '04-answer')
        report['activity'] = list(activity)
        report['checks'].append('Real tool call, progress and final project name rendered')
        click(dock.float_button)
        wait(lambda: not dock.isFloating(), 'Dock chat')
        def bubble_fits():
            bubble = dock.history.bubbles[0]
            viewport = dock.history.viewport()
            origin = bubble.mapTo(viewport, QPoint())
            return origin.x() >= 0 and origin.x() + bubble.width() <= viewport.width() + 1
        wait(bubble_fits, 'Fit message to dock width', 5)
        QTest.qWait(150)
        capture(window, '05-docked')
        thread_a = session.thread
        transcript_a = history_digest(dock)
        dock.input.setPlainText(draft_a)
        click(connection.badge)
        window.show_launcher()
        wait(lambda: not dock.isVisible() and not picker.isVisible(), 'Hide workspace chat and picker on hub')
        verify_hub()
        open_fixture(second_name, create=True)
        wait(lambda: session.state == 'ready' and session.thread and session.thread != thread_a, 'Start independent B thread')
        dock = open_chat()
        require(marker_a not in dock.history.toPlainText(), 'B contains A messages')
        require(not dock.input.toPlainText(), 'B contains A draft')
        ask(f'B 확인 코드 {marker_b}만 그대로 답해 주세요.')
        wait(lambda: bool(completed), 'B response', 120)
        require(marker_b in ''.join(replies), 'No private B response')
        capture(dock, '07-project-b')
        open_fixture(name, create=False)
        wait(lambda: session.state == 'ready' and session.thread == thread_a, 'Resume A after B')
        dock = open_chat()
        require(marker_b not in dock.history.toPlainText(), 'B transcript leaked into A')
        require(history_digest(dock) == transcript_a, 'Restored A transcript differs')
        require(dock.input.toPlainText() == draft_a, 'A draft not restored')
        capture(dock, '08-returned-to-a')
        checkpoint.write_text(json.dumps(dict(run=run, thread=thread_a, transcript=transcript_a)), encoding='utf-8')
        report['checks'].append('A to B to A restored original server thread and transcript; B remained isolated')
        report['status'] = 'passed'
    except Exception:
        report.update(status='failed', error=traceback.format_exc())
        app.setProperty('qaFailure', True)
        window.grab().save(str(out / 'failed.png'))
    finally:
        try:
            connection.disconnect()
            if connection.bridge:
                connection.bridge.shutdown()
        finally:
            (out / ('restart-report.json' if reopen else 'report.json')).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
            app.quit()
