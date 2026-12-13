import os
import subprocess
import sys
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from satellite_studio_v4.platform.project_hub import ProjectHub


@pytest.fixture
def recent_hub(tmp_path):
    app = QApplication.instance() or QApplication([])
    hub = ProjectHub(str(tmp_path))
    path = str(tmp_path / "project.json")
    hub.set_recent([("Study", path, True)])
    hub.resize(1040, 800)
    hub.show()
    hub.recent.setCurrentRow(0)
    hub.recent.setFocus()
    app.processEvents()
    yield app, hub, path
    hub.close()
    hub.deleteLater()
    app.processEvents()


@pytest.mark.parametrize("gesture", ["enter", "double_click"])
def test_recent_load_does_not_replace_list_during_activation(recent_hub, gesture):
    app, hub, path = recent_hub
    order = []
    def open_project(requested_path):
        order.append(("open", requested_path))
        hub.set_recent([("Reopened", requested_path, True)])
    hub.open_requested.connect(open_project)
    hub.recent.itemActivated.connect(
        lambda item: order.append(("activated", item.data(Qt.ItemDataRole.UserRole)))
    )
    if gesture == "enter":
        QTest.keyClick(hub.recent, Qt.Key.Key_Return)
    else:
        center = hub.recent.visualItemRect(hub.recent.currentItem()).center()
        viewport = hub.recent.viewport()
        QTest.mouseClick(viewport, Qt.MouseButton.LeftButton, pos=center)
        QTest.mouseDClick(viewport, Qt.MouseButton.LeftButton, pos=center)
        QTest.mouseRelease(viewport, Qt.MouseButton.LeftButton, pos=center)
    app.processEvents()
    assert order == [("activated", path), ("open", path)]


def test_recent_uses_path_snapshot_and_skips_missing_items(recent_hub):
    app, hub, path = recent_hub
    opened = []
    hub.open_requested.connect(opened.append)
    hub.open_item(hub.recent.item(0))
    hub.open_item(hub.recent.item(0))
    hub.set_recent([("Unavailable", path + ".missing", False)])
    hub.open_item(hub.recent.item(0))
    app.processEvents()
    assert opened == [path]


def test_recent_result_reuses_the_active_project(tmp_path):
    from satellite_studio_v4.app.window import Window

    project = SimpleNamespace(path=tmp_path / "project.json")
    routes = []
    loaded = SimpleNamespace(viewer=SimpleNamespace(info=object()), v4_go=routes.append)
    shell = SimpleNamespace(project=project, insar=loaded, sessions={"current": (project, loaded)},
                            can_switch=lambda: True, show_insar=lambda: None)
    Window.open_cloud_result(shell, str(project.path), "")
    Window.open_cloud_project(shell, str(project.path))
    assert routes == ["results"]


def test_close_timeout_waits_for_pending_persistence(monkeypatch):
    from satellite_studio_v4.app import shutdown
    from satellite_studio_v4.platform import persistence

    request = SimpleNamespace(window=SimpleNamespace(_v4_deleting_projects=set()),
                              started=shutdown.time.monotonic()-30, workspaces=[])
    monkeypatch.setattr(persistence, "pending", lambda: True)
    shutdown.CloseRequest.poll(request)


@pytest.mark.skipif(os.name != "nt", reason="Windows forced-shutdown path")
def test_forced_close_exits_only_its_own_process():
    script = (
        "from satellite_studio_v4.app import shutdown, library_delete\n"
        "library_delete._process_snapshot=lambda: []\n"
        "shutdown.os._exit=lambda code: (_ for _ in ()).throw(RuntimeError('CRT fallback'))\n"
        "shutdown.terminate_owned_process()\n"
        "raise RuntimeError('Self termination returned')"
    )
    proc = subprocess.run([sys.executable, "-c", script], capture_output=True, timeout=10)
    assert proc.returncode == 70, proc.stderr
