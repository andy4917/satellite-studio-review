"""Mirror committed turns using Codex's public paginated application protocol."""
from collections import OrderedDict
import json
import re
import xml.etree.ElementTree as ET
from PySide6.QtCore import QTimer


def operation_detail(item, translate):
    from .agent_workspace import public_log
    kind = item.get('type')
    if kind == 'commandExecution':
        actions = item.get('commandActions') or []
        command = (actions[0].get('command') if len(actions) == 1 else '') or item.get('command', '')
        command = re.sub(r'(?i)(--?(?:api[-_]?key|token|password|secret)\s+)(?:"[^"]*"|\S+)',
                         r'\1[redacted]', command)
        lines = [public_log(command)[:2400]] if command else []
        output = item.get('aggregatedOutput')
        if isinstance(output, str) and output.strip():
            cleaned = public_log(output).rstrip()
            lines.append(cleaned[:6000])
            if len(cleaned) > 6000:
                lines.append(translate('… 출력 일부 생략', '… output truncated'))
        if item.get('exitCode') is not None:
            lines.append(translate('종료 코드 ', 'Exit code ') + str(item['exitCode']))
        return '\n'.join(lines)
    if kind == 'fileChange':
        lines = []
        changes = item.get('changes') or []
        for change in changes[:12]:
            lines.append(public_log(str(change.get('path') or ''))[:512])
            diff = public_log(str(change.get('diff') or ''))
            if diff:
                lines.append(diff[:3000])
                if len(diff) > 3000:
                    lines.append(translate('… 변경 내용 일부 생략', '… diff truncated'))
        if len(changes) > 12:
            lines.append(translate('… 파일 목록 일부 생략', '… file list truncated'))
        return '\n'.join(lines)
    if kind == 'imageView':
        return public_log(str(item.get('path') or ''))[:260]
    if kind == 'webSearch':
        return public_log(str(item.get('query') or ''))[:300]
    return ''


def tool_detail(item, tool, translate):
    from .agent_workspace import public_log
    response = item.get('result') or {}
    content = item.get('contentItems') or response.get('content') or []
    try:
        payload = response.get('structuredContent') or json.loads(content[0]['text'])
        result = payload.get('result') or payload
        if payload.get('ok') is False:
            return public_log(str(payload.get('error', '')))[:350]
        if tool == 'status' and result.get('page'):
            return str(result['page'])[:150]
        if tool == 'read_run_log':
            return str(len(result.get('lines', []))) + translate('줄', ' lines')
        if tool in ('list_projects', 'list_project_results'):
            count = len(result.get('records', [])) if tool == 'list_projects' else result.get('total', 0)
            return str(count) + translate('개', ' items')
        for name in ('path', 'file', 'directory', 'output_path', 'folder'):
            if isinstance(result.get(name), str):
                return public_log(result[name])[:280]
        if isinstance(result.get('matches'), list):
            return str(len(result['matches'])) + translate('개', ' matches')
    except (KeyError, IndexError, AttributeError, TypeError, ValueError):
        pass
    return ''


def delegated_text(item):
    if item.get('namespace') != 'codex_app' or item.get('name') != 'send_message_to_thread':
        return ''
    raw = item.get('output')
    if not isinstance(raw, str) or len(raw) > 262144 or '<!' in raw:
        return ''
    try:
        envelope = ET.fromstring(raw)
    except ET.ParseError:
        return ''
    if (envelope.tag != 'codex_delegation' or envelope.attrib or
            [child.tag for child in envelope] != ['source_thread_id', 'input'] or
            any(len(child) or child.attrib for child in envelope)):
        return ''
    source, message = envelope
    if not re.fullmatch(r'[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}', source.text or ''):
        return ''
    return message.text or ''


def transcript_rows(turns, translate, tools, operations):
    rows = {}
    labels = {'completed': '완료', 'failed': '실패', 'interrupted': '중지됨',
              'inProgress': '진행 중', 'declined': '거부됨'}
    for turn in turns:
        for item in turn.get('items', []):
            kind = item.get('type')
            uid = turn['id'] + '/' + item['id']
            if kind == 'userMessage':
                parts = []
                for part in item.get('content', []):
                    if part.get('type') == 'text':
                        parts.append(part['text'])
                    elif part.get('type') in ('image', 'localImage'):
                        parts.append(translate('[이미지]', '[Image]'))
                    elif part.get('name'):
                        parts.append(str(part['name']))
                role, text = 'user', '\n'.join(parts)
            elif kind == 'functionCallOutput':
                text = delegated_text(item)
                if not text:
                    continue
                role = 'delegated'
                text = translate('다른 Codex 대화에서 전달됨', 'Forwarded from another Codex chat') + '\n' + text
            elif kind == 'agentMessage':
                role = 'commentary' if item.get('phase') in ('commentary', 'partial_answer') else 'Codex'
                text = item.get('text', '')
            elif kind in ('plan', 'mcpToolCall', 'dynamicToolCall') or kind in operations:
                tool = str(item.get('tool') or '').removeprefix('studio_')
                if kind == 'plan':
                    label = translate('계획', 'Plan')
                elif kind in operations:
                    label = translate(*operations[kind])
                else:
                    label = translate(*tools[tool]) if tool in tools else tool
                state = item.get('status', turn.get('status', 'completed'))
                if item.get('success') is False:
                    state = 'failed'
                status = translate(labels.get(state, state), state)
                role, text = 'activity', f'›_   {label}  ·  {status}'
                if kind == 'plan' and item.get('text'):
                    text += '\n' + item['text']
                else:
                    detail = tool_detail(item, tool, translate) if tool in tools else operation_detail(item, translate)
                    if detail:
                        text += '\n' + detail
            else:
                continue
            if text:
                rows[uid] = role, text
        if turn.get('status') == 'failed':
            from .agent_workspace import public_log
            detail = (turn.get('error') or {}).get('message') or translate('답변을 완료할 수 없습니다.', 'The turn failed.')
            rows[turn['id'] + '/status:error'] = 'notice', public_log(str(detail))[:2000]
    return rows


