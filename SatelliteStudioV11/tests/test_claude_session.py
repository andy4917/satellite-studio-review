"""Claude Code connection: stream-json protocol, approvals, chat layout and images. No model traffic."""
import json
import os
import sys
import time
from types import SimpleNamespace

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import pytest
from PySide6.QtCore import QCoreApplication, QSettings, Qt
from PySide6.QtGui import QImage, QTextDocument
from PySide6.QtWidgets import QApplication, QMainWindow

from satellite_studio_v4.app.claude_session import (ALLOWED_TOOLS, ClaudeSession, find_claude, tool_label,
                                                    valid_claude)
from satellite_studio_v4.app.live_control import start


def _window(tmp_path):
    app = QApplication.instance() or QApplication([])
    win = QMainWindow()
    win.insar = None
    (tmp_path/'alpha').mkdir(exist_ok=True)
    win.project = SimpleNamespace(path=tmp_path/'alpha'/'project.json', data={'id': 'a'}, root=tmp_path/'alpha')
    win.state = QSettings(str(tmp_path/'state.ini'), QSettings.Format.IniFormat)
    win.shell = SimpleNamespace(currentIndex=lambda: 1)
    start(win, tmp_path/'control', tmp_path)
    return app, win


@pytest.fixture
def claude(tmp_path):
    app, win = _window(tmp_path)
    session = ClaudeSession(win)
    sent = []
    session._write = sent.append
    session.process = object()          # stands in for a running CLI
    session.selected_path = 'claude'
    session.bound_project_key = session.current_project_key
    session.session_id = 'sid'
    session._initialized({'account': {'tokenSource': 'claude.ai', 'apiProvider': 'firstParty'},
                          'models': [{'value': 'default', 'displayName': 'Default'},
                                     {'value': 'sonnet', 'displayName': 'Sonnet'}]})
    yield session, sent
    session.process = None
    session.disconnect_agent()
    win._live_control.shutdown()
    win.deleteLater()
    app.processEvents()


def delta(text, index=0):
    return dict(type='stream_event', parent_tool_use_id=None,
                event=dict(type='content_block_delta', index=index, delta=dict(type='text_delta', text=text)))


def test_connects_with_lease_and_lists_models(claude):
    c, _ = claude
    assert c.state == 'ready' and c.authenticated
    assert c.bridge.connection_state()['connected'] and c.bridge.client_id == c.client_id
    assert [m['id'] for m in c.models] == ['sonnet']
    assert c.current_project_key.startswith('claude-')


def test_signed_out_cli_requires_login(tmp_path):
    app, win = _window(tmp_path)
    c = ClaudeSession(win)
    c.process = None
    c._initialized({'account': {'tokenSource': 'none', 'apiProvider': 'firstParty'}})
    assert c.state == 'login_required' and not c.authenticated
    win._live_control.shutdown()


def test_claude_ai_sign_in_without_token_source_is_accepted():
    from satellite_studio_v4.app.claude_session import signed_in
    # What a signed-in Claude Pro CLI actually reports: no tokenSource field.
    assert signed_in({'email': 'x', 'organization': 'y', 'subscriptionType': 'Claude Pro', 'apiProvider': 'firstParty'})
    assert not signed_in({'tokenSource': 'none', 'apiProvider': 'firstParty'})
    assert signed_in({'apiProvider': 'bedrock'})


def test_sign_in_retry_rechecks_instead_of_reopening(tmp_path, monkeypatch):
    app, win = _window(tmp_path)
    c = ClaudeSession(win)
    opened = []
    monkeypatch.setattr('subprocess.Popen', lambda *a, **k: opened.append(a) or SimpleNamespace(poll=lambda: 0))
    c.selected_path = 'claude'
    c.process = None
    c._initialized({'account': {'tokenSource': 'none'}})
    assert c.state == 'login_required' and len(opened) == 1     # sign-in opens once by itself
    relaunched = []
    c._launch = lambda: relaunched.append(1)
    c.retry_sign_in()
    assert relaunched and len(opened) == 1                    # the row click rechecks the sign-in
    win._live_control.shutdown()


