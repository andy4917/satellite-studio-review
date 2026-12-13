from __future__ import annotations
from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal, QProcess, QProcessEnvironment
from pathlib import Path
import codecs
import datetime
import json
import subprocess
from .engine import RunRequest, engine_env, resource_root, external_dll_search


class Signals(QObject):
    result = Signal(object)
    error = Signal(str)


class Worker(QRunnable):
    def __init__(self, fn, done, failed):
        super().__init__()
        self.fn = fn
        self.signals = Signals()
        self.signals.result.connect(done)
        self.signals.error.connect(failed)

    def run(self):
        try:
            self.signals.result.emit(self.fn())
        except Exception as exc:
            self.signals.error.emit(f'{type(exc).__name__}: {exc}')


_active_workers = set()


def background(fn, done, failed):
    # Keep Python/Signal objects alive until the queued GUI callback is delivered.
    def finish(value):
        try:
            done(value)
        finally:
            _active_workers.discard(worker)
    def error(value):
        try:
            failed(value)
        finally:
            _active_workers.discard(worker)
    worker = Worker(fn, finish, error)
    _active_workers.add(worker)
    QThreadPool.globalInstance().start(worker)


class EngineJob(QObject):
    output = Signal(str)
    finished = Signal(int, bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.process = QProcess(self)
        self.process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        self.process.readyReadStandardOutput.connect(self._read)
        self.process.finished.connect(self._finish)
        self.process.errorOccurred.connect(self._error)
        self.log = None
        self.cancelled = False
        self.active = False

    def start(self, python: Path, request: RunRequest):
        if self.active:
            raise RuntimeError('A job is already running.')
        work = Path(request.cwd)
        work.mkdir(parents=True, exist_ok=True)
        stamp = datetime.datetime.now().strftime('%Y%m%d_%H%M%S_%f')
        logdir = work / '.satellite-studio'
        logdir.mkdir(exist_ok=True)
        req = logdir / f'{stamp}.json'
        request.save(req)
        self.log = (logdir/f'{stamp}.log').open('w', encoding='utf-8')
        self.request = request
        self.record = logdir/f'{stamp}.status.json'
        self.decoder = codecs.getincrementaldecoder('utf-8')(errors='replace')
        env = QProcessEnvironment()
        for key, val in engine_env(python).items():
            env.insert(key, val)
        self.process.setProcessEnvironment(env)
        self.process.setWorkingDirectory(str(work))
        self.cancelled = False
        self.active = True
        self._status('running', None)
        with external_dll_search():
            self.process.start(str(python), [str(resource_root()/'engine_bridge/bridge.py'), 'run', str(req)])
            # Keep the external DLL search policy until child creation completes.
            self.process.waitForStarted(5000)

    def _status(self, state, code):
        self.record.write_text(json.dumps({'state': state, 'exit_code': code, 'tool': self.request.tool,
                                          'cwd': self.request.cwd}, ensure_ascii=False), encoding='utf-8')

    def _read(self):
        text = self.decoder.decode(bytes(self.process.readAllStandardOutput()))
        if self.log:
            self.log.write(text)
            self.log.flush()
        self.output.emit(text)

    def _error(self, error):
        if error == QProcess.ProcessError.FailedToStart and self.active:
            self.output.emit(self.process.errorString())
            self._finish(-1)

    def _finish(self, code, *args):
        if not self.active:
            return
        self._read()
        if self.log:
            self.log.close()
            self.log = None
        self.active = False
        self._status('cancelled' if self.cancelled else 'success' if code == 0 else 'failed', code)
        self.finished.emit(code, self.cancelled)

    def cancel(self):
        if self.active:
            self.cancelled = True
            pid = self.process.processId()
            if pid:
                subprocess.Popen(['taskkill', '/PID', str(pid), '/T', '/F'],
                                 creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
