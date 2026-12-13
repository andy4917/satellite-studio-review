"""Installation regressions without touching any real Python/Conda environment."""
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest

from satellite_studio_v4.app import engine_install as engine


def test_download_adds_public_roots_without_disabling_tls(tmp_path, monkeypatch):
    import ssl
    payload = b'verified installer'
    monkeypatch.setattr(engine, 'state_root', lambda: tmp_path / 'state')
    monkeypatch.setattr(engine, 'SHA256', engine.hashlib.sha256(payload).hexdigest())
    context = ssl.create_default_context()
    monkeypatch.setattr(engine.ssl, 'create_default_context', lambda: context)

    def open_download(url, timeout, context):
        assert context is tls
        assert context.verify_mode == ssl.CERT_REQUIRED
        assert context.check_hostname
        assert context.cert_store_stats()['x509_ca'] > 0
        return io.BytesIO(payload)

    tls = context
    monkeypatch.setattr(engine.urllib.request, 'urlopen', open_download)
    installer = tmp_path / 'setup.exe'
    assert engine.download(installer, io.StringIO()) == installer
    assert installer.read_bytes() == payload


@pytest.fixture
def isolated_store(tmp_path, monkeypatch):
    monkeypatch.setattr(engine, 'state_root', lambda: tmp_path / 'SatelliteStudioV11')
    return tmp_path / 'SatelliteStudioV11' / 'EngineStore'


def test_v8_has_its_own_state_namespace(tmp_path, monkeypatch):
    monkeypatch.setenv('LOCALAPPDATA', str(tmp_path))
    assert engine.state_root() == tmp_path / 'SatelliteStudioV11'
    assert engine.ENGINE_RECIPE_VERSION == '7.2.0'


def test_v8_discovers_v7_engine_without_changing_legacy_files(tmp_path, monkeypatch):
    monkeypatch.setenv('LOCALAPPDATA', str(tmp_path))
    monkeypatch.setattr(engine, '_original_candidates', None)
    legacy = tmp_path / 'SatelliteStudioV7'
    legacy_python = legacy / 'EngineStore' / 'engine' / 'python.exe'
    legacy_python.parent.mkdir(parents=True)
    legacy_python.write_bytes(b'existing engine placeholder')
    location = legacy / 'engine-location.json'
    location.write_text(json.dumps({'python': str(legacy_python)}), encoding='utf-8')
    before = {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in (legacy_python, location)}

    assert engine.candidates() == [legacy_python]
    assert not (tmp_path / 'SatelliteStudioV11').exists()
    assert {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in before} == before


def test_installation_env_excludes_old_targets_and_keeps_network(tmp_path, monkeypatch):
    old = tmp_path / 'old-engine'
    contaminated = {
        'PATH': str(old / 'Library/bin'), 'CONDA_PREFIX': str(old),
        'CONDA_PKGS_DIRS': str(old / 'pkgs'), 'CONDA_ENVS_PATH': str(old / 'envs'),
        'CONDA_SOLVER': 'unavailable-solver', 'CONDA_SUBDIR': 'linux-64',
        'CONDARC': str(old / '.condarc'), 'MAMBA_ROOT_PREFIX': str(old),
        'PYTHONPATH': str(old / 'site-packages'), 'PYTHONHOME': str(old),
        'VIRTUAL_ENV': str(old), 'PIP_TARGET': str(old / 'site-packages'),
        'PIP_PREFIX': str(old), 'PIP_USER': 'true', 'PIP_REQUIRE_VIRTUALENV': 'true',
        'PIP_CONFIG_FILE': str(old / 'pip.ini'),
        'HTTPS_PROXY': 'http://proxy.example:8080',
        'REQUESTS_CA_BUNDLE': str(tmp_path / 'company-ca.pem'),
        'PIP_CERT': str(tmp_path / 'company-ca.pem'),
        'CONDA_SSL_VERIFY': str(tmp_path / 'company-ca.pem'),
    }
    for key, value in contaminated.items():
        monkeypatch.setenv(key, value)
    store = tmp_path / 'V7'
    env = engine.installation_env(store / 'engine/python.exe', store)
    for key in ('CONDA_PREFIX', 'CONDA_SOLVER', 'CONDA_SUBDIR', 'MAMBA_ROOT_PREFIX',
                'PYTHONPATH', 'PYTHONHOME', 'VIRTUAL_ENV', 'PIP_TARGET',
                'PIP_PREFIX', 'PIP_USER', 'PIP_REQUIRE_VIRTUALENV'):
        assert key not in env
    assert str(old) not in env['PATH']
    assert env['PIP_CONFIG_FILE'] == os.devnull
    assert env['CONDA_PKGS_DIRS'] == str(store / 'pkgs')
    assert env['CONDA_ENVS_PATH'] == str(store / 'envs')
    for key in ('HTTPS_PROXY', 'REQUESTS_CA_BUNDLE', 'PIP_CERT', 'CONDA_SSL_VERIFY'):
        assert env[key] == contaminated[key]


