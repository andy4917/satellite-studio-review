"""Guided searches keep prior results on a failed retry and raw ASF data on success."""
import json
import re
import time
from threading import Event

import pytest
from PySide6.QtCore import Qt, QEvent, QPoint
from PySide6.QtGui import QHelpEvent
from PySide6.QtWidgets import QApplication, QStyleOptionViewItem, QToolTip

from satellite_studio_v4.platform import native_research as native
from satellite_studio_v4.platform.project import Project


def until(app, ready):
    deadline = time.monotonic() + 8
    while not ready():
        app.processEvents()
        time.sleep(.005)
        assert time.monotonic() < deadline, 'Qt catalog operation timed out'


@pytest.fixture
def panel(tmp_path):
    app = QApplication.instance() or QApplication([])
    widget = native.NativeResearch()
    widget.bind_project(Project.create(tmp_path/'project','Catalog QA','insar'))
    widget.area.setText('126.7052,37.456')
    yield app, widget
    widget.close()
    widget.deleteLater()
    app.processEvents()


def test_original_records_are_usable_and_metadata_is_formatted_on_hover(panel, monkeypatch):
    _, widget = panel
    feature = dict(properties=dict(sceneName='ORIGINAL_ASCENDING_ID', fileID='unique',
                                   flightDirection='ASCENDING', footprintInfo='<raw>'))
    with monkeypatch.context() as patch:
        def should_be_lazy(*args, **kwargs):
            pytest.fail('Catalog metadata was formatted before a hover')
        patch.setattr(native.json, 'dumps', should_be_lazy)
        widget.fill_products(widget.results, [feature])
    item = widget.results.topLevelItem(0)
    assert item.text(0) == feature['properties']['sceneName']
    assert item.data(0, Qt.UserRole) == feature
    item.setSelected(True)
    assert widget.selected(widget.results) == [feature]

    captured = []
    monkeypatch.setattr(QToolTip, 'showText', lambda point, text, view: captured.append(text))
    help_event = QHelpEvent(QEvent.ToolTip, QPoint(1, 1), QPoint(1, 1))
    index = widget.results.model().index(0, 0)
    assert widget.results.itemDelegate().helpEvent(help_event, widget.results, QStyleOptionViewItem(), index)
    assert 'unique' in captured[0] and '&lt;raw&gt;' in captured[0]


def test_search_and_stack_retries_preserve_results_and_reenable_controls(panel, monkeypatch):
    app, widget = panel
    first, second = [dict(properties=dict(sceneName=name, fileID=name)) for name in ('first', 'second')]
    monkeypatch.setattr(native.asf, 'search', lambda filters: dict(features=[first], filters=filters, limited=False))
    widget.search_button.click()
    until(app, lambda: not widget.busy)
    widget.results.topLevelItem(0).setSelected(True)
    monkeypatch.setattr(native.asf, 'stack', lambda seed, filters: dict(reference='first', features=[first], observations=[]))
    widget.stack_button.click()
    until(app, lambda: not widget.busy)
    assert widget.selected(widget.stack_table) == [first]

    gate = Event()
    def unavailable(*args):
        gate.wait(12)
        raise ValueError('simulated service outage')
    monkeypatch.setattr(native.asf, 'search', unavailable)
    monkeypatch.setattr(native.asf, 'stack', unavailable)
    before = (widget.project.root/'working/research-plan.json').read_bytes()
    widget.stack_button.click()
    try:
        assert widget.busy and not widget.stack_button.isEnabled()
        # A busy Windows event loop may skip the first second entirely.
        until(app, lambda: widget.busy and re.search(r'[1-9]\d*(?: s elapsed|초 경과)', widget.status.text()))
        assert widget.stack_result['reference'] == 'first'
    finally:
        gate.set()
    until(app, lambda: not widget.busy)
    assert 'outage' in widget.status.text() and widget.stack_button.isEnabled()
    widget.search_button.click()
    until(app, lambda: not widget.busy)
    assert widget.selected(widget.results) == [first] and widget.selected(widget.stack_table) == [first]
    assert (widget.project.root/'working/research-plan.json').read_bytes() == before
    assert not widget._progress_timer.isActive()

    monkeypatch.setattr(native.asf, 'search', lambda filters: dict(features=[second], filters=filters, limited=False))
    widget.search_button.click()
    until(app, lambda: not widget.busy)
    assert widget.results.topLevelItem(0).data(0, Qt.UserRole) == second
    assert widget.stack_table.topLevelItemCount() == 0 and widget.stack_result is None
    saved = json.loads((widget.project.root/'working/research-plan.json').read_text('utf8'))
    assert saved['search']['features'] == [second] and saved['stack'] is None
