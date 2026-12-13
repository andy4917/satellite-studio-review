"""Exercise the real UI log timer without running an installer or an engine."""
import json
import os
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QApplication, QLabel, QLineEdit, QPlainTextEdit, QProgressBar, QWidget

from satellite_studio_v4.app import engine_install
from satellite_studio_v4.platform import insar_adapter


class InstallPanel(QWidget):
    def __init__(self):
        super().__init__()
        self.job = SimpleNamespace(active=False)
        self.preparing = self.catalog_loading = self.checking = False
        self.progress = QProgressBar(self)
        self.engine_status = QLabel(self)
        self.python_path = QLineEdit(self)
        self.log = QPlainTextEdit(self)
        self.log.setMaximumBlockCount(2500)
        self.log.hide()
        self.connected = False
        self.errors = []

    def append_log(self, text):
        cursor = self.log.textCursor()
        cursor.movePosition(cursor.MoveOperation.End)
        cursor.insertText(text)

    def refresh_buttons(self):
        pass

    def set_log_visible(self, visible):
        self.log.setVisible(visible)

    def connect_engine(self):
        self.connected = True

    def error(self, text):
        self.errors.append(text)


@pytest.fixture
def panel(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    path = tmp_path / 'engine-install.log'
    progress_path = tmp_path / 'engine-install-progress.json'
    path.write_text('old-session-1 | 5 MB | #### | 44%\r', encoding='utf-8')
    monkeypatch.setattr(engine_install, 'log_path', lambda: path)
    monkeypatch.setattr(engine_install, 'progress_path', lambda: progress_path)
    monkeypatch.setattr(insar_adapter.InSARWorkspace, '_engine_install_owner', None)
    callbacks = {}

    def capture_background(fn, done, failed):
        assert fn is engine_install.install
        callbacks.update(done=done, failed=failed)

    monkeypatch.setattr(insar_adapter, 'background', capture_background)
    widget = InstallPanel()
    engine_install.install_from_ui(widget)
    started = time.time()
    progress_path.write_text(json.dumps(dict(pid=os.getpid(), started=started,
        stage_started=started, stage='packages', status='running')), encoding='utf-8')
    yield widget, path, callbacks
    for name in ('_engine_progress_timer', '_engine_log_tail_timer'):
        timer = getattr(widget, name, None)
        if timer is not None:
            timer.stop()
    insar_adapter.InSARWorkspace._engine_install_owner = None
    widget.deleteLater()
    app.processEvents()


def test_live_package_percentages_appear_in_lower_log_without_history(panel):
    widget, path, _ = panel
    with path.open('ab') as stream:
        stream.write(b'proj-data-1.25 | 799.8 MB | ## | 21%\r\x1b[A')
        stream.write(b'proj-data-1.25 | 799.8 MB | ### | 22%\r')
    widget._engine_progress_timer.timeout.emit()
    text = widget.log.toPlainText()
    assert not widget.log.isHidden()
    assert 'proj-data-1.25' in text
    assert '22%' in text
    assert 'old-session' not in text
    assert '\x1b' not in text
    before = widget.log.toPlainText()
    widget._engine_progress_timer.timeout.emit()
    assert widget.log.toPlainText() == before
    assert widget.preparing


def test_final_output_is_drained_and_connection_callback_runs(panel):
    widget, path, callbacks = panel
    with path.open('ab') as stream:
        stream.write(b'proj-data-1.25 | 799.8 MB | ########## | 100%\r')
        stream.write(b'No broken requirements found.\nInstallation complete; total duration 15.5s\n')
    python = Path('C:/V7/engine/python.exe')
    callbacks['done'](python)
    assert '100%' in widget.log.toPlainText()
    assert not widget.preparing
    assert widget.connected
    assert widget.python_path.text() == str(python)
    assert widget._engine_progress_timer is None
    assert insar_adapter.InSARWorkspace._engine_install_owner is None


def test_failure_releases_installation_state_and_keeps_error(panel):
    widget, path, callbacks = panel
    with path.open('ab') as stream:
        stream.write(b'ERROR: connection timed out\n')
    callbacks['failed']('connection timed out')
    assert 'connection timed out' in widget.log.toPlainText()
    assert widget.errors and 'connection timed out' in widget.errors[0]
    assert not widget.connected
    assert not widget.preparing
    assert widget._engine_progress_timer is None


def test_unavailable_progress_json_does_not_hide_new_log_output(panel):
    widget, path, _ = panel
    engine_install.progress_path().write_text('{incomplete', encoding='utf-8')
    with path.open('ab') as stream:
        stream.write(b'mkl-2026.1.0 | 109.4 MB | #### | 42%\r')
    widget._engine_progress_timer.timeout.emit()
    assert '42%' in widget.log.toPlainText()
    assert not widget.errors


def test_log_display_failure_cannot_prevent_success_callback(panel, monkeypatch):
    widget, path, callbacks = panel
    with path.open('ab') as stream:
        stream.write(b'proj-data-1.25 | 799.8 MB | ########## | 100%\r')

    def broken_display(text):
        raise RuntimeError('simulated UI display failure')

    monkeypatch.setattr(widget, 'append_log', broken_display)
    callbacks['done'](Path('C:/V7/engine/python.exe'))
    assert widget.connected
    assert not widget.preparing
    assert insar_adapter.InSARWorkspace._engine_install_owner is None
