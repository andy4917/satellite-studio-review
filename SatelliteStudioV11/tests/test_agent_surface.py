"""Semantic control remains isolated from manual UI and private input."""
import json
import os
from types import SimpleNamespace as NS

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import pytest
from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import (QApplication, QComboBox, QLineEdit, QListWidget, QMainWindow,
                              QPlainTextEdit, QPushButton, QTabWidget, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)
from satellite_studio_v4.app.live_control import LiveControl


@pytest.fixture
def control(tmp_path):
    app = QApplication.instance() or QApplication([])
    window = QMainWindow(); window.insar = None; window.project = NS()
    window.shell = NS(currentIndex=lambda: 1)
    window.state = QSettings(str(tmp_path / 'ui.ini'), QSettings.Format.IniFormat)
    central = QWidget(); layout = QVBoxLayout(central); window.setCentralWidget(central)
    field = QLineEdit(); field.setObjectName('projectTitle')
    secret = QLineEdit(); secret.setObjectName('api_key'); secret.setEchoMode(QLineEdit.EchoMode.Password)
    secret.setText('DO-NOT-EXPOSE-THIS-KEY')
    button = QPushButton('Show details'); button.setObjectName('details')
    delete = QPushButton('Delete all files'); delete.setObjectName('delete')
    combo = QComboBox(); combo.addItems(['One', 'Two']); combo.setObjectName('choices')
    tree = QTreeWidget(); tree.setHeaderLabels(['Date']); tree.setObjectName('records')
    tree.addTopLevelItem(QTreeWidgetItem(['2020-01-01']))
    tree.addTopLevelItem(QTreeWidgetItem(['2020-01-13']))
    for widget in (field, secret, button, delete, combo, tree): layout.addWidget(widget)
    window.show(); app.processEvents()
    bridge = LiveControl(window, tmp_path / 'control', tmp_path / 'projects')
    bridge.timer.stop(); bridge.surface.timer.stop()
    bridge.test_widgets = NS(field=field, secret=secret, button=button, delete=delete, combo=combo, tree=tree)
    yield bridge
    bridge.shutdown(); window.close(); window.deleteLater(); app.processEvents()


def call(control, command, args=None):
    return control.dispatch(dict(id='surface', token=control.token, client_id='surface-client', command=command, args=args or {}))


def connect(control, mode='assist'):
    result = call(control, 'agent_connect', {'client_id': 'surface-client', 'name': 'Test agent', 'mode': mode})
    assert result['ok'], result


def target(control, widget, **args):
    return dict(id=control.surface.identity(widget), expected_revision=control.surface.revision, **args)


def test_manual_controls_work_without_engine_client_or_assist_mode(control):
    clicked = []
    control.test_widgets.button.clicked.connect(lambda: clicked.append(True))
    control.test_widgets.button.click()
    assert clicked == [True] and control.test_widgets.button.isEnabled()
    connect(control, 'observe')
    result = call(control, 'ui_invoke', target(control, control.test_widgets.button))
    assert not result['ok'] and result['error_code'] == 'observe_only'
    control.test_widgets.button.click()
    assert clicked == [True, True]
    assert call(control, 'set_agent_mode', {'mode': 'assist'})['ok']
    assert call(control, 'ui_invoke', target(control, control.test_widgets.button))['ok']
    assert clicked == [True, True, True]


def test_snapshot_history_and_edits_redact_secrets(control):
    control.test_widgets.secret.editingFinished.emit()
    snapshot = call(control, 'ui_snapshot', {'include_history': True})
    assert snapshot['ok'], snapshot
    assert 'DO-NOT-EXPOSE-THIS-KEY' not in json.dumps(snapshot)
    row = next(row for row in snapshot['result']['widgets'] if row['name'] == 'api_key')
    assert row['redacted'] and row['actions'] == []
    connect(control)
    result = call(control, 'ui_set_value', target(control, control.test_widgets.secret, value='REPLACEMENT-KEY'))
    assert not result['ok']
    assert control.test_widgets.secret.text() == 'DO-NOT-EXPOSE-THIS-KEY'


def test_human_edit_revision_prevents_stale_agent_overwrite(control):
    connect(control)
    request = target(control, control.test_widgets.field, value='AI change')
    control.test_widgets.field.setText('human draft')
    control.test_widgets.field.textEdited.emit('human draft')
    result = call(control, 'ui_set_value', request)
    assert not result['ok'] and control.test_widgets.field.text() == 'human draft'
    assert call(control, 'ui_set_value', target(control, control.test_widgets.field, value='approved change'))['ok']
    history = call(control, 'ui_history')['result']['events']
    assert history[-1]['origin'] == 'agent'


