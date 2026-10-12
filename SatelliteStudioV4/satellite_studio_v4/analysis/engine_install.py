"""V3 external-engine setup and environment repair; baseline binaries stay intact."""
from __future__ import annotations
import ctypes
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import traceback
import urllib.request
from contextlib import contextmanager

URL = 'https://github.com/conda-forge/miniforge/releases/download/26.5.3-0/Miniforge3-26.5.3-0-Windows-x86_64.exe'
SHA256 = 'ac05d86a4dbf3094fe112e14d1547a07cb10c6ae04bca274f88f1c09a5549876'
PACKAGES = ['python=3.11', 'pip', 'numpy<2', 'scipy', 'h5py', 'rasterio', 'gdal',
            'matplotlib-base', 'tk', 'cvxopt', 'pysolid', 'pygrib']
_original_env = None
_original_candidates = None
_applied = False


def state_root():
    return Path(os.environ.get('LOCALAPPDATA', str(Path.home() / 'AppData/Local'))) / 'SatelliteStudioV3'


def log_path():
    return state_root() / 'logs' / 'engine-install.log'


def safe_path(path):
    value = str(path)
    return value.isascii() and not any(c.isspace() for c in value)


def short_path(path):
    if sys.platform != 'win32':
        return path
    fn = ctypes.windll.kernel32.GetShortPathNameW
    fn.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_uint32]
    fn.restype = ctypes.c_uint32
    size = fn(str(path), None, 0)
    if not size:
        return path
    buffer = ctypes.create_unicode_buffer(size)
    return Path(buffer.value) if fn(str(path), buffer, size) else path


def choose_install_root():
    """Prefer a private local path; try an ASCII per-user ProgramData fallback."""
    local = state_root() / 'EngineStore'
    user_id = hashlib.sha256(str(Path.home()).casefold().encode('utf-8')).hexdigest()[:16]
    fallback = Path(os.environ.get('PROGRAMDATA', r'C:\ProgramData')) / 'SatelliteStudioV3' / user_id
    problems = []
    for candidate in (local, fallback):
        try:
            candidate.mkdir(parents=True, exist_ok=True)
            if not safe_path(candidate): candidate = short_path(candidate)
            if not safe_path(candidate):
                problems.append(f'{candidate}: 한글 또는 공백 포함'); continue
            # Opening a private temporary probe verifies the actual directory ACL.
            probe = candidate / f'.write-test-{os.getpid()}'
            with probe.open('xb') as stream:
                stream.write(b'V3 engine directory check')
            probe.unlink()
            return candidate
        except OSError as exc:
            problems.append(f'{candidate}: {exc}')
    raise RuntimeError('엔진을 설치할 영문 경로에 쓸 수 없습니다. 관리자에게 아래 경로의 쓰기 권한을 요청하세요.\n' + '\n'.join(problems))


def engine_env(python):
    """Resolve data and plugins from the selected engine, never another GDAL."""
    python = Path(python)
    if _original_env:
        env = _original_env(python)
    else:
        env = os.environ.copy()
    root = python.parent.parent if python.parent.name.lower() == 'scripts' else python.parent
    for key in ('PYTHONHOME', 'PYTHONPATH', 'QT_PLUGIN_PATH', 'QT_QPA_PLATFORM_PLUGIN_PATH',
                'GDAL_DATA', 'GDAL_DRIVER_PATH', 'PROJ_DATA', 'PROJ_LIB'):
        env.pop(key, None)
    inherited = env.get('PATH', '').split(os.pathsep)
    bundle = Path(sys._MEIPASS).resolve() if hasattr(sys, '_MEIPASS') else None
    inherited = [p for p in inherited if p and (bundle is None or not Path(p).resolve().is_relative_to(bundle))]
    prefix = [str(root / p) for p in ('', 'Library/bin', 'Scripts')]
    env['PATH'] = os.pathsep.join(dict.fromkeys(prefix + inherited))
    gdal = root / 'Library/share/gdal'
    if not gdal.is_dir(): gdal = root / 'share/gdal'
    proj = root / 'Library/share/proj'
    if not proj.is_dir(): proj = root / 'share/proj'
    plugins = root / 'Library/lib/gdalplugins'
    if gdal.is_dir(): env['GDAL_DATA'] = str(gdal)
    if proj.is_dir():
        env['PROJ_DATA'] = str(proj); env['PROJ_LIB'] = str(proj)
    if plugins.is_dir(): env['GDAL_DRIVER_PATH'] = str(plugins)
    env.update(PYTHONUTF8='1', PYTHONIOENCODING='utf-8', PYTHONUNBUFFERED='1')
    return env


