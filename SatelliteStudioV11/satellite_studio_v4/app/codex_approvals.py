"""Single-use, project- and transport-bound replies to Codex server requests."""
import ntpath
import re

from PySide6.QtCore import QObject, Signal

COMMAND = 'item/commandExecution/requestApproval'
FILES = 'item/fileChange/requestApproval'
PERMISSIONS = 'item/permissions/requestApproval'
MCP = 'mcpServer/elicitation/request'
QUESTIONS = 'item/tool/requestUserInput'
METHODS = {COMMAND, FILES, PERMISSIONS, MCP, QUESTIONS}


def provider_caption(value):
    """Use ordinary provider-facing copy only, never transport fields or program text."""
    if not isinstance(value, str):
        return ''
    text = ' '.join(value.split())
    if (len(text) > 260 or not re.fullmatch(r'[\w\s.,?!·:%\-–’]+', text) or
            re.search(r'(?i:\b(?:get|set|invoke|remove|select|new|write|out|add|start|move|copy|export|import)-[a-z]+\b)|'
                      r'--\w|\s-\w|\b\w+\.\w+\b|'
                      r'(?i:\b(?:powershell|pwsh|python|curl|bash|cmd|chmod|sudo)\b)|'
                      r'(?i:^(?:git|echo|printf|rm|ls|rg|grep|cat|npm|node|mkdir|del|select|insert|update)\s+'
                      r'(?!(?:the|a|an|your)\b))', text)):
        return ''
    return text.replace('_', ' ')


def form_questions(params):
    """Represent the primitive fields supported by Studio. None requires provider-specific UI."""
    schema = params.get('requestedSchema') or {}
    fields = schema.get('properties', {})
    required = schema.get('required', [])
    if (params.get('mode') != 'form' or schema.get('type') != 'object'
            or not isinstance(fields, dict) or len(fields) > 16
            or not isinstance(required, list) or not all(name in fields for name in required)):
        return None
    result = []
    for key, spec in fields.items():
        if not isinstance(spec, dict):
            return None
        kind = spec.get('type')
        if (kind not in ('boolean', 'string', 'integer') or spec.get('format') or spec.get('writeOnly')
                or re.search(r'password|passwd|secret|token|credential|api[\W_]*key|비밀번호|인증키', key, re.I)):
            return None
        options = []
        if kind == 'boolean':
            options = [dict(label='True', value=True), dict(label='False', value=False)]
        elif 'oneOf' in spec:
            options = [dict(label=item['title'], value=item['const']) for item in spec['oneOf']]
        elif 'enum' in spec:
            names = spec.get('enumNames') or spec['enum']
            if len(names) != len(spec['enum']):
                return None
            options = [dict(label=label, value=value) for label, value in zip(names, spec['enum'])]
        if len(options) > 128:
            return None
        title = provider_caption(spec.get('title')) or provider_caption(key)
        description = provider_caption(spec.get('description'))
        if description:
            title = ' · '.join(filter(None, (title, description)))
        result.append(dict(id=key, question=title, options=options, required=key in required, spec=spec))
    return result


def form_content(fields, answers):
    if fields is None:
        return None
    result = {}
    for field in fields:
        key, spec = field['id'], field['spec']
        if key not in answers:
            if field['required']:
                return None
            continue
        value = answers[key]
        if field['options'] and not any(type(value) is type(o['value']) and value == o['value'] for o in field['options']):
            return None
        if spec['type'] == 'integer':
            if not re.fullmatch(r'[+-]?\d{1,20}', str(value)):
                return None
            value = int(value)
            if value < spec.get('minimum', value) or value > spec.get('maximum', value):
                return None
        if spec['type'] == 'string' and (not isinstance(value, str)
                or not spec.get('minLength', 0) <= len(value) <= min(8192, spec.get('maxLength', 8192))):
            return None
        result[key] = value
    return result


