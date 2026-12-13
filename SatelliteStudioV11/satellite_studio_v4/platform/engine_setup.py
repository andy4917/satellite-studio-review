"""Install an isolated optional engine without modifying system Python or PATH."""
from __future__ import annotations
import hashlib
import os
from pathlib import Path
import subprocess
import urllib.request
from satellite_studio_v4.core.engine import external_dll_search, engine_env

URL = 'https://github.com/conda-forge/miniforge/releases/download/26.5.3-0/Miniforge3-26.5.3-0-Windows-x86_64.exe'
SHA256 = 'ac05d86a4dbf3094fe112e14d1547a07cb10c6ae04bca274f88f1c09a5549876'


def install() -> Path:
    root = Path(os.environ['LOCALAPPDATA']) / 'SatelliteStudioPrototype'
    root.mkdir(parents=True, exist_ok=True)
    prefix = root/'engine'
    log_path = root/'engine-install.log'
    with log_path.open('w', encoding='utf-8') as log:
        def run(args):
            log.write('\n'+subprocess.list2cmdline([str(a) for a in args])+'\n')
            log.flush()
            env = os.environ.copy()
            for key in ('PYTHONHOME', 'PYTHONPATH', 'QT_PLUGIN_PATH', 'QT_QPA_PLATFORM_PLUGIN_PATH'):
                env.pop(key, None)
            env['PYTHONUTF8'] = '1'
            if Path(args[0]).name.lower() == 'python.exe':
                env = engine_env(Path(args[0]))
            command = [str(a) for a in args]
            if command[-1].startswith('/D='):
                # NSIS consumes the entire final /D= remainder; it must not be quoted.
                command = subprocess.list2cmdline(command[:-1]) + ' ' + command[-1]
            with external_dll_search():
                result = subprocess.run(command, stdout=log, stderr=subprocess.STDOUT,
                                        env=env, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0), timeout=3600)
            if result.returncode:
                raise RuntimeError(f'Engine installation failed (code {result.returncode}). Log: {log_path}')
        conda = next((p for p in [root/'miniforge/Scripts/conda.exe',
                       Path.home()/'miniforge3/Scripts/conda.exe', Path.home()/'miniconda3/Scripts/conda.exe'] if p.is_file()), None)
        if conda is None:
            installer = root/'MiniforgeSetup.exe'
            with urllib.request.urlopen(URL, timeout=60) as response, installer.open('wb') as out:
                while block := response.read(1024*1024):
                    out.write(block)
            digest = hashlib.sha256()
            with installer.open('rb') as stream:
                for block in iter(lambda: stream.read(1024*1024), b''):
                    digest.update(block)
            if digest.hexdigest() != SHA256:
                raise RuntimeError('Miniforge installer integrity check failed')
            run([installer, '/S', '/InstallationType=JustMe', '/RegisterPython=0', '/AddToPath=0', f'/D={root / "miniforge"}'])
            conda = root/'miniforge/Scripts/conda.exe'
        operation = 'install' if (prefix/'conda-meta/history').is_file() else 'create'
        run([conda, operation, '-y', '-p', prefix, '--override-channels', '-c', 'conda-forge',
             'python=3.11', 'pip', 'numpy<2', 'scipy', 'h5py', 'rasterio', 'gdal', 'matplotlib-base', 'tk', 'cvxopt', 'pysolid', 'pygrib'])
        python = prefix/'python.exe'
        run([python, '-m', 'pip', 'install', 'mintpy==1.6.4', 'numpy<2'])
        run([python, '-c', 'import mintpy, rasterio, h5py; from osgeo import gdal; print(mintpy.__version__)'])
    return python
