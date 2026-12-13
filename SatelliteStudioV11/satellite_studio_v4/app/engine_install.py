"""V11 private engine installation and read-only validation of selected engines.

V3's checksum, atomic state update, install lock and non-destructive recovery
are retained. All V11 state is separate; existing engines are never repaired
in place. Both installation and engine connection require GDAL/PROJ checks.
"""
from __future__ import annotations
import ctypes
import hashlib
import json
import os
from pathlib import Path
import subprocess
import ssl
import sys
import tempfile
import time
import traceback
import urllib.request
import certifi
from contextlib import contextmanager
from .engine_lock import verified_locks
from . import __version__
from .engine_process import run_logged_command

URL = 'https://github.com/conda-forge/miniforge/releases/download/26.5.3-0/Miniforge3-26.5.3-0-Windows-x86_64.exe'
SHA256 = 'ac05d86a4dbf3094fe112e14d1547a07cb10c6ae04bca274f88f1c09a5549876'
# V11 keeps the previously verified recipe; this is not the application version.
ENGINE_RECIPE_VERSION = '7.2.0'
_original_env = None
_original_candidates = None
_original_catalog = None
_applied = False

# Retain explicit corporate network settings while excluding package destination,
# solver, activation and user-config overrides from unrelated installations.
NETWORK_SETTINGS = frozenset({
    'PIP_PROXY', 'PIP_CERT', 'PIP_CLIENT_CERT', 'PIP_INDEX_URL',
    'PIP_EXTRA_INDEX_URL', 'PIP_TRUSTED_HOST', 'CONDA_SSL_VERIFY',
    'CONDA_CLIENT_SSL_CERT', 'CONDA_CLIENT_SSL_CERT_KEY', 'CONDA_PROXY_SERVERS',
})
CONDA_ENTRY = '''import os, sys
import conda.base.constants as constants
# Miniforge is pinned above. Set its search path before importing Context so
# both parser initializations use only this installation's configuration.
constants.SEARCH_PATH = (os.environ['CONDARC'],)
from conda.cli.main import main
raise SystemExit(main(*sys.argv[1:]))
'''


def state_root():
    return Path(os.environ.get('LOCALAPPDATA', str(Path.home() / 'AppData/Local'))) / 'SatelliteStudioV11'


def log_path():
    return state_root() / 'logs' / 'engine-install.log'


STAGES = {
    'paths': ('설치 경로 확인', 'V11 전용 저장 위치와 쓰기 권한을 확인합니다.'),
    'existing': ('기존 V11 엔진 검증', '패키지와 좌표변환·래스터 입출력을 확인합니다.'),
    'base': ('전용 Python 설치 관리자 확인', 'V11 전용 Miniforge의 실행 상태를 확인합니다.'),
    'download': ('Miniforge 다운로드', '설치 파일을 다운로드하고 SHA256을 확인합니다.'),
    'bootstrap': ('Miniforge 설치', '전용 Python 설치 관리자의 파일을 압축 해제합니다.'),
    'packages': ('고정된 과학계산 패키지 설치', '검증된 145개 패키지를 다운로드하고 설치합니다. 호환 조합을 다시 계산하지 않습니다.'),
    'mintpy': ('고정된 MintPy 패키지 설치', '검증된 67개 Python 패키지를 설치하고 파일 해시를 확인합니다. 버전 검색과 소스 빌드를 하지 않습니다.'),
    'validate': ('설치 결과 검증', '패키지·GDAL/PROJ·좌표변환·GeoTIFF·의존성을 검사합니다.'),
    'save': ('엔진 연결 정보 저장', '검증된 V11 엔진의 경로를 저장합니다.'),
}


def progress_path():
    return log_path().with_name('engine-install-progress.json')


def activity_path():
    return log_path().with_name('engine-install-activity.json')


