"""Native Codex app-server client. All Studio commands run on Qt's GUI thread."""
from __future__ import annotations

import ctypes
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
from time import monotonic
import uuid

from PySide6.QtCore import QDir, QLockFile, QObject, QProcess, QSettings, QTemporaryDir, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QApplication
from . import __version__
from .live_control import CommandError, project_editor_open, require_project_editor
from .codex_shared import SharedHistory, operation_detail, tool_detail
from .codex_workflow import WORKFLOW_LABELS, WORKFLOW_TOOLS, thread_options


def project_key(window):
    if not project_editor_open(window):
        return ''
    project = window.project
    from satellite_studio_v4.input.project_files import identity as disk_identity
    canonical = Path(project.path).resolve()
    try:
        folder_id = disk_identity(canonical.parent)
    except OSError:
        folder_id = None
    location = json.dumps(folder_id) if folder_id else os.path.normcase(str(canonical))
    identity = location + '\0' + str(project.data.get('id', ''))
    return hashlib.sha256(identity.encode('utf-8')).hexdigest()


def _msix_codex():
    """Resolve the registered desktop package even when started from Explorer."""
    from ctypes import wintypes
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    count, size = wintypes.UINT(), wintypes.UINT()
    family = 'OpenAI.Codex_2p2nqsd0c76g0'
    lookup = kernel.GetPackagesByPackageFamily
    lookup.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(wintypes.UINT),
                       ctypes.POINTER(wintypes.LPWSTR), ctypes.POINTER(wintypes.UINT),
                       wintypes.LPWSTR]
    if lookup(family, ctypes.byref(count), None, ctypes.byref(size), None) != 122:
        return
    names = (wintypes.LPWSTR * count.value)()
    buf = ctypes.create_unicode_buffer(size.value)
    if lookup(family, ctypes.byref(count), names, ctypes.byref(size), buf):
        return
    resolve = kernel.GetPackagePathByFullName
    resolve.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(wintypes.UINT), wintypes.LPWSTR]
    for name in names:
        length = wintypes.UINT()
        if resolve(name, ctypes.byref(length), None) == 122:
            folder = ctypes.create_unicode_buffer(length.value)
            if resolve(name, ctypes.byref(length), folder) == 0:
                yield Path(folder.value) / 'app' / 'resources' / 'codex.exe'


def _npm_prefixes():
    shim = shutil.which('codex.cmd')
    if shim:
        yield Path(shim).parent
    prefix = os.environ.get('NPM_CONFIG_PREFIX')
    if prefix:
        yield Path(prefix).expanduser()
    config = os.environ.get('NPM_CONFIG_USERCONFIG')
    rc = Path(config).expanduser() if config else Path.home() / '.npmrc'
    try:
        if rc.is_file() and rc.stat().st_size <= 262144:
            with rc.open(encoding='utf-8-sig', errors='replace') as lines:
                for line in lines:
                    key, sep, value = line.partition('=')
                    if sep and key.strip().lower() == 'prefix':
                        raw = os.path.expandvars(value.strip().strip("'\""))
                        path = Path(raw).expanduser()
                        if path.is_absolute():
                            yield path
    except (OSError, RuntimeError):
        pass
    for var, subdir in [('APPDATA', 'npm'), ('ProgramFiles', 'nodejs')]:
        if os.environ.get(var):
            yield Path(os.environ[var]) / subdir
    node = shutil.which('node.exe')
    if node:
        yield Path(node).parent


def _npm_codex():
    arch = (os.environ.get('PROCESSOR_ARCHITEW6432') or os.environ.get('PROCESSOR_ARCHITECTURE')
            or platform.machine()).lower()
    x64, arm64 = ('x64', 'x86_64'), ('arm64', 'aarch64')
    targets = {'amd64': [x64], 'x86_64': [x64], 'arm64': [arm64, x64],
               'aarch64': [arm64, x64], 'x86': [('ia32', 'i686')]}
    for prefix in dict.fromkeys(_npm_prefixes()):
        if not prefix.is_absolute():
            continue
        scoped = prefix / 'node_modules' / '@openai'
        main = scoped / 'codex'
        for package_arch, rust_arch in targets.get(arch, []):
            name = 'codex-win32-' + package_arch
            for package in (main / 'node_modules' / '@openai' / name, scoped / name, main):
                exe = package / 'vendor' / (rust_arch + '-pc-windows-msvc') / 'codex' / 'codex.exe'
                if exe.is_file():
                    yield exe


def find_codex():
    """Return a native executable, independent of PowerShell aliases and scripts."""
    binary = 'codex.exe' if os.name == 'nt' else 'codex'
    found = shutil.which(binary)
    if found:
        return str(Path(found).absolute())
    if os.name == 'nt':
        try:
            for candidate in _msix_codex():
                if candidate.is_file():
                    return str(candidate)
        except (OSError, AttributeError):
            pass
        for candidate in _npm_codex():
            return str(candidate)
    return ''


TOOLS = {
    'status': 'Read the active Studio project, page and workflow status.',
    'list_projects': 'List Studio projects in the approved project folder.',
    'open_project': 'Open a listed project by name when the user requests it.',
    'list_project_results': 'List supported registered result paths in the current project.',
    'open_result': 'Open a result from the current project in the Studio viewer.',
    'read_run_log': 'Read recent log lines of the active Studio analysis.',
    'navigate': 'Switch to a named Studio workspace page.',
    'catalog': 'Inspect current search results, stacks, pairs, jobs or downloads.',
}

