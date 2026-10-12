"""Portable project records. Inspection never implies scientific validity."""
from __future__ import annotations
import json
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path

FOLDERS = ('downloads', 'working', 'analysis', 'cache', 'logs', 'results', 'exports')

def validate_project_name(name):
    if not isinstance(name, str) or not name.strip():
        raise ValueError('Enter a project name.')
    if name != name.strip() or name.endswith('.') or any(c in '<>:"/\\|?*' or ord(c)<32 for c in name):
        raise ValueError('Use a valid folder name without leading or trailing spaces.')
    base = name.split('.')[0].upper()
    if base in {'CON', 'PRN', 'AUX', 'NUL', 'CONIN$', 'CONOUT$'} or base in {f'{p}{n}' for p in ('COM', 'LPT') for n in range(1, 10)}:
        raise ValueError('This name is reserved by Windows.')

def now():
    return datetime.now(timezone.utc).isoformat()

def new_id():
    return str(uuid.uuid4())

class Project:
    def __init__(self, path, data):
        self.path = Path(path).resolve()
        self.root = self.path.parent
        self.data = data

    @classmethod
    def create(cls, root, name, module='insar'):
        root = Path(root).resolve()
        validate_project_name(name)
        if module != 'insar':
            raise ValueError('This project module is not implemented.')
        root.mkdir(parents=True, exist_ok=True)
        path = root/'project.json'
        # Exclusive creation prevents replacing another project, including a concurrent one.
        data = dict(schema_version=1, id=new_id(), name=name.strip(), created=now(),
                    updated=now(), application_version='1.0.0', module=module, datasets=[], runs=[], results=[],
                    insar_settings={})
        with path.open('x', encoding='utf-8') as stream:
            json.dump(data, stream, indent=2)
        for folder in FOLDERS:
            (root/folder).mkdir(exist_ok=True)
        return cls(path, data)

    @classmethod
    def open(cls, path):
        path = Path(path)
        if path.is_dir():
            path = path/'project.json'
        data = json.loads(path.read_text(encoding='utf-8'))
        if data.get('schema_version') != 1:
            raise ValueError('Unsupported project schema; the file was not modified.')
        if data.get('module', 'insar') != 'insar':
            raise ValueError('This project module is not available.')
        data.setdefault('module', 'insar')
        for field in ('id', 'name', 'datasets', 'runs', 'results', 'insar_settings'):
            if field not in data:
                raise ValueError(f'Invalid project: missing {field}.')
        for field in ('datasets', 'runs', 'results'):
            if not isinstance(data[field], list):
                raise ValueError(f'Invalid project: {field} must be a list.')
        obj = cls(path, data)
        for collection in ('datasets', 'results'):
            for item in data[collection]:
                obj.resolve(item['location'])
        return obj

    def save(self, *, deferred=False):
        self.data['updated'] = now()
        from .persistence import write_json
        return write_json(self.path,self.data,deferred=deferred)

    def location(self, path):
        path = Path(path).resolve()
        try:
            return {'scope': 'project', 'path': path.relative_to(self.root).as_posix()}
        except ValueError:
            return {'scope': 'external', 'path': str(path)}

    def resolve(self, location):
        path = Path(location['path'])
        if location['scope'] == 'project':
            resolved = (self.root/path).resolve()
            if path.is_absolute() or not resolved.is_relative_to(self.root):
                raise ValueError('Project-relative path escapes the project folder.')
            return resolved
        if location['scope'] == 'external' and path.is_absolute():
            return path
        raise ValueError('Invalid file location.')

    def register_dataset(self, report):
        location = self.location(report['path'])
        existing = next((d for d in self.data['datasets'] if d['location'] == location), None)
        item = existing if existing is not None else {'id': new_id(), 'added': now()}
        item.update(location=location, inspection=report, inspected=now())
        # Absolute source is represented by location; keep portable metadata free of stale paths.
        item['inspection'] = {k:v for k,v in report.items() if k != 'path'}
        if existing is None:
            self.data['datasets'].append(item)
        self.save()
        return item

    def begin_run(self, request, engine):
        record = dict(id=new_id(), started=now(), tool=request.tool, args=list(request.args),
                      working_directory=self.location(request.cwd), engine=str(engine),
                      preflight=bool(request.preflight), state='running',
                      output_validation='not_performed', source_dataset_ids=[d['id'] for d in self.data['datasets']],
                      settings=dict(self.data['insar_settings']))
        # Registered datasets are context, not a claim that every file was consumed.
        record['source_relationship'] = 'project_context; exact inputs are in arguments and engine logs'
        self.data['runs'].append(record)
        self.save()
        return record['id']

    def end_run(self, run_id, code, cancelled, started=True):
        record = next(r for r in self.data['runs'] if r['id'] == run_id)
        record.update(finished=now(), exit_code=code,
                      state='cancelled' if cancelled else 'process_completed' if code == 0 and started else 'failed')
        self.save()

    def register_result(self, path, run_id=None):
        path = Path(path)
        if not path.is_file():
            raise FileNotFoundError(path)
        location = self.location(path)
        item = next((r for r in self.data['results'] if r['location'] == location), None)
        if item is None:
            item = dict(id=new_id(), location=location, registered=now())
            self.data['results'].append(item)
        item.update(size_bytes=path.stat().st_size, modified_ns=path.stat().st_mtime_ns,
                    run_id=run_id, verification='file_exists; scientific output validity not verified')
        self.save()
        return item

    def register_results(self, paths, run_id=None):
        """Register existing output files together, without claiming scientific validity."""
        items = []
        for path in paths:
            path = Path(path)
            if not path.is_file():
                continue
            location = self.location(path)
            item = next((r for r in self.data['results'] if r['location'] == location), None)
            if item is None:
                item = dict(id=new_id(), location=location, registered=now())
                self.data['results'].append(item)
            item.update(size_bytes=path.stat().st_size, modified_ns=path.stat().st_mtime_ns,
                        run_id=run_id, verification='file_exists; scientific output validity not verified')
            items.append(item)
        if items:
            self.save()
        return items