def test_dangerous_hidden_disabled_and_stale_controls_are_rejected(control):
    connect(control)
    clicked = []
    control.test_widgets.delete.clicked.connect(lambda: clicked.append(True))
    assert not call(control, 'ui_invoke', target(control, control.test_widgets.delete))['ok']
    assert not clicked
    field = control.test_widgets.field
    field.hide()
    assert not call(control, 'ui_set_value', target(control, field, value='hidden'))['ok']
    field.show(); field.setEnabled(False)
    assert not call(control, 'ui_set_value', target(control, field, value='disabled'))['ok']
    assert not call(control, 'ui_invoke', {'id': 'old-session-1', 'expected_revision': control.surface.revision})['ok']


def test_native_selection_ids_and_batch_partial_failure(control):
    connect(control)
    snapshot = call(control, 'ui_snapshot')
    assert snapshot['ok'], snapshot
    tree = next(row for row in snapshot['result']['widgets'] if row['name'] == 'records')
    result = call(control, 'ui_select', target(control, control.test_widgets.tree, ids=[tree['items'][0]['id']]))
    assert result['ok'], result
    assert len(control.test_widgets.tree.selectedItems()) == 1
    result = call(control, 'execute_batch', {'actions': [
        {'command': 'ui_set_value', 'args': target(control, control.test_widgets.field, value='first')},
        {'command': 'ui_select', 'args': target(control, control.test_widgets.combo, index=99)},
        {'command': 'ui_set_value', 'args': target(control, control.test_widgets.field, value='last')}]})
    assert result['ok'] and result['result']['completed'] == 1 and result['result']['failed_index'] == 1
    assert control.test_widgets.field.text() == 'first'
    assert not call(control, 'execute_batch', {'actions': [{'command': 'run_analysis'}]})['ok']


def test_disconnect_observer_failure_and_io_failure_do_not_interrupt_manual_work(control, monkeypatch):
    connect(control)
    job = NS(active=True)
    control.window.insar = NS(job=job)
    assert call(control, 'agent_disconnect')['ok']
    assert job.active is True
    control.window.insar = None
    clicked = []
    control.test_widgets.button.clicked.connect(lambda: clicked.append(True))
    monkeypatch.setattr(control.surface, '_record', lambda *args: (_ for _ in ()).throw(RuntimeError('observer')))
    control.test_widgets.button.click()
    assert clicked == [True] and control.surface.observation_error
    monkeypatch.setattr(control, '_publish_session', lambda: (_ for _ in ()).throw(OSError('denied')))
    control.revoke()
    assert control.transport_error
    monkeypatch.setattr(control, '_poll', lambda: (_ for _ in ()).throw(OSError('inbox denied')))
    control.poll()
    control.test_widgets.button.click()
    assert clicked == [True, True]


def test_history_is_bounded_and_disabled_control_stops_tracking(control):
    for _ in range(510): control.test_widgets.button.click()
    assert len(control.surface.events) == 500
    before = control.surface.sequence
    control.set_enabled(False)
    control.test_widgets.button.click()
    assert control.surface.sequence == before


def test_local_run_review_is_bound_to_current_settings_and_dedicated_gates(control):
    connect(control)
    button = control.test_widgets.button
    button.setText('Run local spatial analysis')
    clicked = []
    button.clicked.connect(lambda: clicked.append(True))
    assert not call(control, 'ui_invoke', target(control, button))['ok']
    review = call(control, 'prepare_ui_action', target(control, button))
    assert review['ok'], review
    assert not clicked
    control.test_widgets.field.setText('different settings')
    assert not call(control, 'ui_invoke', dict(target(control, button), confirm=True, digest=review['result']['digest']))['ok']
    review = call(control, 'prepare_ui_action', target(control, button))
    assert call(control, 'ui_invoke', dict(target(control, button), confirm=True, digest=review['result']['digest']))['ok']
    assert clicked == [True]
    control.window.insar = NS(start=button)
    assert not call(control, 'prepare_ui_action', target(control, button))['ok']
    control.window.insar = None


def test_readonly_engine_log_updates_do_not_invalidate_human_revision(control):
    log = QPlainTextEdit(control.window.centralWidget()); log.setReadOnly(True); log.show()
    control.surface.observe()
    before = control.surface.revision
    log.appendPlainText('Native analysis progress')
    assert control.surface.revision == before


def test_response_write_failure_never_replays_an_action(control, monkeypatch):
    from satellite_studio_v4.app import live_control
    connect(control)
    invoked = []
    control.commands['test_once'] = lambda args, request_id: invoked.append(request_id) or {'accepted': True}
    request = dict(id='once', token=control.token, client_id='surface-client', command='test_once', args={})
    (control.requests / 'once.json').write_text(json.dumps(request), encoding='utf-8')
    original = live_control._atomic_json
    def fail_response(path, value):
        if path.parent == control.responses: raise OSError('locked')
        original(path, value)
    monkeypatch.setattr(live_control, '_atomic_json', fail_response)
    control.poll(); control.poll()
    assert invoked == ['once'] and control.transport_error
    monkeypatch.setattr(live_control, '_atomic_json', original)
    control.poll()
    assert invoked == ['once']
    assert json.loads((control.responses / 'once.json').read_text())['ok']
