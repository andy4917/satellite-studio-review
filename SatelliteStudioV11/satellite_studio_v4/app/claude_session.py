"""Claude Code CLI client for the Studio chat, mirroring CodexSession's interface.

Claude Code runs headless (``claude -p``) with stream-json input and output. Studio tools are
served by the same project MCP server Codex uses. Permission prompts are answered by Studio's
approval card through the CLI's host permission protocol; all commands run on Qt's GUI thread.
"""
from __future__ import annotations

from collections import OrderedDict
import glob
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
from time import monotonic
import uuid

from PySide6.QtCore import QObject, QProcess, QTimer, QUrl, Signal
from PySide6.QtWidgets import QApplication

from .live_control import CommandError, project_editor_open, require_project_editor
from .codex_workflow import ROUTINE_STUDIO_TOOLS, thread_options

PROVIDER = 'Claude'
MCP_PREFIX = 'mcp__satellite_studio__'
CAN_USE_TOOL = 'claude/can_use_tool'
# Read-only tools need no prompt; Studio's routine tools match Codex's auto-approved set.
ALLOWED_TOOLS = ('Read', 'Glob', 'Grep', 'TodoWrite', *(MCP_PREFIX + name for name in sorted(ROUTINE_STUDIO_TOOLS)))
# Questions are asked in the chat itself, and Studio never hands over desktop control.
DISALLOWED_TOOLS = ('AskUserQuestion',)

OPERATIONS = {
    'Bash': ('명령 실행', 'Run command'),
    'PowerShell': ('명령 실행', 'Run command'),
    'Edit': ('파일 변경', 'File changes'),
    'MultiEdit': ('파일 변경', 'File changes'),
    'Write': ('파일 만들기', 'Write file'),
    'NotebookEdit': ('노트북 변경', 'Edit notebook'),
    'Read': ('파일 읽기', 'Read file'),
    'Glob': ('파일 찾기', 'Find files'),
    'Grep': ('내용 검색', 'Search files'),
    'WebSearch': ('웹 검색', 'Web search'),
    'WebFetch': ('웹 페이지 읽기', 'Read web page'),
    'Task': ('에이전트 작업', 'Agent activity'),
    'Agent': ('에이전트 작업', 'Agent activity'),
    'ToolSearch': ('사용할 도구 찾기', 'Find tools'),
}


def claude_project_key(window):
    from .codex_session import project_key
    key = project_key(window)
    return 'claude-' + key if key else ''


def _bundled_claude():
    """Claude Code bundled with the Claude desktop app, newest version first."""
    local = os.environ.get('LOCALAPPDATA')
    if not local:
        return
    pattern = os.path.join(local, 'Claude-Data', '*', 'claude-code', '*', '*', 'claude.exe')

    def version(path):
        parts = Path(path).parent.parent.name.split('.')
        return tuple(int(p) if p.isdigit() else 0 for p in parts)
    for found in sorted(glob.glob(pattern), key=version, reverse=True):
        yield Path(found)


def find_claude(saved=''):
    """Return an executable Claude Code CLI, independent of shell aliases."""
    names = ('claude.exe', 'claude.cmd') if os.name == 'nt' else ('claude',)
    for name in names:
        found = shutil.which(name)
        if found:
            return str(Path(found).absolute())
    home = Path.home()
    candidates = [home / '.local' / 'bin' / names[0], home / '.claude' / 'local' / names[0]]
    if os.environ.get('APPDATA'):
        candidates.append(Path(os.environ['APPDATA']) / 'npm' / 'claude.cmd')
    if os.environ.get('LOCALAPPDATA'):
        candidates.append(Path(os.environ['LOCALAPPDATA']) / 'Programs' / 'claude' / 'claude.exe')
    if saved:
        candidates.insert(0, Path(saved))
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    if os.name == 'nt':
        for candidate in _bundled_claude():
            return str(candidate)
    return ''


def signed_in(account):
    """Account block of the CLI's initialize response.

    A claude.ai sign-in reports email/subscription and omits tokenSource; only an explicit
    tokenSource of "none" without any account identity means nobody is signed in.
    """
    account = account if isinstance(account, dict) else {}
    if account.get('apiProvider', 'firstParty') != 'firstParty' or os.environ.get('ANTHROPIC_API_KEY'):
        return True
    if any(account.get(key) for key in ('email', 'subscriptionType', 'organization', 'apiKeySource')):
        return True
    return str(account.get('tokenSource') or '').lower() not in ('none', '')