def activity_hint(started, now=None):
    """Describe observations without interpreting quiet output as a hang."""
    now = time.time() if now is None else now
    try:
        record = json.loads(activity_path().read_text(encoding='utf-8'))
        if record.get('parent_pid') != os.getpid() or record.get('started', 0) < started:
            return ''
        if record.get('state') not in ('running', 'quiet'):
            return ''
        if now - record['updated'] > 15:
            return '설치 활동 정보 갱신을 기다리고 있습니다. 현재 진행 여부를 확인할 수 없습니다.'
        seconds = int(record.get('seconds_since_output', 0))
        if seconds < 60:
            return ''
        cpu = record.get('cpu_delta_seconds')
        if isinstance(cpu, (int, float)) and cpu > 0.02:
            return f'설치 프로세스 CPU 활동 확인 · {seconds}초 동안 새 로그 출력 없음'
        return f'설치 프로세스 실행 중 · {seconds}초 동안 새 로그 출력 없음 (정지로 단정하지 않습니다)'
    except (OSError, ValueError, KeyError, TypeError, OverflowError):
        return ''


def elapsed_text(seconds):
    minutes, seconds = divmod(max(0, int(seconds)), 60)
    return f'{minutes}분 {seconds:02d}초'


class InstallProgress:
    """Worker-owned progress file, polled by the GUI without cross-thread UI calls."""

    def __init__(self, log):
        self.log = log
        self.record = dict(pid=os.getpid(), started=time.time(), stage_started=time.time(),
                           stage='', status='running')

    def stage(self, name):
        now = time.time()
        if self.record['stage']:
            self.log.write(f"Stage duration: {self.record['stage']} {now - self.record['stage_started']:.1f}s\n")
        self.record.update(stage=name, stage_started=now)
        self.log.write(f'\nStage: {name} — {STAGES[name][0]}\n{STAGES[name][1]}\n')
        self.save()

    def finish(self, status):
        self.record.update(status=status, finished=time.time())
        self.log.write(f"Stage duration: {self.record['stage']} {self.record['finished'] - self.record['stage_started']:.1f}s\n")
        self.log.write(f"Installation {status}; total duration {self.record['finished'] - self.record['started']:.1f}s\n")
        self.save()

    def save(self):
        self.log.flush()
        destination = progress_path()
        temporary = destination.with_suffix(f'.{os.getpid()}.tmp')
        try:
            temporary.write_text(json.dumps(self.record), encoding='utf-8')
            temporary.replace(destination)
        except OSError as exc:
            self.log.write(f'Progress display update unavailable: {exc}\n')
            self.log.flush()


def installation_failure(exc, progress, log_file):
    from satellite_studio_v4.core.failures import format_failure
    # Read only a bounded suffix, even after many retained installation attempts.
    try:
        with log_file.open('rb') as stream:
            stream.seek(0, os.SEEK_END)
            stream.seek(max(0, stream.tell() - 8192))
            tail = stream.read().decode('utf-8', errors='replace')
    except OSError as read_error:
        tail = f'로그를 읽지 못했습니다. {read_error}'
    tail = '\n'.join(tail.splitlines()[-24:])[-3000:]
    stage = STAGES[progress.record['stage']][0]
    duration = elapsed_text(time.time() - progress.record['started'])
    message = (f'{exc}\n경과 시간 {duration}\n설치 로그 {log_file}\n'
               f'최근 설치 로그\n{tail}')
    return format_failure(message, stage='엔진 설치 · ' + stage)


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
    fallback = Path(os.environ.get('PROGRAMDATA', r'C:\ProgramData')) / 'SatelliteStudioV11' / user_id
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
                stream.write(b'V11 engine directory check')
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
    previous_roots = [Path(value).resolve() for key, value in env.items()
                      if key.upper() in ('CONDA_PREFIX', 'VIRTUAL_ENV', 'PYTHONHOME') and value]
    for key in list(env):
        upper = key.upper()
        if ((upper.startswith(('CONDA_', '_CONDA_', 'MAMBA_', 'PYTHON'))
             or upper in ('CONDARC', 'VIRTUAL_ENV', 'VIRTUAL_ENV_PROMPT', '_CE_CONDA', '_CE_M'))
                and upper not in NETWORK_SETTINGS):
            env.pop(key, None)
    for key in ('PYTHONHOME', 'PYTHONPATH', 'QT_PLUGIN_PATH', 'QT_QPA_PLATFORM_PLUGIN_PATH',
                'GDAL_DATA', 'GDAL_DRIVER_PATH', 'PROJ_DATA', 'PROJ_LIB'):
        env.pop(key, None)
    inherited = env.get('PATH', '').split(os.pathsep)
    bundle = Path(sys._MEIPASS).resolve() if hasattr(sys, '_MEIPASS') else None
    inherited = [entry for entry in inherited
                 if entry and not conflicting_python_path(entry, root, previous_roots, bundle)]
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
    env.update(PYTHONUTF8='1', PYTHONIOENCODING='utf-8', PYTHONUNBUFFERED='1',
               PYTHONNOUSERSITE='1', PYTHONDONTWRITEBYTECODE='1')
    return env


