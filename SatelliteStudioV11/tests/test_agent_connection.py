"""Agent status represents a live authenticated lease, independent of the engine."""
import json
import os
from pathlib import Path
import time
from types import SimpleNamespace

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import pytest
from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import QApplication, QLabel, QMainWindow, QPushButton, QSizePolicy, QStyle

from satellite_studio_v4.app.agent_connection import install


@pytest.fixture
def window(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setenv('LOCALAPPDATA', str(tmp_path / 'local'))
    monkeypatch.setenv('SATELLITE_STUDIO_PROJECT_ROOT', str(tmp_path / 'projects'))
    monkeypatch.delenv('SATELLITE_STUDIO_AGENT_CONTROL_DISABLED', raising=False)
    window = QMainWindow()
    window.insar = None
    window.project = None
    window.state = QSettings(str(tmp_path / 'ui.ini'), QSettings.Format.IniFormat)
    window.language = SimpleNamespace(lang='ko')
    window.engine_connection_badge = QLabel('MintPy 미연결', window)
    window.menuBar().setCornerWidget(window.engine_connection_badge, Qt.Corner.TopRightCorner)
    window.show()
    yield window
    connection = getattr(window, '_agent_connection', None)
    if connection:
        connection.timer.stop()
        if connection.bridge:
            connection.bridge.shutdown()
    window.close(); window.deleteLater(); app.processEvents()


def dispatch(bridge, command, args=None, **overrides):
    request = dict(id='badge-test', token=bridge.token, client_id='badge-client', command=command, args=args or {})
    request.update(overrides)
    return bridge.dispatch(request)


def connect(bridge):
    return dispatch(bridge, 'agent_connect', {'client_id': 'badge-client', 'name': 'Codex'})


def test_picker_recalls_explicit_executable_only_after_auto_discovery_fails(window, monkeypatch, tmp_path):
    from satellite_studio_v4.app import codex_chat, codex_session
    panel = install(window)
    picker = codex_chat.ConnectionPicker(panel)
    monkeypatch.setattr(codex_session, 'find_codex', lambda: '')
    picker.discover()
    assert not picker.browse.isHidden()
    exe = tmp_path / '직접 설치 경로' / ('codex.exe' if os.name == 'nt' else 'codex')
    exe.parent.mkdir()
    exe.touch()
    exe.chmod(0o700)
    monkeypatch.setattr(codex_chat.QFileDialog, 'getOpenFileName', lambda *_: (str(exe), ''))
    picker.choose_executable()
    assert picker.path == str(exe) and panel.codex.state == 'disconnected'
    picker.path = ''
    picker.discover()
    assert picker.path == str(exe)
    monkeypatch.setattr(codex_session, 'find_codex', lambda: 'auto-discovered')
    picker.discover()
    assert picker.path == 'auto-discovered'


def test_initial_hub_badge_publishes_discovery_without_project_or_engine(window, monkeypatch):
    panel = install(window)
    assert install(window) is panel
    assert panel.bridge is not None and panel.bridge.engine is None
    assert panel.badge.property('connectionState') == 'disconnected'
    assert 'AI 에이전트 미연결' in panel.badge.text()
    assert window.engine_connection_badge.parent() is window.connection_badges
    assert window.menuBar().cornerWidget(Qt.Corner.TopRightCorner) is window.connection_badges
    assert panel.badge.focusPolicy() == Qt.FocusPolicy.NoFocus
    discovery = json.loads((panel.bridge.discovery_root / 'discovery.json').read_text(encoding='utf-8'))
    session = json.loads(Path(discovery['session_file']).read_text(encoding='utf-8'))
    assert session['enabled'] and not session['connection']['connected']
    assert session['engine_python'] is None
    assert dispatch(panel.bridge, 'status')['result']['project'] is None


def test_badge_requires_authenticated_connection_and_expires(window):
    panel = install(window)
    bridge = panel.bridge
    assert not dispatch(bridge, 'agent_connect', {'client_id': 'badge-client', 'name': 'Codex'}, token='invalid')['ok']
    panel.refresh()
    assert panel.badge.property('connectionState') == 'disconnected'
    assert connect(bridge)['ok']
    assert panel.badge.property('connectionState') == 'connected'
    assert '연결 완료' in panel.badge.text()
    assert 'Codex' in panel.badge.toolTip()
    assert window.engine_connection_badge.text() == 'MintPy 미연결'
    bridge.lease_deadline = time.monotonic() - 1
    panel.refresh()
    assert panel.badge.property('connectionState') == 'disconnected'
    assert not panel.disconnect_action.isEnabled()


def test_disconnect_disable_reenable_and_language(window):
    panel = install(window)
    assert connect(panel.bridge)['ok']
    panel.disconnect_action.trigger()
    assert not panel.bridge.connection_state()['connected']
    assert connect(panel.bridge)['ok']
    old_token = panel.bridge.token
    panel.enable_action.setChecked(False)
    assert not panel.bridge.enabled and panel.bridge.token != old_token
    assert window.state.value('agent_control/enabled') is False
    panel.enable_action.setChecked(True)
    assert panel.bridge.enabled and not panel.bridge.connection_state()['connected']
    window.language.lang = 'en'
    panel.refresh()
    assert 'AI Agent Disconnected' in panel.badge.text()
    assert connect(panel.bridge)['ok']
    assert 'AI Agent Connected' in panel.badge.text()


def test_qa_disabled_mode_has_badge_but_no_endpoint_side_effects(window, monkeypatch):
    monkeypatch.setenv('SATELLITE_STUDIO_AGENT_CONTROL_DISABLED', '1')
    panel = install(window)
    assert panel.bridge is None
    assert panel.badge.property('connectionState') == 'disconnected'
    assert not panel.enable_action.isEnabled()
    assert not (Path(os.environ['LOCALAPPDATA']) / 'SatelliteStudioV11' / 'control').exists()


def test_saved_disable_starts_disconnected_and_requires_explicit_enable(window):
    window.state.setValue('agent_control/enabled', False)
    panel = install(window)
    assert not panel.bridge.enabled
    assert connect(panel.bridge)['error_code'] == 'control_disabled'
    panel.enable_action.setChecked(True)
    assert connect(panel.bridge)['ok']


def test_unwritable_agent_endpoint_does_not_break_manual_controls(window, monkeypatch):
    from satellite_studio_v4.app import live_control
    def fail(*args, **kwargs):
        raise PermissionError('Local endpoint is unavailable')
    monkeypatch.setattr(live_control, 'start', fail)
    panel = install(window)
    assert panel.bridge is None and panel.start_error
    button = QPushButton('Manual action', window)
    invoked = []
    button.clicked.connect(lambda: invoked.append(True))
    button.click()
    assert invoked == [True] and button.isEnabled()
    assert panel.badge.property('connectionState') == 'disconnected'


def test_full_agent_label_reserves_text_and_menu_indicator_width(window):
    panel = install(window)
    window.resize(900, 600)
    for language in ('ko', 'en'):
        window.language.lang = language
        for connected in (False, True):
            if connected:
                assert connect(panel.bridge)['ok']
            else:
                panel.disconnect()
            panel.refresh()
            QApplication.processEvents()
            indicator = panel.badge.style().pixelMetric(QStyle.PixelMetric.PM_MenuButtonIndicator, None, panel.badge)
            required = panel.badge.fontMetrics().horizontalAdvance(panel.badge.text()) + 28 + max(12, indicator)
            assert panel.badge.minimumWidth() >= required
            assert panel.badge.width() >= required
            assert panel.badge.sizePolicy().horizontalPolicy() == QSizePolicy.Policy.Minimum
            if language == 'ko' and connected:
                assert panel.badge.text() == '● AI 에이전트 연결 완료'


def test_picker_offers_claude_and_keeps_one_agent(window, monkeypatch, tmp_path):
    from satellite_studio_v4.app import claude_session, codex_chat, codex_session
    panel = install(window)
    picker = codex_chat.ConnectionPicker(panel)
    monkeypatch.setattr(codex_session, 'find_codex', lambda: '')
    monkeypatch.setattr(claude_session, 'find_claude', lambda saved='': saved)
    picker.discover()
    assert picker.claude_path == '' and not picker.claude_browse.isHidden()
    exe = tmp_path / 'claude.exe'
    exe.touch()
    monkeypatch.setattr(codex_chat.QFileDialog, 'getOpenFileName', lambda *_: (str(exe), ''))
    picker.choose_claude()
    assert picker.claude_path == str(exe) and not picker.claude_row.isHidden()
    assert 'Claude' in picker.claude_row.text() and not picker.chat.isEnabled()
    assert picker.chat.text() == '채팅 열기' and not hasattr(picker, 'desktop')
    picker.discover()
    assert picker.claude_path == str(exe)          # the saved choice is recalled
    calls = []
    panel.claude.connect_agent = lambda path: calls.append(path)
    panel.codex.state = 'ready'

    panel.bridge.set_enabled(True)
    picker.connect_claude()
    assert calls == [str(exe)]          # Codex stays connected alongside Claude