def test_turn_streams_text_tools_and_finishes(claude):
    c, sent = claude
    deltas, progress, finished = [], [], []
    c.message_delta.connect(deltas.append)
    c.progress.connect(lambda *a: progress.append(a))
    c.turn_finished.connect(lambda: finished.append(1))
    assert c.send('결과 보여줘')
    assert sent[-1]['type'] == 'user' and sent[-1]['message']['content'][0]['text'] == '결과 보여줘'
    assert c.state == 'busy'
    c._handle(dict(type='system', subtype='init', session_id='sid'))
    c._handle(dict(type='stream_event', parent_tool_use_id=None, event=dict(type='message_start', message=dict(id='m1'))))
    c._handle(delta('확인'))
    c._handle(delta('합니다.'))
    # The complete message repeats streamed text; it must not be appended twice.
    c._handle(dict(type='assistant', parent_tool_use_id=None, message=dict(id='m1', content=[
        dict(type='text', text='확인합니다.'),
        dict(type='tool_use', id='t1', name='mcp__satellite_studio__status', input={}),
        dict(type='tool_use', id='t2', name='Bash', input=dict(command='dir', description='List files'))])))
    assert ''.join(deltas) == '확인합니다.'
    # Per-block copies of the same message (as the CLI sends them) are not repeated either.
    c._handle(dict(type='assistant', parent_tool_use_id=None, message=dict(id='m1', content=[
        dict(type='text', text='확인합니다.')])))
    assert ''.join(deltas) == '확인합니다.'
    assert progress[-2][1:4] == ('tool', 'Studio 상태 확인', '') and progress[-1][2] == '명령 실행'
    # Sub-agent traffic stays out of the main transcript.
    c._handle(dict(delta('hidden'), parent_tool_use_id='t9'))
    c._handle(dict(type='user', parent_tool_use_id=None, message=dict(content=[
        dict(type='tool_result', tool_use_id='t1', content='{"ok":true}'),
        dict(type='tool_result', tool_use_id='t2', content='denied', is_error=True)])))
    assert progress[-1][4] == 'failed'
    c._handle(dict(type='stream_event', parent_tool_use_id=None, event=dict(type='message_start', message=dict(id='m2'))))
    c._handle(delta('끝'))
    assert deltas[-2:] == ['\n\n', '끝']
    c._handle(dict(type='result', subtype='success', is_error=False, session_id='sid', result='끝'))
    assert c.state == 'ready' and finished
    assert c.settings.value(f'claude/projects/{c.current_project_key}/session') == 'sid'


def test_read_image_is_shown_inline(claude, tmp_path):
    c, _ = claude
    image = tmp_path/'alpha'/'velocity.png'
    QImage(8, 8, QImage.Format_RGB32).save(str(image))
    deltas = []
    c.message_delta.connect(deltas.append)
    c.send('그림')
    c._handle(dict(type='assistant', parent_tool_use_id=None, message=dict(id='m', content=[
        dict(type='tool_use', id='r1', name='Read', input=dict(file_path=str(image)))])))
    c._handle(dict(type='user', parent_tool_use_id=None, message=dict(content=[
        dict(type='tool_result', tool_use_id='r1', content=[dict(type='image')])])))
    assert deltas and deltas[-1].startswith('![velocity.png](<file:') and deltas[-1].endswith('velocity.png>)')


def test_permission_prompt_allow_and_decline(claude):
    c, sent = claude
    c.send('파일 지워')
    request = dict(subtype='can_use_tool', tool_name='Bash', input=dict(command='del a.txt'))
    c._handle(dict(type='control_request', request_id='p1', request=request))
    assert 'p1' in c.requests.requests
    assert 'del a.txt' in c.requests.prompt_text(None, request)
    c.requests.respond('p1', True)
    reply = sent[-1]['response']
    assert reply['request_id'] == 'p1' and reply['response'] == dict(behavior='allow', updatedInput=request['input'])
    c._handle(dict(type='control_request', request_id='p2', request=request))
    c.requests.respond('p2', False)
    assert sent[-1]['response']['response']['behavior'] == 'deny'
    # Requests left open when the turn ends are declined, never left hanging.
    c._handle(dict(type='control_request', request_id='p3', request=request))
    c._handle(dict(type='result', subtype='success', is_error=False))
    assert not c.requests.requests and sent[-1]['response']['response']['behavior'] == 'deny'