def candidates():
    values = []
    try:
        location = json.loads((state_root() / 'engine-location.json').read_text(encoding='utf-8'))
        values.append(Path(location['python']))
    except (OSError, ValueError, KeyError, TypeError): pass
    values.extend((state_root() / 'EngineStore').glob('engine*/python.exe'))
    if _original_candidates: values.extend(_original_candidates())
    for name in ('SatelliteStudioPrototype', 'SatelliteStudio', 'SatelliteStudioNext'):
        values.append(state_root().parent / name / 'engine/python.exe')
    return list(dict.fromkeys(p for p in values if p.is_file()))


@contextmanager
def install_lock(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    stream = path.open('a+b')
    stream.seek(0); stream.write(b'0'); stream.flush(); stream.seek(0)
    locked = False
    try:
        if sys.platform == 'win32':
            import msvcrt
            try: msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError as exc:
                raise RuntimeError('다른 Satellite Studio에서 엔진을 설치 중입니다. 완료 후 다시 시도하세요.') from exc
            locked = True
        yield
    finally:
        if locked:
            stream.seek(0); msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
        stream.close()


def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''): h.update(block)
    return h.hexdigest()


def download(installer, log):
    caches = [installer, *(state_root().parent / name / 'MiniforgeSetup.exe'
                          for name in ('SatelliteStudio', 'SatelliteStudioPrototype', 'SatelliteStudioNext'))]
    for cache in caches:
        if cache.is_file() and digest(cache) == SHA256:
            log.write(f'Verified cached Miniforge installer: {cache}\n'); log.flush(); return cache
    partial = installer.with_suffix('.part')
    for attempt in range(1, 4):
        try:
            log.write(f'Download attempt {attempt}: {URL}\n'); log.flush()
            with urllib.request.urlopen(URL, timeout=60) as response, partial.open('wb') as stream:
                while block := response.read(1024 * 1024): stream.write(block)
            if digest(partial) != SHA256: raise RuntimeError('Miniforge 다운로드 파일 검증 실패 (SHA256).')
            partial.replace(installer)
            return installer
        except Exception:
            traceback.print_exc(file=log); log.flush()
            if attempt == 3: raise
            time.sleep(2 * attempt)


VALIDATE = '''import sys, json, numpy, mintpy, scipy, h5py, rasterio, tkinter, cvxopt, pysolid, pygrib
from osgeo import gdal, osr
assert sys.version_info[:2] == (3,11), 'Python 3.11 engine required'
assert mintpy.__version__ == '1.6.4', 'MintPy 1.6.4 required'
assert int(numpy.__version__.split('.')[0]) < 2, 'NumPy < 2 required'
assert gdal.FindFile('gdal', 'gdalvrt.xsd'), 'GDAL data directory missing'
s = osr.SpatialReference(); assert s.ImportFromEPSG(4326) == 0, 'PROJ database unavailable'
print(json.dumps({'python':sys.version.split()[0], 'mintpy':mintpy.__version__, 'gdal':gdal.VersionInfo(), 'numpy':numpy.__version__}))
'''