def conflicting_python_path(entry, selected_root, previous_roots, bundle):
    path = Path(entry.strip('"')).resolve()
    selected_root = selected_root.resolve()
    if path.is_relative_to(selected_root):
        return False
    if bundle is not None and path.is_relative_to(bundle):
        return True
    if any(path.is_relative_to(previous) for previous in previous_roots):
        return True
    # Recognize other Python/Conda installations without dropping unrelated
    # command-line utilities that optional MintPy tools may legitimately use.
    candidates = [path]
    if path.name.lower() in ('scripts', 'condabin'):
        candidates.append(path.parent)
    if path.name.lower() == 'bin' and path.parent.name.lower() == 'library':
        candidates.append(path.parent.parent)
    return any((candidate / 'python.exe').is_file() or (candidate / 'conda-meta').is_dir()
               for candidate in candidates)


def installation_env(executable, root):
    """Keep every package destination and configuration inside this engine store."""
    root = Path(root)
    env = engine_env(Path(executable))
    for key in list(env):
        upper = key.upper()
        if ((upper.startswith(('CONDA_', '_CONDA_', 'MAMBA_', 'PIP_', 'PYTHON'))
             or upper in ('CONDARC', 'VIRTUAL_ENV', 'VIRTUAL_ENV_PROMPT', '_CE_CONDA', '_CE_M'))
                and upper not in NETWORK_SETTINGS):
            env.pop(key, None)
    prefix = Path(executable).parent
    if prefix.name.lower() == 'scripts':
        prefix = prefix.parent
    windows = Path(env.get('SystemRoot', r'C:\Windows'))
    env['PATH'] = os.pathsep.join(str(path) for path in (
        prefix, prefix / 'Library/bin', prefix / 'Scripts',
        windows / 'System32', windows, windows / 'System32/Wbem',
        windows / 'System32/WindowsPowerShell/v1.0',
    ))
    env.update(
        PYTHONUTF8='1', PYTHONIOENCODING='utf-8', PYTHONUNBUFFERED='1',
        PYTHONNOUSERSITE='1', PYTHONDONTWRITEBYTECODE='1',
        PIP_CONFIG_FILE=os.devnull, PIP_CACHE_DIR=str(root / 'pip-cache'),
        CONDARC=str(root / 'condarc.yaml'), CONDA_PKGS_DIRS=str(root / 'pkgs'),
        CONDA_ENVS_PATH=str(root / 'envs'), CONDA_REGISTER_ENVS='false',
        CONDA_AUTO_UPDATE_CONDA='false', CONDA_NOTIFY_OUTDATED_CONDA='false',
        CONDA_ALWAYS_YES='true',
    )
    return env


def prepare_installation_config(root):
    root = Path(root)
    # JSON is valid YAML. This file is exclusively owned by the V11 installer.
    config = dict(channels=['https://conda.anaconda.org/conda-forge'],
                  channel_priority='strict', pkgs_dirs=[str(root / 'pkgs')],
                  envs_dirs=[str(root / 'envs')], create_default_packages=[],
                  auto_update_conda=False, register_envs=False)
    (root / 'condarc.yaml').write_text(json.dumps(config, indent=2), encoding='utf-8')