def valid_claude(filename):
    name = Path(filename).name.casefold() if filename else ''
    allowed = ('claude.exe', 'claude.cmd') if os.name == 'nt' else ('claude',)
    return bool(filename and Path(filename).is_absolute() and name in allowed and Path(filename).is_file())


def _clip(text, limit=300):
    text = ' '.join(str(text or '').split()) if '\n' not in str(text or '') else str(text).strip()
    return text if len(text) <= limit else text[:limit - 1] + '…'


def tool_label(name, tr):
    if name.startswith(MCP_PREFIX):
        from .codex_session import TOOL_LABELS
        tool = name[len(MCP_PREFIX):]
        return tr(*TOOL_LABELS[tool]) if tool in TOOL_LABELS else tool[:100]
    if name in OPERATIONS:
        return tr(*OPERATIONS[name])
    if name.startswith('mcp__'):
        return name.split('__', 2)[-1][:100]
    return name[:100]


def tool_summary(name, args):
    """Short, public detail of a tool call shown under its activity row."""
    args = args if isinstance(args, dict) else {}
    if name in ('Bash', 'PowerShell'):
        return _clip(args.get('description') or args.get('command'), 300)
    if name in ('Edit', 'MultiEdit', 'Write', 'Read', 'NotebookEdit'):
        return str(args.get('file_path') or args.get('notebook_path') or '')
    if name in ('Glob', 'Grep'):
        return _clip(args.get('pattern'), 200) + (('  ·  ' + str(args['path'])) if args.get('path') else '')
    if name == 'WebSearch':
        return _clip(args.get('query'), 200)
    if name == 'WebFetch':
        return _clip(args.get('url'), 300)
    if name in ('Task', 'Agent'):
        return _clip(args.get('description'), 200)
    if name.startswith(MCP_PREFIX):
        brief = {k: v for k, v in args.items() if isinstance(v, (str, int, float, bool))}
        return _clip(', '.join(f'{k}={v}' for k, v in list(brief.items())[:4]), 200)
    return ''


def result_text(content):
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return '\n'.join(str(part.get('text', '')) for part in content if isinstance(part, dict))
    return ''


class _NoSharedHistory:
    """Claude conversations are owned by Studio only; there is no second writer to follow."""
    thread = ''
    rows = None
    turns = OrderedDict()
    external_status = ''
    loading = False

    def select(self, _thread):
        pass

    def poll(self):
        pass


class ClaudeRequests(QObject):
    """Single-use replies to the CLI's permission prompts, bound to one process and turn."""
    changed = Signal()

    def __init__(self, session):
        super().__init__(session)
        self.session = session
        self.requests = {}
        session.project_changed.connect(self.invalidate)
        session.turn_finished.connect(self.invalidate)

    def receive(self, request_id, params):
        s = self.session
        if request_id in self.requests:
            return
        self.requests[request_id] = (s.process, s.current_project_key, CAN_USE_TOOL, params)
        if s.state != 'busy':
            self.respond(request_id, False)
            return
        self.changed.emit()
        if hasattr(s.window, 'statusBar'):
            s.window.statusBar().showMessage(s._tr('Claude 채팅에서 확인해 주세요.', 'Review the request in Claude chat.'), 6000)

    def prompt_text(self, _method, params):
        tr = self.session._tr
        name = str(params.get('tool_name') or '')
        args = params.get('input') or {}
        label = tool_label(name, tr)
        if name in ('Bash', 'PowerShell'):
            text = tr('Claude가 명령을 실행하려고 합니다.', 'Claude wants to run a command.')
            command = _clip(args.get('command'), 600)
            if args.get('description'):
                text += ' ' + _clip(args['description'], 200)
            return text + ('\n' + command if command else '')
        if name in ('Edit', 'MultiEdit', 'Write', 'NotebookEdit'):
            path = args.get('file_path') or args.get('notebook_path') or ''
            text = tr('Claude가 파일을 변경하려고 합니다.', 'Claude wants to change a file.') + '\n' + str(path)
            if path and self._outside_project(path):
                text += '\n' + tr('프로젝트 폴더 밖의 위치입니다.', 'This location is outside the project.')
            return text
        if name.startswith(MCP_PREFIX):
            return tr('Studio에서 ‘' + label + '’ 작업을 실행하려고 합니다.', 'Claude wants to use “' + label + '” in Studio.')
        detail = tool_summary(name, args)
        reason = _clip(params.get('decision_reason') or params.get('reason') or '', 200)
        text = tr('Claude가 ‘' + label + '’ 도구를 사용하려고 합니다.', 'Claude wants to use “' + label + '”.')
        return '\n'.join(filter(None, (text, detail, reason)))

    def _outside_project(self, value):
        project = getattr(self.session.window, 'project', None)
        root = getattr(project, 'root', None)
        if not root:
            return False
        try:
            return not Path(value).resolve().is_relative_to(Path(root).resolve())
        except (OSError, ValueError):
            return True

    def respond(self, request_id, allow, answers=None):
        record = self.requests.pop(request_id, None)
        if not record:
            return
        proc, project, _method, params = record
        s = self.session
        current = proc is not None and s.process is proc and project == s.current_project_key and s.state == 'busy'
        if allow and current:
            response = dict(behavior='allow', updatedInput=params.get('input') or {})
        else:
            response = dict(behavior='deny', message='The user declined this action in Satellite Studio.')
        if proc is not None and s.process is proc:
            s._write(dict(type='control_response', response=dict(subtype='success', request_id=request_id,
                                                                  response=response)))
        self.changed.emit()

    def cancelled(self, request_id):
        if self.requests.pop(request_id, None):
            self.changed.emit()

    def invalidate(self, *_):
        for request_id in list(self.requests):
            self.respond(request_id, False)