def test_unstreamed_message_text_is_shown_once_per_block(claude):
    c, _ = claude
    deltas = []
    c.message_delta.connect(deltas.append)
    c.send('no partials')
    c._handle(dict(type='assistant', parent_tool_use_id=None, message=dict(id='x', content=[dict(type='text', text='A')])))
    c._handle(dict(type='assistant', parent_tool_use_id=None, message=dict(id='x', content=[dict(type='text', text='B')])))
    assert ''.join(deltas) == 'A\n\nB'


def test_interrupt_and_error_results(claude):
    c, sent = claude
    errors = []
    c.error.connect(errors.append)
    c.send('long')
    c.interrupt()
    assert sent[-1]['type'] == 'control_request' and sent[-1]['request']['subtype'] == 'interrupt'
    c._handle(dict(type='result', subtype='error_during_execution', is_error=True))
    assert c.state == 'ready' and not errors
    c.send('again')
    c._handle(dict(type='result', subtype='error_max_turns', is_error=True, errors=['limit']))
    assert c.state == 'ready' and errors == ['limit']


def test_model_change_is_sent_to_cli(claude):
    c, sent = claude
    assert not c.set_model('invented')
    assert c.set_model('sonnet')
    assert sent[-1]['request'] == dict(subtype='set_model', model='sonnet')
    assert c.set_model('')
    assert sent[-1]['request'] == dict(subtype='set_model', model='default')


def test_project_switch_restarts_with_new_key(claude, tmp_path):
    c, _ = claude
    launched = []
    c._launch = lambda: launched.append(c.current_project_key)
    old = c.current_project_key
    (tmp_path/'beta').mkdir()
    c.window.project = SimpleNamespace(path=tmp_path/'beta'/'project.json', data={'id': 'b'}, root=tmp_path/'beta')
    c.process = None
    c.sync_project()
    assert launched and launched[-1] != old and launched[-1].startswith('claude-')


def test_tool_labels_and_routine_permissions():
    tr = lambda ko, en: ko
    assert tool_label('mcp__satellite_studio__run_analysis', tr) == 'MintPy 해석 실행'
    assert tool_label('Edit', tr) == '파일 변경'
    assert 'mcp__satellite_studio__status' in ALLOWED_TOOLS
    assert 'mcp__satellite_studio__run_analysis' not in ALLOWED_TOOLS  # needs the user's approval
    assert 'Bash' not in ALLOWED_TOOLS


def test_find_claude_prefers_saved_and_validates(tmp_path, monkeypatch):
    monkeypatch.setenv('PATH', '')
    monkeypatch.setenv('LOCALAPPDATA', str(tmp_path/'none'))
    monkeypatch.setenv('APPDATA', str(tmp_path/'none'))
    monkeypatch.setattr('pathlib.Path.home', lambda: tmp_path/'home')
    exe = tmp_path/('claude.exe' if os.name == 'nt' else 'claude')
    exe.write_bytes(b'')
    assert find_claude() == ''
    assert find_claude(str(exe)) == str(exe)
    assert valid_claude(str(exe)) and not valid_claude(str(tmp_path/'other.exe'))


FAKE_CLI = r'''
import json, sys
args = sys.argv[1:]
assert '--permission-prompts' in args and '--mcp-config' in args
cfg = json.load(open(args[args.index('--mcp-config') + 1], encoding='utf-8'))
assert 'satellite_studio' in cfg['mcpServers']
sid = args[args.index('--session-id') + 1]
for line in sys.stdin:
    msg = json.loads(line)
    out = []
    if msg.get('type') == 'control_request':
        out.append(dict(type='control_response', response=dict(subtype='success', request_id=msg['request_id'], response=dict(
            account=dict(tokenSource='claude.ai', apiProvider='firstParty'),
            models=[dict(value='sonnet', displayName='Sonnet')]))))
    elif msg.get('type') == 'user':
        text = msg['message']['content'][0]['text']
        out.append(dict(type='system', subtype='init', session_id=sid))
        out.append(dict(type='stream_event', parent_tool_use_id=None, event=dict(type='message_start', message=dict(id='m'))))
        for part in ('echo: ', text):
            out.append(dict(type='stream_event', parent_tool_use_id=None, event=dict(
                type='content_block_delta', index=0, delta=dict(type='text_delta', text=part))))
        out.append(dict(type='result', subtype='success', is_error=False, session_id=sid))
    for item in out:
        sys.stdout.write(json.dumps(item, ensure_ascii=False) + '\n')
    sys.stdout.flush()
'''