def candidates():
    values = []
    try:
        location = json.loads((state_root() / 'engine-location.json').read_text(encoding='utf-8'))
        values.append(Path(location['python']))
    except (OSError, ValueError, KeyError, TypeError): pass
    values.extend((state_root() / 'EngineStore').glob('engine*/python.exe'))
    for name in ('SatelliteStudioV7', 'SatelliteStudioV6', 'SatelliteStudioV5', 'SatelliteStudioV4', 'SatelliteStudioV3', 'SatelliteStudioPrototype', 'SatelliteStudio', 'SatelliteStudioNext'):
        legacy = state_root().parent / name
        try:
            record = json.loads((legacy / 'engine-location.json').read_text(encoding='utf-8'))
            values.append(Path(record['python']))
        except (OSError, ValueError, KeyError, TypeError): pass
        values.extend((legacy / 'EngineStore').glob('engine*/python.exe'))
        values.append(legacy / 'engine/python.exe')
    if _original_candidates: values.extend(_original_candidates())
    return list(dict.fromkeys(Path(p) for p in values if Path(p).is_file()))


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
    # Fresh Windows installations may not have populated their root store yet.
    # Keep OS/custom trust and add the packaged public roots, with full TLS checks.
    tls = ssl.create_default_context()
    tls.load_verify_locations(cafile=certifi.where())
    for attempt in range(1, 4):
        try:
            log.write(f'Download attempt {attempt}: {URL}\n'); log.flush()
            with urllib.request.urlopen(URL, timeout=60, context=tls) as response, partial.open('wb') as stream:
                while block := response.read(1024 * 1024): stream.write(block)
            if digest(partial) != SHA256: raise RuntimeError('Miniforge 다운로드 파일 검증 실패 (SHA256).')
            partial.replace(installer)
            return installer
        except Exception:
            traceback.print_exc(file=log); log.flush()
            if attempt == 3: raise
            time.sleep(2 * attempt)


VALIDATE = '''import sys, json, os, math, numpy, mintpy, scipy, h5py, rasterio, tkinter, cvxopt, pysolid, pygrib, pyproj
from pathlib import Path
from osgeo import gdal, osr
assert sys.version_info[:2] == (3,11), 'Python 3.11 engine required'
assert mintpy.__version__ == '1.6.4', 'MintPy 1.6.4 required'
assert int(numpy.__version__.split('.')[0]) < 2, 'NumPy < 2 required'
root = Path(sys.prefix).resolve()
gdal_data = Path(os.environ.get('GDAL_DATA', '')).resolve()
proj_data = Path(os.environ.get('PROJ_DATA', '')).resolve()
assert gdal_data.is_relative_to(root), 'GDAL resources must belong to selected engine'
assert proj_data.is_relative_to(root), 'PROJ resources must belong to selected engine'
assert (gdal_data / 'gdalvrt.xsd').is_file(), 'GDAL data directory missing'
assert (proj_data / 'proj.db').is_file(), 'PROJ database missing'
assert gdal.FindFile('gdal', 'gdalvrt.xsd'), 'GDAL cannot resolve its data directory'
gdal.UseExceptions(); osr.UseExceptions()
source = osr.SpatialReference(); assert source.ImportFromEPSG(4326) == 0, 'PROJ EPSG:4326 unavailable'
target = osr.SpatialReference(); assert target.ImportFromEPSG(32652) == 0, 'PROJ EPSG:32652 unavailable'
source.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
target.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
x, y, _ = osr.CoordinateTransformation(source, target).TransformPoint(129, 37)
assert abs(x - 500000) < 0.01 and 4090000 < y < 4100000, 'GDAL/PROJ coordinate transform failed'
px, py = pyproj.Transformer.from_crs(4326, 32652, always_xy=True).transform(129, 37)
assert abs(px - x) < 0.01 and abs(py - y) < 0.01, 'PyProj and GDAL transforms disagree'
assert gdal.GetDriverByName('GTiff') is not None, 'GDAL GeoTIFF driver missing'
ds = gdal.GetDriverByName('MEM').Create('', 2, 2, 1, gdal.GDT_Float32)
sample = numpy.array([[1, 2], [3, 4]], dtype='float32')
ds.GetRasterBand(1).WriteArray(sample)
assert numpy.array_equal(ds.ReadAsArray(), sample), 'GDAL array bridge is broken'
from rasterio.io import MemoryFile
with MemoryFile() as memory:
    with memory.open(driver='GTiff', width=2, height=2, count=1, dtype='float32',
                     crs='EPSG:32652', transform=rasterio.transform.from_origin(500000, 4100000, 20, 20)) as dataset:
        dataset.write(sample, 1)
    with memory.open() as dataset:
        assert numpy.array_equal(dataset.read(1), sample), 'Rasterio GeoTIFF round trip failed'
        assert dataset.crs.to_epsg() == 32652, 'Rasterio CRS resolution failed'
print(json.dumps({'python':sys.version.split()[0], 'mintpy':mintpy.__version__, 'gdal':gdal.VersionInfo(),
                  'numpy':numpy.__version__, 'rasterio':rasterio.__version__, 'pyproj':pyproj.__version__,
                  'gdal_data':str(gdal_data), 'proj_data':str(proj_data),
                  'checks':['osgeo import','engine resources','EPSG transform','GDAL array I/O','Rasterio GeoTIFF I/O']}))
'''


