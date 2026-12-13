"""Focused protocol and workflow boundary tests; no remote service or account."""
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from types import SimpleNamespace as NS

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
if __name__ == '__main__':
    source = Path(__file__).resolve().parents[1]
    sys.path[:0] = [str(source), str(source / 'vendor')]

import pytest
from PySide6.QtCore import QDate, QSettings, Qt
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDateEdit,
                              QDoubleSpinBox, QLabel, QLineEdit, QMainWindow,
                              QPlainTextEdit, QPushButton, QSpinBox, QTabWidget,
                              QTreeWidget, QTreeWidgetItem, QWidget)

from satellite_studio_v4.app.live_control import LiveControl, _bounded_path


@pytest.fixture(scope='module')
def app():
    return QApplication.instance() or QApplication([])


def combo(values):
    widget = QComboBox()
    for value in values:
        widget.addItem(str(value), value)
    return widget


def tree():
    widget = QTreeWidget()
    widget.setSelectionMode(QTreeWidget.SelectionMode.ExtendedSelection)
    return widget


def add(table, value):
    item = QTreeWidgetItem(['record'])
    item.setData(0, Qt.ItemDataRole.UserRole, value)
    table.addTopLevelItem(item)
    return item


@pytest.fixture
def bridge(app, tmp_path, monkeypatch):
    root = tmp_path / 'projects'
    project = root / 'approved'
    project.mkdir(parents=True)
    engine = tmp_path / 'python.exe'
    engine.write_bytes(b'test fixture only')
    window = QMainWindow()
    window.shell = NS(currentIndex=lambda: 1)
    window.project = NS(root=project, data={'id': 'test-project'})
    window.hub = NS(name=QLineEdit())
    window.can_switch = lambda: True
    def create_project(name, parent, module):
        directory = Path(parent) / name
        directory.mkdir()
        window.project = NS(root=directory, data={'id': name})
    window.create_project = create_project
    monkeypatch.setenv('SATELLITE_STUDIO_PROJECT_ROOT', str(root))
    review = QWidget(window)
    review.with_download, review.only, review.cancel = QPushButton(review), QPushButton(review), QPushButton(review)
    hyp3 = NS(_reviewed=None, review=review, submitting=False, refreshing=False, account_id='private-account',
              table=tree(), refresh_button=QPushButton(), download_button=QPushButton(), visible_jobs=lambda: [])
    native = NS(busy=False, search_result=None, stack_result=None, network=None,
                results=tree(), stack_table=tree(), pairs=tree(), map_page=QWidget(),
                product=combo(['SLC', 'BURST']), direction=combo(['Any direction', 'ASCENDING', 'DESCENDING']),
                polarization=combo(['', 'VV']), track=QLineEdit(), start=QDateEdit(), end=QDateEdit(),
                limit=QSpinBox(), area=QLineEdit(), search_button=QPushButton(), stack_button=QPushButton(),
                process_selected_button=QPushButton(), days=QLineEdit(), metres=QLineEdit(), channel=combo(['VV']),
                overlap=QCheckBox(), looks=combo([None, '5x1', '10x2', '20x4']), water_mask=QCheckBox(),
                pair_toggle=QCheckBox())
    native.limit.setMaximum(10000)
    native.set_map_area = native.area.setText
    native.save_manual_area = lambda: None
    native.criteria = lambda: {'product': native.product.currentData(), 'polarization': native.polarization.currentData(),
                               'area': native.area.text(), 'start': native.start.date().toString('yyyy-MM-dd'),
                               'end': native.end.date().toString('yyyy-MM-dd')}
    native.build_calls = []
    native.build_pairs = native.build_calls.append
    # NativeResearch is a QWidget in Studio. A fake QWidget is sufficient for tab routing here.
    research = NS(native=native, hyp3=hyp3, records=[], extracting=False, folder=QLineEdit(str(project / 'downloads')),
                  downloads_page=QWidget(), tabs=NS(setCurrentWidget=lambda _: None), download_read_only=False,
                  busy=lambda: False, save=lambda: None, summary=QLabel())
    hyp3.owner = research
    memory = QDoubleSpinBox(); memory.setRange(1, 64); memory.setValue(4)
    w = NS(research=research, job=NS(active=False), preparing=False, checking=False, catalog_loading=False,
           python=None, python_path=QLineEdit(), engine_status=QLabel('Disconnected'), report=None, validated=None,
           section_title=QLabel('Data Research'), input_path=QLineEdit(str(project)), output_path=QLineEdit(str(project / 'analysis')),
           check=QPushButton(), validate_button=QPushButton(), start=QPushButton(),
           extra_cfg=QPlainTextEdit(), saved_area=lambda: None, reference_date=combo(['auto', 'no']),
           memory=memory, endstep=combo(['velocity', 'load_data', 'hdfeos5']), capture=lambda: None,
           settings=QSettings(str(tmp_path / 'settings.ini'), QSettings.Format.IniFormat))
    w.v4_go = w.section_title.setText
    w.connect_engine = lambda: setattr(w, 'catalog_loading', True)
    window.insar = w
    window.show(); review.show(); app.processEvents()
    control = LiveControl(window, tmp_path / 'control', root, engine)
    control.timer.stop()
    result = control.dispatch(dict(id='connect', token=control.token, client_id='test-client', command='agent_connect',
                                   args={'client_id': 'test-client', 'name': 'Test agent', 'mode': 'assist'}))
    assert result['ok'], result
    yield control
    window.close(); window.deleteLater(); app.processEvents()