def _command_summary(params, tr):
    text = str(params.get('command') or '').strip()
    # A Windows shell wrapper identifies the interpreter, not the requested work.
    wrapper = re.fullmatch(r'(?i)(?:"[^"]*\\(?:pwsh|powershell)\.exe"|(?:pwsh|powershell)(?:\.exe)?)'
                           r'\s+(?:-NoProfile\s+)?-(?:Command|c)\s+(.+)', text, re.S)
    if wrapper:
        text = wrapper[1].strip().strip("'\"")
    actions = params.get('commandActions') or []
    verbs = {a.get('type') for a in actions}
    expressions = [text, *(str(a.get('command', '')) for a in actions)]
    joined = '\n'.join(expressions)
    if params.get('kind') == 'writeStdin':
        return tr('실행 중인 프로그램에 입력을 보내려고 합니다. 프로그램이 파일이나 설정을 바꿀 수 있습니다.',
                  'Codex wants to send input to a running program. The program may change files or settings.'), text
    if re.search(r'(?i)(?:^|[\s;&|\x27\x22])(?:remove-item|rm|rmdir|del|erase|unlink)\s', joined):
        return tr('파일이나 폴더를 삭제할 수 있는 작업을 실행하려고 합니다.',
                  'Codex wants to run a task that can delete files or folders.'), text
    if re.search(r'(?i)(?:^|[\s;&|\x27\x22])(?:set-content|out-file|add-content|move-item|copy-item|rename-item|'
                 r'new-item|mkdir|mv|cp|tee)\s', joined):
        return tr('파일이나 폴더를 만들거나 변경할 수 있는 작업을 실행하려고 합니다.',
                  'Codex wants to run a task that can create or change files or folders.'), text
    # Only describe a read action when the parser and the command agree.
    # A pipeline, redirection, script or command substitution can do additional work.
    simple = not any(re.search(r'[;&|<>$\x60()\r\n]|--pre(?:=|\s)|\s-exec\b', s) for s in expressions)
    match = re.match(r'(?i)^([a-z][a-z0-9-]*)\b', text)
    verb = match[1].lower() if match else ''
    known = {'get-content':'read','cat':'read','head':'read','tail':'read',
             'get-childitem':'listFiles','ls':'listFiles','dir':'listFiles',
             'select-string':'search','rg':'search','grep':'search'}
    action = known.get(verb)
    if simple and ((action and (not verbs or verbs == {action})) or (not text and verbs in ({'read'},{'listFiles'},{'search'}))):
        action = action or next(iter(verbs))
        labels = {'read': ('파일 내용을 읽으려고 합니다.', 'Codex wants to read a file.'),
                  'listFiles': ('폴더에 어떤 파일이 있는지 확인하려고 합니다.', 'Codex wants to list the files in a folder.'),
                  'search': ('파일이나 그 안의 내용을 검색하려고 합니다.', 'Codex wants to search for files or their contents.')}
        return tr(*labels[action]), text
    if re.match(r'(?i)^(invoke-webrequest|invoke-restmethod|curl|wget)\s', text):
        return tr('네트워크로 데이터를 주고받는 작업을 실행하려고 합니다. 파일이 바뀔 수 있습니다.',
                  'Codex wants to transfer data over the network. The task may change files.'), text
    return tr('컴퓨터에서 작업을 실행하려고 합니다. 이 작업은 파일이나 설정을 바꿀 수 있습니다.',
              'Codex wants to run a task on your computer. It may change files or settings.'), text


def _outside_project(session, value, cwd=''):
    project = getattr(session.window, 'project', None)
    root = getattr(project, 'root', None) or getattr(getattr(project, 'path', None), 'parent', None)
    if not root or not isinstance(value, str) or not value:
        return False
    # Compare path components without accessing drives, network shares, or targets.
    base = ntpath.normpath(str(root))
    resolved = ntpath.normpath(ntpath.join(str(cwd or base), value))
    try:
        return ntpath.normcase(ntpath.commonpath([base, resolved])) != ntpath.normcase(base)
    except ValueError:
        return True


def _command_paths(command):
    path = r'(?:[a-zA-Z]:[\\/]|\\\\|/)'
    pattern = rf'''(["'])({path}[^"'\r\n]+)\1|(?<![\w:/\\])({path}[^\s"';&|]+)'''
    return [m[2] or m[3] for m in re.finditer(pattern, command)]