TOOL_LABELS = {
    'status': ('Studio 상태 확인', 'Inspect Studio'),
    'list_projects': ('프로젝트 목록 조회', 'List projects'),
    'open_project': ('프로젝트 열기', 'Open project'),
    'list_project_results': ('프로젝트 결과 조회', 'List project results'),
    'open_result': ('결과 열기', 'Open result'),
    'read_run_log': ('실행 로그 확인', 'Read run log'),
    'navigate': ('작업 화면 이동', 'Navigate Studio'),
    'catalog': ('자료 목록 확인', 'Read catalog'),
}

OPERATIONS = {
    'commandExecution': ('명령 실행', 'Run command'),
    'fileChange': ('파일 변경', 'File changes'),
    'webSearch': ('웹 검색', 'Web search'),
    'imageView': ('이미지 확인', 'View image'),
    'imageGeneration': ('이미지 생성', 'Generate image'),
    'contextCompaction': ('대화 요약', 'Compact conversation'),
    'subAgentActivity': ('에이전트 작업', 'Agent activity'),
    'collabAgentToolCall': ('에이전트 작업', 'Agent activity'),
    'enteredReviewMode': ('검토 시작', 'Start review'),
    'exitedReviewMode': ('검토 종료', 'Finish review'),
    'sleep': ('대기', 'Wait'),
}
TOOLS.update(WORKFLOW_TOOLS)
TOOL_LABELS.update(WORKFLOW_LABELS)


