"""Runs ONLY inside the selected external MintPy Python environment.

JSON is the boundary between the desktop and the analysis engine. No shell is used.
"""
from __future__ import annotations
import argparse
import contextlib
import importlib
import importlib.metadata
import io
import json
import os
from pathlib import Path
import sys


def entries():
    return {e.name: e for e in importlib.metadata.distribution('mintpy').entry_points
            if e.group == 'console_scripts'}


def schema(name):
    entry = entries()[name]
    module = importlib.import_module(entry.module)
    if name == 'multi_transect.py':
        help_out = io.StringIO()
        with contextlib.redirect_stdout(help_out):
            module.usage()
        descriptions = {'f': 'Input velocity HDF5 (legacy nested layout)', 's': 'Start pixel y,x',
            'e': 'End pixel y,x', 'n': 'Number of transects', 'd': 'Transect spacing in pixels',
            'g': 'GPS file', 'l': 'Lower Y bound', 'h': 'Upper Y bound', 'r': 'Reference station',
            'L': 'Station list, comma-separated', 'F': 'Fault coordinates text file',
            'p': 'Flip left-right: yes/no', 'u': 'Flip up-down: yes/no', 'G': 'GPS: all/insar/profile',
            'S': 'GPS source', 'i': 'Incidence angle file', 'I': 'Display InSAR: on/off',
            'A': 'Display average: on/off', 'U': 'Display standard deviation: on/off',
            'E': 'Export MATLAB: on/off', 'D': 'Profile distance', 'W': 'Profile length',
            'x': 'Lower X bound', 'X': 'Upper X bound'}
        args = [dict(dest=key, flags=['-'+key], required=False, nargs=None, default='MintPy default',
                     choices=None, help=desc, group='Legacy options', action='_StoreAction')
                for key, desc in descriptions.items()]
        return dict(name=name, arguments=args, manual=False, help=help_out.getvalue(),
                    description='Multiple fault profiles · legacy HDF5 layout required')
    if name == 'mintpy':
        return dict(name=name, manual=False, description='MintPy command dispatcher (each subcommand is also listed separately)',
                    help=module.__doc__ + '\n' + module.EXAMPLE,
                    arguments=[dict(dest='command', flags=[], required=False, nargs=None, default='',
                                    choices=[n.removesuffix('.py') for n in entries() if n != 'mintpy'],
                                    help='Select a subcommand and enter its arguments in the Extra Arguments tab.',
                                    group='Command', action='_StoreAction')])
    if not hasattr(module, 'create_parser'):
        capture = io.StringIO()
        with contextlib.redirect_stdout(capture):
            if hasattr(module, 'usage'):
                module.usage()
        return {'name': name, 'arguments': [], 'help': capture.getvalue(),
                'manual': True, 'description': 'Legacy / command dispatcher'}
    parser = module.create_parser()
    actions = []
    for group in parser._action_groups:
        for a in group._group_actions:
            if isinstance(a, (argparse._HelpAction, argparse._VersionAction)):
                continue
            actions.append({'dest': a.dest, 'flags': a.option_strings,
                            'required': a.required, 'nargs': a.nargs,
                            'default': str(a.default), 'choices': list(a.choices) if a.choices is not None else None,
                            'help': a.help or '', 'group': group.title,
                            'action': type(a).__name__})
    return {'name': name, 'arguments': actions, 'help': parser.format_help(),
            'description': parser.description or '', 'manual': False}


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
        sys.stderr.reconfigure(encoding='utf-8', errors='replace')
    mode = sys.argv[1]
    if mode == 'catalog':
        result = {'version': importlib.metadata.version('mintpy'), 'tools': []}
        for name in entries():
            try:
                with contextlib.redirect_stdout(io.StringIO()):
                    item = schema(name)
                result['tools'].append(item)
            except Exception as exc:
                result['tools'].append({'name': name, 'arguments': [], 'manual': True,
                                        'error': str(exc), 'help': str(exc)})
        print(json.dumps(result, ensure_ascii=False, default=str))
    elif mode == 'run':
        request = json.loads(Path(sys.argv[2]).read_text(encoding='utf-8'))
        name = request['tool']
        entry = entries()[name]  # Only installed MintPy entry points can execute.
        os.chdir(request['cwd'])
        if request.get('hyp3_patch'):
            import hyp3_compat
            hyp3_compat.install()
        import compat
        compat.apply(name)
        sys.argv = [name, *request['args']]
        if request.get('preflight'):
            import preflight
            preflight.run(entry, request)
        else:
            entry.load()()
    else:
        raise ValueError(f'Unknown bridge operation: {mode}')


if __name__ == '__main__':
    main()