def _wait(predicate, seconds=20):
    until = time.monotonic() + seconds
    while time.monotonic() < until and not predicate():
        QCoreApplication.processEvents()
        time.sleep(.01)
    return predicate()


@pytest.mark.skipif(os.name != 'nt', reason='uses a Windows .cmd shim')
def test_real_process_round_trip_through_cmd_shim(tmp_path):
    app, win = _window(tmp_path)
    script = tmp_path/'fake_claude.py'
    script.write_text(FAKE_CLI, encoding='utf-8')
    shim = tmp_path/'claude.cmd'
    shim.write_text(f'@"{sys.executable}" -I "{script}" %*\r\n', encoding='utf-8')
    c = ClaudeSession(win)
    deltas = []
    c.message_delta.connect(deltas.append)
    c.connect_agent(str(shim))
    assert _wait(lambda: c.state == 'ready'), (c.state, c.detail, getattr(c, 'stderr_tail', ''))
    assert c.send('안녕 & "quotes"')
    assert _wait(lambda: c.state == 'ready' and deltas)
    assert ''.join(deltas) == 'echo: 안녕 & "quotes"'
    c.disconnect_agent()
    win._live_control.shutdown()


@pytest.fixture
def claude_dock(claude, tmp_path, monkeypatch):
    from satellite_studio_v4.app.codex_chat import ChatDock
    monkeypatch.setenv('LOCALAPPDATA', str(tmp_path))
    session, _ = claude
    connection = SimpleNamespace(codex=None, window=session.window, text=session._tr,
                                 open_desktop_chat=lambda: None, in_workspace=lambda: True)
    dock = ChatDock(connection, session, 'Claude')
    session.window.addDockWidget(Qt.RightDockWidgetArea, dock)
    session.window.resize(520, 400)
    session.window.show()
    QCoreApplication.processEvents()
    yield dock
    dock.save_timer.stop()
    dock.text_flush.stop()
    session.window.hide()


def test_claude_dock_labels_and_reply_after_tool_starts_below(claude_dock):
    dock = claude_dock
    assert dock.windowTitle() == 'Claude 채팅' and dock.objectName() == 'studioClaudeChat'
    assert 'Claude' in dock.input.placeholderText()
    dock.append_delta('먼저 확인')
    first = dock.reply_body
    dock.show_progress('t/1', 'tool', 'Studio 상태 확인', '', 'running')
    assert dock.reply_body is None and first.toPlainText() == '먼저 확인'
    dock.append_delta('\n\n')
    assert dock.reply_body is None          # a bare separator does not open an empty reply
    dock.append_delta('결과입니다')
    dock.flush_text()
    assert dock.reply_body is not first and dock.reply_body.toPlainText() == '결과입니다'


def test_markdown_image_renders_inline(tmp_path):
    from satellite_studio_v4.app.chat_markdown import ChatDocument, needs_render, render
    QApplication.instance() or QApplication([])
    image = tmp_path/'map.png'
    QImage(900, 300, QImage.Format_RGB32).save(str(image))
    document = ChatDocument()
    render(document, f'결과 그림: `{image}`', tmp_path, '#59349d')
    formats = [f.toImageFormat() for f in _formats(document) if f.isImageFormat()]
    assert formats and formats[0].width() == 520          # scaled to the chat width
    assert not document.resource(QTextDocument.ResourceType.ImageResource.value, formats[0].name()).isNull()
    assert needs_render('see ![p](a.png)', None) and needs_render('an *italic* word', None)
    assert not needs_render('**bold** and `code`\n- item', None)


def _formats(document):
    block = document.begin()
    while block.isValid():
        it = block.begin()
        while not it.atEnd():
            yield it.fragment().charFormat()
            it += 1
        block = block.next()