class CodexSession(QObject):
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

    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.settings = window.state
        self.current_project_key = project_key(window)
        self.observed_project = window.project if self.current_project_key else None
        self.bound_project_key = ''
        self.opening_key = ''
        self.creation_lock = None
        self.awaiting_interrupt = False
        self.authenticated = False
        self.ever_connected = False
        self.state = 'disconnected'
        self.detail = ''
        self.models = []
        self.model = ''
        self.thread_default_model = ''
        self.process = None
        self._queued_reader = None
        self.owns_writer = False
        self.submission = None
        self.claiming = False
        self.probing_upgrade = False
        self.waiting_for_writer = False
        self.start_pending = self.steer_pending = False
        self.writer_retry = QTimer(self)
        self.writer_retry.setSingleShot(True)
        self.writer_retry.timeout.connect(self._claim_submission)
        from .codex_approvals import StudioRequests
        self.requests = StudioRequests(self)
        self.shared_history = SharedHistory(self)
        self.thread = ''
        self.turn = ''
        self.pending = {}
        self.request_errors = {}
        self.sequence = 0
        self.selected_path = ''
        self.resume_id = ''
        self.retry_count = 0
        self.retry = QTimer(self)
        self.retry.setSingleShot(True)
        self.retry.timeout.connect(self._launch)
        self.client_id = 'studio_codex_' + uuid.uuid4().hex
        self.scratch = QTemporaryDir()
        self.heartbeat = QTimer(self)
        self.heartbeat.setInterval(15000)
        self.heartbeat.timeout.connect(self._heartbeat)
        self.deadline = QTimer(self)
        self.deadline.setSingleShot(True)
        self.deadline.timeout.connect(lambda: self._transport_lost('Codex 응답 시간이 초과되었습니다.'))
        self.stream_items = set()
        self.interrupt_requested = False
        self.activities = {}
        self.commentary_ids = set()
        QApplication.instance().aboutToQuit.connect(self.disconnect_agent)
        for stack in (getattr(window, 'shell', None), getattr(window, 'session_stack', None)):
            if hasattr(stack, 'currentChanged'):
                stack.currentChanged.connect(self.sync_project)

    def sync_project(self, *_):
        """Detach the old UI immediately; serialize thread changes with any active turn."""
        observed = self.window.project if project_editor_open(self.window) else None
        if observed is self.observed_project:
            return
        self.observed_project = observed
        target = project_key(self.window)
        if target == self.current_project_key:
            return
        self.shared_history.select('')
        busy = self.state == 'busy' and self.owns_writer
        self.submission = None
        self.waiting_for_writer = self.start_pending = self.steer_pending = False
        self.writer_retry.stop()
        if busy:
            self._close_activities('interrupted')
            self.turn_finished.emit()
            self.awaiting_interrupt = True
        self.current_project_key = target
        if self.authenticated:
            self._state('connecting', '프로젝트 대화를 전환하고 있습니다.')
        self.project_changed.emit(target)
        if not self.authenticated:
            return
        if self.process is None and self.selected_path and self.state == 'connecting':
            # The writer is closing. Its replacement binds the latest project.
            return
        if self.awaiting_interrupt:
            self.interrupt()
            self.deadline.start(20000)
        elif not self.opening_key and not self.claiming:
            self._start_thread()

    def _state(self, state, detail=''):
        self.state, self.detail = state, detail
        self.state_changed.emit(state, detail)

    @property
    def bridge(self):
        return getattr(self.window, '_live_control', None)

    def connect_agent(self, path):
        try:
            require_project_editor(self.window)
        except CommandError as error:
            self.error.emit(str(error))
            return
        self.disconnect_agent()
        self.selected_path = str(path)
        self._launch()

    def _launch(self):
        path = self.selected_path
        if not path:
            return
        if not self.bridge or not self.bridge.enabled:
            self._fail('Studio에서 AI 에이전트 연결 사용을 먼저 켜세요.')
            return
        if not path or not Path(path).is_file() or not self.scratch.isValid():
            path = find_codex()
            if not path or not self.scratch.isValid():
                self._transport_lost('Codex 실행 파일 또는 작업 폴더를 찾을 수 없습니다.')
                return
            self.selected_path = path
        proc = self.process = QProcess(self)
        proc.setProgram(str(path))
        proc.setArguments(['app-server', '--disable', 'computer_use', '--enable', 'default_mode_request_user_input',
                           '-c', 'plugins.computer-use@openai-bundled.enabled=false',
                           '-c', 'plugins.unified-computer-use@openai-bundled.enabled=false'])
        proc.setWorkingDirectory(self.scratch.path())
        proc.readyReadStandardOutput.connect(lambda: self._read(proc))
        # Drain diagnostics independently of the NDJSON protocol.
        proc.readyReadStandardError.connect(proc.readAllStandardError)
        proc.started.connect(lambda: self._initialize() if self.process is proc else None)
        proc.errorOccurred.connect(lambda _: self._transport_lost('Codex를 시작하거나 통신할 수 없습니다. ' + proc.errorString())
                                   if self.process is proc else None)
        proc.finished.connect(lambda *_: self._finished_reading(proc))
        self._state('connecting', 'Codex 연결을 확인하고 있습니다.')
        self.deadline.start(60000)
        proc.start()

    def _initialize(self):
        self._request('initialize', {
            'clientInfo': {'name': 'satellite_studio', 'title': 'Satellite Studio', 'version': __version__},
            'capabilities': {'experimentalApi': True},
        }, self._initialized)

    def _initialized(self, _):
        self._write({'method': 'initialized'})
        self._request('account/read', {'refreshToken': False}, self._account)

    def _account(self, result):
        if (result.get('account') or {}).get('type') != 'chatgpt':
            self.deadline.stop()
            self._state('login_required', 'Codex에서 ChatGPT 계정으로 로그인하세요.')
            return
        self._model_page(None, {}, set())
        lease = self._acquire_lease()
        if not lease['ok']:
            self._fail(lease.get('error', 'Studio 연결이 거부되었습니다.'))
            return
        self.authenticated = self.ever_connected = True
        self.heartbeat.start()
        self._start_thread()

    def _model_page(self, cursor, models, cursors):
        params = dict(limit=100, includeHidden=False)
        if cursor:
            params['cursor'] = cursor

        def received(result):
            for item in result.get('data', []):
                slug = item.get('model') or item.get('id')
                if slug and not item.get('hidden'):
                    models[slug] = dict(id=slug, displayName=item.get('displayName') or slug,
                                        isDefault=bool(item.get('isDefault')))
            following = result.get('nextCursor')
            if following and following not in cursors:
                cursors.add(following)
                self._model_page(following, models, cursors)
                return
            self.models = list(models.values())
            if self.model not in models:
                self.model = ''
            self.models_changed.emit()

        self._request('model/list', params, received)

    def set_model(self, model):
        if self.state != 'ready' or (model and not any(item['id'] == model for item in self.models)):
            return False
        if self.model != model:
            self.model = model
            self.models_changed.emit()
        return True

    def login(self):
        if self.state != 'login_required':
            return
        self._state('connecting', '브라우저에서 ChatGPT 로그인을 완료하세요.')
        self.deadline.start(300000)
        self._request('account/login/start', {'type': 'chatgpt'}, self._open_login)

    def _open_login(self, result):
        url = QUrl(result.get('authUrl', ''))
        if url.scheme() != 'https' or not QDesktopServices.openUrl(url):
            self._fail('로그인 페이지를 열 수 없습니다. Codex에서 로그인한 후 다시 연결하세요.')

    def _start_thread(self):
        if not self.bridge or not self.bridge.enabled:
            self._fail('Studio 에이전트 연결이 해제되었습니다.')
            return
        target = self.current_project_key
        if not target:
            self.thread = self.bound_project_key = self.resume_id = ''
            self.deadline.stop()
            self._state('ready', 'Codex 연결됨')
            return
        if self.thread and self.bound_project_key == target:
            self.deadline.stop()
            self._state('ready', 'Codex 연결됨')
            self.shared_history.select(self.thread)
            return
        self.opening_key = target
        project_name = str(self.window.project.data.get('name') or self.window.project.path.parent.name)
        self.thread = self.bound_project_key = self.turn = ''
        self.settings.sync()
        self.resume_id = self.settings.value(f'codex/projects/{target}/thread', '', type=str)
        self._state('connecting', '프로젝트 대화를 여는 중입니다.')
        self.deadline.start(60000)
        if not self.resume_id:
            # Simultaneous Studio instances must not allocate competing threads.
            lock = QLockFile(str(Path(QDir.tempPath()) / ('SatelliteStudio-codex-' + target + '.lock')))
            if not lock.tryLock(0):
                self.opening_key = ''
                QTimer.singleShot(200, self, lambda: self._retry_project(target))
                return
            self.creation_lock = lock
            self.settings.sync()
            self.resume_id = self.settings.value(f'codex/projects/{target}/thread', '', type=str)
        if self.resume_id:
            options = self._project_options()  # Refresh the project-bound Studio route for Desktop too.
            if not self._current_context(target, self.resume_id):
                self.probing_upgrade = True
                self._request('thread/resume', dict(threadId=self.resume_id, excludeTurns=True, **options),
                              self._upgrade_open_thread)
            else:
                self._read_project_thread()
            return
        # Client-owned dynamic tools do not follow a thread to the desktop writer.
        # The project MCP server can serve either writer through the same Studio bridge.
        self._request('thread/start', self._project_options(),
                      lambda result: self._name_thread(result, project_name))

    def _recover_empty_thread(self, detail):
        project = self.opening_key or self.bound_project_key
        old = self.resume_id
        if not old or not project or project != self.current_project_key:
            return False
        detail = detail.lower()
        if not any(message in detail for message in ('no rollout found', 'thread not found')):
            return False
        from .chat_archive import ChatArchive
        prefix = f'codex/projects/{project}/'
        lock = QLockFile(str(Path(QDir.tempPath()) / ('SatelliteStudio-codex-' + project + '.lock')))
        if self.creation_lock or not lock.tryLock(0):
            return False
        self.settings.sync()
        if (self.settings.value(prefix + 'thread', '', type=str) != old
                or self.settings.value(prefix + 'usedThread', '', type=str) == old
                or not ChatArchive().is_empty(project)):
            lock.unlock()
            return False
        self.creation_lock = lock
        self.recovering_project = project
        self.probing_upgrade = False
        self.opening_key = project
        self.resume_id = ''
        # Keep the old binding on disk until the replacement has been named.
        name = str(self.window.project.data.get('name') or self.window.project.path.parent.name)
        self._request('thread/start', self._project_options(), lambda result: self._name_thread(result, name))
        return True

    def _project_options(self):
        return thread_options(Path(self.window.project.path).resolve().parent, self.bridge, self.client_id)

    def _current_context(self, project, thread_id):
        return self.settings.value(f'codex/projects/{project}/workspace_context', '', type=str) == 'mcp2:' + thread_id

    def _record_context(self, project, thread_id):
        self.settings.setValue(f'codex/projects/{project}/workspace_context', 'mcp2:' + thread_id)
        self.settings.sync()

    def _read_project_thread(self):
        self._request('thread/read', dict(threadId=self.resume_id, includeTurns=False), self._thread_started)

    def _upgrade_open_thread(self, result):
        self.probing_upgrade = False
        self.owns_writer = True
        if self.opening_key != self.current_project_key:
            self._yield_writer()
            return
        self._upgrade_context(self.opening_key, self.resume_id, lambda: self._thread_started(result))

    def _upgrade_context(self, project, thread_id, done):
        # Prior releases persisted an instruction allowing only eight tools. A new
        # resume configuration alone doesn't replace that message in the conversation.
        options = self._project_options()
        text = ('Satellite Studio updated this project’s supported tools. For Studio operations follow '
                'this current project context. Legacy client-owned studio_* tools are superseded '
                'by the satellite_studio MCP server and its project-bound CLI. ' + options['developerInstructions'])
        def recorded(_):
            self._record_context(project, thread_id)
            done()
        self._request('thread/inject_items', dict(threadId=thread_id, items=[
            dict(type='message', role='developer', content=[dict(type='input_text', text=text)])]), recorded)

    def _name_thread(self, result, project_name):
        self.owns_writer = True
        # app-server materializes the rollout when a new thread is named.
        # An unnamed, never-used thread cannot be resumed after a cold restart.
        thread_id = (result.get('thread') or {}).get('id')
        if not thread_id:
            self._fail('Codex 대화를 시작할 수 없습니다.')
            return
        self._request('thread/name/set', dict(threadId=thread_id, name='Satellite Studio · ' + project_name[:120]),
                      lambda _: self._thread_started(result))

    def _retry_project(self, key):
        if (self.authenticated and self.current_project_key == key and not self.opening_key
                and not self.thread and not self.awaiting_interrupt):
            self._start_thread()

    def _release_creation_lock(self):
        if self.creation_lock:
            self.creation_lock.unlock()
            self.creation_lock = None

    def _dispatch(self, name, args):
        if not self.bridge or not self.bridge.enabled:
            return dict(ok=False, error='Studio agent control has been disabled.')
        return self.bridge.dispatch(dict(id=uuid.uuid4().hex, token=self.bridge.token,
                                         client_id=self.client_id, command=name, args=args))

    def _thread_started(self, result):
        opened, self.opening_key = self.opening_key, ''
        recovered = opened == getattr(self, 'recovering_project', None)
        self.recovering_project = ''
        thread_id = (result.get('thread') or {}).get('id')
        if not opened or not thread_id or (self.resume_id and self.resume_id != thread_id):
            self._fail('Codex 대화를 시작할 수 없습니다.')
            return
        if not self.resume_id:
            self.settings.setValue(f'codex/projects/{opened}/thread', thread_id)
            self._record_context(opened, thread_id)
            self.settings.sync()
            if self.settings.status() != QSettings.Status.NoError:
                self._fail('프로젝트 대화 연결 정보를 저장할 수 없습니다.')
                return
        self._release_creation_lock()
        if opened != self.current_project_key:
            if self.owns_writer and self.process is not None:
                self._yield_writer()
            else:
                self._start_thread()
            return
        self.thread = self.resume_id = thread_id
        self.bound_project_key = opened
        if self.submission and self.owns_writer:
            self.submission['threadId'] = thread_id
            self._start_submission()
            return
        self.thread_default_model = result.get('model') or next(
            (item['id'] for item in self.models if item['isDefault']), '')
        self.retry_count = 0
        self.heartbeat.start()
        self.deadline.stop()
        if not recovered and self.owns_writer and self.process is not None:
            self._yield_writer()
            return
        self._state('ready', 'Codex 연결됨')
        self.shared_history.select(self.thread)

    def _yield_writer(self):
        """Release this app-server's exclusive writer so the desktop can continue the thread."""
        if not self.owns_writer or self.process is None:
            return
        self.owns_writer = False
        proc, self.process = self.process, None
        self.pending.clear()
        self.request_errors.clear()
        self.shared_history.loading = False
        self.opening_key = ''
        self.deadline.stop()
        self._state('connecting', '공유 대화를 동기화하고 있습니다.')
        def released(*_):
            proc.deleteLater()
            if self.selected_path and self.process is None and self.state == 'connecting':
                self._launch()
        proc.finished.connect(released)
        proc.closeWriteChannel()
        QTimer.singleShot(500, proc, lambda: proc.kill() if proc.state() != QProcess.ProcessState.NotRunning else None)

    def _heartbeat(self):
        if self._dispatch('heartbeat', {})['ok']:
            return
        if self.bridge and self.bridge.enabled and self.bridge.lease_reason(self.client_id) == 'lease_expired':
            if self._acquire_lease()['ok']:
                return
        self._fail('Studio 에이전트 연결이 해제되었습니다.')

    def _acquire_lease(self):
        return self._dispatch('agent_connect', dict(client_id=self.client_id, name='Codex', mode='assist'))

    def send(self, text):
        self.sync_project()
        if self.state != 'ready' or not text.strip():
            return False
        if self.bound_project_key != self.current_project_key or not self.thread:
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
        self.turn = ''
        self.interrupt_requested = False
        self.stream_items.clear()
        self.activities.clear()
        self.commentary_ids.clear()
        params = dict(threadId=self.thread, clientUserMessageId=uuid.uuid4().hex,
                      input=[dict(type='text', text=text)])
        if self.model:
            params['model'] = self.model
        elif self.thread_default_model:
            # turn/start overrides stick to the thread, including when switching
            # the picker back from a specific model to the server's default.
            params['model'] = self.thread_default_model
        self.submission = params
        self._state('busy', 'Codex 응답 중')
        self.deadline.start(60000)
        if self.owns_writer:
            self._start_submission()
        else:
            self._claim_submission()
        return True

    def _claim_submission(self):
        if not self.submission or self.claiming or self.bound_project_key != self.current_project_key:
            return
        self.claiming = True
        self._request('thread/resume', dict(threadId=self.thread, excludeTurns=True, **self._project_options()),
                      self._claimed_writer)

    def _wait_for_writer(self):
        self.claiming = False
        self.waiting_for_writer = True
        self.deadline.stop()
        self._state('busy', self._tr('Codex 앱이 이 대화를 사용 중입니다. 입력을 Studio에서 보관하고 있습니다.',
                                     'The Codex app owns this chat. Studio is holding your message.'))
        self.shared_history.poll()
        self.writer_retry.start(3000)

    def can_steer(self):
        return (self.owns_writer and self.state == 'busy' and bool(self.turn) and not self.start_pending
                and not self.steer_pending and not self.interrupt_requested and not self.awaiting_interrupt)

    def steer(self, text):
        self.sync_project()
        if not text.strip() or not self.can_steer() or self.current_project_key != self.bound_project_key:
            return False
        key, thread, turn = self.bound_project_key, self.thread, self.turn
        self.steer_pending = True
        self.composer_changed.emit()
        def received(_):
            if self.thread != thread or self.current_project_key != key or self.turn != turn:
                return
            self.steer_pending = False
            self.input_committed.emit(key, text)
            self.composer_changed.emit()
        def rejected(detail):
            if self.thread == thread and self.current_project_key == key and self.turn == turn:
                self.steer_pending = False
                self.composer_changed.emit()
                self.composer_notice.emit(self._tr('추가 지시를 보내지 못했습니다. 입력을 보관했습니다.',
                                                   'Could not send the follow-up. Your draft was kept.') + ' ' + str(detail))
        self._request('turn/steer', dict(threadId=thread, expectedTurnId=turn, clientUserMessageId=uuid.uuid4().hex,
                                         input=[dict(type='text', text=text)]), received, rejected)
        return True

    def _claimed_writer(self, result):
        self.owns_writer = True
        self.waiting_for_writer = False
        self.writer_retry.stop()
        if (not self.submission or self.submission['threadId'] != self.thread or
                self.thread != (result.get('thread') or {}).get('id')):
            self.claiming = False
            self._yield_writer()
            return
        if self._current_context(self.bound_project_key, self.thread):
            self._start_submission()
        else:
            self._upgrade_context(self.bound_project_key, self.thread, self._start_submission)

    def _start_submission(self):
        self.claiming = False
        params, self.submission = self.submission, None
        if not params or self.current_project_key != self.bound_project_key:
            self.awaiting_interrupt = False
            self._yield_writer()
            return
        self.settings.setValue(f'codex/projects/{self.bound_project_key}/usedThread', self.thread)
        self.settings.sync()
        self.start_pending = True
        self.deadline.start(60000)
        self.composer_changed.emit()
        project, thread = self.bound_project_key, self.thread
        def received(result):
            if self.thread != thread:
                return
            self.start_pending = False
            if self.bound_project_key == self.current_project_key == project:
                self.input_committed.emit(project, params['input'][0]['text'])
            self._turn_started(result)
            self.composer_changed.emit()
        self._request('turn/start', params, received)

    def _turn_started(self, result):
        self.turn = (result.get('turn') or {}).get('id', '')
        self.deadline.stop()
        if self.interrupt_requested:
            self.interrupt()
            if self.awaiting_interrupt:
                self.deadline.start(20000)

    def interrupt(self):
        if self.state != 'busy' and not self.awaiting_interrupt:
            return
        self.interrupt_requested = True
        if self.submission is not None:
            self.submission = None
            self.waiting_for_writer = False
            self.writer_retry.stop()
            self.deadline.stop()
            self._state('ready', 'Codex 연결됨')
            return
        if self.turn and not any(name == 'turn/interrupt' for name, _ in self.pending.values()):
            self._request('turn/interrupt', dict(threadId=self.thread, turnId=self.turn), lambda _: None)

    def _drop_transport(self):
        self.shared_history.select('')
        self.owns_writer = False
        self.claiming = False
        self.probing_upgrade = False
        self.submission = None
        self.waiting_for_writer = self.start_pending = self.steer_pending = False
        self.writer_retry.stop()
        self.requests.invalidate()
        self.heartbeat.stop()
        self.deadline.stop()
        proc, self.process = self.process, None
        if self.bridge and self.bridge.has_lease(self.client_id):
            self._dispatch('agent_disconnect', {})
        self.pending.clear()
        self.request_errors.clear()
        self._release_creation_lock()
        self.authenticated = self.awaiting_interrupt = False
        self.opening_key = self.bound_project_key = ''
        self._close_activities('interrupted')
        self.thread = self.turn = ''
        if proc is not None:
            proc.closeWriteChannel()
            if proc.state() != QProcess.ProcessState.NotRunning:
                proc.kill()
                proc.waitForFinished(1000)
            proc.deleteLater()
        if self.state == 'busy':
            self.turn_finished.emit()

    def disconnect_agent(self):
        self.retry.stop()
        self.selected_path = self.resume_id = ''
        self.ever_connected = False
        self.thread_default_model = ''
        self.retry_count = 0
        self._drop_transport()
        self._state('disconnected')

    def _transport_lost(self, message):
        if not self.ever_connected or not self.bridge or not self.bridge.enabled:
            self._fail(message)
            return
        if self.state == 'busy':
            self.error.emit('응답이 중단되었습니다. 다시 연결된 후 필요한 요청을 직접 보내세요.')
        self._drop_transport()
        delay = min(30, 2 ** min(self.retry_count, 5))
        self.retry_count += 1
        self._state('connecting', f'{message} {delay}초 후 다시 연결합니다.')
        self.retry.start(delay * 1000)

    def _fail(self, message):
        self.disconnect_agent()
        self.error.emit(str(message))

    def _write(self, message):
        if self.process is not None:
            payload = json.dumps(message, ensure_ascii=False).encode('utf-8') + b'\n'
            self.process.write(payload)

    def _request(self, method, params, callback, on_error=None):
        self.sequence += 1
        self.pending[self.sequence] = (method, callback)
        if on_error:
            self.request_errors[self.sequence] = on_error
        self._write(dict(id=self.sequence, method=method, params=params))

    def _finished_reading(self, proc):
        if self.process is proc:
            self._read(proc, closing=True)
            if self.process is proc:
                self._transport_lost('Codex 프로세스 연결이 종료되었습니다.')

    def _read(self, proc, *, closing=False):
        if self.process is not proc or (self._queued_reader is proc and not closing):
            return
        self._queued_reader = None
        deadline = monotonic() + .006
        while self.process is proc and proc.canReadLine():
            try:
                message = json.loads(bytes(proc.readLine()))
                if not isinstance(message, dict):
                    raise ValueError()
                self._handle(message)
            except (ValueError, KeyError, TypeError, AttributeError):
                self._fail('Codex 응답 형식을 확인할 수 없습니다. 설치 버전을 확인하세요.')
            if not closing and self.process is proc and monotonic() >= deadline and proc.canReadLine():
                # Qt will not emit readyRead again for bytes already in this buffer.
                self._queued_reader = proc
                def resume():
                    if self._queued_reader is proc:
                        self._queued_reader = None
                        self._read(proc)
                QTimer.singleShot(0, self, resume)
                break

    def _handle(self, message):
        self.sync_project()
        method = message.get('method')
        request_id = message.get('id')
        params = message.get('params') or {}
        if not method:
            entry = self.pending.pop(request_id, None)
            on_error = self.request_errors.pop(request_id, None)
            if entry:
                name, callback = entry
                if 'error' in message:
                    detail = name + ': ' + str(message['error'].get('message', 'Codex 오류'))[:1000]
                    if on_error:
                        on_error(detail)
                        return
                    if name == 'thread/resume':
                        self.claiming = False
                    if name in ('thread/read', 'thread/resume') and self._recover_empty_thread(detail):
                        return
                    if name == 'thread/turns/list':
                        self.shared_history.loading = False
                    elif name == 'thread/resume' and self.probing_upgrade:
                        self.probing_upgrade = False
                        if 'active writer' in detail.lower():
                            self._read_project_thread()
                        else:
                            self._fail(detail)
                    elif name == 'thread/resume' and not self.submission:
                        self._start_thread()
                    elif name == 'thread/resume' and self.submission and 'active writer' in detail.lower():
                        self._wait_for_writer()
                    elif name == 'turn/interrupt':
                        self.error.emit(detail)
                    elif name == 'model/list':
                        self.error.emit(detail)
                    elif name in ('turn/start', 'thread/resume'):
                        self.submission = None
                        self.waiting_for_writer = self.start_pending = False
                        self.writer_retry.stop()
                        self.deadline.stop()
                        if self.awaiting_interrupt:
                            self.awaiting_interrupt = False
                            self._start_thread()
                        else:
                            self._state('ready', 'Codex 연결됨')
                            self.error.emit(detail)
                            self.turn_finished.emit()
                            self._yield_writer()
                    elif name in ('thread/read', 'thread/start') and self.opening_key != self.current_project_key:
                        self.opening_key = ''
                        self._release_creation_lock()
                        self._start_thread()
                    elif self.ever_connected and name in ('initialize', 'account/read', 'thread/resume'):
                        self._transport_lost(detail)
                    else:
                        self._fail(detail)
                else:
                    callback(message.get('result') or {})
            return
        if request_id is not None:
            if method == 'item/tool/call':
                self._tool(request_id, params)
            elif not self.requests.receive(request_id, method, params):
                self._write(dict(id=request_id, error=dict(code=-32601, message='Unsupported Studio request')))
            return
        if method == 'serverRequest/resolved':
            self.requests.resolved(params.get('threadId'), params.get('requestId'))
            return
        if method == 'account/login/completed' and self.state == 'connecting':
            if params.get('success'):
                self.deadline.start(60000)
                self._request('account/read', {'refreshToken': False}, self._account)
            else:
                self.deadline.stop()
                self._state('login_required', '로그인을 완료한 후 다시 시도하세요.')
            return
        if method == 'account/updated' and self.authenticated and 'authMode' in params:
            if params['authMode'] not in ('chatgpt', 'chatgptAuthTokens'):
                self._fail('Codex 로그인 상태가 변경되었습니다. 다시 연결하세요.')
            return
        if self.awaiting_interrupt and params.get('threadId') == self.thread:
            if method == 'turn/started':
                self.turn = (params.get('turn') or {}).get('id', '')
                self.interrupt()
            elif method == 'turn/completed':
                self.awaiting_interrupt = False
                self.turn = ''
                if self.owns_writer and self.process is not None:
                    self._yield_writer()
                else:
                    self._start_thread()
            return
        if not self.owns_writer or self.state != 'busy' or params.get('threadId') != self.thread:
            return
        if self.turn and params.get('turnId') not in (None, self.turn):
            return
        if method == 'turn/started':
            self.turn = (params.get('turn') or {}).get('id', '')
        elif method == 'item/agentMessage/delta':
            item_id = params.get('itemId', '')
            delta = params.get('delta', '')
            if item_id in self.commentary_ids:
                self._progress_delta(item_id, 'commentary', 'Codex', delta)
            else:
                self._append(item_id, delta)
        elif method in ('item/started', 'item/completed'):
            self._item_event(params.get('item') or {}, method == 'item/completed')
        elif method == 'item/plan/delta':
            self._progress_delta(params['itemId'], 'plan', self._tr('계획', 'Plan'), params.get('delta', ''))
        elif method == 'turn/plan/updated':
            steps = params.get('plan') or []
            symbols = {'pending': '○', 'inProgress': '●', 'completed': '✓'}
            lines = [params.get('explanation') or '']
            lines.extend(symbols.get(s.get('status'), '○') + ' ' + s.get('step', '') for s in steps)
            self._activity('plan', 'plan', self._tr('계획', 'Plan'), '\n'.join(filter(None, lines)),
                           'done' if steps and all(s.get('status') == 'completed' for s in steps) else 'running')
        elif method == 'item/mcpToolCall/progress':
            from .agent_workspace import public_log
            item_id = params.get('itemId', '')
            old = self.activities.get(item_id)
            if old:
                self._activity(item_id, old[0], old[1], public_log(str(params.get('message', '')))[:500], 'running')
        elif method == 'error' and params.get('willRetry'):
            self._activity('retry', 'operation', self._tr('Codex 응답 재시도', 'Retrying response'), '', 'running')
        elif method == 'turn/completed':
            turn = params.get('turn') or {}
            self.deadline.stop()
            if turn.get('status') == 'failed':
                self.error.emit((turn.get('error') or {}).get('message', '응답을 완료할 수 없습니다.'))
            status = {'failed': 'failed', 'interrupted': 'interrupted'}.get(turn.get('status'), 'done')
            self._close_activities(status)
            self.turn = ''
            self.start_pending = self.steer_pending = False
            self._state('ready', 'Codex 연결됨')
            self.turn_finished.emit()
            self._yield_writer()

    def _tr(self, ko, en):
        return en if getattr(getattr(self.window, 'language', None), 'lang', 'ko') == 'en' else ko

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

    def _progress_delta(self, item_id, kind, label, delta):
        old = self.activities.get(item_id)
        self._activity(item_id, kind, label, (old[2] if old else '') + delta, 'running')

    def _item_event(self, item, completed):
        item_id = item.get('id', '')
        kind = item.get('type')
        old = self.activities.get(item_id)
        detail = old[2] if old else ''
        status = 'done' if completed else 'running'
        if completed and (item.get('status') in ('failed', 'declined') or item.get('success') is False):
            status = 'failed'
        if kind == 'agentMessage':
            if item.get('phase') in ('commentary', 'partial_answer') or item_id in self.commentary_ids:
                self.commentary_ids.add(item_id)
                self._activity(item_id, 'commentary', 'Codex', item.get('text') or detail, status)
            elif completed and item_id not in self.stream_items:
                self._append(item_id, item.get('text', ''))
        elif kind == 'plan':
            self._activity(item_id, 'plan', self._tr('계획', 'Plan'), item.get('text') or detail, status)
        elif kind == 'imageView' and completed and item.get('path'):
            # Show the image Codex opened, as the Codex app does.
            from PySide6.QtCore import QUrl
            name = Path(str(item['path'])).name.replace('[', '').replace(']', '')
            href = bytes(QUrl.fromLocalFile(str(item['path'])).toEncoded()).decode('ascii')
            self._append(item_id, f'![{name}](<{href}>)')
        elif kind in ('dynamicToolCall', 'mcpToolCall'):
            tool = str(item.get('tool', '')).removeprefix('studio_')
            label = self._tr(*TOOL_LABELS[tool]) if tool in TOOL_LABELS else tool[:100]
            if tool in TOOL_LABELS:
                detail = tool_detail(item, tool, self._tr) or detail
            self._activity(item_id, 'tool', label, detail, status)
        elif kind in OPERATIONS:
            if kind == 'fileChange':
                paths = [str(change['path']) for change in item.get('changes', []) if change.get('path')]
                if paths:
                    detail = '\n'.join(paths)
            detail = operation_detail(item, self._tr) or detail
            self._activity(item_id, 'operation', self._tr(*OPERATIONS[kind]), detail, status)
            if kind == 'fileChange' and self.turn and item_id:
                self.file_event.emit(f'{self.turn}/{item_id}', item, completed)

    def _append(self, item_id, text):
        if not text:
            return
        if self.stream_items and item_id not in self.stream_items:
            self.message_delta.emit('\n\n')
        self.stream_items.add(item_id)
        self.message_delta.emit(text)

    def _tool(self, request_id, params):
        self.sync_project()
        name = params.get('tool', '').removeprefix('studio_')
        args = params.get('arguments') or {}
        try:
            require_project_editor(self.window)
        except CommandError as error:
            self._write(dict(id=request_id, result=dict(success=False,
                contentItems=[dict(type='inputText', text=str(error))])))
            return
        current_turn = (self.owns_writer and self.state == 'busy' and params.get('threadId') == self.thread
                        and self.bound_project_key == self.current_project_key
                        and (not self.turn or params.get('turnId') in (None, self.turn)))
        if (not current_turn
                or name not in TOOLS or params.get('tool') != 'studio_' + name
                or not isinstance(args, dict) or not self.bridge or not self.bridge.enabled
                or not self.bridge.has_lease(self.client_id)):
            result = dict(ok=False, error='This Studio tool is unavailable.')
        else:
            self.tool_activity.emit(name)
            result = self._dispatch(name, args)
        call_id = params.get('callId', '')
        if name in TOOL_LABELS and current_turn:
            payload = result.get('result') or result
            detail = ''
            if not result.get('ok'):
                from .agent_workspace import public_log
                detail = public_log(str(result.get('error', '')))[:500]
            elif name == 'status':
                detail = str(payload.get('page', ''))[:150]
            elif name == 'read_run_log':
                detail = str(len(payload.get('lines', []))) + self._tr('줄', ' lines')
            elif name in ('list_projects', 'list_project_results'):
                count = len(payload.get('records', [])) if name == 'list_projects' else payload.get('total', 0)
                detail = str(count) + self._tr('개', ' items')
            self._activity(call_id, 'tool', self._tr(*TOOL_LABELS[name]), detail,
                           'done' if result.get('ok') else 'failed')
        image=None
        if name=='inspect_palette_map' and result.get('ok'):
            payload=dict(result['result']);image=payload.pop('image_jpeg')
            result=dict(result,result=payload)
        content = json.dumps(result, ensure_ascii=False, default=str)
        if len(content) > 65000:
            content = json.dumps(dict(truncated=True, preview=content[:63000]), ensure_ascii=False)
        items=[dict(type='inputText',text=content)]
        if image:items.append(dict(type='inputImage',imageUrl='data:image/jpeg;base64,'+image))
        self._write(dict(id=request_id,result=dict(success=bool(result['ok']),contentItems=items)))

