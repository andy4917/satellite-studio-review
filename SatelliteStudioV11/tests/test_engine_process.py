"""Owned test subprocesses only; no real installer, engine or user data touched."""
import json
import os
from pathlib import Path
import subprocess
import sys
import threading

import pytest

from satellite_studio_v4.app import engine_process as runner

TEST_PYTHON = getattr(sys, '_base_executable', sys.executable)


def require_native_tree_control(tmp_path):
    """Do not launch grandchildren when the host forbids native tree cleanup."""
    if os.name != 'nt':
        return
    process = subprocess.Popen([TEST_PYTHON, '-I', '-c', 'import time; time.sleep(30)'],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW)
    try:
        with (tmp_path / 'cleanup-probe.log').open('w', encoding='utf-8') as log:
            try:
                runner._terminate_owned_tree(process, log, 'owned test capability probe')
            except runner.ProcessTreeCleanupError as exc:
                pytest.skip('Host disallows taskkill tree control; direct handle cleanup succeeded: ' + str(exc))
    finally:
        if process.poll() is None:
            process.kill()
        process.wait(timeout=5)


def execute(tmp_path, code, **options):
    log_path = tmp_path / 'command.log'
    activity = tmp_path / 'activity.json'
    with log_path.open('w', encoding='utf-8', buffering=1) as log:
        result = runner.run_logged_command([TEST_PYTHON, '-I', '-u', '-c', code],
            env=os.environ.copy(), log=log, timeout=options.pop('timeout', 15),
            activity_path=activity, poll_interval=0.05, heartbeat_interval=0.1,
            **options)
    return result, json.loads(activity.read_text()), log_path.read_text()


def test_success_preserves_stdout_percentages_and_records_child_exit(tmp_path):
    result, record, text = execute(tmp_path,
        "print('proj-data-1.25 | 799.8 MB | #### | 42%'); print('complete')")
    assert result.returncode == 0
    assert '42%' in text and 'complete' in text
    assert record['state'] == 'complete'
    assert record['returncode'] == 0
    assert record['child_pid'] != os.getpid()
    assert record['parent_pid'] == os.getpid()
    assert record['elapsed_seconds'] >= 0
    assert record['log_bytes'] == (tmp_path / 'command.log').stat().st_size
    assert not list(tmp_path.glob('activity-*.tmp'))


def test_nonzero_exit_is_returned_and_not_marked_success(tmp_path):
    result, record, text = execute(tmp_path, "import sys; print('ERROR: bad input'); sys.exit(7)")
    assert result.returncode == 7
    assert record['state'] == 'failed'
    assert record['returncode'] == 7
    assert 'ERROR: bad input' in text


def test_quiet_process_keeps_running_and_can_complete(tmp_path, monkeypatch):
    snapshots = []
    original = runner._write_activity

    def observe(path, record):
        snapshots.append(dict(record))
        original(path, record)

    monkeypatch.setattr(runner, '_write_activity', observe)
    result, record, _ = execute(tmp_path, 'import time; time.sleep(0.8); print("finished")', quiet_after=0.2)
    assert result.returncode == 0
    quiet = [value for value in snapshots if value['state'] == 'quiet']
    assert quiet and quiet[0]['seconds_since_output'] >= 0.2
    assert quiet[0]['returncode'] is None
    assert record['state'] == 'complete'
    assert record['cleanup_confirmed'] is None


def test_activity_file_failure_does_not_fail_command_or_repeat_warning(tmp_path, monkeypatch):
    calls = []

    def unavailable(path, record):
        calls.append(record['state'])
        raise OSError('snapshot access denied')

    monkeypatch.setattr(runner, '_write_activity', unavailable)
    log_path = tmp_path / 'command.log'
    with log_path.open('w', encoding='utf-8') as log:
        result = runner.run_logged_command([TEST_PYTHON, '-I', '-c', 'print("good")'],
            env=os.environ.copy(), log=log, timeout=15,
            activity_path=tmp_path / 'blocked.json', poll_interval=0.05,
            heartbeat_interval=0.1)
    assert result.returncode == 0
    text = log_path.read_text()
    assert 'good' in text
    assert text.count('activity display unavailable') == 1
    assert calls == ['starting']


def test_spawn_failure_is_recorded_as_failed(tmp_path):
    activity = tmp_path / 'activity.json'
    with (tmp_path / 'log.txt').open('w') as log, pytest.raises(OSError):
        runner.run_logged_command([str(tmp_path / 'does-not-exist.exe')],
            env=os.environ.copy(), log=log, timeout=10, activity_path=activity)
    record = json.loads(activity.read_text())
    assert record['state'] == 'failed'
    assert record['child_pid'] is None


def test_explicit_cancel_stops_owned_child(tmp_path):
    require_native_tree_control(tmp_path)
    cancel = threading.Event()
    timer = threading.Timer(0.6, cancel.set)
    timer.start()
    try:
        with pytest.raises(runner.InstallationCancelled):
            execute(tmp_path, 'import time; time.sleep(30)', cancel_event=cancel)
    finally:
        timer.cancel()
    record = json.loads((tmp_path / 'activity.json').read_text())
    assert record['state'] == 'cancelled'
    assert record['returncode'] is not None
    assert record['cleanup_confirmed'] is True


