"""The saved map, last issued query and displayed ASF results have different lifetimes."""
import json
from time import monotonic, sleep

import pytest
from PySide6.QtCore import QDate
from PySide6.QtWidgets import QApplication

from satellite_studio_v4.platform import native_research as native
from satellite_studio_v4.platform.project import Project


@pytest.fixture
def panel():
    app = QApplication.instance() or QApplication([])
    widget = native.NativeResearch()
    yield app, widget
    widget.deleteLater()
    app.processEvents()


def wait(app, widget):
    deadline = monotonic() + 5
    while widget._loading_filters or widget.busy:
        app.processEvents()
        sleep(.002)
        assert monotonic() < deadline


def legacy(project, area='126.64,37.43'):
    filters = dict(area=native.asf.area_wkt(area), product='BURST', start='2025-11-05', end='2026-11-05',
                   limit=712, relativeOrbit='32', flightDirection='ASCENDING', polarization='VV+VH')
    plan = project.root / 'working/research-plan.json'
    plan.write_text(json.dumps({'search': {'filters': filters, 'features': [{'stale': True}]}}), encoding='utf-8')
    return filters, plan


def test_legacy_restores_full_conditions_before_search_and_new_project_resets_them(panel, tmp_path, monkeypatch):
    app, widget = panel
    project = Project.create(tmp_path / 'dcre', 'DCRE')
    expected, plan = legacy(project)
    project.data['research'] = {'search_aoi': expected['area']}
    project.save()
    original = project.path.read_bytes(), plan.read_bytes()
    queries = []
    def lookup(filters):
        queries.append(dict(filters))
        return dict(filters=filters, features=[], limited=False)
    monkeypatch.setattr(native.asf, 'search', lookup)
    widget.bind_project(project)
    wait(app, widget)
    assert widget.criteria() == expected and widget.results.topLevelItemCount() == 0
    assert widget.looks.findData('5x1') >= 0 and not widget.geometry.isEnabled()
    assert widget.polarization.currentText() == 'VV or VH (separate bursts)'
    assert queries == [] and (project.path.read_bytes(), plan.read_bytes()) == original
    widget.search_button.click()
    wait(app, widget)
    assert queries == [expected]
    assert Project.open(project.path).data['research']['search_filters'] == expected
    widget.bind_project(Project.create(tmp_path / 'new', 'New'))
    assert widget.product.currentData() == 'SLC' and widget.polarization.currentData() == ''
    assert widget.area.text() == widget.track.text() == '' and widget.direction.currentIndex() == 0
    assert widget.limit.value() == 500 and widget.end.date() == QDate.currentDate()
    assert widget.start.date() == QDate.currentDate().addYears(-1)
    assert widget.looks.findData('5x1') < 0 and widget.geometry.isEnabled()


@pytest.mark.parametrize('new_area', ['', '126.7,37.4'])
def test_cleared_or_changed_legacy_area_never_revives_stale_filters(panel, tmp_path, new_area):
    app, widget = panel
    project = Project.create(tmp_path / 'test', 'Test')
    legacy(project)
    project.data['research'] = {'search_aoi': new_area}
    widget.bind_project(project)
    wait(app, widget)
    assert widget.product.currentData() == 'SLC' and widget.area.text() == new_area


def test_failed_attempt_persists_only_valid_submitted_criteria_and_preserves_previous_results(panel, tmp_path, monkeypatch):
    app, widget = panel
    project = Project.create(tmp_path / 'test', 'Test')
    previous, plan = legacy(project)
    original_plan = plan.read_bytes()
    widget.bind_project(project)
    wait(app, widget)
    assert widget.criteria() == previous
    widget.limit.setValue(333)
    attempted = widget.criteria()
    def failed(filters):
        raise ValueError('Simulated failure')
    monkeypatch.setattr(native.asf, 'search', failed)
    widget.search_button.click()
    wait(app, widget)
    assert Project.open(project.path).data['research']['search_filters'] == attempted
    assert plan.read_bytes() == original_plan
    widget.limit.setValue(999)
    widget.start.setDate(widget.end.date().addDays(1))
    widget.search_button.click()
    assert Project.open(project.path).data['research']['search_filters'] == attempted
    widget.area.setText('127,37')
    widget.area.editingFinished.emit()
    widget.bind_project(Project.open(project.path))
    assert widget.criteria() == dict(attempted, area=native.asf.area_wkt('127,37'))


def test_corrupt_old_snapshot_and_stale_callbacks_leave_search_usable(panel, tmp_path, monkeypatch):
    _, widget = panel
    project = Project.create(tmp_path / 'old', 'Old')
    expected, plan = legacy(project)
    callbacks = []
    monkeypatch.setattr(native, 'background', lambda work, done, failed: callbacks.append((work, done, failed)))
    widget.bind_project(project)
    assert not widget.search_button.isEnabled()
    callbacks[0][1](dict(expected, area='POLYGON (not coordinates)'))
    assert widget.search_button.isEnabled() and widget.product.currentData() == 'SLC'
    widget.bind_project(Project.open(project.path))
    widget.limit.setValue(34)
    callbacks[1][1](expected)
    assert widget.limit.value() == 34 and widget.search_button.isEnabled()
    widget.bind_project(Project.open(project.path))
    widget.bind_project(Project.create(tmp_path / 'next', 'Next'))
    callbacks[2][1](expected)
    assert widget.product.currentData() == 'SLC' and widget.search_button.isEnabled()
    plan.write_text('{', encoding='utf-8')
    widget.bind_project(Project.open(project.path))
    with pytest.raises(ValueError):
        callbacks[3][0]()
    callbacks[3][2]('malformed')
    assert widget.search_button.isEnabled() and not widget.busy