def _permission_scope(profile, paths, tr):
    descriptions = []
    network = profile.get('network') or {}
    if network.get('enabled'):
        descriptions.append(tr('네트워크 연결도 허용합니다.', 'This allows network connections.'))
    fs = profile.get('fileSystem') or {}
    access = set()
    extra = any(value and key not in ('network','fileSystem') for key,value in profile.items())
    extra |= any(value and key not in ('enabled',) for key,value in network.items())
    extra |= any(value and key not in ('read','write','entries','globScanMaxDepth') for key,value in fs.items())
    for kind in ('read','write'):
        if fs.get(kind):
            access.add(kind)
            paths.extend(fs[kind])
    outside = False
    whole_system = False
    for entry in fs.get('entries') or []:
        kind = entry.get('access')
        if kind == 'deny':
            continue
        if kind not in ('read','write'):
            extra = True
            continue
        access.add(kind)
        path = entry.get('path') or {}
        if path.get('type') == 'special':
            scope = (path.get('value') or {}).get('kind')
            outside |= scope in ('root','tmpdir','slash_tmp')
            whole_system |= scope == 'root'
            extra |= scope not in ('project_roots','root','tmpdir','slash_tmp')
        else:
            paths.append(path.get('path') or path.get('pattern'))
    if 'read' in access:
        descriptions.append(tr('지정된 위치에서 파일을 읽을 수 있습니다.', 'Codex can read files in the requested locations.'))
    if 'write' in access:
        descriptions.append(tr('지정된 위치에서 파일을 만들거나 변경할 수 있습니다.',
                               'Codex can create or change files in the requested locations.'))
    if whole_system:
        descriptions.append(tr('파일 시스템 전체가 요청 범위에 포함됩니다.', 'The request covers the entire filesystem.'))
    if extra:
        descriptions.append(tr('Studio에서 세부 범위를 확인하기 어려운 추가 권한도 포함됩니다.',
                               'The request includes additional permissions whose scope Studio cannot describe.'))
    return descriptions, outside


def permission_prompt(session, method, params):
    tr = session._tr
    lines, paths = [], []
    cwd = params.get('cwd') or ''
    if method == COMMAND:
        summary, command = _command_summary(params, tr)
        lines.append(summary)
        paths.append(cwd)
        paths.extend(action.get('path') for action in params.get('commandActions') or [])
        # Paths are used internally only to flag outside-project access.
        paths.extend(_command_paths(command))
    elif method == FILES:
        changes = params.get('_studioChanges') or []
        operations = {change[0] for change in changes}
        if 'delete' in operations:
            lines.append(tr('파일을 삭제하는 변경 사항을 적용하려고 합니다.',
                            'Codex wants to apply changes that delete files.'))
        elif operations == {'add'}:
            lines.append(tr('새 파일을 만들려고 합니다.', 'Codex wants to create new files.'))
        elif operations == {'update'}:
            lines.append(tr('기존 파일을 변경하려고 합니다.', 'Codex wants to change existing files.'))
        else:
            lines.append(tr('파일을 추가하거나 변경하거나 삭제하려고 합니다.', 'Codex wants to add, change, or delete files.'))
        paths.extend(path for _, path in changes)
        if params.get('grantRoot'):
            paths.append(params['grantRoot'])
            lines.append(tr('허용하면 이번 대화가 끝날 때까지 해당 폴더에 계속 쓸 수 있습니다.',
                            'Allowing this may grant write access to that folder for the rest of this chat.'))
    elif method == PERMISSIONS:
        lines.append(tr('이번 작업이 끝날 때까지 사용할 권한을 요청합니다.',
                        'Codex is asking for permissions until this task ends.'))
    elif method == MCP:
        server = str(params.get('serverName') or '')
        meta = params.get('_meta') or {}
        if server == 'satellite_studio':
            from .codex_session import TOOL_LABELS
            label = TOOL_LABELS.get(str(meta.get('tool_name') or ''))
            if label:
                return tr('Studio에서 ‘' + label[0] + '’ 작업을 실행하려고 합니다.',
                          'Codex wants to use “' + label[1] + '” in Studio.')
            return tr('연결된 Studio 기능을 실행하려고 합니다.', 'Codex wants to use a connected Studio feature.')
        provider = server.replace('_',' ').replace('-',' ') if re.fullmatch(r'[A-Za-z][A-Za-z0-9_-]{0,44}', server) else ''
        provider = provider or tr('연결된 도구', 'The connected tool')
        fields = form_questions(params)
        if fields is None:
            return tr('이 요청을 확인하려면 제공자의 전용 화면을 사용해야 합니다.',
                      'This request requires the provider’s verification interface.')
        if fields:
            summary = tr(provider + '에서 아래 답변을 요청합니다.', provider + ' is asking for the answers below.')
        else:
            summary = tr(provider + '에서 작업을 진행할 수 있도록 허용해 주세요.',
                         provider + ' is requesting permission to proceed.')
        caption = provider_caption(params.get('message'))
        return ' '.join(filter(None, (summary, caption)))
    profile = params.get('additionalPermissions') or params.get('permissions') or {}
    scope, outside = _permission_scope(profile, paths, tr)
    if params.get('networkApprovalContext') and not (profile.get('network') or {}).get('enabled'):
        lines.append(tr('외부 네트워크에 연결할 수 있습니다.', 'This allows a connection to an external network.'))
    lines.extend(scope)
    if outside or any(_outside_project(session, path, cwd) for path in paths if path):
        lines.append(tr('프로젝트 폴더 밖의 위치도 포함됩니다.', 'The request includes locations outside the project.'))
    return ' '.join(lines)