def run(args, log, timeout=3600):
    from satellite_studio_v4.core.engine import external_dll_search
    args = list(map(str, args))
    command = args
    if args[-1].startswith('/D='):
        command = subprocess.list2cmdline(args[:-1]) + ' ' + args[-1]
    log.write('\n' + (command if isinstance(command, str) else subprocess.list2cmdline(command)) + '\n'); log.flush()
    with external_dll_search():
        result = subprocess.run(command, env=engine_env(Path(args[0])), stdout=log,
            stderr=subprocess.STDOUT, timeout=timeout,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    if result.returncode:
        raise RuntimeError(f'명령 실행 실패 (code {result.returncode}): {Path(args[0]).name}')


def validate(python, log):
    run([python, '-B', '-c', VALIDATE], log, timeout=180)
    run([python, '-B', '-m', 'pip', 'check'], log, timeout=180)


def install(root=None):
    """Create an isolated V3 engine; never repair an unrelated analysis environment."""
    log_file = log_path(); log_file.parent.mkdir(parents=True, exist_ok=True)
    with install_lock(log_file.with_suffix('.lock')), log_file.open('a', encoding='utf-8', buffering=1) as log:
        log.write('\n=== V3 engine install ' + time.strftime('%Y-%m-%d %H:%M:%S') + ' ===\n')
        try:
            root = Path(root) if root is not None else choose_install_root()
            if not safe_path(root): raise RuntimeError('엔진 설치 위치는 공백 없는 영문 경로여야 합니다.')
            root.mkdir(parents=True, exist_ok=True); log.write(f'Engine store: {root}\n')
            prefix = root / 'engine'
            try:
                saved = Path(json.loads((state_root() / 'engine-location.json').read_text(encoding='utf-8'))['python'])
                if saved.name.lower() == 'python.exe' and saved.parent.parent.resolve() == root.resolve():
                    prefix = saved.parent
            except (OSError, ValueError, KeyError, TypeError): pass
            if (prefix / 'python.exe').is_file():
                try:
                    validate(prefix / 'python.exe', log)
                    remember(prefix / 'python.exe'); return prefix / 'python.exe'
                except Exception:
                    log.write('Existing V3 engine failed validation; preserving it and creating a recovery engine.\n')
            if prefix.exists():
                prefix = root / ('engine-' + time.strftime('%Y%m%d-%H%M%S') + f'-{os.getpid()}')
            conda = None
            base_paths = [root / 'miniforge', *(state_root().parent / n / 'miniforge'
                          for n in ('SatelliteStudio', 'SatelliteStudioPrototype', 'SatelliteStudioNext'))]
            for base in base_paths:
                candidate = base / 'Scripts/conda.exe'
                if candidate.is_file():
                    try:
                        run([candidate, '--version'], log, timeout=60); conda = candidate; break
                    except Exception: log.write(f'Conda unusable; preserving {base} and trying another installation.\n')
            if conda is None:
                installer = download(root / 'MiniforgeSetup.exe', log)
                base = root / 'miniforge'
                if base.exists(): base = root / ('miniforge-' + time.strftime('%Y%m%d-%H%M%S') + f'-{os.getpid()}')
                run([installer, '/S', '/InstallationType=JustMe', '/RegisterPython=0', '/AddToPath=0', f'/D={base}'], log)
                conda = base / 'Scripts/conda.exe'
                run([conda, '--version'], log, timeout=60)
            run([conda, 'create', '-y', '-p', prefix, '--override-channels', '-c', 'conda-forge',
                 '--strict-channel-priority', *PACKAGES], log)
            python = prefix / 'python.exe'
            run([python, '-m', 'pip', 'install', '--retries', '3', '--timeout', '60', 'mintpy==1.6.4', 'numpy<2'], log)
            validate(python, log)
            remember(python); log.write('Installation and validation complete.\n')
            return python
        except Exception as exc:
            traceback.print_exc(file=log); log.flush()
            raise RuntimeError(f'엔진 설치 또는 검증에 실패했습니다: {exc}\n다시 설치하면 불완전한 환경은 보존하고 새 환경을 만듭니다.\n설치 로그: {log_file}') from exc


def remember(python):
    destination = state_root() / 'engine-location.json'
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_suffix(f'.{os.getpid()}.tmp')
    temporary.write_text(json.dumps({'python': str(python), 'version': '3.0.1'}, ensure_ascii=False), encoding='utf-8')
    temporary.replace(destination)


def install_from_ui(self):
    from satellite_studio_v4.platform.insar_adapter import InSARWorkspace, background
    if self.job.active or self.preparing or self.catalog_loading or self.checking: return
    if InSARWorkspace._engine_install_owner is not None:
        self.error('다른 프로젝트에서 엔진을 설치 중입니다. 완료 후 다시 시도하세요.'); return
    InSARWorkspace._engine_install_owner = self; self.preparing = True; self.refresh_buttons()
    self.progress.setRange(0, 0); self.progress.setFormat('MintPy 엔진 설치 및 검증 중')
    self.append_log(f'엔진 설치 로그: {log_path()}\n')
    def finish():
        InSARWorkspace._engine_install_owner = None; self.preparing = False
        self.progress.setRange(0, 1); self.refresh_buttons()
    def done(python):
        finish(); self.progress.setValue(1); self.progress.setFormat('엔진 설치 및 검증 완료')
        self.python_path.setText(str(python)); self.connect_engine()
    def failed(message):
        finish(); self.progress.setValue(0); self.progress.setFormat('엔진 설치 실패 — 로그 확인 후 재시도')
        self.error(message)
    try: background(install, done, failed)
    except Exception as exc: failed(str(exc))


def decorate_help(workspace):
    field = getattr(workspace, 'engine_path', None)
    if field is not None and not field.text():
        available = candidates()
        if available: field.setText(str(available[0]))
    details = getattr(workspace, 'details', None)
    if details is not None:
        text = details.toPlainText()
        text = text.replace('LocalAppData/SatelliteStudioPrototype', 'LocalAppData/SatelliteStudioV3/EngineStore')
        details.setPlainText(text)


def apply():
    """Patch all engine aliases before any workspace/background task is created."""
    global _original_env, _original_candidates, _applied
    if _applied: return
    from satellite_studio_v4.core import engine
    from satellite_studio_v4.core.main_window import MainWindow
    from satellite_studio_v4.platform.insar_adapter import InSARWorkspace
    from satellite_studio_v4.platform import engine_setup
    _original_env = engine.engine_env; _original_candidates = engine.candidates
    for name, module in list(sys.modules.items()):
        if module is None or not name.startswith(('satellite_studio_v4.core', 'satellite_studio_v4.platform', 'satellite_studio_v4.input')): continue
        if getattr(module, 'engine_env', None) is _original_env: module.engine_env = engine_env
        if getattr(module, 'candidates', None) is _original_candidates: module.candidates = candidates
    engine_setup.install = install
    MainWindow.install_engine = install_from_ui; InSARWorkspace.install_engine = install_from_ui
    def auto_connect(self):
        if not self.python_path.text():
            available = candidates()
            if available: self.python_path.setText(str(available[0]))
        MainWindow.auto_connect(self)
    InSARWorkspace.auto_connect = auto_connect
    original_page = MainWindow.settings_page
    def settings_page(self):
        from PySide6.QtWidgets import QPlainTextEdit
        page = original_page(self)
        for text in page.findChildren(QPlainTextEdit):
            value = text.toPlainText()
            value = value.replace('LocalAppData/SatelliteStudioPrototype', 'LocalAppData/SatelliteStudioV3/EngineStore')
            text.setPlainText(value + '\n\nV3 엔진 설치: 별도 V3 환경을 설치하고 GDAL·PROJ 경로와 필수 패키지를 검증합니다. '
                              '기존에 선택한 엔진도 연결할 때 해당 환경의 경로를 적용합니다. '
                              '한글·공백 경로는 영문 짧은 경로 또는 사용자별 ProgramData 경로를 사용합니다. '
                              '설치 로그: ' + str(log_path()))
        return page
    MainWindow.settings_page = settings_page
    _applied = True