def call(bridge, command, args=None, **override):
    request = dict(id='test', token=bridge.token, client_id='test-client', command=command, args=args or {})
    request.update(override)
    return bridge.dispatch(request)


def test_token_allowlist_and_unexpected_arguments(bridge):
    assert not call(bridge, 'status', token='wrong')['ok']
    assert not call(bridge, 'eval', {'code': 'anything'})['ok']
    assert not call(bridge, 'connect_engine', {'python': 'unapproved.exe'})['ok']
    assert not call(bridge, 'status', {'include_credentials': True})['ok']
    assert bridge.w.catalog_loading is False


def test_file_protocol_is_once_only_and_uses_matching_id(bridge):
    seen = []
    bridge.commands['probe'] = lambda args, _id: seen.append(_id) or {'accepted': True}
    request = dict(id='001', token=bridge.token, client_id='test-client', command='probe', args={})
    (bridge.requests / '001.json').write_text(json.dumps(request), encoding='utf-8')
    bridge.poll(); bridge.poll()
    assert seen == ['001']
    assert json.loads((bridge.responses / '001.json').read_text())['ok']
    (bridge.requests / '002.json').write_text(json.dumps(request), encoding='utf-8')
    bridge.mark_inbox_dirty()
    bridge.poll()
    assert not json.loads((bridge.responses / '002.json').read_text())['ok']
    assert seen == ['001']


def test_paths_and_project_scope_cannot_escape(bridge):
    with pytest.raises(ValueError):
        _bounded_path('../outside', bridge.root)
    result = call(bridge, 'set_download_folder', {'path': '../../outside'})
    assert not result['ok']
    bridge.window.project.root = bridge.root.parent / 'unapproved'
    assert not call(bridge, 'connect_engine')['ok']
    assert bridge.w.catalog_loading is False


def test_project_creation_is_bounded_and_no_overwrite(bridge):
    assert not call(bridge, 'create_project', {'name': '../escape'})['ok']
    assert not call(bridge, 'create_project', {'name': 'approved'})['ok']
    result = call(bridge, 'create_project', {'name': 'niigata-three-years'})
    assert result['ok'], result
    assert bridge.window.project.root == bridge.root / 'niigata-three-years'


def test_search_uses_burst_vv_and_three_year_dates_without_starting_it(bridge):
    clicked = []
    bridge.w.research.native.search_button.clicked.connect(lambda: clicked.append(True))
    result = call(bridge, 'configure_search', dict(area='138.95,37.84,139.15,37.98',
                  start='2016-07-15', end='2019-07-14', direction='DESCENDING', relative_orbit=46))
    assert result['ok'], result
    assert result['result']['product'] == 'BURST'
    assert result['result']['polarization'] == 'VV'
    assert result['result']['end'] == '2019-07-14'
    assert bridge.w.research.native.track.text() == '46'
    assert not clicked
    assert call(bridge, 'search')['ok']
    assert clicked == [True]


def test_invalid_search_is_rejected_before_controls_change(bridge):
    native = bridge.w.research.native
    assert not call(bridge, 'configure_search', dict(area='139,38', start='2019-01-01', end='2018-01-01'))['ok']
    assert native.product.currentData() == 'SLC'


def test_selection_requires_existing_ids_and_preview_does_not_submit(bridge):
    n = bridge.w.research.native
    add(n.stack_table, {'properties': {'fileID': 'a'}})
    add(n.stack_table, {'properties': {'fileID': 'b'}})
    n.stack_result = {'features': []}
    assert call(bridge, 'select_stack', {'ids': ['a', 'b']})['ok']
    assert not call(bridge, 'select_stack', {'ids': ['unknown']})['ok']
    assert len(n.stack_table.selectedItems()) == 2
    assert call(bridge, 'preview_network')['ok']
    assert n.build_calls == [False]


