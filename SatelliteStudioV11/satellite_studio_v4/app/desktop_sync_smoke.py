"""Opt-in two-way acceptance check using a separate, visible Codex desktop client.

Run with --desktop-sync-smoke OUTPUT. The coordinator reads ready.json, opens
the indicated chat and sends the single desktop_prompt in the desktop app.
All test state and the project are isolated under OUTPUT by the launcher.
"""
import json
from pathlib import Path
import sys
import time
import traceback
import uuid


def start(app, window, out):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QMessageBox, QTextEdit

    out = Path(out)
    report = {'frozen': bool(getattr(sys, 'frozen', False)), 'checks': []}
    connection = window.agent_connection
    suffix = uuid.uuid4().hex[:8].upper()
    studio_code = 'ST-' + suffix
    desktop_code = 'DT-' + uuid.uuid4().hex[:8].upper()
    title = '데스크톱 동기화 확인 ' + suffix

    def wait(predicate, label, seconds=120):
        deadline = time.monotonic() + seconds
        while not predicate():
            if time.monotonic() >= deadline:
                raise TimeoutError(label)
            QTest.qWait(30)

    def click(widget):
        if not widget.isVisible() or not widget.isEnabled():
            raise RuntimeError('Expected a visible, enabled control: ' + widget.text())
        QTest.mouseClick(widget, Qt.MouseButton.LeftButton)

    def save(file, value):
        tmp = out / (file + '.tmp')
        tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')
        tmp.replace(out / file)

    try:
        window.resize(1250, 825)
        window.hub.name.setText(title)
        click(window.hub.create)
        wait(lambda: connection.in_workspace(), 'Open the fixture workspace')
        if window.project.root.resolve().parent != (out / 'projects').resolve():
            raise RuntimeError('Test project is outside the isolated directory')
        click(connection.badge)
        picker = connection.picker
        click(picker.search)
        click(picker.row)
        session = connection.codex
        wait(lambda: bool(session.thread) and session.state == 'ready', 'Connect the project thread')
        click(picker.chat)
        dock = connection.chat

        def texts(role):
            return [row.toPlainText().strip() for row in dock.history.content.findChildren(QTextEdit)
                    if (getattr(row, 'row_kind', None) in ('assistant', 'Codex') if role == 'assistant'
                        else getattr(row, 'row_kind', None) == role)]

        def ask(text):
            dock.input.setPlainText(text)
            QTest.keyClick(dock.input, Qt.Key.Key_Return)

        studio_prompt = f'연결 확인입니다. 코드 {studio_code}만 답해 주세요.'
        desktop_prompt = f'이번 데스크톱 확인 코드는 {desktop_code}입니다. 앞선 Studio 확인 코드와 이번 코드를 공백으로 이어서 두 코드만 답해 주세요.'
        ask(studio_prompt)
        wait(lambda: session.state == 'ready' and any(studio_code in text for text in texts('assistant')),
             'First Studio answer')
        if texts('user').count(studio_prompt) != 1:
            raise RuntimeError('Local Studio turn is missing or duplicated')
        report['checks'].append('Studio sent a unique prompt and displayed the model reply')
        payload = {'thread_id': session.thread, 'project': title, 'studio_prompt': studio_prompt,
                   'studio_code': studio_code, 'desktop_code': desktop_code, 'desktop_prompt': desktop_prompt}
        save('ready.json', payload)
        dock.grab().save(str(out / '01-studio-message.png'))
        wait(lambda: any(studio_code in text and desktop_code in text for text in texts('assistant')),
             'External desktop user and assistant messages did not reach Studio', 360)
        manual = texts('user').count(desktop_prompt)
        delegated = sum(text.partition('\n')[2] == desktop_prompt for text in texts('delegated'))
        if manual + delegated != 1:
            raise RuntimeError('External prompt is missing, duplicated, or has an unexpected origin')
        report['second_prompt_origin'] = 'delegated' if delegated else 'user'
        report['checks'].append('Desktop continuation and its independent model reply appeared in the open Studio chat')
        dock.grab().save(str(out / '02-desktop-message-in-studio.png'))
        before = len(texts('assistant'))
        file_code = 'FILE-' + uuid.uuid4().hex[:8].upper()
        fixture = window.project.root / 'working' / 'qa-roundtrip' / 'studio-readback.txt'
        fixture.parent.mkdir(parents=True, exist_ok=True)
        fixture.write_text(file_code, encoding='utf-8')
        ask('현재 프로젝트 폴더에서 studio-readback.txt 파일을 찾아 내용을 읽으세요. '
            '직전 데스크톱 메시지의 DT 코드와 파일에서 읽은 FILE 코드를 순서대로 답해 주세요.')
        wait(lambda: session.state == 'ready' and len(texts('assistant')) > before
             and desktop_code in texts('assistant')[-1] and file_code in texts('assistant')[-1],
             'Studio follow-up recalling desktop marker and reading a private project file')
        dock.grab().save(str(out / '03-studio-recalled.png'))
        report.update(status='passed', thread_id=session.thread)
        report['checks'].append('Studio recalled the desktop-only code and returned the contents of a file located under the project')
    except Exception:
        report.update(status='failed', error=traceback.format_exc())
        session = connection.codex
        report['session_state'] = getattr(session, 'state', None)
        report['thread_id'] = getattr(session, 'thread', None)
        report['pending_dialogs'] = [
            {'title': dialog.windowTitle(), 'text': dialog.text(), 'details': dialog.informativeText()}
            for dialog in app.topLevelWidgets() if isinstance(dialog, QMessageBox) and dialog.isVisible()
        ]
        if connection.chat is not None:
            report['last_chat_rows'] = [row.toPlainText()[-700:] for row in
                connection.chat.history.content.findChildren(QTextEdit)][-6:]
        app.setProperty('qaFailure', True)
    finally:
        save('report.json', report)
        connection.disconnect()
        if connection.bridge:
            connection.bridge.shutdown()
        app.quit()