def run(args, log, timeout=3600, install_root=None):
    from satellite_studio_v4.core.engine import external_dll_search
    args = list(map(str, args))
    if install_root is not None and Path(args[0]).name.lower() == 'conda.exe':
        base = Path(args[0]).parent.parent
        args = [str(base / 'python.exe'), '-I', '-B', '-c', CONDA_ENTRY, *args[1:]]
    command = args
    if args[-1].startswith('/D='):
        command = subprocess.list2cmdline(args[:-1]) + ' ' + args[-1]
    log.write('\n' + (command if isinstance(command, str) else subprocess.list2cmdline(command)) + '\n'); log.flush()
    started = time.monotonic()
    try:
        with external_dll_search():
            env = (installation_env(Path(args[0]), install_root)
                   if install_root is not None else engine_env(Path(args[0])))
            # Connection checks have separate logs and must not overwrite the
            # active installer's process heartbeat.
            observed_path = (activity_path() if
                Path(getattr(log, 'name', '')).name == 'engine-install.log' else None)
            result = run_logged_command(command, env=env, log=log, timeout=timeout,
                                        activity_path=observed_path)
    except Exception as exc:
        log.write(f'Command exception after {time.monotonic() - started:.1f}s: {type(exc).__name__}: {exc}\n')
        log.flush()
        raise
    log.write(f'Command completed in {time.monotonic() - started:.1f}s; exit code {result.returncode}\n')
    log.flush()
    if result.returncode:
        raise RuntimeError(f'명령 실행 실패 (code {result.returncode}): {Path(args[0]).name}')


def validate(python, log):
    """Run real native imports, data-file lookups, coordinate and I/O checks."""
    if not Path(python).is_file():
        raise FileNotFoundError('엔진 Python 실행 파일을 찾을 수 없습니다: ' + str(python))
    run([python, '-I', '-B', '-c', VALIDATE], log, timeout=180)
    run([python, '-I', '-B', '-m', 'pip', 'check'], log, timeout=180)


def connect_existing(python):
    """Validate an existing engine without installing or updating packages."""
    python = Path(python)
    destination = log_path().with_name('engine-validation.log')
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open('a', encoding='utf-8', buffering=1) as log:
        log.write('\n=== V11 read-only engine validation ' + time.strftime('%Y-%m-%d %H:%M:%S') + ' ===\n')
        try:
            validate(python, log)
        except Exception as exc:
            traceback.print_exc(file=log)
            raise RuntimeError('선택한 엔진의 GDAL·PROJ 또는 필수 패키지 검증에 실패했습니다. '
                               '기존 엔진은 변경하지 않았습니다. V11 엔진 설치를 실행하거나 다른 엔진을 선택하세요.\n'
                               f'검증 로그: {destination}\n{exc}') from exc
    return python


def catalog(python):
    """A connection is ready only after the same checks used by installation."""
    python = connect_existing(python)
    result = _original_catalog(python)
    remember(python)
    return result


def engine_resources():
    """The native baseline and source launcher store bridge assets differently."""
    if getattr(sys, 'frozen', False):
        root = Path(sys._MEIPASS)
    else:
        root = Path(__file__).resolve().parents[2]
    if not (root / 'engine_bridge/bridge.py').is_file():
        raise FileNotFoundError('엔진 브리지 리소스가 누락되었습니다: ' + str(root / 'engine_bridge/bridge.py'))
    return root


