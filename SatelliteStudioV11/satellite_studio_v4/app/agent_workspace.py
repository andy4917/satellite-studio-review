"""Bounded project/result navigation and sanitized execution-log observations."""
from __future__ import annotations

import json
from pathlib import Path
import re


def public_log(text):
    """Do not expose credentials or signed URL queries from process output."""
    text = re.sub(r'https?://[^\s<>"\x27]+',
                  lambda m: re.sub(r'//[^/@\s]+:[^/@\s]+@', '//[redacted]@',
                                   m.group(0).split('?', 1)[0].split('#', 1)[0]), text)
    text = re.sub(r'(?im)\b(authorization|proxy-authorization|cookie|set-cookie)\s*[:=][^\r\n]*',
                  r'\1: [redacted]', text)
    text = re.sub(r'(?i)\b((?:api[_ -]?)?key|(?:access[_ -]?|refresh[_ -]?|session[_ -]?)?token|password|secret)'
                  r'(\s*[:=]\s*)(?:"[^"\r\n]*"|\x27[^\x27\r\n]*\x27|[^\s,;]+)',
                  r'\1\2[redacted]', text)
    return text


class WorkspaceCommands:
    def __init__(self, bridge):
        self.bridge = bridge
        self.commands = {name: getattr(self, name) for name in
                         ('list_projects', 'open_project', 'open_result', 'read_run_log','nisar_input','nisar_calculate','nisar_status')}
        string = {'type': 'string'}
        self.schemas = {
            'nisar_status': ({}, []),
            'nisar_input': ({'paths': {'type':'array','minItems':1,'maxItems':500,'items':string},
                             'aoi': {'type':'array','minItems':4,'maxItems':4,'items':{'type':'number'}}}, ['paths']),
            'nisar_calculate': ({'product': {'enum':['GUNW','SME2']}}, ['product']),
            'list_projects': ({'limit': {'type': 'integer', 'minimum': 1, 'maximum': 500}}, []),
            'open_project': ({'name': string}, ['name']),
            'open_result': ({'path': string}, ['path']),
            'read_run_log': ({'limit': {'type': 'integer', 'minimum': 1, 'maximum': 1000}}, []),
        }
        self.read_only = {'list_projects', 'read_run_log'}

    def nisar_workspace(self):
        from .live_control import CommandError, require_project_editor
        require_project_editor(self.bridge.window)
        if self.bridge.project().data.get('module') != 'nisar':
            raise CommandError('Open a NISAR project first.')
        return self.bridge.w

    def nisar_input(self,args,_id):
        from .live_control import CommandError, _bounded_path, _keys
        _keys(args, ('paths','aoi'), ('paths',))
        w = self.nisar_workspace()
        if w.busy():
            raise CommandError('Wait for the active NISAR operation.')
        paths = args['paths']
        if not isinstance(paths,list) or not 1 <= len(paths) <= 500 or not all(isinstance(p,str) for p in paths):
            raise CommandError('Supply project product file paths.')
        files = [_bounded_path(p,w.project.root) for p in paths]
        if any(not p.is_file() or p.suffix.lower() not in ('.h5','.hdf5','.he5') for p in files):
            raise CommandError('Select existing project HDF5 products.')
        if 'aoi' in args:
            a = args['aoi']
            if (not isinstance(a,list) or len(a)!=4 or not all(type(v) in (int,float) for v in a)
                    or not (-180<=a[0]<a[2]<=180 and -90<=a[1]<a[3]<=90)):
                raise CommandError('Supply west, south, east, north in degrees.')
            w.set_aoi(a)
        w.add_paths(files)
        return self.nisar_status({}, _id)

    def nisar_calculate(self,args,_id):
        from .live_control import CommandError, _keys
        _keys(args, ('product',), ('product',))
        w = self.nisar_workspace()
        controls = {'GUNW':w.run_mintpy,'SME2':w.run_sme}
        control = controls.get(args['product'])
        if w.busy() or control is None or not control.isEnabled():
            raise CommandError(w.readiness.text())
        control.click()
        return self.nisar_status({}, _id)

    def nisar_status(self,args,_id):
        from .live_control import _keys
        _keys(args, ())
        return self.product_status(self.nisar_workspace())

    @staticmethod
    def product_status(w):
        return dict(checking=bool(w.checking), running=bool(w.analyzing or w.job.active),
                    readiness=w.readiness.text(), product=(w.check or {}).get('kind'),
                    selected_files=len(w.paths), message=w.input_status.text())

    def list_projects(self, args, request_id):
        from .live_control import CommandError, _keys
        _keys(args, ('limit',))
        limit = args.get('limit', 200)
        if type(limit) is not int or not 1 <= limit <= 500:
            raise CommandError('Project limit must be an integer from 1 to 500.')
        records = []
        root = self.bridge.root.resolve()
        for path in sorted(root.glob('*/project.json')):
            if len(records) >= limit:
                break
            try:
                if not path.resolve().is_relative_to(root) or path.stat().st_size > 1024 * 1024:
                    continue
                data = json.loads(path.read_text(encoding='utf-8'))
                if data.get('schema_version') != 1:
                    continue
                records.append(dict(name=path.parent.name, title=str(data.get('name', path.parent.name)),
                                    path=str(path), updated=str(data.get('updated', '')),
                                    runs=len(data.get('runs', [])), results=len(data.get('results', []))))
            except (OSError, ValueError, TypeError, AttributeError):
                continue
        return dict(project_root=str(root), records=records, limit=limit)

    def open_project(self, args, request_id):
        from .live_control import CommandError, _bounded_path, _keys
        from satellite_studio_v4.platform.project import validate_project_name
        _keys(args, ('name',), ('name',))
        try:
            validate_project_name(args['name'])
        except (ValueError, TypeError):
            raise CommandError('Choose a project name returned by list_projects.') from None
        directory = _bounded_path(args['name'], self.bridge.root, existing=True)
        path = (directory / 'project.json').resolve()
        if not path.is_relative_to(directory) or not path.is_file():
            raise CommandError('The selected project record does not exist inside its project.')
        window = self.bridge.window
        if not window.can_switch():
            raise CommandError('Wait for active application work before switching projects.')
        window.load_project(str(path))
        return dict(accepted=True, requested_project=str(path))

    def open_result(self, args, request_id):
        from .live_control import CommandError, _bounded_path, _keys
        _keys(args, ('path',), ('path',))
        self.bridge.idle(research=True)
        project = self.bridge.project()
        path = _bounded_path(args['path'], Path(project.root))
        if not path.is_file() or path.suffix.lower() not in ('.h5', '.he5', '.npz', '.tif', '.tiff'):
            raise CommandError('Choose an existing supported result inside the current project.')
        if not self.bridge.window.can_switch():
            raise CommandError('Wait for active application work before opening a result.')
        self.bridge.window.open_cloud_result(str(project.path), str(path))
        return dict(accepted=True, requested_result=str(path))

    def read_run_log(self, args, request_id):
        from .live_control import CommandError, _keys
        _keys(args, ('limit',))
        limit = args.get('limit', 200)
        if type(limit) is not int or not 1 <= limit <= 1000:
            raise CommandError('Log limit must be an integer from 1 to 1000.')
        workspace = self.bridge.window.insar
        if workspace is None:
            return dict(lines=[], running=False, run=None, truncated=False)
        log = getattr(workspace, 'log', None)
        raw = log.toPlainText() if log is not None else ''
        lines = raw.splitlines()
        tail = '\n'.join(lines[-limit:])
        bounded = tail[-64000:]
        return dict(lines=public_log(bounded).splitlines(),
                    running=bool(getattr(getattr(workspace, 'job', None), 'active', False)),
                    run=str(workspace.last_run) if getattr(workspace, 'last_run', None) else None,
                    truncated=len(lines) > limit or len(tail) > len(bounded))
