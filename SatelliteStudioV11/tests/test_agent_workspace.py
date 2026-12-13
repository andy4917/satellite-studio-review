import json
from types import SimpleNamespace as NS

import pytest

from satellite_studio_v4.app.agent_workspace import WorkspaceCommands, public_log


@pytest.fixture
def workspace(tmp_path):
    root = tmp_path / 'projects'
    project = root / 'example'
    project.mkdir(parents=True)
    path = project / 'project.json'
    path.write_text(json.dumps(dict(schema_version=1, name='Example', runs=[], results=[])), encoding='utf-8')
    opened = []
    window = NS(insar=None, can_switch=lambda: True, load_project=opened.append,
                open_cloud_result=lambda *args: opened.append(args))
    bridge = NS(root=root, window=window, idle=lambda **kwargs: None,
                project=lambda: NS(root=project, path=path))
    return WorkspaceCommands(bridge), opened, project


def test_project_navigation_remains_scoped_and_respects_active_work(workspace):
    api, opened, project = workspace
    assert api.list_projects({}, 'id')['records'][0]['name'] == 'example'
    with pytest.raises(ValueError):
        api.open_project({'name': '../escape'}, 'id')
    api.bridge.window.can_switch = lambda: False
    with pytest.raises(ValueError):
        api.open_project({'name': 'example'}, 'id')
    assert not opened
    api.bridge.window.can_switch = lambda: True
    assert api.open_project({'name': 'example'}, 'id')['accepted']
    assert opened == [str(project / 'project.json')]


def test_result_navigation_cannot_open_outside_project_or_executable(workspace):
    api, opened, project = workspace
    (project / 'result.h5').write_bytes(b'fixture')
    assert api.open_result({'path': 'result.h5'}, 'id')['accepted']
    with pytest.raises(ValueError):
        api.open_result({'path': '../elsewhere.h5'}, 'id')
    (project / 'payload.exe').write_bytes(b'fixture')
    with pytest.raises(ValueError):
        api.open_result({'path': 'payload.exe'}, 'id')
    assert len(opened) == 1


def test_log_observation_is_bounded_read_only_and_redacts_credentials(workspace):
    api, _, _ = workspace
    assert api.read_run_log({}, 'id')['lines'] == []
    raw = 'older\nAuthorization: Bearer SECRET\napi_key=KEYVALUE\nhttps://user:pass@host/path?token=SIGNED\nstep completed'
    job = NS(active=True)
    api.bridge.window.insar = NS(log=NS(toPlainText=lambda: raw), job=job, last_run=None)
    result = api.read_run_log({'limit': 4}, 'id')
    output = '\n'.join(result['lines'])
    for secret in ('SECRET', 'KEYVALUE', 'SIGNED', 'user:pass'):
        assert secret not in output
    assert result['running'] and result['truncated'] and job.active
    assert result['lines'][-1] == 'step completed'
    with pytest.raises(ValueError):
        api.read_run_log({'limit': 10000}, 'id')


def test_optional_connection_failure_preserves_manual_controls(monkeypatch):
    from PySide6.QtWidgets import QApplication, QLabel, QMainWindow, QPushButton
    from satellite_studio_v4.app import agent_connection
    from satellite_studio_v4.app.agent_optional import install_for_window
    app = QApplication.instance() or QApplication([])
    window = QMainWindow()
    window.engine_connection_badge = QLabel('MintPy Connected', window)
    manual = QPushButton('Manual Search', window)
    clicks = []
    manual.clicked.connect(lambda: clicks.append(True))
    def unavailable(_):
        raise OSError('Unwritable optional endpoint')
    monkeypatch.setattr(agent_connection, 'install', unavailable)
    assert install_for_window(window) is None
    manual.click()
    assert clicks == [True] and manual.isEnabled()
    assert window.engine_connection_badge.text() == 'MintPy Connected'
    assert window.agent_connection_badge.property('connectionState') == 'disconnected'
    window.deleteLater()
    app.processEvents()