def install(root=None):
    """Create an isolated V11 engine; never repair an unrelated analysis environment."""
    log_file = log_path(); log_file.parent.mkdir(parents=True, exist_ok=True)
    with install_lock(log_file.with_suffix('.lock')), log_file.open('a', encoding='utf-8', buffering=1) as log:
        log.write('\n=== V11 engine install ' + time.strftime('%Y-%m-%d %H:%M:%S') + ' ===\n')
        progress = InstallProgress(log)
        try:
            progress.stage('paths')
            root = Path(root) if root is not None else choose_install_root()
            if not safe_path(root): raise RuntimeError('엔진 설치 위치는 공백 없는 영문 경로여야 합니다.')
            root.mkdir(parents=True, exist_ok=True); log.write(f'Engine store: {root}\n')
            prepare_installation_config(root)
            prefix = root / 'engine'
            try:
                saved = Path(json.loads((state_root() / 'engine-location.json').read_text(encoding='utf-8'))['python'])
                if saved.name.lower() == 'python.exe' and saved.parent.parent.resolve() == root.resolve():
                    prefix = saved.parent
            except (OSError, ValueError, KeyError, TypeError): pass
            if (prefix / 'python.exe').is_file():
                try:
                    progress.stage('existing')
                    validate(prefix / 'python.exe', log)
                    progress.stage('save')
                    remember(prefix / 'python.exe')
                    progress.finish('complete')
                    return prefix / 'python.exe'
                except Exception:
                    log.write('Existing V11 engine failed validation; preserving it and creating a recovery engine.\n')
            if prefix.exists():
                prefix = root / ('engine-' + time.strftime('%Y%m%d-%H%M%S') + f'-{os.getpid()}')
            conda_lock, pip_lock = verified_locks(engine_resources())
            log.write('Verified engine recipe 7.2.0: 145 Conda archives + 67 Python wheels.\n'
                      'Exact package files and SHA256 hashes; no dependency solving or source builds.\n')
            log.flush()
            conda = None
            progress.stage('base')
            base_paths = [root / 'miniforge', *sorted(root.glob('miniforge-*'), reverse=True)]
            for base in base_paths:
                candidate = base / 'Scripts/conda.exe'
                if candidate.is_file():
                    try:
                        run([candidate, '--version'], log, timeout=60, install_root=root)
                        conda = candidate
                        break
                    except Exception: log.write(f'Conda unusable; preserving {base} and trying another installation.\n')
            if conda is None:
                progress.stage('download')
                installer = download(root / 'MiniforgeSetup.exe', log)
                base = root / 'miniforge'
                if base.exists(): base = root / ('miniforge-' + time.strftime('%Y%m%d-%H%M%S') + f'-{os.getpid()}')
                progress.stage('bootstrap')
                run([installer, '/S', '/InstallationType=JustMe', '/RegisterPython=0',
                     '/AddToPath=0', '/NoRegistry=1', '/NoShortcuts=1', f'/D={base}'],
                    log, install_root=root)
                conda = base / 'Scripts/conda.exe'
                run([conda, '--version'], log, timeout=60, install_root=root)
            progress.stage('packages')
            run([conda, 'create', '-y', '-p', prefix, '--file', conda_lock,
                 '--no-default-packages'], log, install_root=root)
            python = prefix / 'python.exe'
            progress.stage('mintpy')
            run([python, '-I', '-B', '-m', 'pip', '--disable-pip-version-check',
                 '--no-input', 'install', '--retries', '3', '--timeout', '60',
                 '--no-deps', '--require-hashes', '--only-binary=:all:',
                 '--no-index', '-r', pip_lock], log, install_root=root)
            progress.stage('validate')
            validate(python, log)
            progress.stage('save')
            remember(python)
            progress.finish('complete')
            return python
        except Exception as exc:
            traceback.print_exc(file=log); log.flush()
            progress.finish('failed')
            raise RuntimeError(installation_failure(exc, progress, log_file)) from exc


def remember(python):
    destination = state_root() / 'engine-location.json'
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=destination.parent,
                                     prefix='engine-location-', suffix='.tmp', delete=False) as stream:
        temporary = Path(stream.name)
        json.dump({'python': str(python), 'version': __version__}, stream, ensure_ascii=False)
    try:
        temporary.replace(destination)
    finally:
        temporary.unlink(missing_ok=True)


