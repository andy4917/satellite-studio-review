"""Observe one owned installation command without changing its output stream.

Quiet output is not a declaration that a process is hung.  Only an explicit
timeout/cancellation terminates the owned, still-live process tree.  This is not
a system-wide process monitor and never enumerates or stops unrelated programs.
"""
from __future__ import annotations

import ctypes
import json
import os
from pathlib import Path
import signal
import subprocess
import tempfile
import time


class InstallationCancelled(RuntimeError):
    """An explicitly supplied cancellation event was set."""


class ProcessTreeCleanupError(RuntimeError):
    """The owned command could not be confirmed stopped within the deadline."""


def _write_activity(path, record):
    """Replace a small JSON snapshot atomically; never alter the install log."""
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8',
                                         dir=destination.parent,
                                         prefix=destination.stem + '-',
                                         suffix='.tmp', delete=False) as stream:
            temporary = Path(stream.name)
            json.dump(record, stream, ensure_ascii=False)
        temporary.replace(destination)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def _log_bytes(log):
    try:
        return os.fstat(log.fileno()).st_size
    except (OSError, ValueError, AttributeError):
        return None


def _cpu_seconds(process):
    """Read CPU time for this child handle only; unsupported hosts return None."""
    if os.name != 'nt':
        return None
    try:
        from ctypes import wintypes
        get_times = ctypes.WinDLL('kernel32', use_last_error=True).GetProcessTimes
        get_times.argtypes = [wintypes.HANDLE,
                             ctypes.POINTER(wintypes.FILETIME),
                             ctypes.POINTER(wintypes.FILETIME),
                             ctypes.POINTER(wintypes.FILETIME),
                             ctypes.POINTER(wintypes.FILETIME)]
        get_times.restype = wintypes.BOOL
        created, exited, kernel, user = (wintypes.FILETIME() for _ in range(4))
        if not get_times(int(process._handle), ctypes.byref(created),
                         ctypes.byref(exited), ctypes.byref(kernel), ctypes.byref(user)):
            return None
        ticks = ((kernel.dwHighDateTime << 32) | kernel.dwLowDateTime)
        ticks += ((user.dwHighDateTime << 32) | user.dwLowDateTime)
        return ticks / 10_000_000.0
    except (AttributeError, OSError, ValueError):
        return None


def _terminate_owned_tree(process, log, reason):
    """Stop only a live child created by this runner, with bounded cleanup.

    Windows taskkill /T follows this child's descendants.  If a child has already
    exited, its old PID is never targeted; descendants that outlive an unexpected
    parent exit cannot be proven stopped by this minimal runner.
    """
    if process.poll() is not None:
        return None
    log.write(f'\nStopping owned installation process {process.pid}: {reason}\n')
    log.flush()
    tree_error = None
    if os.name == 'nt':
        taskkill = Path(os.environ.get('SystemRoot', r'C:\Windows')) / 'System32/taskkill.exe'
        try:
            result = subprocess.run(
                [str(taskkill), '/PID', str(process.pid), '/T', '/F'],
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                timeout=10, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
            )
            if result.returncode:
                detail = (result.stdout or b'').decode('oem', errors='replace')[-1200:]
                tree_error = f'taskkill exit {result.returncode}: {detail}'
        except (OSError, subprocess.TimeoutExpired) as exc:
            tree_error = f'{type(exc).__name__}: {exc}'
    else:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        except OSError as exc:
            tree_error = f'{type(exc).__name__}: {exc}'
    # Always reap the direct child, even if tree cleanup reported a failure.
    try:
        if process.poll() is None:
            process.kill()
        process.wait(timeout=5)
    except (OSError, subprocess.TimeoutExpired) as exc:
        detail = f'Owned installation process did not stop: {type(exc).__name__}: {exc}'
        log.write(detail + '\n'); log.flush()
        raise ProcessTreeCleanupError(detail) from exc
    if tree_error:
        detail = ('Installation process stopped, but descendant cleanup could not '
                  'be confirmed. Do not start another installation until the '
                  'remaining installer processes have stopped. ' + tree_error)
        log.write(detail + '\n'); log.flush()
        raise ProcessTreeCleanupError(detail)
    log.write(f'Owned installation process tree stopped; exit code {process.returncode}\n')
    log.flush()
    return True


