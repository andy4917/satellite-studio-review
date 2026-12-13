"""V8 project-scoped agent control of real Studio widgets on their GUI thread.

The launcher explicitly supplies the inbox location, project parent and installed
engine. Write requests atomically to requests/<id>.json, with id, token, command
and args. Responses are written atomically to responses/<id>.json. session.json
contains the session token and command names. This is a local, same-user interface,
not a network service or a general Python/Qt execution interface.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import math
import os
from pathlib import Path
import re
import secrets
import time
from collections import deque
from contextlib import nullcontext

from PySide6.QtCore import QDate, QFileSystemWatcher, QObject, QTimer, Qt, Signal
from PySide6.QtWidgets import QApplication


class CommandError(ValueError):
    """A safe, credential-free diagnostic for the local controller."""

    def __init__(self, message, code='invalid_command'):
        super().__init__(message)
        self.code = code


READ_ONLY = frozenset(('status', 'describe', 'catalog', 'screenshot', 'ui_snapshot', 'ui_history',
                       'credential_status', 'list_projects', 'read_run_log', 'prepare_ui_action'))
PROJECT_READS = frozenset(('list_project_results', 'find_local', 'file_search_results',
                           'read_project_text', 'read_workbook', 'spatial_status','inspect_palette_map', 'nisar_status'))
CONNECTION_COMMANDS = frozenset(('agent_connect', 'heartbeat', 'agent_disconnect', 'set_agent_mode'))
LEASE_SECONDS = 60
# Codex and Claude (and an external client) can hold leases at the same time.
MAX_AGENT_LEASES = 4


def project_editor_open(window):
    shell = getattr(window, 'shell', None)
    return shell is not None and shell.currentIndex() == 1 and getattr(window, 'project', None) is not None


def require_project_editor(window):
    if not project_editor_open(window):
        english = getattr(getattr(window, 'language', None), 'lang', 'ko') == 'en'
        message = ('Open a project in Studio to use the agent in the project workspace.' if english else
                   '프로젝트 작업 화면에서만 AI 에이전트를 사용할 수 있습니다. 먼저 프로젝트를 여세요.')
        raise CommandError(message, 'project_editor_required')


def _atomic_json(path, value):
    temporary = path.with_name(path.name + '.' + secrets.token_hex(8) + '.tmp')
    with temporary.open('x', encoding='utf-8') as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2, allow_nan=False)
    temporary.replace(path)


def _bounded_path(value, parent, *, existing=False):
    path = Path(value).expanduser()
    if not path.is_absolute():
        path = parent / path
    path = path.resolve()
    if not path.is_relative_to(parent.resolve()):
        raise CommandError('Path is outside the approved project directory.')
    if existing and not path.is_dir():
        raise CommandError('Input directory does not exist.')
    return path


def _keys(args, allowed, required=()):
    if set(args) - set(allowed) or set(required) - set(args):
        raise CommandError('Unexpected or missing command arguments.')


def _number(value, low, high):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not low <= value <= high:
        raise CommandError('Numeric value is outside the supported range.')
    return value


def _combo(widget, value, *, data=True):
    index = widget.findData(value) if data else widget.findText(value)
    if index < 0:
        raise CommandError('The requested option is not available in Studio.')
    widget.setCurrentIndex(index)


def _click(button):
    if not button.isEnabled():
        raise CommandError('This action is currently disabled in Studio.')
    button.click()


def _selected(table, key):
    return [key(item.data(0, Qt.ItemDataRole.UserRole)) for item in table.selectedItems()]


def _select(table, ids, key):
    if not isinstance(ids, list) or len(ids) > 10000 or any(not isinstance(x, str) for x in ids):
        raise CommandError('Selection must be a list of record IDs.')
    rows = {key(table.topLevelItem(i).data(0, Qt.ItemDataRole.UserRole)): table.topLevelItem(i)
            for i in range(table.topLevelItemCount())}
    if set(ids) - rows.keys():
        raise CommandError('One or more selected IDs are absent from the current table.')
    table.clearSelection()
    for value in ids:
        rows[value].setSelected(True)


def _feature_id(feature):
    p = feature.get('properties') or {}
    return str(p.get('fileID') or p.get('sceneName') or '')


def _pair_id(pair):
    return pair['reference'] + '|' + pair['secondary']


def _public_feature(feature):
    p = feature.get('properties') or {}
    result = {'id': _feature_id(feature)}
    for key in ('sceneName', 'startTime', 'stopTime', 'flightDirection', 'pathNumber', 'relativeOrbit',
                'polarization', 'perpendicularBaseline', 'temporalBaseline', 'processingLevel', 'platform'):
        if isinstance(p.get(key), (str, int, float, bool)):
            result[key] = p[key]
    burst = p.get('burst') or {}
    result['burst'] = {k: burst[k] for k in ('fullBurstID', 'relativeBurstID', 'subswath', 'burstIndex') if k in burst}
    if feature.get('geometry'):
        result['geometry'] = feature['geometry']
    return result


class LiveControl(QObject):
    connection_changed = Signal()

    def __init__(self, window, control_dir, project_root, engine_python=None):
        super().__init__(window)
        self.window = window
        self.root = Path(project_root).expanduser().resolve()
        self.engine = Path(engine_python).expanduser().resolve() if engine_python else None
        self.directory = Path(control_dir).expanduser().resolve()
        if self.engine is not None and not self.engine.is_file():
            raise ValueError('The explicitly configured engine Python does not exist.')
        self.root.mkdir(parents=True, exist_ok=True)
        self.requests = self.directory / 'requests'
        self.responses = self.directory / 'responses'
        self.screenshots = self.directory / 'screenshots'
        self.secrets = self.directory / 'secrets'
        self.archive = self.directory / 'processed'
        for folder in (self.requests, self.responses, self.screenshots, self.secrets, self.archive):
            folder.mkdir(parents=True, exist_ok=True)
            if not folder.resolve().is_relative_to(self.directory):
                raise ValueError('The control directory contains an escaping directory link.')
        self.token = secrets.token_urlsafe(32)
        self.enabled = True
        # client_id -> dict(name, mode, deadline). Insertion order: oldest first.
        self.leases = {}
        self.disconnect_reasons = {}
        self.last_disconnect_reason = None
        self.project_scopes = {}
        self._request_client_id = None
        self.last_error = None
        self.started_at = time.time()
        self.discovery_root = None
        self.seen = set()
        self.processing = False
        self.last_action = ''
        self.extraction_error = None
        self.pending_requests = deque()
        self.pending_response = None
        self.inbox_dirty = True
        self.transport_error = None
        self.commands = {
            'describe': self.describe, 'agent_connect': self.agent_connect,
            'heartbeat': self.heartbeat, 'agent_disconnect': self.agent_disconnect,
            'set_agent_mode': self.set_agent_mode,
            'ui_snapshot': self.ui_snapshot, 'ui_history': self.ui_history, 'ui_invoke': self.ui_invoke,
            'prepare_ui_action': self.prepare_ui_action,
            'ui_choose_data_file': self.ui_choose_data_file, 'ui_set_value': self.ui_set_value, 'ui_select': self.ui_select, 'execute_batch': self.execute_batch,
            'credential_status': self.credential_status, 'set_api_key': self.set_api_key,
            'status': self.status, 'catalog': self.catalog, 'screenshot': self.screenshot,
            'create_project': self.create_project, 'navigate': self.navigate,
            'connect_engine': self.connect_engine, 'install_engine': self.install_engine,
            'configure_search': self.configure_search,
            'search': self.search, 'select_results': self.select_results, 'find_stack': self.find_stack,
            'select_stack': self.select_stack, 'configure_network': self.configure_network,
            'preview_network': self.preview_network, 'select_pairs': self.select_pairs,
            'prepare_processing': self.prepare_processing, 'confirm_processing': self.confirm_processing,
            'cancel_processing_review': self.cancel_processing_review,
            'refresh_jobs': self.refresh_jobs, 'select_jobs': self.select_jobs, 'download_jobs': self.download_jobs,
            'set_download_folder': self.set_download_folder,
            'extract_downloads': self.extract_downloads, 'set_input_folder': self.set_input_folder,
            'crop_input_bbox': self.crop_input_bbox, 'clear_input_crop': self.clear_input_crop,
            'configure_analysis': self.configure_analysis, 'check_input': self.check_input,
            'validate_mintpy': self.validate_mintpy, 'run_analysis': self.run_analysis,
        }
        from .agent_surface import AgentSurface
        from .agent_workspace import WorkspaceCommands
        self.workspace_commands = WorkspaceCommands(self)
        self.commands.update(self.workspace_commands.commands)
        from .codex_workflow import LocalWorkflow
        self.local_workflow = LocalWorkflow(self)
        self.commands.update(self.local_workflow.commands)
        from .agent_spatial import SpatialCommands
        self.spatial_commands = SpatialCommands(self)
        self.commands.update(self.spatial_commands.commands)
        self.protocol = self.build_protocol()
        _atomic_json(self.directory / 'protocol.json', self.protocol)
        if not self.publish_session():
            raise OSError('The local session could not be published.')
        self.surface = AgentSurface(self)
        self.inbox_watcher = QFileSystemWatcher([str(self.requests)], self)
        self.inbox_watcher.directoryChanged.connect(self.mark_inbox_dirty)
        self.timer = QTimer(self)
        self.timer.setInterval(50)
        self.timer.timeout.connect(self.poll)
        self.timer.start()

    def publish_session(self):
        try:
            self._publish_session()
            return True
        except Exception:
            self.transport_error = 'The local agent session could not be written.'
            return False

    def _publish_session(self):
        _atomic_json(self.directory / 'session.json', dict(
            protocol=2, application='Satellite Studio V11', pid=os.getpid(), token=self.token,
            started_at=self.started_at, enabled=self.enabled, lease_seconds=LEASE_SECONDS,
            requests_dir=str(self.requests), responses_dir=str(self.responses), secrets_dir=str(self.secrets),
            protocol_file=str(self.directory / 'protocol.json'), project_root=str(self.root),
            engine_python=str(self.engine) if self.engine else None, commands=sorted(self.commands),
            connection=self.connection_state(expire=False)))

    # -- leases ----------------------------------------------------------------------------
    # The single-agent names below address the lease of the requesting client, or else the
    # most recently connected one, so existing callers keep working with several agents.
    def _focus(self):
        if self._request_client_id in self.leases:
            return self._request_client_id
        return next(reversed(self.leases), None)

    @property
    def client_id(self):
        return self._focus()

    @property
    def agent_name(self):
        focus = self._focus()
        return self.leases[focus]['name'] if focus else None

    @property
    def agent_mode(self):
        focus = self._focus()
        return self.leases[focus]['mode'] if focus else 'observe'

    @agent_mode.setter
    def agent_mode(self, mode):
        focus = self._focus()
        if focus:
            self.leases[focus]['mode'] = mode

    @property
    def lease_deadline(self):
        focus = self._focus()
        return self.leases[focus]['deadline'] if focus else 0.0

    @lease_deadline.setter
    def lease_deadline(self, deadline):
        focus = self._focus()
        if focus:
            self.leases[focus]['deadline'] = deadline

    @property
    def codex_project_scope(self):
        focus = self._focus()
        scope = self.project_scopes.get(focus)
        return (focus, *scope) if scope else None

    @codex_project_scope.setter
    def codex_project_scope(self, scope):
        # (client_id, project_path, project_id), one per connected agent.
        if scope:
            self.project_scopes[scope[0]] = tuple(scope[1:])

    def has_lease(self, client_id):
        self.expire_lease()
        return bool(self.enabled and client_id in self.leases)

    def lease_reason(self, client_id):
        return self.disconnect_reasons.get(client_id)

    def connection_state(self, *, expire=True):
        if expire:
            self.expire_lease()
        connected = bool(self.enabled and self.leases)
        focus = self._focus() if connected else None
        names = [lease['name'] for lease in self.leases.values()] if connected else []
        return dict(enabled=self.enabled, connected=connected,
                    mode=self.agent_mode,
                    client_id=focus,
                    clients=list(self.leases) if connected else [],
                    name=', '.join(names) if connected else None,
                    seconds_remaining=max(0, round(self.lease_deadline-time.monotonic(), 1)) if connected else 0)

    def expire_lease(self):
        now = time.monotonic()
        expired = [cid for cid, lease in self.leases.items() if now >= lease['deadline']]
        if expired:
            for cid in expired:
                self._release(cid, 'lease_expired')
            self.publish_session()
            self.connection_changed.emit()

    def _release(self, client_id, reason):
        self.leases.pop(client_id, None)
        self.project_scopes.pop(client_id, None)
        self.disconnect_reasons[client_id] = reason
        self.last_disconnect_reason = reason

    def revoke(self, reason='disconnected'):
        for cid in list(self.leases):
            self._release(cid, reason)
        self.last_disconnect_reason = reason
        self.publish_session()
        self.connection_changed.emit()

    def set_enabled(self, enabled):
        self.enabled = bool(enabled)
        self.token = secrets.token_urlsafe(32)
        self.revoke('disabled' if not enabled else 'enabled')

    def shutdown(self):
        self.timer.stop()
        self.surface.timer.stop()
        self.enabled = False
        self.revoke('application_closed')

    def agent_connect(self, args, _id):
        _keys(args, ('client_id', 'name', 'mode'), ('client_id', 'name'))
        client_id, name = args['client_id'], args['name']
        if not isinstance(client_id, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', client_id):
            raise CommandError('Use a client ID with 1–128 letters, digits, underscores or hyphens.')
        if not isinstance(name, str) or not 1 <= len(name.strip()) <= 80 or any(ord(c) < 32 for c in name):
            raise CommandError('Use a short, printable agent name.')
        if self._request_client_id != client_id:
            raise CommandError('The envelope and connection client IDs must match.', 'client_mismatch')
        if not self.enabled:
            raise CommandError('Agent control is disabled in Studio.', 'control_disabled')
        self.expire_lease()
        if client_id not in self.leases and len(self.leases) >= MAX_AGENT_LEASES:
            raise CommandError('Too many agents are connected. Disconnect one first.', 'lease_conflict')
        mode = args.get('mode', 'observe')
        if mode not in ('observe', 'assist'):
            raise CommandError('Agent mode must be observe or assist.')
        self.leases[client_id] = dict(name=name.strip(), mode=mode, deadline=time.monotonic() + LEASE_SECONDS)
        self.disconnect_reasons.pop(client_id, None)
        self.publish_session(); self.connection_changed.emit()
        return self.connection_state()

    def set_agent_mode(self, args, _id):
        _keys(args, ('mode',), ('mode',)); self.require_lease()
        if args['mode'] not in ('observe', 'assist'):
            raise CommandError('Agent mode must be observe or assist.')
        self.agent_mode = args['mode']
        self.publish_session(); self.connection_changed.emit()
        return self.connection_state()

    def require_lease(self):
        self.expire_lease()
        if not self.enabled:
            raise CommandError('Agent control is disabled in Studio.', 'control_disabled')
        if self._request_client_id not in self.leases:
            raise CommandError('Connect this client and keep its heartbeat active before controlling Studio.', 'lease_required')

    def heartbeat(self, args, _id):
        _keys(args, ()); self.require_lease()
        self.lease_deadline = time.monotonic() + LEASE_SECONDS
        self.publish_session(); self.connection_changed.emit()
        return self.connection_state()

    def agent_disconnect(self, args, _id):
        _keys(args, ()); self.require_lease()
        self._release(self._request_client_id, 'agent_disconnected')
        self.publish_session(); self.connection_changed.emit()
        return self.connection_state()

    def describe(self, args, _id):
        _keys(args, ())
        return self.protocol

    def build_protocol(self):
        """Publish complete argument schemas without another SDK or dependency."""
        string = {'type': 'string'}
        boolean = {'type': 'boolean'}
        ids = {'type': 'array', 'items': string, 'maxItems': 10000}
        def enum(*values): return {'enum': list(values)}
        def number(minimum, maximum): return {'type': 'number', 'minimum': minimum, 'maximum': maximum}
        specs = {command: ({}, []) for command in self.commands}
        specs.update({
            'agent_connect': ({'client_id': {'type': 'string', 'pattern': '^[A-Za-z0-9_-]{1,128}$'},
                               'name': {'type': 'string', 'minLength': 1, 'maxLength': 80},
                               'mode': enum('observe', 'assist')}, ['client_id', 'name']),
            'set_agent_mode': ({'mode': enum('observe', 'assist')}, ['mode']),
            'ui_choose_data_file': ({'id': string, 'expected_revision': number(0,1e12), 'path': string, 'mode': enum('open','save')}, ['id','expected_revision','path','mode']),
            'ui_snapshot': ({'limit': number(1, 800), 'include_history': boolean}, []),
            'ui_history': ({'after': number(0, 1e12), 'limit': number(1, 200)}, []),
            'ui_invoke': ({'id': string, 'expected_revision': number(0, 1e12), 'confirm': {'const': True},
                           'digest': string}, ['id', 'expected_revision']),
            'prepare_ui_action': ({'id': string, 'expected_revision': number(0, 1e12)}, ['id', 'expected_revision']),
            'ui_set_value': ({'id': string, 'value': {}, 'expected_revision': number(0, 1e12)}, ['id', 'value', 'expected_revision']),
            'ui_select': ({'id': string, 'index': number(0, 100000), 'ids': ids,
                           'expected_revision': number(0, 1e12)}, ['id', 'expected_revision']),
            'set_api_key': ({'provider': enum('vworld', 'google'), 'secret_file': string}, ['provider', 'secret_file']),
            'execute_batch': ({'actions': {'type': 'array', 'minItems': 1, 'maxItems': 32,
                'items': {'type': 'object', 'properties': {'command': string, 'args': {'type': 'object'}},
                          'required': ['command'], 'additionalProperties': False}}}, ['actions']),
            'catalog': ({'kind': enum('results', 'stack', 'pairs', 'jobs', 'downloads'),
                         'offset': number(0, 100000), 'limit': number(1, 1000)}, ['kind']),
            'create_project': ({'name': {'type': 'string', 'minLength': 1, 'maxLength': 120}}, ['name']),
            'navigate': ({'page': enum('research', 'input', 'results', 'spatial', 'help', 'cloud','aster','multi','tools','palette','plates','moran','plate_compare','comparison','slope','soil_results'),
                          'research_tab': enum('map', 'results', 'jobs', 'downloads')}, ['page']),
            'configure_search': ({'area': dict(string, description='WGS84 point, bounding box west,south,east,north, or polygon WKT.'),
                                  'start': {'type': 'string', 'format': 'date'}, 'end': {'type': 'string', 'format': 'date'},
                                  'direction': enum('ASCENDING', 'DESCENDING', 'Any direction'),
                                  'relative_orbit': {'type': ['integer', 'null'], 'minimum': 1, 'maximum': 175},
                                  'limit': number(1, 10000), 'polarization': enum('VV')}, ['area', 'start', 'end']),
            'configure_network': ({'max_days': number(.01, 3650), 'max_metres': number(.01, 100000),
                                   'overlap': boolean, 'looks': enum(None, '5x1', '10x2', '20x4'),
                                   'water_mask': boolean}, ['max_days', 'max_metres']),
            'confirm_processing': ({'digest': string, 'confirm': {'const': True}, 'download_when_ready': boolean},
                                   ['digest', 'confirm', 'download_when_ready']),
            'extract_downloads': ({'ids': ids, 'destination': string}, ['ids', 'destination']),
            'crop_input_bbox': ({'bounds': {'type': 'array', 'minItems': 4, 'maxItems': 4,
                                          'items': number(-1e9, 1e9)}, 'crs': enum('native', 'EPSG:4326')}, ['bounds']),
            'install_engine': ({'confirm': {'const': True}}, ['confirm']),
        })
        specs.update(self.workspace_commands.schemas)
        specs.update(self.local_workflow.schemas)
        specs.update(self.spatial_commands.schemas)
        for command in ('select_results', 'select_stack', 'select_pairs', 'select_jobs'):
            specs[command] = ({'ids': ids}, ['ids'])
        for command in ('set_input_folder', 'set_download_folder'):
            specs[command] = ({'path': dict(string, description='Path inside the current approved project.')}, ['path'])
        from satellite_studio_v4.analysis.mintpy_settings import BY_KEY
        parameters = {key: {'anyOf': [enum(*parameter.modes), number(parameter.minimum, len(parameter.modes)-1)]}
                      if parameter.modes else number(parameter.minimum, parameter.maximum)
                      for key, parameter in BY_KEY.items()}
        specs['configure_analysis'] = ({'auto_reference': {'const': True}, 'memory_gib': number(.5, 64),
            'scope': enum('velocity', 'load_data', 'hdfeos5'),
            'parameters': {'type': 'object', 'properties': parameters, 'additionalProperties': False}}, ['auto_reference'])
        return dict(protocol=2, application='Satellite Studio V11', transport='atomic JSON files; no network listener',
                    request=dict(required=['id', 'token', 'client_id', 'command'],
                                 properties={'id': {'type': 'string', 'pattern': '^[A-Za-z0-9_-]{1,64}$'},
                                             'token': string, 'client_id': string, 'command': enum(*sorted(self.commands)),
                                             'args': {'type': 'object'}}, type='object', additionalProperties=False),
                    max_request_bytes=131072, lease_seconds=LEASE_SECONDS, recommended_heartbeat_seconds=15,
                    workflow_notes=['Agent connection is independent of the MintPy engine and project.',
                                    'Connections default to observe mode. Only assist mode allows app changes.',
                                    'Generic UI edits require expected_revision from a fresh native UI snapshot.',
                                    'Read status or describe with the session token; mutations need an active client lease.',
                                    'Commands use real application controls and never capture global input or focus.',
                                    'prepare_processing opens a native review. confirm_processing requires its current digest.',
                                    'Search is Sentinel-1 BURST VV. Raw imagery is not MintPy-ready interferograms.',
                                    'Paths are restricted to the approved project. Reference pixel selection remains automatic.',
                                    'Use fresh request IDs and atomically rename each completed request into requests_dir.'],
                    commands={name: dict(args={'type': 'object', 'properties': properties,
                                              'required': required, 'additionalProperties': False},
                                         lease_required=name not in READ_ONLY and name != 'agent_connect',
                                         asynchronous=name in ('search', 'find_stack', 'preview_network', 'prepare_processing',
                                                               'confirm_processing', 'refresh_jobs', 'download_jobs',
                                                               'extract_downloads', 'check_input', 'validate_mintpy',
                                                               'run_analysis', 'connect_engine', 'install_engine'))
                              for name, (properties, required) in specs.items()})

    @property
    def w(self):
        if self.window.insar is None:
            raise CommandError('Create or open a project in Studio first.')
        return self.window.insar

    def project(self):
        project = self.window.project
        if project is None:
            raise CommandError('Create or open a project in Studio first.')
        path = Path(project.root).resolve()
        if path == self.root or not path.is_relative_to(self.root):
            scope = (path, str(project.data.get('id', '')))
            if (not self._request_client_id or self._request_client_id not in self.leases or
                    self.project_scopes.get(self._request_client_id) != scope or not project_editor_open(self.window)):
                raise CommandError('The current project is outside the approved project parent.')
        return project

    def idle(self, *, research=False):
        self.project()
        w = self.w
        if w.job.active or getattr(w, 'preparing', False) or getattr(w, 'analyzing', False) or w.checking:
            raise CommandError('Analysis or data validation is running.')
        if research and (w.research.native.busy or w.research.hyp3.submitting or w.research.extracting):
            raise CommandError('A research operation is running.')

    def poll(self):
        try:
            self._poll()
        except Exception:
            self.processing = False
            self.transport_error = 'The agent command inbox is temporarily unavailable.'

    def mark_inbox_dirty(self, *_):
        self.inbox_dirty = True

    def _poll(self):
        self.expire_lease()
        if self.processing:
            return
        if self.pending_response is not None:
            path, response = self.pending_response
            _atomic_json(self.responses / path.name, response)
            if path.exists() and path.resolve().parent == self.requests.resolve():
                path.replace(self.archive / path.name)
            self.pending_response = None
            self.transport_error = None
        if self.inbox_dirty:
            self.pending_requests = deque(sorted(path for path in self.requests.glob('*.json') if path.stem not in self.seen))
            self.inbox_dirty = False
        while self.pending_requests:
            path = self.pending_requests.popleft()
            if path.stem in self.seen or (self.responses / path.name).exists():
                continue
            self.processing = True
            try:
                if not re.fullmatch(r'[A-Za-z0-9_-]{1,64}', path.stem):
                    self.seen.add(path.stem)
                    continue
                if path.is_symlink() or path.resolve().parent != self.requests.resolve() or path.stat().st_size > 131072:
                    raise CommandError('Invalid request file.')
                request = json.loads(path.read_text(encoding='utf-8-sig'))
                if not isinstance(request, dict) or request.get('id') != path.stem:
                    raise CommandError('Request ID must match its file name.')
                response = self.dispatch(request)
            except (ValueError, OSError):
                response = {'id': path.stem, 'ok': False, 'error': 'Invalid request file.'}
            except Exception:
                response = {'id': path.stem, 'ok': False, 'error': 'Studio could not read the request.'}
            finally:
                self.processing = False
            self.seen.add(path.stem)
            self.pending_response = (path, response)
            _atomic_json(self.responses / path.name, response)
            if path.exists() and path.resolve().parent == self.requests.resolve():
                path.replace(self.archive / path.name)
            self.pending_response = None
            self.transport_error = None
            break

    def dispatch(self, request):
        result = {'id': request.get('id'), 'ok': False}
        try:
            token = request.get('token')
            if not isinstance(token, str) or not hmac.compare_digest(token, self.token):
                raise CommandError('Invalid session token.', 'unauthorized')
            command = request.get('command')
            args = request.get('args', {})
            if command not in self.commands or not isinstance(args, dict):
                raise CommandError('Unknown command or invalid arguments.')
            if not self.enabled and command not in ('status', 'describe'):
                raise CommandError('Agent control and observation are disabled in Studio.', 'control_disabled')
            self._request_client_id = request.get('client_id')
            if 'expected_project' in request:
                # The MCP transport binds even read-only tools to the connected workspace.
                require_project_editor(self.window)
                self.require_lease()
                project = self.window.project
                expected = dict(path=str(Path(project.root).resolve()), id=str(project.data.get('id', '')))
                if request['expected_project'] != expected:
                    raise CommandError('The active Studio project has changed.', 'project_mismatch')
            if command not in READ_ONLY and command != 'agent_connect':
                self.require_lease()
            mutating = command not in READ_ONLY | PROJECT_READS | CONNECTION_COMMANDS
            if mutating and self.agent_mode != 'assist':
                raise CommandError('The agent is observing. Switch to assist mode only when the user requests app changes.', 'observe_only')
            if command not in READ_ONLY | CONNECTION_COMMANDS:
                require_project_editor(self.window)
            if QApplication.activeModalWidget() is not None and mutating and command not in {'ui_invoke', 'ui_set_value', 'ui_select'}:
                raise CommandError('A native Studio dialog requires attention first.', 'native_dialog_open')
            if mutating:
                self.last_action = command
                self.window.statusBar().showMessage('Live workflow: ' + command.replace('_', ' '), 10000)
            with self.surface.agent_action() if mutating else nullcontext():
                result.update(ok=True, result=self.commands[command](args, request.get('id', 'capture')))
        except CommandError as exc:
            result.update(ok=False, error=str(exc), error_code=exc.code)
        except Exception as exc:
            # Native exceptions can contain URLs/account details. Keep their text in
            # the native UI/log only; never serialize it through this interface.
            result.update(ok=False, error='Studio action failed (' + type(exc).__name__ + '). See the application.', error_code='application_error')
        finally:
            self._request_client_id = None
        if not result['ok']:
            self.last_error = {key: result[key] for key in ('id', 'error', 'error_code')}
        return result

    def surface_command(self, method, args):
        from .agent_surface import SurfaceError
        try:
            return method(args)
        except SurfaceError as exc:
            raise CommandError(str(exc), 'ui_action_rejected') from None

    def ui_snapshot(self, args, _id):
        return self.surface_command(self.surface.snapshot, args)

    def ui_history(self, args, _id):
        return self.surface_command(self.surface.history, args)

    def ui_choose_data_file(self, args, _id):
        from .agent_files import project_choice
        _keys(args, ('id','expected_revision','path','mode'), ('id','expected_revision','path','mode'))
        if args['mode'] not in ('open','save') or not isinstance(args['path'], str):
            raise CommandError('Choose a file path and open or save mode.')
        with project_choice(self.project().root, args['path'], args['mode']) as choice:
            result = self.ui_invoke({k: args[k] for k in ('id','expected_revision')}, _id)
        if choice['error'] or not choice['used']:
            raise CommandError(choice['error'] or 'This control did not consume a supported file choice. Inspect the current UI.')
        return result

    def ui_invoke(self, args, _id):
        return self.surface_command(self.surface.invoke, args)

    def prepare_ui_action(self, args, _id):
        return self.surface_command(self.surface.prepare_action, args)

    def ui_set_value(self, args, _id):
        return self.surface_command(self.surface.set_value, args)

    def ui_select(self, args, _id):
        return self.surface_command(self.surface.select, args)

    def credential_status(self, args, _id):
        _keys(args, ())
        from . import agent_credentials
        return agent_credentials.status(self.window)

    def set_api_key(self, args, _id):
        _keys(args, ('provider', 'secret_file'), ('provider', 'secret_file'))
        from . import agent_credentials
        try:
            return agent_credentials.set_api_key(self.window, args['provider'], args['secret_file'], secrets_dir=self.secrets)
        except agent_credentials.CredentialError as exc:
            raise CommandError(str(exc), 'credential_rejected') from None

    def execute_batch(self, args, _id):
        _keys(args, ('actions',), ('actions',))
        allowed = {'navigate', 'configure_search', 'select_results', 'select_stack', 'configure_network',
                   'select_pairs', 'select_jobs', 'configure_analysis', 'ui_set_value', 'ui_select'}
        actions = args['actions']
        if not isinstance(actions, list) or not 1 <= len(actions) <= 32:
            raise CommandError('A batch requires 1–32 synchronous configuration or selection actions.')
        for action in actions:
            if (not isinstance(action, dict) or set(action) - {'command', 'args'} or
                    action.get('command') not in allowed or not isinstance(action.get('args', {}), dict)):
                raise CommandError('This command is not permitted in a synchronous batch.')
        results = []
        started = time.monotonic()
        for index, action in enumerate(actions):
            if index and time.monotonic() - started > .15:
                return dict(completed=len(results), results=results, failed_index=index,
                            error='Batch yielded to keep the UI responsive. Submit remaining actions separately.',
                            error_code='batch_time_budget')
            try:
                require_project_editor(self.window)
                result = self.commands[action['command']](action.get('args', {}), _id)
                results.append(dict(command=action['command'], result=result))
            except CommandError as exc:
                return dict(completed=len(results), results=results, failed_index=index, error=str(exc), error_code=exc.code)
            except Exception:
                return dict(completed=len(results), results=results, failed_index=index,
                            error='A native configuration action failed. Inspect the current app state.', error_code='application_error')
        return dict(completed=len(results), results=results, failed_index=None)

    def review(self):
        reviewed = self.w.research.hyp3._reviewed
        if not reviewed:
            return None
        safe = {'definitions': reviewed['definitions'], 'cost': reviewed['cost'],
                'project': str(reviewed['project'].root), 'generation': reviewed['generation'],
                'account': reviewed['account'], 'session': self.token}
        digest = hashlib.sha256(json.dumps(safe, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
        return {'digest': digest, 'pairs': len(reviewed['definitions']), 'estimated_credits': reviewed['cost'],
                'remaining_credits': reviewed['user'].get('remaining_credits'),
                'visible': self.w.research.hyp3.review.isVisible(),
                'definitions': [{'job_type': d.get('job_type'), 'job_parameters': {
                    k: v for k, v in d.get('job_parameters', {}).items()
                    if k in ('granules', 'looks', 'include_dem', 'include_inc_map', 'include_look_vectors', 'apply_water_mask')
                }} for d in reviewed['definitions']]}

    def status(self, args, _id):
        _keys(args, ())
        if not self.enabled:
            return dict(agent_connection=self.connection_state(), observation_enabled=False)
        from .agent_surface import safe_text
        def label(widget, method='text'):
            getter = getattr(widget, method, None)
            return safe_text(getter(), 1000) if callable(getter) else ''
        application_status = label(self.window.statusBar(), 'currentMessage')
        if self.window.insar is None:
            return dict(project=None, page='home', last_action=self.last_action,
                        modal_open=QApplication.activeModalWidget() is not None, engine_connected=False,
                        agent_connection=self.connection_state(), last_command_error=self.last_error,
                        transport_error=self.transport_error, ui_revision=self.surface.revision, history_cursor=self.surface.sequence,
                        workflow_status={'application': application_status})
        w, research = self.w, self.w.research
        if self.window.project.data.get('module') == 'nisar':
            return dict(project=str(self.window.project.root), page=w.section_title.text(),
                        module='nisar', agent_connection=self.connection_state(),
                        last_action=self.last_action, last_command_error=self.last_error,
                        transport_error=self.transport_error, ui_revision=self.surface.revision,
                        history_cursor=self.surface.sequence, modal_open=QApplication.activeModalWidget() is not None,
                        workflow_status=dict(application=application_status, input=label(w.input_status)),
                        nisar=self.workspace_commands.product_status(w))
        n, h = research.native, research.hyp3
        project = self.window.project
        report = w.report or {}
        grid = report.get('grid') or {}
        network = n.network or {}
        modal = QApplication.activeModalWidget()
        return dict(project=str(project.root) if project else None, last_action=self.last_action,
                    agent_connection=self.connection_state(), last_command_error=self.last_error,
                    transport_error=self.transport_error, ui_revision=self.surface.revision, history_cursor=self.surface.sequence,
                    workflow_status=dict(search=label(getattr(n, 'status', None)),
                                         processing=label(getattr(h, 'status', None)),
                                         downloads=label(getattr(research, 'summary', None)),
                                         input=label(getattr(w, 'scan_status', None)), application=application_status),
                    modal_open=modal is not None, modal_type=type(modal).__name__ if modal else None,
                    page=w.section_title.text(), engine_connected=bool(w.python), engine_loading=w.catalog_loading,
                    engine_status=w.engine_status.text(), search_busy=n.busy,
                    result_count=len((n.search_result or {}).get('features', [])),
                    stack_count=len((n.stack_result or {}).get('features', [])),
                    network=dict(pairs=len(network.get('pairs', [])), products=len(network.get('products', [])),
                                 components=len(network.get('components', [])), isolated=len(network.get('isolated', []))),
                    selected_results=_selected(n.results, _feature_id), selected_stack=_selected(n.stack_table, _feature_id),
                    selected_pairs=_selected(n.pairs, _pair_id),
                    jobs_refreshing=h.refreshing, jobs_submitting=h.submitting, authenticated=bool(h.account_id),
                    processing_review=self.review(), download_count=len(research.records), extracting=research.extracting,
                    extraction_error=self.extraction_error, checking=w.checking, preparing=w.preparing,
                    analysis_running=w.job.active, validated=bool(w.validated),
                    last_run=str(w.last_run) if getattr(w, 'last_run', None) else None,
                    analysis_progress=w.progress.format() if hasattr(w, 'progress') else None,
                    input_path=w.input_path.text(), output_path=w.output_path.text(),
                    input_status=report.get('status'), pair_count=len(report.get('pairs', [])),
                    dates=report.get('dates', []), grid_status=grid.get('status'), common_bounds=grid.get('common_bounds'),
                    grid_reference=grid.get('reference'), saved_crop=w.saved_area(),
                    check_enabled=w.check.isEnabled(), validate_enabled=w.validate_button.isEnabled(),
                    run_enabled=w.start.isEnabled(), spatial_reference_auto=self.reference_is_auto(),
                    mintpy_parameters=self.safe_parameters())

    def catalog(self, args, _id):
        _keys(args, ('kind', 'offset', 'limit'), ('kind',))
        offset = int(_number(args.get('offset', 0), 0, 100000))
        limit = int(_number(args.get('limit', 500), 1, 1000))
        n, h = self.w.research.native, self.w.research.hyp3
        kind = args['kind']
        if kind in ('results', 'stack'):
            value = n.search_result if kind == 'results' else n.stack_result
            records = [_public_feature(f) for f in (value or {}).get('features', [])]
        elif kind == 'pairs':
            records = [dict(id=_pair_id(p), **{k: p[k] for k in ('reference', 'secondary', 'days', 'metres', 'overlap')})
                       for p in (n.network or {}).get('pairs', [])]
        elif kind == 'jobs':
            records = [{k: job.get(k) for k in ('job_id', 'job_type', 'status_code', 'request_time', 'expiration_time')}
                       for job in h.visible_jobs()]
        elif kind == 'downloads':
            records = [{k: row.get(k) for k in ('id', 'name', 'path', 'status', 'received', 'total', 'extracted', 'source')}
                       for row in self.w.research.records]
        else:
            raise CommandError('Unknown catalog kind.')
        return dict(total=len(records), records=records[offset:offset + limit])

    def screenshot(self, args, request_id):
        _keys(args, ())
        if not re.fullmatch(r'[A-Za-z0-9_-]{1,64}', request_id):
            raise CommandError('Invalid screenshot ID.')
        path = self.screenshots / (request_id + '.png')
        if path.exists():
            raise CommandError('Screenshot ID already exists.')
        if not self.window.grab().save(str(path), 'PNG'):
            raise CommandError('Studio could not save its window image.')
        return {'path': str(path)}

    def create_project(self, args, _id):
        _keys(args, ('name',), ('name',))
        from .library import default_project_root
        from satellite_studio_v4.platform.project import validate_project_name
        name = args['name']
        if not isinstance(name, str) or len(name) > 120:
            raise CommandError('Invalid project name.')
        try:
            validate_project_name(name)
        except ValueError:
            raise CommandError('Invalid project name.') from None
        if default_project_root().resolve() != self.root:
            raise CommandError('Studio project parent does not match the approved bridge project parent.')
        target = _bounded_path(name, self.root)
        if target.exists():
            raise CommandError('Project directory already exists.')
        if not self.window.can_switch():
            raise CommandError('Studio cannot switch projects while work is active.')
        self.window.hub.name.setText(name)
        self.window.create_project(name, str(self.root), 'insar')
        if self.window.project is None or Path(self.window.project.root).resolve() != target:
            raise CommandError('Studio did not create the requested project. See its message.')
        return {'project': str(target)}

    def navigate(self, args, _id):
        _keys(args, ('page', 'research_tab'), ('page',))
        if args['page'] not in ('research', 'input', 'results', 'spatial', 'help', 'cloud','aster','multi','tools','palette','plates','moran','plate_compare','comparison','slope','soil_results'):
            raise CommandError('Unknown Studio page.')
        if args['page'] == 'soil_results' and args['page'] not in self.w.v4_pages:
            raise CommandError('Soil results require a NISAR project.')
        if args['page'] in ('aster','multi') and not hasattr(self.w,'v3_multi'):
            raise CommandError('This page requires a Sentinel workspace.')
        self.w.v4_go(args['page'])
        if 'research_tab' in args:
            research = self.w.research
            tabs = {'map': research.native.map_page, 'results': research.native,
                    'jobs': research.hyp3, 'downloads': research.downloads_page}
            if args['research_tab'] not in tabs:
                raise CommandError('Unknown research tab.')
            research.tabs.setCurrentWidget(tabs[args['research_tab']])
        return {'accepted': True}

    def connect_engine(self, args, _id):
        _keys(args, ())
        self.idle()
        if self.w.catalog_loading:
            raise CommandError('The engine is already connecting.')
        if self.engine is None or not self.engine.is_file():
            from .engine_install import candidates
            selected = self.w.python_path.text().strip()
            choices = ([Path(selected)] if selected else []) + candidates()
            self.engine = next((path.resolve() for path in choices if path.is_file()), None)
        if self.engine is None:
            raise CommandError('No existing MintPy engine was found. Use the native Install MintPy Engine action.', 'engine_not_found')
        self.w.python_path.setText(str(self.engine))
        self.w.connect_engine()
        self.publish_session()
        return {'accepted': True}

    def install_engine(self, args, _id):
        _keys(args, ('confirm',), ('confirm',)); self.idle()
        if args['confirm'] is not True:
            raise CommandError('Explicit confirmation is required to download and install the engine.')
        if self.w.catalog_loading:
            raise CommandError('The engine is currently connecting.')
        self.w.v4_go('help')
        _click(self.w.install_button)
        return {'accepted': True, 'uses_native_installer': True}

    def configure_search(self, args, _id):
        _keys(args, ('area', 'start', 'end', 'direction', 'relative_orbit', 'limit', 'polarization'), ('area', 'start', 'end'))
        self.idle(research=True)
        from satellite_studio_v4.platform.asf_provider import area_wkt
        try:
            area = area_wkt(args['area'])
        except Exception:
            raise CommandError('Invalid ASF search area.') from None
        start, end = QDate.fromString(args['start'], 'yyyy-MM-dd'), QDate.fromString(args['end'], 'yyyy-MM-dd')
        if not start.isValid() or not end.isValid() or start > end:
            raise CommandError('Use a valid ordered ISO date range.')
        direction = args.get('direction', 'DESCENDING')
        if direction not in ('ASCENDING', 'DESCENDING', 'Any direction') or args.get('polarization', 'VV') != 'VV':
            raise CommandError('This workflow supports Sentinel-1 BURST VV and explicit pass direction.')
        orbit = args.get('relative_orbit')
        if orbit is not None:
            _number(orbit, 1, 175)
            if int(orbit) != orbit:
                raise CommandError('Relative orbit must be an integer.')
        limit = int(_number(args.get('limit', 1000), 1, 10000))
        n = self.w.research.native
        _combo(n.product, 'BURST'); _combo(n.polarization, 'VV'); _combo(n.direction, direction, data=False)
        n.track.setText('' if orbit is None else str(int(orbit)))
        n.start.setDate(start); n.end.setDate(end); n.limit.setValue(limit)
        n.area.setText(area)
        n.save_manual_area()
        self.navigate({'page': 'research', 'research_tab': 'map'}, _id)
        return n.criteria()

    def search(self, args, _id):
        _keys(args, ()); self.idle(research=True)
        _click(self.w.research.native.search_button)
        return {'accepted': True}

    def select_results(self, args, _id):
        _keys(args, ('ids',), ('ids',)); self.idle(research=True)
        _select(self.w.research.native.results, args['ids'], _feature_id)
        return {'selected': len(args['ids'])}

    def find_stack(self, args, _id):
        _keys(args, ()); self.idle(research=True)
        _click(self.w.research.native.stack_button)
        return {'accepted': True}

    def select_stack(self, args, _id):
        _keys(args, ('ids',), ('ids',)); self.idle(research=True)
        _select(self.w.research.native.stack_table, args['ids'], _feature_id)
        return {'selected': len(args['ids'])}

    def configure_network(self, args, _id):
        _keys(args, ('max_days', 'max_metres', 'overlap', 'looks', 'water_mask'), ('max_days', 'max_metres'))
        self.idle(research=True)
        days = _number(args['max_days'], 0.01, 3650)
        metres = _number(args['max_metres'], 0.01, 100000)
        if args.get('looks') not in (None, '5x1', '10x2', '20x4'):
            raise CommandError('Unsupported multilooking option.')
        for key in ('overlap', 'water_mask'):
            if key in args and type(args[key]) is not bool:
                raise CommandError('Checkbox options must be boolean.')
        n = self.w.research.native
        n.days.setText(str(days)); n.metres.setText(str(metres)); _combo(n.channel, 'VV', data=False)
        n.overlap.setChecked(args.get('overlap', True))
        _combo(n.looks, args.get('looks'))
        n.water_mask.setChecked(args.get('water_mask', False))
        n.pair_toggle.setChecked(True)
        return {'accepted': True}

    def preview_network(self, args, _id):
        _keys(args, ()); self.idle(research=True)
        n = self.w.research.native
        if not n.stack_result or len(n.stack_table.selectedItems()) < 2:
            raise CommandError('Select at least two compatible stack scenes first.')
        n.build_pairs(False)
        return {'accepted': True, 'submitted': False}

    def select_pairs(self, args, _id):
        _keys(args, ('ids',), ('ids',)); self.idle(research=True)
        _select(self.w.research.native.pairs, args['ids'], _pair_id)
        return {'selected': len(args['ids'])}

    def prepare_processing(self, args, _id):
        _keys(args, ()); self.idle(research=True)
        _click(self.w.research.native.process_selected_button)
        return {'accepted': True, 'submitted': False, 'next': 'Review the native HyP3 cost and pair list.'}

    def confirm_processing(self, args, _id):
        _keys(args, ('digest', 'confirm', 'download_when_ready'), ('digest', 'confirm', 'download_when_ready'))
        self.idle(research=True)
        review = self.review()
        if args['confirm'] is not True or type(args['download_when_ready']) is not bool:
            raise CommandError('Explicit confirmation and download choice are required.')
        if not review or not review['visible'] or not isinstance(args['digest'], str) or not hmac.compare_digest(args['digest'], review['digest']):
            raise CommandError('The reviewed jobs or cost changed. Inspect the current review before confirming.')
        h = self.w.research.hyp3
        _bounded_path(h.owner.folder.text(), Path(self.project().root))
        _click(h.review.with_download if args['download_when_ready'] else h.review.only)
        return {'accepted': True}

    def cancel_processing_review(self, args, _id):
        _keys(args, ()); self.project()
        _click(self.w.research.hyp3.review.cancel)
        return {'accepted': True}

    def refresh_jobs(self, args, _id):
        _keys(args, ()); self.project()
        _click(self.w.research.hyp3.refresh_button)
        return {'accepted': True}

    def select_jobs(self, args, _id):
        _keys(args, ('ids',), ('ids',)); self.project()
        _select(self.w.research.hyp3.table, args['ids'], str)
        return {'selected': len(args['ids'])}

    def download_jobs(self, args, _id):
        _keys(args, ()); self.project()
        _bounded_path(self.w.research.folder.text(), Path(self.project().root))
        _click(self.w.research.hyp3.download_button)
        return {'accepted': True}

    def set_download_folder(self, args, _id):
        _keys(args, ('path',), ('path',)); self.idle(research=True)
        research = self.w.research
        if research.busy() or research.download_read_only:
            raise CommandError('Wait for active transfers before changing the destination.')
        path = _bounded_path(args['path'], Path(self.project().root))
        path.mkdir(parents=True, exist_ok=True)
        research.folder.setText(str(path)); research.save()
        return {'path': str(path)}

    def extract_downloads(self, args, _id):
        _keys(args, ('ids', 'destination'), ('ids', 'destination')); self.idle(research=True)
        from satellite_studio_v4.core.jobs import background
        from satellite_studio_v4.platform.research_files import extract_products
        research = self.w.research
        if not isinstance(args['ids'], list) or not args['ids'] or any(not isinstance(x, str) for x in args['ids']):
            raise CommandError('Choose completed download IDs.')
        by_id = {r['id']: r for r in research.records}
        if len(set(args['ids'])) != len(args['ids']) or set(args['ids']) - by_id.keys():
            raise CommandError('Duplicate or unknown download ID.')
        records = [by_id[key] for key in args['ids']]
        root = Path(self.project().root)
        destination = _bounded_path(args['destination'], root)
        for row in records:
            path = _bounded_path(row['path'], root)
            if row['status'] != 'Complete' or path.suffix.lower() != '.zip' or not path.is_file():
                raise CommandError('Only completed ZIP downloads can be extracted.')
        research.extracting = True
        self.extraction_error = None
        research.summary.setText('Extracting verified products…')
        self.navigate({'page': 'research', 'research_tab': 'downloads'}, _id)
        def done(outputs):
            research.extracting = False
            for row, folder in zip(records, outputs):
                row.update(status='Extracted', extracted=folder)
            research.save(); research.refresh_rows()
            research.summary.setText('Products extracted. Select the input folder and run Check Data.')
        def failed(_error):
            research.extracting = False
            self.extraction_error = 'Extraction failed. Inspect the downloaded archives and destination.'
            research.summary.setText(self.extraction_error)
        background(lambda: extract_products([r['path'] for r in records], destination), done, failed)
        return {'accepted': True, 'destination': str(destination)}

    def set_input_folder(self, args, _id):
        _keys(args, ('path',), ('path',)); self.idle(research=True)
        path = _bounded_path(args['path'], Path(self.project().root), existing=True)
        self.w.research.input_ready.emit(str(path))
        self.w.v4_go('input')
        return {'accepted': True}

    def crop_input_bbox(self, args, _id):
        _keys(args, ('bounds', 'crs'), ('bounds',)); self.idle()
        from satellite_studio_v4.core.area import plan_area
        from rasterio.warp import transform_bounds
        if not self.w.report or not self.w.report.get('grid'):
            raise CommandError('Check Data before defining the input crop.')
        bounds = args['bounds']
        if not isinstance(bounds, list) or len(bounds) != 4:
            raise CommandError('Supply west, south, east, north bounds.')
        for value in bounds:
            _number(value, -1e9, 1e9)
        crs = self.w.report['grid']['reference']['crs']
        if args.get('crs', 'native') == 'EPSG:4326':
            bounds = transform_bounds('EPSG:4326', crs, *bounds)
        elif args.get('crs', 'native') != 'native':
            raise CommandError('Crop CRS must be native or EPSG:4326.')
        try:
            selection = plan_area(self.w.report, bounds)
        except ValueError:
            raise CommandError('Crop must lie inside the common raster footprint and contain full pixels.') from None
        self.w.settings.setValue(self.w.area_key(), json.dumps(selection))
        self.w.settings.sync(); self.w.invalidate_scan()
        self.w.scan_status.setText('Area saved. Run Check Data again before starting analysis.')
        return selection

    def clear_input_crop(self, args, _id):
        _keys(args, ()); self.idle(); self.w.clear_area()
        return {'accepted': True}

    def reference_is_auto(self):
        for line in self.w.extra_cfg.toPlainText().splitlines():
            line = line.split('#', 1)[0].strip()
            if '=' not in line:
                continue
            key, value = (part.strip() for part in line.split('=', 1))
            if key in ('mintpy.reference.yx', 'mintpy.reference.lalo', 'mintpy.reference.maskFile', 'mintpy.reference.referenceFile') and value.lower() not in ('auto', 'none', ''):
                return False
        return True

    def safe_parameters(self):
        from satellite_studio_v4.analysis.mintpy_settings import BY_KEY
        parameters = {}
        for line in self.w.extra_cfg.toPlainText().splitlines():
            key, separator, value = line.split('#', 1)[0].partition('=')
            key, value = key.strip(), value.strip()
            if separator and key in BY_KEY:
                try:
                    parameters[key] = BY_KEY[key].encode(BY_KEY[key].decode(value))
                except (ValueError, TypeError):
                    if value == 'auto':
                        parameters[key] = 'auto'
        return parameters

    def configure_analysis(self, args, _id):
        _keys(args, ('memory_gib', 'scope', 'auto_reference', 'parameters'), ('auto_reference',)); self.idle()
        from satellite_studio_v4.analysis.mintpy_settings import BY_KEY
        if args['auto_reference'] is not True:
            raise CommandError('This workflow requires automatic MintPy spatial reference selection.')
        memory = _number(args.get('memory_gib', self.w.memory.value()), self.w.memory.minimum(), self.w.memory.maximum())
        scope = args.get('scope', 'velocity')
        if scope not in ('velocity', 'load_data', 'hdfeos5'):
            raise CommandError('Unknown analysis scope.')
        parameters = args.get('parameters', {})
        if not isinstance(parameters, dict) or set(parameters) - BY_KEY.keys():
            raise CommandError('Only the Studio MintPy parameter controls may be configured.')
        encoded = {}
        for key, value in parameters.items():
            if isinstance(value, bool) or not isinstance(value, (str, float, int)):
                raise CommandError('Use native MintPy values or numeric control values.')
            try:
                encoded[key] = BY_KEY[key].encode(BY_KEY[key].decode(value) if isinstance(value, str) else value)
            except (ValueError, TypeError):
                raise CommandError('Invalid value for the Studio parameter ' + key + '.') from None
        # Remove only explicit spatial reference coordinates/files. All scientific
        # defaults, including minimum reference coherence, remain in the real editor.
        lines = [line for line in self.w.extra_cfg.toPlainText().splitlines()
                 if line.split('=', 1)[0].strip() not in ('mintpy.reference.yx', 'mintpy.reference.lalo',
                                                         'mintpy.reference.maskFile', 'mintpy.reference.referenceFile')
                 and line.split('=', 1)[0].strip() not in encoded]
        lines.extend(key + ' = ' + value for key, value in encoded.items())
        self.w.extra_cfg.setPlainText('\n'.join(lines))
        self.w.memory.setValue(memory); _combo(self.w.endstep, scope); _combo(self.w.reference_date, 'auto')
        self.w.capture()
        return {'accepted': True, 'spatial_reference_auto': self.reference_is_auto(),
                'mintpy_parameters': self.safe_parameters()}

    def check_input(self, args, _id):
        _keys(args, ()); self.idle()
        _bounded_path(self.w.input_path.text(), Path(self.project().root), existing=True)
        self.w.v4_go('input'); _click(self.w.check)
        return {'accepted': True}

    def validate_mintpy(self, args, _id):
        _keys(args, ()); self.idle()
        _bounded_path(self.w.output_path.text(), Path(self.project().root))
        if not self.reference_is_auto():
            raise CommandError('Remove explicit spatial reference settings before validating this workflow.')
        _click(self.w.validate_button)
        return {'accepted': True}

    def run_analysis(self, args, _id):
        _keys(args, ()); self.idle()
        _bounded_path(self.w.output_path.text(), Path(self.project().root))
        if not self.reference_is_auto():
            raise CommandError('Automatic spatial reference selection is required.')
        _click(self.w.start)
        return {'accepted': True}


def start(window, control_dir=None, project_root=None, engine_python=None):
    """Publish the authorized V8 feature, or use explicit isolated paths in tests."""
    if getattr(window, '_live_control', None) is not None:
        raise ValueError('A live control session is already active.')
    from .library import default_project_root
    discovery_root = None
    if control_dir is None:
        discovery_root = Path(os.environ.get('LOCALAPPDATA', Path.home() / 'AppData' / 'Local')) / 'SatelliteStudioV11' / 'control'
        control_dir = discovery_root / 'sessions' / str(os.getpid())
    if project_root is None:
        project_root = default_project_root()
    bridge = LiveControl(window, control_dir, project_root, engine_python)
    try:
        if discovery_root is not None:
            bridge.discovery_root = discovery_root
            _atomic_json(discovery_root / 'discovery.json', dict(
                protocol=2, application='Satellite Studio V11', pid=os.getpid(),
                session_file=str(Path(control_dir) / 'session.json'),
                protocol_file=str(Path(control_dir) / 'protocol.json'),
                sessions_dir=str(discovery_root / 'sessions')))
    except Exception:
        bridge.shutdown()
        bridge.deleteLater()
        raise
    window._live_control = bridge
    QApplication.instance().aboutToQuit.connect(window._live_control.shutdown)
    return window._live_control