def install_from_ui(self):
    from PySide6.QtCore import QTimer
    from .engine_progress import InstallLogTail
    from satellite_studio_v4.platform.insar_adapter import InSARWorkspace, background
    from ..core.main_window import engine_controls_busy
    if engine_controls_busy(self):
        self.refresh_buttons()
        return
    if InSARWorkspace._engine_install_owner is not None:
        self.error('다른 프로젝트에서 엔진을 설치하고 있습니다. 완료 후 다시 시도하세요.')
        return
    InSARWorkspace._engine_install_owner = self
    self.preparing = True
    self.refresh_buttons()
    self.set_log_visible(True)
    # Observe only bytes appended by this attempt. The installer, subprocess
    # arguments, stdout destination and package selection remain unchanged.
    old_tail_timer = getattr(self, '_engine_log_tail_timer', None)
    if old_tail_timer is not None:
        old_tail_timer.stop()
        old_tail_timer.deleteLater()
        self._engine_log_tail_timer = None
    try:
        log_offset = log_path().stat().st_size
    except OSError:
        log_offset = 0
    log_tail = InstallLogTail(log_path(), start_offset=log_offset)
    started = time.time()
    previous_stage = [None]
    last_activity_notice = [0.0]
    self.progress.setRange(0, 0)
    self.progress.setFormat('MintPy 엔진 설치 준비 중')
    self.append_log(f'엔진 설치 로그 {log_path()}\n')
    timer = QTimer(self)
    timer.setInterval(1000)
    self._engine_progress_timer = timer
    display_failed = [False]

    def append_install_output(final=False):
        if display_failed[0]:
            return
        try:
            lines = log_tail.poll(final=final)
            if lines:
                # A single insertion per tick keeps Qt layout work small even
                # when Conda writes many carriage-return progress updates.
                self.append_log('\n'.join(lines) + '\n')
        except Exception:
            # Log presentation must never turn a successful installation into
            # a failure or prevent its owner from being released.
            import logging
            display_failed[0] = True
            logging.exception('Engine installation log display unavailable')

    def update_progress():
        append_install_output()
        try:
            record = json.loads(progress_path().read_text(encoding='utf-8'))
            if record.get('pid') != os.getpid() or record.get('started', 0) < started:
                return
            name = record['stage']
            title, detail = STAGES[name]
            total = elapsed_text(time.time() - record['started'])
            stage_time = elapsed_text(time.time() - record['stage_started'])
            self.progress.setFormat(f'{title} · 전체 {total} · 현재 단계 {stage_time}')
            self.engine_status.setText(f'{title} · 전체 {total} · 현재 단계 {stage_time}')
            self.progress.setToolTip(detail)
            if previous_stage[0] != name:
                previous_stage[0] = name
                self.append_log(f'{title} — {detail}\n')
            hint = activity_hint(started)
            if hint:
                self.progress.setToolTip(detail + '\n' + hint)
                self.engine_status.setText(f'{title} · {hint}')
                now = time.monotonic()
                if now - last_activity_notice[0] >= 30:
                    last_activity_notice[0] = now
                    self.append_log(hint + '\n')
        except (OSError, ValueError, KeyError, TypeError):
            pass

    timer.timeout.connect(update_progress)
    timer.start()

    def finish():
        timer.stop()
        timer.deleteLater()
        self._engine_progress_timer = None
        # Freeze at this attempt's final byte and drain any bounded backlog
        # asynchronously. Never delay the installer callback or follow a
        # later installation's output through this reader.
        append_install_output(final=True)
        if not display_failed[0] and log_tail.pending and not log_tail.error:
            tail_timer = QTimer(self)
            tail_timer.setInterval(100)
            self._engine_log_tail_timer = tail_timer

            def drain_tail():
                append_install_output(final=True)
                if display_failed[0] or not log_tail.pending or log_tail.error:
                    tail_timer.stop()
                    tail_timer.deleteLater()
                    if getattr(self, '_engine_log_tail_timer', None) is tail_timer:
                        self._engine_log_tail_timer = None

            tail_timer.timeout.connect(drain_tail)
            tail_timer.start()
        InSARWorkspace._engine_install_owner = None
        self.preparing = False
        self.progress.setRange(0, 1)
        self.refresh_buttons()

    def done(python):
        finish()
        self.progress.setValue(1)
        self.progress.setFormat('엔진 설치·검증 완료 · ' + elapsed_text(time.time() - started))
        self.python_path.setText(str(python))
        self.connect_engine()

    def failed(message):
        from satellite_studio_v4.core.failures import format_failure
        finish()
        self.progress.setValue(0)
        self.progress.setFormat('엔진 설치 실패 · 설치 로그에서 단계와 원인 확인')
        self.engine_status.setText('엔진 설치 실패 · 설치 로그에서 단계와 원인 확인')
        self.error(format_failure(message, stage='엔진 설치'))

    try:
        background(install, done, failed)
    except Exception as exc:
        failed(str(exc))