class StudioRequests(QObject):
    changed = Signal()

    def __init__(self, session):
        super().__init__(session)
        self.session = session
        self.requests = {}
        self.file_changes = {}
        if hasattr(session, 'file_event'):
            session.file_event.connect(self._record_changes)
        session.project_changed.connect(self.invalidate)
        session.turn_finished.connect(self.invalidate)

    def _record_changes(self, _key, item, completed):
        uid = item.get('id')
        if completed:
            self.file_changes.pop(uid, None)
            return
        changes = []
        for change in item.get('changes') or []:
            kind = change.get('kind') or {}
            changes.append((kind.get('type'), change.get('path')))
            if kind.get('move_path'):
                changes.append(('update', kind['move_path']))
        self.file_changes[uid] = changes

    def _current(self, proc, project, params):
        s = self.session
        return (proc is not None and s.process is proc and s.owns_writer and s.state == 'busy'
                and bool(s.thread) and params.get('threadId') == s.thread
                and project and project == s.bound_project_key == s.current_project_key
                and (not s.turn or params.get('turnId') == s.turn))

    def receive(self, uid, method, params):
        if method not in METHODS:
            return False
        if uid in self.requests:
            return True
        s = self.session
        if method == FILES:
            params = dict(params, _studioChanges=self.file_changes.get(params.get('itemId'), []))
        if method == MCP and not params.get('turnId'):
            # Some servers omit turn correlation. Bind once to the current local
            # writer and invalidate the request when this turn finishes.
            params = dict(params, turnId=s.turn)
        record = self.requests[uid] = (s.process, s.bound_project_key, method, params)
        if not self._current(record[0], record[1], params):
            self.respond(uid, False)
        else:
            self.changed.emit()
            if hasattr(s.window, 'statusBar'):
                s.window.statusBar().showMessage(s._tr('Codex 채팅에서 확인해 주세요.', 'Review the request in Codex chat.'), 6000)
        return True

    def respond(self, uid, allow, answers=None):
        record = self.requests.get(uid)
        if not record:
            return
        proc, project, method, params = record
        allow = allow and self._current(proc, project, params)
        if method == QUESTIONS:
            values = {}
            if allow:
                for question in params.get('questions', []):
                    qid = question['id']
                    value = (answers or {}).get(qid, '')
                    if not isinstance(value, str) or not value.strip():
                        return
                    options = [o.get('label') for o in question.get('options') or []]
                    if options and not question.get('isOther') and value not in options:
                        return
                    values[qid] = {'answers': [value]}
            result = {'answers': values}
        elif method == MCP:
            content = form_content(form_questions(params), answers or {}) if allow else None
            if allow and content is None:
                return
            result = {'action': 'accept' if allow else 'decline', 'content': content}
        elif method == PERMISSIONS:
            result = {'scope': 'turn', 'permissions': params.get('permissions', {}) if allow else {}}
        else:
            if method == COMMAND and params.get('availableDecisions') is not None:
                choices = params['availableDecisions']
                allow = allow and 'accept' in choices
                denied = 'decline' if 'decline' in choices else 'cancel'
            else:
                denied = 'decline'
            result = {'decision': 'accept' if allow else denied}
        self.requests.pop(uid)
        if proc is not None and self.session.process is proc:
            self.session._write({'id': uid, 'result': result})
        self.changed.emit()

    def resolved(self, thread, uid):
        record = self.requests.get(uid)
        if record and record[3].get('threadId') == thread:
            self.requests.pop(uid)
            self.changed.emit()

    def invalidate(self, *_):
        self.file_changes.clear()
        for uid in list(self.requests):
            self.respond(uid, False)
