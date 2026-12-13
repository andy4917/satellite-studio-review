"""Project-bound MCP/CLI transport for clients that do not own Studio dynamic tools."""
from __future__ import annotations

import json
import os
from pathlib import Path
import sys
import time
import uuid
from . import __version__

READ_ONLY_TOOLS = {
    'status', 'catalog', 'list_projects', 'list_project_results', 'read_run_log', 'find_local',
    'file_search_results', 'read_project_text', 'read_workbook', 'spatial_status','inspect_palette_map',
    'ui_snapshot', 'prepare_ui_action', 'nisar_status', 'ui_history', 'credential_status',
}


# Keep this path usable before Qt or a Windows console has been initialized.
def _stream(fd):
    stream = sys.stdin if fd == 0 else sys.stdout
    if stream is not None:
        return stream.buffer
    if os.name == 'nt':
        import ctypes
        import msvcrt
        from ctypes import wintypes
        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        kernel.GetStdHandle.argtypes = [wintypes.DWORD]
        kernel.GetStdHandle.restype = wintypes.HANDLE
        handle = kernel.GetStdHandle(-10 if fd == 0 else -11)
        if handle and handle != ctypes.c_void_p(-1).value:
            descriptor = msvcrt.open_osfhandle(handle, os.O_BINARY | (os.O_RDONLY if fd == 0 else os.O_WRONLY))
            return os.fdopen(descriptor, 'rb' if fd == 0 else 'wb', buffering=0)
    return os.fdopen(fd, 'rb' if fd == 0 else 'wb', closefd=False)


def _read(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))


class ProjectServer:
    def __init__(self, route):
        self.route = Path(route).resolve()

    def tools(self):
        route = _read(self.route)
        protocol = _read(Path(route['session_file']).with_name('protocol.json'))
        return [dict(name=name, description=description, inputSchema=protocol['commands'][name]['args'],
                     annotations=dict(readOnlyHint=name in READ_ONLY_TOOLS))
                for name, description in route['tools'].items() if name in protocol['commands']]

    def call(self, name, args):
        route = _read(self.route)
        if name not in route['tools'] or not isinstance(args, dict):
            raise ValueError('Unknown Studio tool or invalid arguments.')
        session_file = Path(route['session_file'])
        session = _read(session_file)
        connection = session.get('connection', {})
        if not session.get('enabled') or route['client_id'] not in (connection.get('clients') or [connection.get('client_id')]):
            raise RuntimeError('Open this Studio project and connect the AI agent (Codex or Claude), then retry.')
        uid = uuid.uuid4().hex
        req = dict(id=uid, token=session['token'], client_id=route['client_id'], command=name, args=args,
                   expected_project=dict(path=route['project_path'], id=route['project_id']))
        raw = json.dumps(req, ensure_ascii=False).encode('utf-8')
        if len(raw) > 131072:
            raise ValueError('Studio request is too large.')
        inbox = session_file.parent / 'requests'
        tmp = inbox / (uid + '.tmp')
        with tmp.open('xb') as stream:
            stream.write(raw)
        tmp.replace(inbox / (uid + '.json'))
        answer = session_file.parent / 'responses' / (uid + '.json')
        until = time.monotonic() + 25
        while not answer.is_file():
            if time.monotonic() > until:
                raise TimeoutError('Studio has not responded. Check its status before retrying an action.')
            time.sleep(.03)
        response = _read(answer)
        if response.get('id') != uid:
            raise RuntimeError('Invalid Studio response.')
        return response

    def handle(self, message):
        method = message.get('method')
        if 'id' not in message:
            return None
        response = dict(jsonrpc='2.0', id=message['id'])
        params = message.get('params') or {}
        if method == 'initialize':
            supported = ('2025-11-25', '2025-06-18', '2025-03-26', '2024-11-05')
            version = params.get('protocolVersion')
            result = dict(protocolVersion=version if version in supported else supported[0], capabilities={'tools': {}},
                        serverInfo=dict(name='Satellite Studio', version=__version__))
        elif method == 'tools/list':
            result = dict(tools=self.tools())
        elif method == 'tools/call':
            try:
                value = self.call(params.get('name'), params.get('arguments') or {})
            except (ValueError, OSError, KeyError, RuntimeError) as error:
                value = dict(ok=False, error=str(error))
            image=None
            if params.get('name')=='inspect_palette_map' and value.get('ok'):
                payload=dict(value['result'])
                image=payload.pop('image_jpeg')
                value=dict(value,result=payload)
            content=[dict(type='text',text=json.dumps(value,ensure_ascii=False))]
            if image:content.append(dict(type='image',mimeType='image/jpeg',data=image))
            result=dict(content=content,isError=not value.get('ok',False))
        elif method == 'ping':
            result = {}
        else:
            response['error'] = dict(code=-32601, message='Unsupported method')
            return response
        response['result'] = result
        return response


def main(argv):
    server = ProjectServer(argv[1])
    stdout = _stream(1)
    def write(value):
        stdout.write(json.dumps(value, ensure_ascii=False).encode('utf-8') + b'\n')
        stdout.flush()
    if argv[0] == '--studio-tool':
        try:
            if argv[2] in ('list', 'names', 'describe'):
                entries = server.tools()
                names = [item['name'] for item in entries]
                if argv[2] == 'describe':
                    name = argv[3] if len(argv) > 3 else ''
                    if name not in names:
                        raise ValueError('Choose a command from names.')
                    result = dict(ok=True, tool=entries[names.index(name)])
                elif argv[2] == 'names':
                    result = dict(ok=True, commands=names)
                else:
                    result = dict(ok=True, commands=names, tools=entries)
            else:
                raw_args = argv[3] if len(argv) > 3 else '{}'
                if raw_args == '--stdin':
                    raw_args = _stream(0).read(131073).decode('utf-8-sig')
                result = server.call(argv[2], json.loads(raw_args))
        except (OSError, ValueError, KeyError, IndexError, RuntimeError) as error:
            result = dict(ok=False, error=str(error))
        write(result)
        return 0 if result.get('ok') else 1
    for raw in _stream(0):
        request = None
        try:
            request = json.loads(raw)
            if not isinstance(request, dict):
                raise ValueError('Expected a JSON-RPC object')
            reply = server.handle(request)
        except (ValueError, KeyError, OSError, TypeError) as error:
            reply = dict(jsonrpc='2.0', id=request.get('id') if isinstance(request, dict) else None,
                         error=dict(code=-32603, message=str(error)))
        if reply is not None:
            write(reply)
    return 0