def open_install_log():
    from PySide6.QtCore import QUrl
    from PySide6.QtGui import QDesktopServices
    destination = log_path()
    destination.parent.mkdir(parents=True, exist_ok=True)
    if not destination.is_file():
        destination = destination.parent
    QDesktopServices.openUrl(QUrl.fromLocalFile(str(destination)))

def decorate_help(workspace):
    field = getattr(workspace, 'engine_path', None)
    if field is not None and not field.text():
        available = candidates()
        if available: field.setText(str(available[0]))
    details = getattr(workspace, 'details', None)
    if details is not None:
        text = details.toPlainText()
        for previous in ('LocalAppData/SatelliteStudioPrototype', 'LocalAppData/SatelliteStudioV3/EngineStore'):
            text = text.replace(previous, 'LocalAppData/SatelliteStudioV11/EngineStore')
        if 'V11 엔진 검증' not in text:
            text += help_text()
        details.setPlainText(text)


def help_text():
    return ('\n\nV11 엔진 검증\n'
            '설치 및 연결 시 Python 3.11, MintPy 1.6.4, NumPy < 2, GDAL(osgeo), PROJ 데이터베이스, '
            '좌표 변환, GeoTIFF 읽기·쓰기와 pip 의존성을 확인합니다.\n'
            'V11 기본 설치: ' + str(state_root() / 'EngineStore') + '\n'
            '건강한 기존 엔진은 경로를 선택하여 재사용할 수 있습니다. '
            '연결 검사는 패키지를 설치·수정하지 않습니다. 설치 버튼은 별도 V11 환경을 만듭니다.\n'
            'GDAL·PROJ 자료는 선택한 엔진 내부 경로만 사용합니다. '
            '검증 실패 시 불완전한 엔진을 보존하고 새로운 V11 환경으로 복구합니다.\n'
            '설치 로그: ' + str(log_path()) + '\n'
            '검증 로그: ' + str(log_path().with_name('engine-validation.log')))


def apply():
    """Patch all engine aliases before any workspace/background task is created."""
    global _original_env, _original_candidates, _original_catalog, _applied
    if _applied: return
    from satellite_studio_v4.core import engine
    from satellite_studio_v4.core.main_window import MainWindow
    from satellite_studio_v4.platform.insar_adapter import InSARWorkspace
    from satellite_studio_v4.platform import engine_setup
    _original_env = engine.engine_env; _original_candidates = engine.candidates
    _original_catalog = engine.catalog
    original_resource_root = engine.resource_root
    for name, module in list(sys.modules.items()):
        if module is None or not name.startswith(('satellite_studio_v4.core', 'satellite_studio_v4.platform', 'satellite_studio_v4.input', 'satellite_studio_v4.analysis')): continue
        # EngineJob imports this function directly; updating only engine's
        # catalog path leaves the actual QProcess on the legacy source path.
        if getattr(module, 'resource_root', None) is original_resource_root: module.resource_root = engine_resources
        if getattr(module, 'engine_env', None) is _original_env: module.engine_env = engine_env
        if getattr(module, 'candidates', None) is _original_candidates: module.candidates = candidates
        if getattr(module, 'catalog', None) is _original_catalog: module.catalog = catalog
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
        from PySide6.QtWidgets import QPlainTextEdit, QPushButton
        page = original_page(self)
        for text in page.findChildren(QPlainTextEdit):
            value = text.toPlainText()
            for previous in ('LocalAppData/SatelliteStudioPrototype', 'LocalAppData/SatelliteStudioV3/EngineStore'):
                value = value.replace(previous, 'LocalAppData/SatelliteStudioV11/EngineStore')
            text.setPlainText(value + help_text())
        button = QPushButton('설치 로그 열기', page)
        button.setObjectName('engineInstallLogButton')
        button.clicked.connect(open_install_log)
        page.layout().addWidget(button)
        return page
    MainWindow.settings_page = settings_page
    _applied = True