def test_processing_confirmation_requires_current_visible_review_digest(bridge, app):
    h = bridge.w.research.hyp3
    clicks = []
    h.review.with_download.clicked.connect(lambda: clicks.append(True))
    assert not call(bridge, 'confirm_processing', {'digest': 'none', 'confirm': True, 'download_when_ready': True})['ok']
    h._reviewed = dict(definitions=[{'job_type': 'INSAR_ISCE_BURST', 'job_parameters': {'granules': ['a', 'b']}}],
                      cost=5, user={'remaining_credits': 100, 'user_id': 'private-user'}, cookie='SECRET_COOKIE',
                      account='private-account', project=bridge.window.project, generation=1)
    review = bridge.review()
    assert 'SECRET_COOKIE' not in json.dumps(review)
    assert 'private-user' not in json.dumps(review)
    assert not call(bridge, 'confirm_processing', {'digest': review['digest'], 'confirm': False, 'download_when_ready': True})['ok']
    h._reviewed['cost'] = 6
    assert not call(bridge, 'confirm_processing', {'digest': review['digest'], 'confirm': True, 'download_when_ready': True})['ok']
    current = bridge.review()
    assert call(bridge, 'confirm_processing', {'digest': current['digest'], 'confirm': True, 'download_when_ready': True})['ok']
    assert clicks == [True]


def test_status_and_catalog_do_not_export_account_or_download_credentials(bridge):
    research = bridge.w.research
    research.records = [dict(id='one', name='one.zip', path='local.zip', status='Complete',
                             catalog_url='https://host/file?secret=PASSWORD', cookie='SECRET_COOKIE')]
    research.native.search_result = {'features': [{'properties': {
        'fileID': 'burst-one', 'url': 'https://host?token=PASSWORD', 'startTime': '2016-07-15',
        'burst': {'fullBurstID': '046_097507_IW3'}}}]}
    values = [call(bridge, 'status'), call(bridge, 'catalog', {'kind': 'downloads'}), call(bridge, 'catalog', {'kind': 'results'})]
    assert all(v['ok'] for v in values), values
    serialized = json.dumps(values)
    assert 'PASSWORD' not in serialized and 'SECRET_COOKIE' not in serialized and 'private-account' not in serialized
    assert '046_097507_IW3' in serialized


def test_status_explains_async_failures_without_signed_url_credentials(bridge):
    bridge.w.research.native.status = QLabel('ASF search failed: https://example.test/search?token=PRIVATE_SEARCH_TOKEN')
    bridge.w.research.hyp3.status = QLabel('Processing is waiting for account authentication.')
    bridge.w.research.summary.setText('Download retry pending: https://example.test/data?signature=PRIVATE_SIGNATURE')
    bridge.w.scan_status = QLabel('Check Data: missing unwrapped phase files.')
    result = call(bridge, 'status')
    assert result['ok'], result
    status = result['result']['workflow_status']
    assert 'ASF search failed' in status['search']
    assert 'waiting for account' in status['processing']
    assert 'missing unwrapped phase' in status['input']
    assert 'PRIVATE_SEARCH_TOKEN' not in json.dumps(status)
    assert 'PRIVATE_SIGNATURE' not in json.dumps(status)


def test_automatic_spatial_reference_preserves_other_science_options(bridge):
    bridge.w.extra_cfg.setPlainText('mintpy.reference.yx = 10,20\nmintpy.reference.lalo = 38,139\n'
                                   'mintpy.reference.minCoherence = 0.85\nmintpy.troposphericDelay.method = no')
    assert not bridge.reference_is_auto()
    assert not call(bridge, 'run_analysis')['ok']
    result = call(bridge, 'configure_analysis', {'auto_reference': True, 'memory_gib': 4})
    assert result['ok'], result
    assert bridge.reference_is_auto()
    text = bridge.w.extra_cfg.toPlainText()
    assert 'mintpy.reference.minCoherence = 0.85' in text
    assert 'mintpy.troposphericDelay.method = no' in text


def test_window_screenshot_stays_in_session_directory(bridge):
    result = call(bridge, 'screenshot')
    assert result['ok'], result
    assert Path(result['result']['path']).is_file()
    assert Path(result['result']['path']).parent == bridge.screenshots
    assert not call(bridge, 'screenshot', {'path': '../../escape.png'})['ok']


