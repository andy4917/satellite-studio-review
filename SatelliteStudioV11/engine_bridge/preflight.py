"""Execute installed MintPy steps verbatim; never substitute a quality threshold."""
import importlib.metadata
import json
import sys
from pathlib import Path


def run(entry, request):
    destination = Path(request['cwd'])/'mintpy_validation.json'
    args = request['args']
    end = args[args.index('--end')+1] if '--end' in args else 'velocity'
    config = args[0]
    steps = ['load_data', 'modify_network', 'reference_point']
    if end in steps:
        steps = steps[:steps.index(end) + 1]
    report = {'engine_version':importlib.metadata.version('mintpy'),
              'scope':'Executed stages only. Later inversion/corrections and scientific quality are not certified.',
              'config':Path(config).read_text(encoding='utf-8'),
              'status':'RUNNING', 'stages':[]}
    def save():
        effective = Path(request['cwd'])/'smallbaselineApp.cfg'
        if effective.exists():
            report['effective_template'] = effective.read_text(encoding='utf-8')
        destination.write_text(json.dumps(report,indent=2),encoding='utf-8')
    save()
    for step in steps:
        record = {'name':step,'status':'RUNNING','basis':f'Installed MintPy {entry.module} --dostep {step}'}
        report['stages'].append(record)
        save()
        print(f'\n[MintPy validation] {step}',flush=True)
        try:
            sys.argv = [entry.name, config, '--dir', request['cwd'], '--dostep', step]
            try:
                entry.load()()
            except SystemExit as exc:
                if exc.code not in (0,None):
                    raise
            record['status']='PASS'
        except BaseException as exc:
            record.update(status='FAIL',error=f'{type(exc).__name__}: {exc}')
            report['status']='FAIL'
            save()
            raise
        save()
    report['status']='PASS'
    save()
    print('\n[MintPy validation] PASS for executed stages; no settings changed.',flush=True)
