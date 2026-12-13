"""Engine status follows the active workspace, independent of analysis activity."""
from pathlib import Path
from types import SimpleNamespace

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QLabel, QLineEdit, QMainWindow, QStackedWidget, QWidget

from satellite_studio_v4.app.window import Window
from satellite_studio_v4.platform.insar_adapter import InSARWorkspace


class BadgeWindow(QMainWindow):
    refresh_engine_connection_badge = Window.refresh_engine_connection_badge
    _save_text = Window._save_text

    def __init__(self):
        super().__init__()
        self.shell = QStackedWidget()
        self.shell.addWidget(QWidget())
        self.shell.addWidget(QWidget())
        self.shell.setCurrentIndex(1)
        self.setCentralWidget(self.shell)
        self.language = SimpleNamespace(lang='ko')
        self.project = object()
        self.insar = SimpleNamespace(python=None, catalog_loading=False,
                                     python_path=QLineEdit(r'C:\engine\python.exe'))
        self.engine_connection_badge = QLabel()
        self.menuBar().setCornerWidget(self.engine_connection_badge, Qt.TopRightCorner)


@pytest.fixture
def window(monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(InSARWorkspace, '_engine_install_owner', None)
    window = BadgeWindow()
    yield window
    window.close()
    window.deleteLater()
    app.processEvents()


def test_connection_transitions_and_engine_tooltip(window):
    window.refresh_engine_connection_badge()
    assert window.engine_connection_badge.property('connectionState') == 'disconnected'
    assert '미연결' in window.engine_connection_badge.text()
    window.insar.catalog_loading = True
    window.refresh_engine_connection_badge()
    assert window.engine_connection_badge.property('connectionState') == 'connecting'
    window.insar.catalog_loading = False
    window.insar.python = Path(r'C:\engine\python.exe')
    window.refresh_engine_connection_badge()
    assert window.engine_connection_badge.property('connectionState') == 'connected'
    assert str(window.insar.python) in window.engine_connection_badge.toolTip()
    window.insar.python = None
    window.refresh_engine_connection_badge()
    assert window.engine_connection_badge.property('connectionState') == 'disconnected'


def test_running_analysis_keeps_connected_status(window):
    window.insar.python = Path(r'C:\engine\python.exe')
    window.insar.job = SimpleNamespace(active=True)
    window.insar.preparing = True
    window.refresh_engine_connection_badge()
    assert window.engine_connection_badge.property('connectionState') == 'connected'


def test_installation_status_belongs_to_current_workspace(window, monkeypatch):
    monkeypatch.setattr(InSARWorkspace, '_engine_install_owner', window.insar)
    window.refresh_engine_connection_badge()
    assert window.engine_connection_badge.property('connectionState') == 'installing'
    window.insar = SimpleNamespace(python=None, catalog_loading=False)
    window.refresh_engine_connection_badge()
    assert window.engine_connection_badge.property('connectionState') == 'disconnected'


def test_hub_does_not_show_previous_workspace_as_connected(window):
    window.insar.python = Path(r'C:\engine\python.exe')
    window.shell.setCurrentIndex(0)
    window.refresh_engine_connection_badge()
    assert window.engine_connection_badge.property('connectionState') == 'disconnected'
    assert 'python.exe' not in window.engine_connection_badge.toolTip()


def test_language_switch_and_corner_placement(window):
    window.language.lang = 'en'
    window.refresh_engine_connection_badge()
    assert 'MintPy Disconnected' in window.engine_connection_badge.text()
    assert window.menuBar().cornerWidget(Qt.TopRightCorner) is window.engine_connection_badge