def turn_settled(turn):
    status = turn.get('status')
    if status == 'interrupted':
        # A different app-server can hydrate an active writer's unfinished rollout
        # as "interrupted", without an end time or error.
        return turn.get('completedAt') is not None or bool(turn.get('error'))
    return status in ('completed', 'failed')


class SharedHistory:
    """Fetch recent turns first; page further only when the previous snapshot is missing."""
    def __init__(self, session):
        self.session = session
        self.thread = ''
        self.turns = OrderedDict()
        self.rows = None
        self.loading = False
        self.epoch = 0
        self.external_status = ''
        self.status_probe = None
        self.timer = QTimer(session)
        self.timer.setInterval(1100)
        self.timer.timeout.connect(self.poll)

    def select(self, thread):
        if self.thread != thread:
            self.epoch += 1
            self.thread = thread
            self.turns.clear()
            self.rows = None
            self.loading = False
            self.status_probe = None
            self._set_external_status('')
        if thread:
            self.timer.start()
            self.poll()
        else:
            self.timer.stop()

    def _set_external_status(self, status):
        if self.external_status != status:
            self.external_status = status
            self.session.external_status_changed.emit()

    def _observe_external(self, turn):
        s = self.session
        if not turn or s.owns_writer or turn_settled(turn):
            self.status_probe = None
            self._set_external_status('')
            return
        fallback = 'running' if turn.get('status') == 'inProgress' else 'unconfirmed'
        if not self.external_status:
            self._set_external_status(fallback)
        key = (self.epoch, self.thread, s.process, turn['id'])
        if self.status_probe == key:
            return
        self.status_probe = key
        def receive(result):
            if self.status_probe != key:
                return
            self.status_probe = None
            if (s.owns_writer or s.process is not key[2] or s.bound_project_key != s.current_project_key
                    or not self.turns or next(reversed(self.turns)) != key[3]):
                return
            status = (result.get('thread') or {}).get('status') or {}
            flags = status.get('activeFlags') or []
            if status.get('type') == 'active':
                if 'waitingOnApproval' in flags:
                    self._set_external_status('approval')
                elif 'waitingOnUserInput' in flags:
                    self._set_external_status('input')
                else:
                    self._set_external_status('running')
            else:
                self._set_external_status(fallback)
        s._request('thread/read', dict(threadId=self.thread, includeTurns=False), receive,
                   lambda _: receive({}))

    def poll(self):
        s = self.session
        thread = self.thread
        if (self.loading or not s.process or not thread or thread != s.thread or
                s.current_project_key != s.bound_project_key or
                (s.state != 'ready' and not s.waiting_for_writer)):
            return
        self.loading = True
        epoch = self.epoch
        batch = []
        def fetch(cursor):
            params = dict(threadId=thread, itemsView='full', sortDirection='desc', limit=16)
            if cursor:
                params['cursor'] = cursor
            s._request('thread/turns/list', params, receive)
        def receive(result):
            if self.epoch != epoch:
                return
            page = result.get('data', [])
            batch.extend(page)
            if result.get('nextCursor') and not any(t['id'] in self.turns for t in page):
                fetch(result['nextCursor'])
                return
            self.loading = False
            if s.current_project_key != s.bound_project_key or thread != s.thread:
                return
            changed = self.rows is None
            for turn in reversed(batch):
                if self.turns.get(turn['id']) != turn:
                    self.turns[turn['id']] = turn
                    changed = True
            if changed:
                from .codex_session import TOOL_LABELS, OPERATIONS
                self.rows = transcript_rows(self.turns.values(), s._tr, TOOL_LABELS, OPERATIONS)
            latest = next(reversed(self.turns.values())) if self.turns else None
            self._observe_external(latest)
            if changed and (s.state == 'ready' or s.waiting_for_writer):
                s.history_changed.emit(s.current_project_key, self.rows)
        fetch(None)