def run_logged_command(command, *, env, log, timeout, activity_path,
                       quiet_after=60, poll_interval=1, heartbeat_interval=2,
                       cancel_event=None):
    """Run exact args/environment and record truthful, lightweight activity.

    stdout/stderr go directly to the supplied file, preserving package progress.
    No PIPE reader, solver flag, buffering option or package setting is injected.
    A quiet command continues until completion or the explicit overall timeout.
    """
    if timeout <= 0:
        raise ValueError('Installation command timeout must be positive')
    poll_interval = max(0.01, min(2.0, float(poll_interval)))
    heartbeat_interval = max(poll_interval, float(heartbeat_interval))
    quiet_after = max(0.0, float(quiet_after))
    started = time.time()
    monotonic_started = time.monotonic()
    last_output = monotonic_started
    last_output_wall = started
    log.flush()
    byte_count = _log_bytes(log)
    record = dict(schema='SatelliteStudio.EngineActivity/1', parent_pid=os.getpid(),
                  child_pid=None, started=started, updated=started,
                  elapsed_seconds=0.0, last_output_at=last_output_wall,
                  seconds_since_output=0.0, log_bytes=byte_count,
                  cpu_seconds=None, cpu_delta_seconds=None, state='starting',
                  returncode=None, cleanup_confirmed=None)
    activity_available = activity_path is not None
    next_heartbeat = monotonic_started
    last_cpu = None

    def publish(state, process=None, cleanup_confirmed=None):
        nonlocal activity_available, byte_count, last_output, last_output_wall, last_cpu
        now = time.monotonic()
        wall = time.time()
        size = _log_bytes(log)
        if size is not None and size != byte_count:
            last_output = now
            last_output_wall = wall
            byte_count = size
        cpu = _cpu_seconds(process) if process is not None else None
        delta = max(0.0, cpu - last_cpu) if cpu is not None and last_cpu is not None else None
        if cpu is not None:
            last_cpu = cpu
        quiet_seconds = max(0.0, now - last_output)
        if state == 'running' and quiet_seconds >= quiet_after:
            state = 'quiet'
        record.update(child_pid=process.pid if process is not None else None,
                      updated=wall, elapsed_seconds=round(now - monotonic_started, 3),
                      last_output_at=last_output_wall,
                      seconds_since_output=round(quiet_seconds, 3), log_bytes=size,
                      cpu_seconds=cpu, cpu_delta_seconds=delta, state=state,
                      returncode=process.returncode if process is not None else None,
                      cleanup_confirmed=cleanup_confirmed)
        if activity_available:
            try:
                _write_activity(activity_path, record)
            except (OSError, ValueError, TypeError) as exc:
                activity_available = False
                log.write(f'Installation activity display unavailable: {type(exc).__name__}: {exc}\n')
                log.flush()

    publish('starting')
    options = dict(env=env, stdout=log, stderr=subprocess.STDOUT)
    if os.name == 'nt':
        options['creationflags'] = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
    else:
        options['start_new_session'] = True
    try:
        process = subprocess.Popen(command, **options)
    except Exception:
        publish('failed')
        raise
    try:
        publish('running', process)
        next_heartbeat = time.monotonic() + heartbeat_interval
        while True:
            code = process.poll()
            if code is not None:
                publish('complete' if code == 0 else 'failed', process)
                return subprocess.CompletedProcess(command, code)
            now = time.monotonic()
            cancelled = cancel_event is not None and cancel_event.is_set()
            expired = now - monotonic_started >= timeout
            if cancelled or expired:
                state = 'cancelled' if cancelled else 'timeout'
                try:
                    cleaned = _terminate_owned_tree(process, log, state)
                except ProcessTreeCleanupError:
                    publish(state, process, cleanup_confirmed=False)
                    raise
                publish(state, process, cleanup_confirmed=cleaned)
                if cancelled:
                    raise InstallationCancelled('Engine installation was cancelled.')
                raise subprocess.TimeoutExpired(command, timeout)
            if now >= next_heartbeat:
                publish('running', process)
                next_heartbeat = now + heartbeat_interval
            remaining = max(0.01, timeout - (time.monotonic() - monotonic_started))
            try:
                process.wait(timeout=min(poll_interval, remaining))
            except subprocess.TimeoutExpired:
                pass
    except (InstallationCancelled, subprocess.TimeoutExpired, ProcessTreeCleanupError):
        raise
    except BaseException:
        # An unexpected observer/parent exception must not silently abandon the
        # direct child.  Cleanup remains restricted to this still-live command.
        try:
            cleaned = _terminate_owned_tree(process, log, 'runner interrupted')
        except ProcessTreeCleanupError:
            publish('failed', process, cleanup_confirmed=False)
            raise
        publish('failed', process, cleanup_confirmed=cleaned)
        raise