def test_conda_execution_uses_private_python_and_only_private_config(tmp_path, monkeypatch):
    calls = []

    def capture(command, **kwargs):
        calls.append((command, kwargs))
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(engine, 'run_logged_command', capture)
    conda = tmp_path / 'miniforge/Scripts/conda.exe'
    engine.run([conda, 'create', '-p', tmp_path / 'engine'], io.StringIO(), install_root=tmp_path)
    command, options = calls[0]
    assert command[:4] == [str(tmp_path / 'miniforge/python.exe'), '-I', '-B', '-c']
    assert command[4] == engine.CONDA_ENTRY
    assert "constants.SEARCH_PATH = (os.environ['CONDARC'],)" in command[4]
    assert options['env']['CONDARC'] == str(tmp_path / 'condarc.yaml')


def test_runtime_removes_old_python_paths_and_preserves_other_utilities(tmp_path, monkeypatch):
    selected = tmp_path / 'V7/engine'
    old = tmp_path / 'V5/engine'
    old.mkdir(parents=True)
    (old / 'python.exe').touch()
    utils = tmp_path / 'useful-tools/bin'
    active = tmp_path / 'activated-anaconda'
    monkeypatch.setenv('PATH', os.pathsep.join(map(str, [
        old, old / 'Scripts', old / 'Library/bin', utils, active / 'Library/bin',
    ])))
    monkeypatch.setenv('CONDA_PREFIX', str(active))
    monkeypatch.setenv('CONDA_DLL_SEARCH_MODIFICATION_ENABLE', '1')
    env = engine.engine_env(selected / 'python.exe')
    paths = env['PATH'].split(os.pathsep)
    assert paths[:3] == [str(selected), str(selected / 'Library/bin'), str(selected / 'Scripts')]
    assert str(utils) in paths
    assert not any(path.startswith(str(old)) or path.startswith(str(active)) for path in paths)
    assert 'CONDA_PREFIX' not in env
    assert 'CONDA_DLL_SEARCH_MODIFICATION_ENABLE' not in env


def test_first_install_ignores_other_versions_conda(isolated_store, monkeypatch):
    legacy = engine.state_root().parent / 'SatelliteStudio/miniforge/Scripts/conda.exe'
    legacy.parent.mkdir(parents=True)
    legacy.touch()
    commands = []
    validations = []

    def fake_run(args, log, timeout=3600, install_root=None):
        commands.append([str(value) for value in args])
        assert install_root == isolated_store

    monkeypatch.setattr(engine, 'run', fake_run)
    monkeypatch.setattr(engine, 'download', lambda installer, log: installer)
    monkeypatch.setattr(engine, 'validate', lambda python, log: validations.append(python))
    python = engine.install(isolated_store)
    assert python == isolated_store / 'engine/python.exe'
    assert not any(command[0] == str(legacy) for command in commands)
    bootstrap = next(command for command in commands if command[0].endswith('MiniforgeSetup.exe'))
    assert '/NoRegistry=1' in bootstrap
    assert '/NoShortcuts=1' in bootstrap
    create = next(command for command in commands if 'create' in command)
    assert create[create.index('-p') + 1] == str(isolated_store / 'engine')
    assert '--no-default-packages' in create
    assert '--file' in create
    assert create[create.index('--file') + 1].endswith('conda-win-64.lock')
    assert '--override-channels' not in create
    assert 'python=3.11' not in create
    pip = next(command for command in commands if 'pip' in command and 'install' in command)
    assert pip[1:5] == ['-I', '-B', '-m', 'pip']
    assert all(option in pip for option in ('--no-deps', '--require-hashes', '--only-binary=:all:', '--no-index'))
    assert pip[-2] == '-r' and pip[-1].endswith('pip-win-64.lock')
    assert validations == [python]
    record = json.loads((engine.state_root() / 'engine-location.json').read_text())
    assert record == {'python': str(python), 'version': '11.0.0'}


