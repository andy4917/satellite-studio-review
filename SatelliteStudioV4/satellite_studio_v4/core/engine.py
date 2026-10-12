from __future__ import annotations
from dataclasses import dataclass
from pathlib import Path
import json
import os
import subprocess
import sys
from contextlib import contextmanager


@contextmanager
def external_dll_search():
    """Do not let a frozen app's DLL directory leak into external Python."""
    frozen = sys.platform == 'win32' and hasattr(sys, '_MEIPASS')
    if frozen:
        import ctypes
        ctypes.windll.kernel32.SetDllDirectoryW(None)
    try:
        yield
    finally:
        if frozen:
            ctypes.windll.kernel32.SetDllDirectoryW(str(sys._MEIPASS))


def resource_root() -> Path:
    return Path(getattr(sys, '_MEIPASS', Path(__file__).resolve().parents[2]))


def engine_env(python: Path) -> dict[str, str]:
    env = os.environ.copy()
    root = python.parent.parent if python.parent.name.lower() == 'scripts' else python.parent
    inherited = env.get('PATH', '').split(os.pathsep)
    if hasattr(sys, '_MEIPASS'):
        bundle = Path(sys._MEIPASS).resolve()
        inherited = [p for p in inherited if p and not Path(p).resolve().is_relative_to(bundle)]
    env['PATH'] = os.pathsep.join([*(str(root / p) for p in ('', 'Library/bin', 'Scripts')), *inherited])
    for key in ('PYTHONHOME', 'PYTHONPATH', 'QT_PLUGIN_PATH', 'QT_QPA_PLATFORM_PLUGIN_PATH'):
        env.pop(key, None)
    env['PYTHONUTF8'] = '1'
    env['PYTHONIOENCODING'] = 'utf-8'
    env['PYTHONUNBUFFERED'] = '1'
    return env


def candidates() -> list[Path]:
    home = Path.home()
    values = [Path(os.environ.get('LOCALAPPDATA', home)) / f'{name}/engine/python.exe'
              for name in ('SatelliteStudioNext', 'SatelliteStudio')]
    for base in (home/'miniforge3', home/'miniconda3', home/'anaconda3'):
        values.extend(sorted((base/'envs').glob('*/python.exe')))
    return [p for p in values if p.is_file()]


def catalog(python: Path) -> dict:
    with external_dll_search():
        result = subprocess.run([str(python), str(resource_root()/'engine_bridge/bridge.py'), 'catalog'],
                                env=engine_env(python), capture_output=True, encoding='utf-8',
                                errors='replace', timeout=180, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    if result.returncode:
        raise RuntimeError(result.stderr[-6000:] or result.stdout[-6000:])
    return json.loads(result.stdout)


def build_arguments(spec: dict, values: dict[str, str | bool], extra: list[str]) -> list[str]:
    """Each multi-value editor uses one token per line; spaces in paths are literal."""
    positional, optional = [], []
    for i, action in enumerate(spec.get('arguments', [])):
        value = values.get(str(i), '')
        flags = action['flags']
        target = optional if flags else positional
        if action['nargs'] == 0:
            if value:
                target.append(flags[0])
            continue
        if value == '' or value is False:
            if action.get('required'):
                raise ValueError(f"Required input: {action['dest']}")
            continue
        text = str(value)
        if action['action'] == '_AppendAction' and action['nargs'] not in (None, '?', 1):
            # Blank lines separate occurrences, tokens within one occurrence use separate lines.
            groups = text.replace('\r\n', '\n').split('\n\n')
            for group in groups:
                if group.strip():
                    target.extend([flags[0], *group.splitlines()])
            continue
        if action['action'] == '_AppendAction' and flags and action['nargs'] in (None, '?', 1):
            for token in text.splitlines():
                target.extend([flags[0], token])
            continue
        multi = action['nargs'] not in (None, '?', 1)
        tokens = text.splitlines() if multi else [text]
        if flags:
            target.append(flags[0])
        target.extend(tokens)
    return positional + optional + extra


@dataclass
class RunRequest:
    tool: str
    args: list[str]
    cwd: str
    hyp3_patch: bool = False
    preflight: bool = False

    def save(self, path: Path):
        path.write_text(json.dumps(self.__dict__, ensure_ascii=False, indent=2), encoding='utf-8')