def test_analysis_parameters_use_the_real_parameter_validation(bridge):
    result = call(bridge, 'configure_analysis', {'auto_reference': True, 'parameters': {
        'mintpy.networkInversion.minTempCoh': 0.7, 'mintpy.networkInversion.maskDataset': 'coherence',
        'mintpy.reference.minCoherence': 0.85}})
    assert result['ok'], result
    assert result['result']['mintpy_parameters']['mintpy.networkInversion.minTempCoh'] == '0.7'
    before = bridge.w.extra_cfg.toPlainText()
    for invalid in ({'mintpy.reference.yx': '10,20'}, {'mintpy.networkInversion.minTempCoh': 2},
                    {'mintpy.load.unwFile': 'outside'}, {'mintpy.troposphericDelay.method': 'arbitrary'}):
        assert not call(bridge, 'configure_analysis', {'auto_reference': True, 'parameters': invalid})['ok']
        assert bridge.w.extra_cfg.toPlainText() == before


def test_expired_lease_disconnects_and_blocks_mutations_but_not_status(bridge):
    bridge.lease_deadline = time.monotonic() - 1
    status = call(bridge, 'status')
    assert status['ok'] and not status['result']['agent_connection']['connected']
    result = call(bridge, 'connect_engine')
    assert not result['ok'] and result['error_code'] == 'lease_required'
    assert bridge.w.catalog_loading is False


def test_two_agents_hold_leases_together_and_release_independently(bridge):
    first = bridge.client_id
    assert not call(bridge, 'heartbeat', client_id='other')['ok']
    other = call(bridge, 'agent_connect', {'client_id': 'other', 'name': 'Claude'}, client_id='other')
    assert other['ok'] and set(other['result']['clients']) == {first, 'other'}
    assert call(bridge, 'heartbeat', client_id='other')['ok']
    assert call(bridge, 'heartbeat')['result']['seconds_remaining'] > 59
    # Releasing one keeps the other connected.
    assert call(bridge, 'agent_disconnect', client_id='other')['ok']
    assert bridge.has_lease(first) and not bridge.has_lease('other')
    assert call(bridge, 'heartbeat')['ok']
    assert call(bridge, 'agent_disconnect')['ok']
    assert not bridge.connection_state()['connected']
    for i in range(4):
        assert call(bridge, 'agent_connect', {'client_id': f'c{i}', 'name': 'agent'}, client_id=f'c{i}')['ok']
    assert call(bridge, 'agent_connect', {'client_id': 'c9', 'name': 'agent'}, client_id='c9')['error_code'] == 'lease_conflict'


def test_one_expired_lease_does_not_disconnect_the_other(bridge):
    first = bridge.client_id
    assert call(bridge, 'agent_connect', {'client_id': 'other', 'name': 'Claude'}, client_id='other')['ok']
    bridge.leases['other']['deadline'] = time.monotonic() - 1
    assert bridge.connection_state()['connected'] and bridge.has_lease(first)
    assert bridge.lease_reason('other') == 'lease_expired' and bridge.lease_reason(first) != 'lease_expired'


def test_disabled_feature_rotates_token_and_rejects_connections(bridge):
    old_token = bridge.token
    bridge.set_enabled(False)
    assert bridge.token != old_token and not bridge.connection_state()['connected']
    assert call(bridge, 'status', token=old_token)['error_code'] == 'unauthorized'
    assert call(bridge, 'ui_snapshot')['error_code'] == 'control_disabled'
    assert call(bridge, 'ui_history')['error_code'] == 'control_disabled'
    assert set(call(bridge, 'status')['result']) == {'agent_connection', 'observation_enabled'}
    assert call(bridge, 'agent_connect', {'client_id': 'test-client', 'name': 'Test agent'})['error_code'] == 'control_disabled'
    bridge.set_enabled(True)
    assert not bridge.connection_state()['connected']
    assert call(bridge, 'agent_connect', {'client_id': 'test-client', 'name': 'Test agent'})['ok']


def test_describe_covers_every_command_without_leaking_token(bridge):
    bridge.revoke()
    result = call(bridge, 'describe')
    assert result['ok']
    protocol = result['result']
    assert set(protocol['commands']) == set(bridge.commands)
    assert protocol['commands']['configure_search']['args']['required'] == ['area', 'start', 'end']
    assert protocol['commands']['confirm_processing']['lease_required']
    assert not protocol['commands']['status']['lease_required']
    assert bridge.token not in json.dumps(protocol)