def test_timeout_stops_owned_child_tree(tmp_path):
    require_native_tree_control(tmp_path)
    child_pid = tmp_path / 'child.pid'
    child_command = 'import time; time.sleep(30)'
    parent_code = (
        'import pathlib, subprocess, sys, time; '
        f'p=subprocess.Popen([sys.executable,"-I","-c",{child_command!r}]); '
        f'pathlib.Path({str(child_pid)!r}).write_text(str(p.pid)); '
        'print("spawned",flush=True); time.sleep(30)'
    )
    with pytest.raises(subprocess.TimeoutExpired):
        execute(tmp_path, parent_code, timeout=1.5)
    record = json.loads((tmp_path / 'activity.json').read_text())
    assert record['state'] == 'timeout'
    assert record['cleanup_confirmed'] is True
    assert record['returncode'] is not None
    assert child_pid.is_file(), 'Disposable grandchild was not started before timeout'
    pid = int(child_pid.read_text())
    if os.name == 'nt':
        import ctypes
        from ctypes import wintypes
        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel.OpenProcess.restype = wintypes.HANDLE
        kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        kernel.WaitForSingleObject.restype = wintypes.DWORD
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        handle = kernel.OpenProcess(0x00100000, False, pid)
        if handle:
            try:
                assert kernel.WaitForSingleObject(handle, 5000) == 0
            finally:
                kernel.CloseHandle(handle)


def test_no_tree_kill_for_already_exited_child(tmp_path, monkeypatch):
    class Exited:
        pid = 999999

        def poll(self):
            return 0

    monkeypatch.setattr(runner.subprocess, 'run', lambda *args, **kwargs: pytest.fail('Must not target an old PID'))
    with (tmp_path / 'log.txt').open('w') as log:
        assert runner._terminate_owned_tree(Exited(), log, 'test') is None


def test_windows_tree_command_targets_only_owned_live_pid(tmp_path, monkeypatch):
    if os.name != 'nt':
        pytest.skip('Windows taskkill command contract')
    commands = []

    class Owned:
        pid = 123456
        returncode = None

        def poll(self):
            return self.returncode

        def kill(self):
            self.returncode = 1

        def wait(self, timeout):
            assert timeout == 5
            return self.returncode

    process = Owned()

    def terminate(command, **kwargs):
        commands.append((command, kwargs))
        process.returncode = 1
        return subprocess.CompletedProcess(command, 0, stdout=b'stopped')

    monkeypatch.setattr(runner.subprocess, 'run', terminate)
    with (tmp_path / 'log.txt').open('w') as log:
        assert runner._terminate_owned_tree(process, log, 'timeout') is True
    command, options = commands[0]
    assert Path(command[0]).is_absolute() and Path(command[0]).name == 'taskkill.exe'
    assert command[1:] == ['/PID', str(process.pid), '/T', '/F']
    assert options['timeout'] == 10
    assert options['creationflags'] == subprocess.CREATE_NO_WINDOW


def test_cancel_state_contract_with_controlled_cleanup(tmp_path, monkeypatch):
    cancel = threading.Event()
    cancel.set()
    stopped = []

    def controlled_cleanup(process, log, reason):
        stopped.append((process.pid, reason))
        process.kill()
        process.wait(timeout=5)
        return True

    monkeypatch.setattr(runner, '_terminate_owned_tree', controlled_cleanup)
    with pytest.raises(runner.InstallationCancelled):
        execute(tmp_path, 'import time; time.sleep(30)', cancel_event=cancel)
    record = json.loads((tmp_path / 'activity.json').read_text())
    assert record['state'] == 'cancelled'
    assert record['cleanup_confirmed'] is True
    assert stopped == [(record['child_pid'], 'cancelled')]


def test_cleanup_failure_is_explicit_and_never_marked_confirmed(tmp_path, monkeypatch):
    if os.name != 'nt':
        pytest.skip('Windows taskkill failure contract')
    original = runner.subprocess.run

    def fail_taskkill(command, **kwargs):
        if Path(command[0]).name.lower() == 'taskkill.exe':
            return subprocess.CompletedProcess(command, 1, stdout=b'simulated tree cleanup failure')
        return original(command, **kwargs)

    monkeypatch.setattr(runner.subprocess, 'run', fail_taskkill)
    with pytest.raises(runner.ProcessTreeCleanupError, match='descendant cleanup could not be confirmed'):
        execute(tmp_path, 'import time; time.sleep(30)', timeout=0.4)
    record = json.loads((tmp_path / 'activity.json').read_text())
    assert record['state'] == 'timeout'
    assert record['cleanup_confirmed'] is False


def test_cpu_time_is_sampled_for_owned_child_on_windows(tmp_path, monkeypatch):
    if os.name != 'nt':
        pytest.skip('GetProcessTimes is Windows specific')
    snapshots = []
    original = runner._write_activity

    def observe(path, record):
        snapshots.append(dict(record))
        original(path, record)

    monkeypatch.setattr(runner, '_write_activity', observe)
    code = 'import time\nend=time.monotonic()+0.6\nwhile time.monotonic()<end: pass\n'
    result, record, _ = execute(tmp_path, code)
    assert result.returncode == 0
    assert record['cpu_seconds'] is not None and record['cpu_seconds'] > 0
    assert any((value['cpu_delta_seconds'] or 0) > 0 for value in snapshots)