def test_retry_reuses_recovered_private_miniforge(isolated_store, monkeypatch):
    broken = isolated_store / 'miniforge/Scripts/conda.exe'
    recovered = isolated_store / 'miniforge-20261112-recovered/Scripts/conda.exe'
    for conda in (broken, recovered):
        conda.parent.mkdir(parents=True, exist_ok=True)
        conda.touch()
    incomplete = isolated_store / 'engine'
    incomplete.mkdir()
    (incomplete / 'keep.txt').write_text('original incomplete environment')
    commands = []

    def fake_run(args, log, timeout=3600, install_root=None):
        commands.append(args)
        if Path(args[0]) == broken:
            raise RuntimeError('broken private base')

    monkeypatch.setattr(engine, 'run', fake_run)
    monkeypatch.setattr(engine, 'validate', lambda python, log: None)
    monkeypatch.setattr(engine, 'download', lambda *args: pytest.fail('Healthy recovered base must be reused'))
    python = engine.install(isolated_store)
    create = next(args for args in commands if 'create' in args)
    assert create[0] == recovered
    assert python.parent != incomplete
    assert (incomplete / 'keep.txt').read_text() == 'original incomplete environment'


def test_failed_install_keeps_previous_selection(isolated_store, monkeypatch):
    old_python = isolated_store.parent.parent / 'V6/engine/python.exe'
    engine.remember(old_python)
    monkeypatch.setattr(engine, 'download', lambda installer, log: installer)

    def fail(*args, **kwargs):
        raise RuntimeError('network unavailable')

    monkeypatch.setattr(engine, 'run', fail)
    with pytest.raises(RuntimeError, match='network unavailable'):
        engine.install(isolated_store)
    record = json.loads((engine.state_root() / 'engine-location.json').read_text())
    assert record['python'] == str(old_python)


def test_concurrent_connections_write_independent_atomic_records(isolated_store, monkeypatch):
    barrier = threading.Barrier(8)
    replace_lock = threading.Lock()
    original_replace = Path.replace

    def overlapping_replacements(path, destination):
        barrier.wait(timeout=10)
        with replace_lock:
            return original_replace(path, destination)

    monkeypatch.setattr(Path, 'replace', overlapping_replacements)
    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(engine.remember, [isolated_store / f'engine-{i}/python.exe' for i in range(8)]))
    record = json.loads((engine.state_root() / 'engine-location.json').read_text())
    assert record['version'] == '11.0.0'
    assert not list(engine.state_root().glob('engine-location-*.tmp'))


@pytest.mark.skipif(sys.platform != 'win32', reason='Windows byte-range install lock')
def test_install_lock_rejects_concurrent_install_and_releases(tmp_path):
    lock = tmp_path / 'engine-install.lock'
    with engine.install_lock(lock):
        with pytest.raises(RuntimeError):
            with engine.install_lock(lock):
                pytest.fail('A second installer acquired the lock')
    with engine.install_lock(lock):
        pass


def test_progress_records_current_stage_duration_and_completion(isolated_store):
    engine.log_path().parent.mkdir(parents=True)
    log = io.StringIO()
    progress = engine.InstallProgress(log)
    progress.stage('packages')
    record = json.loads(engine.progress_path().read_text())
    assert record['stage'] == 'packages'
    assert record['status'] == 'running'
    assert record['pid'] == os.getpid()
    progress.stage('validate')
    progress.finish('complete')
    record = json.loads(engine.progress_path().read_text())
    assert record['status'] == 'complete'
    assert record['finished'] >= record['started']
    assert 'Stage duration: packages' in log.getvalue()
    assert 'total duration' in log.getvalue()


def test_command_logs_timeout_and_elapsed_time(tmp_path, monkeypatch):
    def timeout(command, **kwargs):
        raise subprocess.TimeoutExpired(command, kwargs['timeout'])

    monkeypatch.setattr(engine, 'run_logged_command', timeout)
    log = io.StringIO()
    with pytest.raises(subprocess.TimeoutExpired):
        engine.run([tmp_path / 'python.exe', '--version'], log, timeout=5)
    assert 'Command exception after' in log.getvalue()
    assert 'TimeoutExpired' in log.getvalue()


def test_failure_message_contains_stage_log_and_bounded_evidence(isolated_store):
    engine.log_path().parent.mkdir(parents=True)
    with engine.log_path().open('w', encoding='utf-8') as log:
        progress = engine.InstallProgress(log)
        progress.stage('download')
        log.write('old progress\n' * 10000)
        log.write('ConnectionError: proxy connection timed out\n')
        progress.finish('failed')
    message = engine.installation_failure(RuntimeError('download failed'), progress, engine.log_path())
    assert 'Miniforge' in message
    assert str(engine.log_path()) in message
    assert 'proxy connection timed out' in message
    assert len(message) < 6000