def test_real_window_integration_without_network_or_user_settings(tmp_path):
    env = dict(os.environ, QT_QPA_PLATFORM='offscreen', SATELLITE_STUDIO_PROJECT_ROOT=str(tmp_path / 'projects'),
               LOCALAPPDATA=str(tmp_path / 'local'), APPDATA=str(tmp_path / 'roaming'), PYTHONIOENCODING='utf-8',
               SATELLITE_STUDIO_AGENT_CONTROL_DISABLED='1')
    subprocess.run([sys.executable, str(Path(__file__).resolve()), '--real-window', str(tmp_path)],
                   env=env, check=True, timeout=55)


def exercise_real_window(root):
    from PySide6.QtCore import QCoreApplication, QThreadPool
    QCoreApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)
    QSettings.setDefaultFormat(QSettings.Format.IniFormat)
    for scope in (QSettings.Scope.UserScope, QSettings.Scope.SystemScope):
        QSettings.setPath(QSettings.Format.IniFormat, scope, str(root / 'settings'))
    from satellite_studio_v4.app.window import Window
    from satellite_studio_v4.core.main_window import MainWindow
    from satellite_studio_v4.core.area_dialog import AreaMap
    from satellite_studio_v4.platform.data_research import DataResearch
    # Disable only external I/O; all controls, routing and command handlers are real.
    MainWindow.auto_connect = lambda self: None
    DataResearch.ensure_profile = lambda self: None
    DataResearch.refresh_downloads = lambda self, **options: None
    AreaMap.refresh_tiles = lambda self: None
    app = QApplication([])
    window = Window(QSettings(str(root / 'ui.ini'), QSettings.Format.IniFormat))
    window.show()
    control = LiveControl(window, root / 'control', root / 'projects', sys.executable)
    control.timer.stop()
    assert call(control, 'status')['result']['page'] == 'home'
    assert call(control, 'agent_connect', {'client_id': 'test-client', 'name': 'Integration test', 'mode': 'assist'})['ok']
    result = call(control, 'create_project', {'name': 'niigata-integration'})
    assert result.get('error_code') == 'project_editor_required', result
    window.create_project('niigata-integration', str(root / 'projects'))
    result = call(control, 'configure_search', dict(area='138.95,37.84,139.15,37.98',
                  start='2016-07-15', end='2019-07-14', direction='DESCENDING', relative_orbit=46))
    assert result['ok'], result
    native = window.insar.research.native
    features = [dict(properties=dict(fileID='test-' + str(i), sceneName='test-' + str(i),
                    processingLevel='BURST', flightDirection='DESCENDING', polarization='VV',
                    startTime='2016-07-' + str(15 + i) + 'T00:00:00Z', pathNumber=46,
                    burst={'fullBurstID': '046_097507_IW3'})) for i in range(2)]
    native.search_result = {'features': features}
    native.fill_products(native.results, features)
    result = call(control, 'select_results', {'ids': ['test-0']})
    assert result['ok'], result
    native.stack_result = {'features': features}
    native.fill_products(native.stack_table, features)
    result = call(control, 'select_stack', {'ids': ['test-0', 'test-1']})
    assert result['ok'], result
    result = call(control, 'configure_network', {'max_days': 48, 'max_metres': 150, 'looks': '5x1'})
    assert result['ok'], result
    result = call(control, 'configure_analysis', {'auto_reference': True, 'memory_gib': 4,
                  'parameters': {'mintpy.networkInversion.minTempCoh': 0.7}})
    assert result['ok'], result
    assert result['result']['mintpy_parameters']['mintpy.networkInversion.minTempCoh'] == '0.7'
    result = call(control, 'catalog', {'kind': 'results'})
    assert result['ok'] and result['result']['total'] == 2, result
    app.processEvents()
    for command in ('status', 'ui_snapshot', 'screenshot'):
        result = call(control, command)
        if command == 'ui_snapshot' and not result['ok']:
            control.surface.snapshot({})
        assert result['ok'], result
    for page in ('input', 'results', 'research'):
        result = call(control, 'navigate', {'page': page})
        assert result['ok'], result
    window.insar.research.shutdown()
    from satellite_studio_v4.platform.persistence import flush
    flush()
    QThreadPool.globalInstance().waitForDone(5000)
    print('REAL_WINDOW_LIVE_CONTROL_PASS')


if __name__ == '__main__' and '--real-window' in sys.argv:
    source = Path(__file__).resolve().parents[1]
    sys.path[:0] = [str(source), str(source / 'vendor')]
    exercise_real_window(Path(sys.argv[-1]))