class ClaudeSession(QObject):
    history_changed = Signal(str, object)
    external_status_changed = Signal()
    input_committed = Signal(str, str)
    composer_changed = Signal()
    composer_notice = Signal(str)
    state_changed = Signal(str, str)
    message_delta = Signal(str)
    turn_finished = Signal()
    error = Signal(str)
    tool_activity = Signal(str)
    progress = Signal(str, str, str, str, str)
    file_event = Signal(str, object, bool)
    models_changed = Signal()
    project_changed = Signal(str)

    provider = PROVIDER

    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.settings = window.state
        self.current_project_key = claude_project_key(window)
        self.observed_project = window.project if self.current_project_key else None
        self.bound_project_key = ''
        self.state = 'disconnected'
        self.detail = ''
        self.models = []
        self.model = ''
        self.process = None
        self.selected_path = ''
        self.authenticated = False
        self.ever_connected = False
        self.owns_writer = True
        self.submission = None
        self.waiting_for_writer = False
        self.start_pending = self.steer_pending = False
        self.shared_history = _NoSharedHistory()
        self.requests = ClaudeRequests(self)
        self.thread = ''
        self.session_id = ''
        self.session_saved = False
        self.turn = ''
        self.pending = {}
        self.sequence = 0
        self.interrupt_requested = False
        self.stream_items = set()
        self.streamed_blocks = set()
        self.activities = {}
        self.tool_inputs = {}
        self.message_id = ''
        self.retry_count = 0
        self.login_process = None
        self.login_opened = False
        self._queued_reader = None
        self.client_id = 'studio_claude_' + uuid.uuid4().hex
        from PySide6.QtCore import QTemporaryDir
        self.scratch = QTemporaryDir()
        self.retry = QTimer(self)
        self.retry.setSingleShot(True)
        self.retry.timeout.connect(self._launch)
        self.heartbeat = QTimer(self)
        self.heartbeat.setInterval(15000)
        self.heartbeat.timeout.connect(self._heartbeat)
        self.deadline = QTimer(self)
        self.deadline.setSingleShot(True)
        self.deadline.timeout.connect(lambda: self._transport_lost(self._tr('Claude 응답 시간이 초과되었습니다.',
                                                                            'Claude did not respond in time.')))
        self.login_watch = QTimer(self)
        self.login_watch.setInterval(1000)
        self.login_watch.timeout.connect(self._login_finished)
        QApplication.instance().aboutToQuit.connect(self.disconnect_agent)
        for stack in (getattr(window, 'shell', None), getattr(window, 'session_stack', None)):
            if hasattr(stack, 'currentChanged'):
                stack.currentChanged.connect(self.sync_project)

    # -- state ---------------------------------------------------------------------------
    def _tr(self, ko, en):
        return en if getattr(getattr(self.window, 'language', None), 'lang', 'ko') == 'en' else ko

    def _state(self, state, detail=''):
        self.state, self.detail = state, detail
        self.state_changed.emit(state, detail)

    @property
    def bridge(self):
        return getattr(self.window, '_live_control', None)

    def can_steer(self):
        return False

    def steer(self, _text):
        return False

    def sync_project(self, *_):
        observed = self.window.project if project_editor_open(self.window) else None
        if observed is self.observed_project:
            return
        self.observed_project = observed
        target = claude_project_key(self.window)
        if target == self.current_project_key:
            return
        busy = self.state == 'busy'
        if busy:
            self._close_activities('interrupted')
            self.turn_finished.emit()
        self.current_project_key = target
        self.project_changed.emit(target)
        if self.selected_path and self.state not in ('login_required', 'disconnected'):
            # Each project runs its own CLI process: working folder, MCP route and session differ.
            self._restart_for_project()

    # -- process -------------------------------------------------------------------------
    def connect_agent(self, path):
        try:
            require_project_editor(self.window)
        except CommandError as error:
            self.error.emit(str(error))
            return
        self.disconnect_agent()
        self.selected_path = str(path)
        self.login_opened = False
        self._launch()

    def _session_key(self, project):
        return f'claude/projects/{project}/session'

    def _launch(self):
        path = self.selected_path
        if not path:
            return
        if not self.bridge or not self.bridge.enabled:
            self._fail(self._tr('Studio에서 AI 에이전트 연결 사용을 먼저 켜세요.', 'Enable agent control in Studio first.'))
            return
        if not Path(path).is_file():
            path = find_claude()
            if not path:
                self._transport_lost(self._tr('Claude Code 실행 파일을 찾을 수 없습니다.', 'Claude Code was not found.'))
                return
            self.selected_path = path
        project = self.current_project_key
        if not project or not project_editor_open(self.window):
            self._state('ready', self._tr('Claude 연결됨', 'Claude connected'))
            return
        folder = Path(self.window.project.path).resolve().parent
        options = thread_options(folder, self.bridge, self.client_id, route_folder='claude-projects')
        server = options['config'].get('mcp_servers.satellite_studio') or {}
        mcp = dict(mcpServers=dict(satellite_studio=dict(type='stdio', command=server.get('command', ''),
                                                         args=list(server.get('args', [])))))
        instructions = options['developerInstructions'].replace('normal Codex file and shell tools',
                                                                'normal Claude Code file and shell tools')
        instructions = instructions.replace('Turns initiated independently in Codex', 'Sessions started outside Studio')
        if not self.scratch.isValid():
            self._fail(self._tr('임시 작업 폴더를 만들 수 없습니다.', 'Could not create a temporary folder.'))
            return
        # Files, not arguments: the prompt contains shell metacharacters and a .cmd shim goes through cmd.exe.
        mcp_file = Path(self.scratch.path()) / 'studio-mcp.json'
        prompt_file = Path(self.scratch.path()) / 'studio-instructions.txt'
        mcp_file.write_text(json.dumps(mcp, ensure_ascii=False), encoding='utf-8')
        prompt_file.write_text(instructions, encoding='utf-8')
        self.settings.sync()
        saved = self.settings.value(self._session_key(project), '', type=str)
        if saved:
            self.session_id, self.session_saved = saved, True
        elif self.bound_project_key != project or not self.session_id:
            self.session_id, self.session_saved = str(uuid.uuid4()), False
        args = ['-p', '--input-format', 'stream-json', '--output-format', 'stream-json', '--verbose',
                '--include-partial-messages', '--permission-prompts', 'host', '--permission-mode', 'acceptEdits',
                '--strict-mcp-config', '--mcp-config', str(mcp_file),
                '--append-system-prompt-file', str(prompt_file),
                '--allowedTools', ','.join(ALLOWED_TOOLS), '--disallowedTools', ','.join(DISALLOWED_TOOLS)]
        args += ['--resume', self.session_id] if self.session_saved else ['--session-id', self.session_id]
        if self.model:
            args += ['--model', self.model]
        proc = self.process = QProcess(self)
        if path.lower().endswith('.cmd'):
            proc.setProgram(os.environ.get('COMSPEC', 'cmd.exe'))
            proc.setArguments(['/d', '/s', '/c', path, *args])
        else:
            proc.setProgram(path)
            proc.setArguments(args)
        proc.setWorkingDirectory(str(folder))
        proc.readyReadStandardOutput.connect(lambda: self._read(proc))
        proc.readyReadStandardError.connect(lambda: self._stderr(proc))
        proc.started.connect(lambda: self._initialize() if self.process is proc else None)
        proc.errorOccurred.connect(lambda _: self._transport_lost(self._tr('Claude Code를 시작할 수 없습니다. ',
                                                                           'Could not start Claude Code. ') + proc.errorString())
                                   if self.process is proc else None)
        proc.finished.connect(lambda *_: self._finished_reading(proc))
        self.stderr_tail = ''
        self.bound_project_key = project
        self.thread = ''
        self._state('connecting', self._tr('Claude 연결을 확인하고 있습니다.', 'Checking the Claude connection.'))
        self.deadline.start(60000)
        proc.start()

    def _stderr(self, proc):
        data = bytes(proc.readAllStandardError()).decode('utf-8', 'replace')
        if proc is self.process:
            self.stderr_tail = (getattr(self, 'stderr_tail', '') + data)[-2000:]

    def _initialize(self):
        self._control(dict(subtype='initialize'), self._initialized)

    def _initialized(self, response):
        account = response.get('account') or {}
        if not signed_in(account):
            self.deadline.stop()
            proc, self.process = self.process, None
            self._stop_process(proc)
            self._state('login_required', self._tr('Claude Code에 로그인하세요.', 'Sign in to Claude Code.'))
            if not self.login_opened:
                # Open the sign-in once per connection attempt; Studio reconnects when it closes.
                self.login_opened = True
                self.login()
            return
        models = []
        for item in response.get('models') or []:
            value = str(item.get('value') or '')
            if value and value != 'default':
                models.append(dict(id=value, displayName=str(item.get('displayName') or value), isDefault=False))
        self.models = models
        if self.model and not any(m['id'] == self.model for m in models):
            self.model = ''
        self.models_changed.emit()
        lease = self._acquire_lease()
        if not lease['ok']:
            self._fail(lease.get('error', 'Studio 연결이 거부되었습니다.'))
            return
        self.authenticated = self.ever_connected = True
        self.retry_count = 0
        self.thread = self.session_id
        self.heartbeat.start()
        self.deadline.stop()
        self._state('ready', self._tr('Claude 연결됨', 'Claude connected'))

    def _restart_for_project(self):
        self.requests.invalidate()
        proc, self.process = self.process, None
        self._stop_process(proc)
        self.turn = ''
        self.thread = ''
        self.retry.stop()
        if self.selected_path:
            self._launch()

    def _stop_process(self, proc):
        if proc is None:
            return
        try:
            proc.readyReadStandardOutput.disconnect()
            proc.finished.disconnect()
            proc.errorOccurred.disconnect()
        except (RuntimeError, TypeError):
            pass
        proc.closeWriteChannel()
        if proc.state() != QProcess.ProcessState.NotRunning:
            proc.kill()
            proc.waitForFinished(1000)
        proc.deleteLater()

    def login(self):
        if self.state != 'login_required' or not self.selected_path:
            return
        if self.login_process is not None and self.login_process.poll() is None:
            return  # The sign-in window is still open.
        flags = getattr(subprocess, 'CREATE_NEW_CONSOLE', 0)
        try:
            command = [self.selected_path, 'auth', 'login']
            if self.selected_path.lower().endswith('.cmd'):
                command = [os.environ.get('COMSPEC', 'cmd.exe'), '/d', '/s', '/c', *command]
            self.login_process = subprocess.Popen(command, creationflags=flags)
        except OSError as error:
            self._fail(self._tr('로그인 창을 열 수 없습니다. ', 'Could not open sign-in. ') + str(error))
            return
        self._state('login_required', self._tr('열린 창에서 Claude 로그인을 완료하세요. 완료되면 자동으로 연결합니다.',
                                               'Finish signing in to Claude in the opened window. Studio connects afterwards.'))
        self.login_watch.start()

    def retry_sign_in(self):
        """Recheck after the user signed in elsewhere, or reopen sign-in if it was closed unfinished."""
        if self.state != 'login_required' or not self.selected_path:
            return
        if self.login_process is not None and self.login_process.poll() is None:
            return
        self.login_watch.stop()
        self.login_process = None
        self.login_opened = False
        self._launch()

    def _login_finished(self):
        if self.login_process is None or self.login_process.poll() is None:
            return
        self.login_watch.stop()
        self.login_process = None
        if self.state == 'login_required' and self.selected_path:
            self._launch()

    def _heartbeat(self):
        if self._dispatch('heartbeat', {})['ok']:
            return
        if self.bridge and self.bridge.enabled and self.bridge.lease_reason(self.client_id) == 'lease_expired':
            if self._acquire_lease()['ok']:
                return
        self._fail(self._tr('Studio 에이전트 연결이 해제되었습니다.', 'The Studio agent connection was released.'))

    def _dispatch(self, name, args):
        if not self.bridge or not self.bridge.enabled:
            return dict(ok=False, error='Studio agent control has been disabled.')
        return self.bridge.dispatch(dict(id=uuid.uuid4().hex, token=self.bridge.token,
                                         client_id=self.client_id, command=name, args=args))

    def _acquire_lease(self):
        return self._dispatch('agent_connect', dict(client_id=self.client_id, name=PROVIDER, mode='assist'))

    # -- model ---------------------------------------------------------------------------
    def set_model(self, model):
        if self.state != 'ready' or (model and not any(item['id'] == model for item in self.models)):
            return False
        if self.model != model:
            self.model = model
            if self.process is not None:
                self._control(dict(subtype='set_model', model=model or 'default'), lambda _: None)
            self.models_changed.emit()
        return True

    # -- turns ---------------------------------------------------------------------------
    def send(self, text):
        self.sync_project()
        if self.state != 'ready' or not text.strip() or self.process is None:
            return False
        if self.bound_project_key != self.current_project_key:
            return False
        try:
            require_project_editor(self.window)
        except CommandError as error:
            self.error.emit(str(error))
            return False
        if not self.bridge or not self.bridge.has_lease(self.client_id):
            self._heartbeat()
            if self.state != 'ready':
                return False
        self.turn = uuid.uuid4().hex
        self.interrupt_requested = False
        self.stream_items.clear()
        self.streamed_blocks.clear()
        self.activities.clear()
        self.tool_inputs.clear()
        self.message_id = ''
        self._write(dict(type='user', parent_tool_use_id=None,
                         message=dict(role='user', content=[dict(type='text', text=text)])))
        self._state('busy', self._tr('Claude 응답 중', 'Claude is responding'))
        self.input_committed.emit(self.current_project_key, text)
        self.composer_changed.emit()
        # Long tool calls are legitimate; only a silent transport is a failure.
        self.deadline.start(600000)
        return True

    def interrupt(self):
        if self.state != 'busy' or self.process is None:
            return
        self.interrupt_requested = True
        self._control(dict(subtype='interrupt'), lambda _: None)

    def _turn_done(self, status, message=''):
        self.deadline.stop()
        if message:
            self.error.emit(message)
        self._close_activities(status)
        self.turn = ''
        self._state('ready', self._tr('Claude 연결됨', 'Claude connected'))
        self.turn_finished.emit()

    # -- transport -----------------------------------------------------------------------
    def _write(self, message):
        if self.process is not None:
            self.process.write(json.dumps(message, ensure_ascii=False).encode('utf-8') + b'\n')

    def _control(self, request, callback):
        self.sequence += 1
        request_id = f'studio-{self.sequence}'
        self.pending[request_id] = callback
        self._write(dict(type='control_request', request_id=request_id, request=request))

    def _drop_transport(self):
        self.requests.invalidate()
        self.heartbeat.stop()
        self.deadline.stop()
        self.login_watch.stop()
        proc, self.process = self.process, None
        if self.bridge and self.bridge.has_lease(self.client_id):
            self._dispatch('agent_disconnect', {})
        self.pending.clear()
        self.authenticated = False
        self.bound_project_key = ''
        self._close_activities('interrupted')
        self.thread = self.turn = ''
        self._stop_process(proc)
        if self.state == 'busy':
            self.turn_finished.emit()

    def disconnect_agent(self):
        self.retry.stop()
        self.selected_path = ''
        self.ever_connected = False
        self.retry_count = 0
        self._drop_transport()
        self._state('disconnected')

    def _transport_lost(self, message):
        if not self.ever_connected or not self.bridge or not self.bridge.enabled:
            self._fail(message)
            return
        if self.state == 'busy':
            self.error.emit(self._tr('응답이 중단되었습니다. 다시 연결된 후 필요한 요청을 직접 보내세요.',
                                     'The reply stopped. Resend your request once reconnected.'))
        self._drop_transport()
        delay = min(30, 2 ** min(self.retry_count, 5))
        self.retry_count += 1
        self._state('connecting', f'{message} ' + self._tr(f'{delay}초 후 다시 연결합니다.', f'Reconnecting in {delay}s.'))
        self.retry.start(delay * 1000)

    def _fail(self, message):
        self.disconnect_agent()
        self.error.emit(str(message))

    def _finished_reading(self, proc):
        if self.process is not proc:
            return
        self._read(proc, closing=True)
        if self.process is not proc:
            return
        tail = getattr(self, 'stderr_tail', '')
        if self.session_saved and re.search(r'no conversation found|session .* not found', tail, re.I):
            # The saved conversation no longer exists (deleted or another machine). Start fresh.
            self.settings.remove(self._session_key(self.bound_project_key))
            self.settings.sync()
            self.session_saved = False
            self.session_id = ''
            self.process = None
            proc.deleteLater()
            self._launch()
            return
        detail = tail.strip().splitlines()[-1][:300] if tail.strip() else ''
        self._transport_lost(self._tr('Claude Code 프로세스가 종료되었습니다.', 'Claude Code exited.')
                             + (' ' + detail if detail else ''))

    def _read(self, proc, *, closing=False):
        if self.process is not proc or (self._queued_reader is proc and not closing):
            return
        self._queued_reader = None
        deadline = monotonic() + .006
        while self.process is proc and proc.canReadLine():
            line = bytes(proc.readLine()).strip()
            if not line:
                continue
            try:
                message = json.loads(line)
            except ValueError:
                continue  # Diagnostics that are not protocol messages.
            if isinstance(message, dict):
                self._handle(message)
            if not closing and self.process is proc and monotonic() >= deadline and proc.canReadLine():
                self._queued_reader = proc

                def resume():
                    if self._queued_reader is proc:
                        self._queued_reader = None
                        self._read(proc)
                QTimer.singleShot(0, self, resume)
                break

    # -- protocol ------------------------------------------------------------------------
    def _handle(self, message):
        kind = message.get('type')
        if kind == 'control_response':
            response = message.get('response') or {}
            callback = self.pending.pop(response.get('request_id'), None)
            if callback is None:
                return
            if response.get('subtype') == 'error':
                if self.state == 'connecting':
                    self._transport_lost(str(response.get('error') or 'Claude Code error')[:300])
                return
            callback(response.get('response') or {})
            return
        if kind == 'control_request':
            request = message.get('request') or {}
            request_id = message.get('request_id')
            if request.get('subtype') == 'can_use_tool' and request_id:
                self.requests.receive(request_id, request)
            elif request_id:
                self._write(dict(type='control_response', response=dict(
                    subtype='error', request_id=request_id, error='Unsupported Studio request')))
            return
        if kind == 'control_cancel_request':
            self.requests.cancelled(message.get('request_id'))
            return
        if kind == 'system':
            if message.get('subtype') == 'init' and message.get('session_id'):
                self._remember_session(message['session_id'])
            return
        if self.state != 'busy':
            return
        if message.get('parent_tool_use_id'):
            return  # Sub-agent internals stay inside their own activity row.
        if self.deadline.isActive():
            self.deadline.start(600000)
        if kind == 'stream_event':
            self._stream_event(message.get('event') or {})
        elif kind == 'assistant':
            self._assistant(message.get('message') or {})
        elif kind == 'user':
            self._tool_results(message.get('message') or {})
        elif kind == 'result':
            if message.get('session_id'):
                self._remember_session(message['session_id'])
            if self.interrupt_requested:
                self._turn_done('interrupted')
            elif message.get('is_error') or message.get('subtype') not in (None, 'success'):
                errors = message.get('errors') or []
                detail = message.get('result') or (errors[0] if errors else '') or message.get('subtype', '')
                self._turn_done('failed', str(detail)[:1000] or self._tr('응답을 완료할 수 없습니다.',
                                                                          'The reply could not be completed.'))
            else:
                self._turn_done('done')

    def _remember_session(self, session_id):
        self.session_id = self.thread = str(session_id)
        if not self.session_saved and self.bound_project_key:
            self.settings.setValue(self._session_key(self.bound_project_key), self.session_id)
            self.settings.sync()
            self.session_saved = True

    def _stream_event(self, event):
        kind = event.get('type')
        if kind == 'message_start':
            self.message_id = str((event.get('message') or {}).get('id') or '')
        elif kind == 'content_block_delta':
            delta = event.get('delta') or {}
            if delta.get('type') == 'text_delta':
                key = f"{self.message_id}:{event.get('index', 0)}"
                # Partial messages carry all of this message's text; its complete copy is skipped.
                self.streamed_blocks.add(self.message_id)
                self._append(key, delta.get('text', ''))

    def _assistant(self, message):
        message_id = str(message.get('id') or '')
        for index, block in enumerate(message.get('content') or []):
            if not isinstance(block, dict):
                continue
            if block.get('type') == 'text':
                # The CLI may send each content block as its own message, so block
                # positions differ from the streamed indexes. Deduplicate per message.
                if message_id not in self.streamed_blocks and block.get('text'):
                    self._append(f'{message_id}:full{len(self.stream_items)}', block['text'])
            elif block.get('type') == 'tool_use':
                tool_id = str(block.get('id') or '')
                name = str(block.get('name') or '')
                args = block.get('input') or {}
                self.tool_inputs[tool_id] = (name, args)
                if name == 'TodoWrite':
                    self._plan(args)
                    continue
                self.tool_activity.emit(name)
                kind = 'tool' if name.startswith(MCP_PREFIX) else 'operation'
                self._activity(tool_id, kind, tool_label(name, self._tr), tool_summary(name, args), 'running')

    def _plan(self, args):
        symbols = {'pending': '○', 'in_progress': '●', 'completed': '✓'}
        todos = args.get('todos') or []
        lines = [symbols.get(t.get('status'), '○') + ' ' + str(t.get('content', '')) for t in todos if isinstance(t, dict)]
        done = bool(todos) and all(isinstance(t, dict) and t.get('status') == 'completed' for t in todos)
        self._activity('plan', 'plan', self._tr('계획', 'Plan'), '\n'.join(lines), 'done' if done else 'running')

    def _tool_results(self, message):
        content = message.get('content')
        if not isinstance(content, list):
            return
        from .chat_file_links import IMAGES
        for block in content:
            if not isinstance(block, dict) or block.get('type') != 'tool_result':
                continue
            tool_id = str(block.get('tool_use_id') or '')
            name, args = self.tool_inputs.get(tool_id, ('', {}))
            if name == 'TodoWrite' or tool_id not in self.activities:
                continue
            kind, label, detail, _ = self.activities[tool_id]
            failed = bool(block.get('is_error'))
            if failed:
                from .agent_workspace import public_log
                reason = public_log(result_text(block.get('content')))[:300]
                detail = '\n'.join(filter(None, (detail, reason)))
            self._activity(tool_id, kind, label, detail, 'failed' if failed else 'done')
            path = str(args.get('file_path') or '') if name == 'Read' else ''
            if path and not failed and Path(path).suffix.lower() in IMAGES and Path(path).is_file():
                # Show the image Claude looked at, as the Claude app does.
                title = Path(path).name.replace('[', '').replace(']', '')
                href = bytes(QUrl.fromLocalFile(path).toEncoded()).decode('ascii')
                self._append('image:' + tool_id, f'![{title}](<{href}>)')

    def _activity(self, item_id, kind, label, text, status):
        if not item_id:
            return
        record = (kind, label, text, status)
        if self.activities.get(item_id) != record:
            self.activities[item_id] = record
            self.progress.emit(f'{self.turn}/{item_id}', *record)

    def _close_activities(self, status):
        for item_id, (kind, label, detail, previous) in list(self.activities.items()):
            if previous == 'running':
                self._activity(item_id, kind, label, detail, status)

    def _append(self, item_id, text):
        if not text:
            return
        if self.stream_items and item_id not in self.stream_items:
            self.message_delta.emit('\n\n')
        self.stream_items.add(item_id)
        self.message_delta.emit(text)
