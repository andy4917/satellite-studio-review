"""Regression checks for ASF catalog selection, pair display and project ownership."""
from datetime import date, timedelta
from time import monotonic, sleep

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from satellite_studio_v4.platform import native_research as native
from satellite_studio_v4.platform.data_research import DataResearch
from satellite_studio_v4.platform.project import Project


def scene(index):
    when = date(2024, 1, 1) + timedelta(days=index)
    return {
        'properties': dict(sceneName=f'scene{index}', fileID=f'scene{index}-SLC',
                           startTime=when.isoformat() + 'T00:00:00Z', polarization='VV+VH',
                           temporalBaseline=index, perpendicularBaseline=index),
        'geometry': {'type': 'Polygon', 'coordinates': [[[0, 0], [0, 1], [1, 1], [1, 0], [0, 0]]]},
    }


def wait(app, panel):
    deadline = monotonic() + 5
    while panel.busy:
        app.processEvents()
        assert monotonic() < deadline
        sleep(.002)


@pytest.fixture
def panel():
    app = QApplication.instance() or QApplication([])
    widget = native.NativeResearch()
    yield app, widget
    widget.close()
    widget.deleteLater()
    app.processEvents()


def build_preview(app, widget, features, channel='VV'):
    widget.stack_result = {'features': features}
    widget.fill_products(widget.stack_table, features, baseline=True)
    widget.stack_table.selectAll()
    widget.days.setText('365')
    widget.metres.setText('100')
    widget.channel.setCurrentText(channel)
    widget.build_pairs(False)
    wait(app, widget)


def test_search_submits_stable_polarization_even_when_product_label_changes(panel):
    _, widget = panel
    widget.area.setText('126.637,37.434')
    widget.polarization.setCurrentIndex(widget.polarization.findData('VV+VH'))
    assert widget.polarization.currentText() == 'VV+VH'
    widget.product.setCurrentIndex(widget.product.findData('BURST'))
    assert widget.polarization.currentText() == 'VV or VH (separate bursts)'
    assert widget.criteria()['polarization'] == 'VV+VH'
    widget.product.setCurrentIndex(widget.product.findData('SLC'))
    assert widget.polarization.currentText() == 'VV+VH'
    assert widget.criteria()['polarization'] == 'VV+VH'


def test_changing_reference_invalidates_old_actions_even_if_new_stack_fails(panel, monkeypatch):
    app, widget = panel
    first, second, other = (scene(i) for i in (0, 12, 24))
    widget.search_result = {'features': [first, other], 'filters': {}}
    widget.fill_products(widget.results, [first, other])
    widget.results.setCurrentItem(widget.results.topLevelItem(0))
    build_preview(app, widget, [first, second])
    widget.pairs.selectAll()
    assert widget.process_selected_button.isEnabled()
    sent = []
    widget.processing_requested.connect(lambda *args: sent.append(args))

    widget.results.setCurrentItem(widget.results.topLevelItem(1))
    def unavailable(*args):
        raise ValueError('stack lookup failed')
    monkeypatch.setattr(native.asf, 'stack', unavailable)
    widget.stack_button.click()
    wait(app, widget)

    assert 'lookup failed' in widget.status.text()
    assert widget.stack_result is None and widget.network is None
    assert widget.stack_table.topLevelItemCount() == widget.pairs.topLevelItemCount() == 0
    assert not widget.process_selected_button.isEnabled() and not widget.download_button.isEnabled()
    widget.process_selected()
    assert not sent


def test_pair_table_keeps_raw_ids_out_of_global_translation_and_batches_inserts(panel):
    app, widget = panel
    inserts = []
    widget.pairs.model().rowsInserted.connect(lambda _, start, end: inserts.append((start, end)))
    build_preview(app, widget, [scene(i) for i in range(30)])
    assert inserts == [(0, 434)]
    assert widget.pairs.property('localeKeep') and widget.pairs.header().property('localeKeep')
    first = widget.pairs.topLevelItem(0)
    assert first.text(5) == 'scene0-SLC → scene1-SLC'
    assert first.data(0, Qt.UserRole) == widget.network['pairs'][0]


def test_processing_options_follow_product_and_crosspol_preview_stays_available(panel):
    app, widget = panel
    assert widget.looks.findData('5x1') < 0
    widget.product.setCurrentIndex(widget.product.findData('BURST'))
    widget.looks.setCurrentIndex(widget.looks.findData('5x1'))
    assert widget.looks.currentData() == '5x1'
    widget.product.setCurrentIndex(widget.product.findData('SLC'))
    assert widget.looks.findData('5x1') < 0 and widget.looks.currentData() is None

    build_preview(app, widget, [scene(0), scene(12)], channel='VH')
    widget.pairs.selectAll()
    assert widget.pairs.topLevelItemCount() == 1 and widget.download_button.isEnabled()
    sent = []
    widget.processing_requested.connect(lambda *args: sent.append(args))
    widget.process_selected_button.click()
    assert 'VV' in widget.status.text() and 'HH' in widget.status.text() and not sent
    widget.pair_button.click()
    assert not widget.busy and 'VH' in widget.status.text() and not sent


def test_second_project_window_can_search_without_overwriting_project_or_pair_plan(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(DataResearch, 'ensure_profile', lambda self: None)
    monkeypatch.setattr(native.asf, 'search', lambda filters: dict(features=[], filters=filters, limited=False))
    primary, secondary = DataResearch(), DataResearch()
    project = Project.create(tmp_path/'project', 'AOI writers')
    try:
        primary.bind_project(project)
        secondary.bind_project(Project.open(project.path))
        assert primary.native.project_writable and not secondary.native.project_writable
        primary.native.area.setText('126.7,37.4')
        primary.native.search_button.click()
        wait(app, primary.native)
        project.register_dataset({'path': str(tmp_path/'new.tif')})
        before = project.path.read_bytes()
        plan = project.root/'working/research-plan.json'
        original_plan = plan.read_bytes()

        widget = secondary.native
        widget.area.setText('127.7,37.5')
        widget.area.editingFinished.emit()
        widget.search_button.click()
        wait(app, widget)
        assert widget.search_result['filters']['area'] == native.asf.area_wkt('127.7,37.5')
        assert plan.read_bytes() == original_plan and project.path.read_bytes() == before
        assert len(Project.open(project.path).data['datasets']) == 1
    finally:
        for owner in (secondary, primary):
            owner.shutdown()
            owner.close()
            owner.deleteLater()
        app.processEvents()
