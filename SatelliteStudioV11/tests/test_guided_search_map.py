"""A map selection must become one exact, reusable ASF search geometry."""
import time
import threading
import pytest
from pyproj import Transformer
from shapely import wkt
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QPushButton, QTabWidget, QWidget
from satellite_studio_v4.app import map_canvas, map_controls
from satellite_studio_v4.platform import native_research as native
from satellite_studio_v4.platform.project import Project


def until(app, predicate):
    timeout = time.monotonic() + 6
    while not predicate():
        app.processEvents(); time.sleep(.003)
        assert time.monotonic() < timeout, 'Timed out waiting for the catalog UI'
    app.processEvents()


@pytest.fixture
def ui(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(map_canvas.ProviderGeoRasterCanvas, 'pump', lambda self: None)
    for module in (map_canvas, map_controls):
        monkeypatch.setattr(module, 'vworld_api_key', lambda: 'fixture-key')
    panel = native.NativeResearch()
    project = Project.create(tmp_path/'project', 'Search area QA')
    project.data['research'] = {'existing_key': 'keep'}
    panel.bind_project(project)
    tabs = QTabWidget()
    tabs.addTab(QWidget(), 'Website')
    tabs.addTab(panel.map_page, 'Map search')
    tabs.addTab(panel, 'Search results')
    panel.show_results_requested.connect(lambda: tabs.setCurrentWidget(panel))
    tabs.resize(1000, 720); tabs.show()
    app.processEvents()
    assert panel.map_page.map_view is None
    yield app, panel, project, tabs
    tabs.close(); tabs.deleteLater(); app.processEvents()


def open_map(app, panel, tabs):
    tabs.setCurrentWidget(panel.map_page)
    until(app, lambda: panel.map_page.map_view is not None and panel.map_page.map_view.isVisible())
    return panel.map_page.map_view


def lonlat(canvas, pixel):
    point = canvas.mapToScene(pixel)
    return Transformer.from_crs(3857, 4326, always_xy=True).transform(point.x(), -point.y())


@pytest.mark.parametrize('mode', ['point', 'area'])
def test_map_provider_pan_zoom_and_search_share_geometry(ui, monkeypatch, mode):
    app, panel, project, tabs = ui
    calls = []
    def search(filters):
        calls.append(filters)
        return dict(features=[], filters=filters, limited=False)
    monkeypatch.setattr(native.asf, 'search', search)
    panel.area.setText('126.7052,37.456')
    dialog = open_map(app, panel, tabs)
    view = dialog.map
    assert {dialog.providers.combo.itemData(i) for i in range(dialog.providers.combo.count())} == {'osm','vworld'}
    center = view.viewport().rect().center()
    position = view.mapToScene(center)
    zoom = view.transform().m11()
    dialog.providers.combo.setCurrentIndex(dialog.providers.combo.findData('vworld'))
    app.processEvents()
    assert view.provider == 'vworld' and view.mapToScene(center) == position and view.transform().m11() == zoom
    dialog.findChild(QPushButton,'asfMap_pan').click()
    target = center + QPoint(48, 33)
    QTest.mousePress(view.viewport(),Qt.LeftButton,Qt.NoModifier,center)
    QTest.mouseMove(view.viewport(),target,8)
    QTest.mouseRelease(view.viewport(),Qt.LeftButton,Qt.NoModifier,target)
    assert view.mapToScene(center) != position
    wheel = QWheelEvent(QPointF(center),QPointF(view.viewport().mapToGlobal(center)),
                        QPoint(),QPoint(0,120),Qt.NoButton,Qt.NoModifier,Qt.NoScrollPhase,False)
    QApplication.sendEvent(view.viewport(), wheel)
    assert view.transform().m11() > zoom
    dialog.findChild(QPushButton,'asfMap_'+mode).click()
    if mode == 'area':
        a = center + QPoint(57,46); b = center - QPoint(41,29)
        east, south = lonlat(view, a); west, north = lonlat(view, b)
        expected = (west,south,east,north)
        QTest.mousePress(view.viewport(),Qt.LeftButton,Qt.NoModifier,a)
        QTest.mouseMove(view.viewport(),b,8)
        QTest.mouseRelease(view.viewport(),Qt.LeftButton,Qt.NoModifier,b)
    else:
        x,y = lonlat(view, target); expected = (x,y,x,y)
        QTest.mouseClick(view.viewport(),Qt.LeftButton,Qt.NoModifier,target)
    app.processEvents()
    assert not calls and tabs.currentWidget() is panel.map_page
    assert project.data['research']['search_aoi'] == panel.area.text()
    panel.search_button.click()
    until(app, lambda: len(calls)==1 and not panel.busy)
    assert tabs.currentWidget() is panel and not view.basemap and not view.pending
    assert wkt.loads(calls[0]['area']).bounds == pytest.approx(expected, abs=1e-10)
    assert panel.search_result['filters']['area'] == calls[0]['area']
    reopened = Project.open(project.path)
    assert reopened.data['research'] == {
        'existing_key': 'keep', 'search_aoi': calls[0]['area'], 'search_filters': calls[0],
    }
    panel.bind_project(reopened)
    assert panel.area.text() == calls[0]['area'] and len(calls)==1
    again = open_map(app, panel, tabs)
    assert again._initial_extent is not None
    tabs.setCurrentWidget(panel); app.processEvents()
    assert len(calls)==1 and panel.area.text()==calls[0]['area']


def test_manual_multipolygon_and_late_result_cannot_replace_new_search(ui, monkeypatch):
    app, panel, project, tabs = ui
    gate = threading.Event()
    started = threading.Event()
    old_done = threading.Event()
    first = 'MULTIPOLYGON (((126 37,126.1 37,126.1 37.1,126 37)),((127 37,127.1 37,127.1 37.1,127 37)))'
    def search(filters):
        if filters['area'].startswith('MULTIPOLYGON'):
            started.set()
            gate.wait(5)
            old_done.set()
        return dict(features=[], filters=filters, limited=False)
    monkeypatch.setattr(native.asf,'search',search)
    panel.area.setText(first); panel.search_button.click()
    until(app, started.is_set)
    assert wkt.loads(project.data['research']['search_aoi']).equals(wkt.loads(first))
    dialog = open_map(app, panel, tabs)
    assert len([i for i in dialog.map.scene().items() if i.zValue() == 12]) == 2
    app.processEvents()
    panel.area.setText('126.7052,37.456')
    assert not panel.busy and panel.search_button.isEnabled()
    panel.search_button.click()
    until(app, lambda: not panel.busy and panel.search_result is not None)
    latest = panel.search_result['filters']['area']
    gate.set(); until(app, old_done.is_set)
    for _ in range(20):
        app.processEvents(); time.sleep(.002)
    assert panel.search_result['filters']['area'] == project.data['research']['search_aoi'] == latest


def test_project_and_page_change_release_tiles_and_reset_selection(ui, tmp_path):
    app, panel, _, tabs = ui
    visible = open_map(app, panel, tabs)
    panel.set_map_area('POINT (126 37)')
    assert visible._initial_extent is not None
    project = Project.create(tmp_path/'another', 'Other project')
    panel.bind_project(project)
    app.processEvents()
    assert panel.area.text() == '' and visible._initial_extent is None
    assert not visible.map.pending
    tabs.setCurrentWidget(panel)
    assert not visible.map.basemap and not visible.map.pending and not visible.map.timer.isActive()
    tabs.setCurrentWidget(panel.map_page)
    app.processEvents()
    assert visible.map.basemap and visible.map.isVisible()


def test_invalid_manual_area_keeps_user_on_map_and_valid_polygon_saves_on_edit(ui):
    app, panel, project, tabs = ui
    visible = open_map(app, panel, tabs)
    panel.area.setText('126 37 127 38')
    panel.area.editingFinished.emit()
    assert wkt.loads(project.data['research']['search_aoi']).area == pytest.approx(1)
    assert len(visible._overlays) == 1
    panel.area.setText('bad')
    panel.search_button.click()
    assert tabs.currentWidget() is panel.map_page and panel.map_feedback.text() and not panel.busy
