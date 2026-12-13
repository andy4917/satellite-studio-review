import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from types import SimpleNamespace
import numpy as np
import pytest
from PySide6.QtCore import Qt, QPoint, QPointF
from PySide6.QtGui import QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLineEdit
from satellite_studio_v4.input.spatial_view import install
from satellite_studio_v4.platform.spatial.workspace import SpatialWorkspace
from satellite_studio_v4.platform.spatial.acceptance import fixture_inputs


@pytest.fixture(scope='module')
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def workspace(app, tmp_path, monkeypatch):
    w = SpatialWorkspace(SimpleNamespace(viewer=None))
    install(w)
    monkeypatch.setattr(w.v2_map.canvas, 'pump', lambda: None)
    w.v2_map.basemap.setChecked(False)
    w.resize(1500, 950)
    w.show()
    w.layer = fixture_inputs(tmp_path)['layer']
    w.layer.valid[2, 3] = False
    w.draw_map()
    app.processEvents()
    w.v2_map.canvas.fit()
    yield w
    w.v2_map.canvas.clear_data()
    w.close()
    w.deleteLater()
    app.processEvents()


def test_primary_tab_is_free_map_without_matplotlib_frame(workspace):
    w = workspace
    assert w.detail.currentIndex() == 0
    assert w.detail.widget(0).isAncestorOf(w.v2_map)
    assert w.v2_map.isVisible() and w.canvas.isHidden() and w.toolbar.isHidden()
    assert not any('2D' in w.detail.tabText(i) for i in range(w.detail.count()))
    assert w.v2_map.canvas.viewport().height() > 400
    count = w.detail.count()
    install(w)
    assert w.detail.count() == count


def test_masks_rgba_and_native_pixel_locations_preserved(workspace):
    w = workspace
    payload = w.v2_map.payload
    image = w.figure.axes[0].images[0]
    np.testing.assert_array_equal(payload['rendered_rgba'], image.to_rgba(image.get_array(), bytes=True))
    assert np.isnan(payload['values'][2,3])
    assert payload['rendered_rgba'][2,3,3] == 0
    for r, c in [(0,0),(2,3),(7,7)]:
        assert w.v2_map.canvas.source_cell(w.v2_map.canvas.source_point(r,c)) == (r,c)
    tr = w.layer.grid['transform']
    assert payload['transform'] * (.5,.5) == (tr[0]+tr[2]/2, tr[1]+tr[3]/2)
    w.invalid.setCurrentIndex(1)
    assert w.v2_map.payload['rendered_rgba'][2,3,3] == 255
    w.display.setCurrentIndex(1)
    assert w.v2_map.payload['values'][2,3] == w.layer.values[2,3]


def test_drag_wheel_and_redraw_preserve_viewport(workspace, app):
    w = workspace
    canvas = w.v2_map.canvas
    viewport = canvas.viewport()
    start = viewport.rect().center()
    before = canvas.mapToScene(start)
    QTest.mousePress(viewport, Qt.LeftButton, Qt.NoModifier, start)
    QTest.mouseMove(viewport, start+QPoint(60,35), 20)
    QTest.mouseRelease(viewport, Qt.LeftButton, Qt.NoModifier, start+QPoint(60,35))
    assert (canvas.mapToScene(start)-before).manhattanLength() > 1
    scale = canvas.transform().m11()
    event = QWheelEvent(QPointF(start), QPointF(viewport.mapToGlobal(start)), QPoint(), QPoint(0,120),
                        Qt.NoButton, Qt.NoModifier, Qt.ScrollPhase.NoScrollPhase, False)
    app.sendEvent(viewport, event)
    assert canvas.transform().m11() > scale
    center = canvas.mapToScene(start)
    transform = canvas.transform()
    w.invalid.setCurrentIndex(1)
    app.processEvents()
    assert canvas.transform() == transform
    assert (canvas.mapToScene(start)-center).manhattanLength() < 1e-6


def test_native_click_sets_analysis_points_and_invalidating_clears(workspace, app):
    w = workspace
    w.fields.update(row=QLineEdit(),column=QLineEdit(),row2=QLineEdit(),column2=QLineEdit())
    w.pick.setCurrentIndex(2)
    canvas = w.v2_map.canvas
    QTest.mouseClick(canvas.viewport(), Qt.LeftButton, Qt.NoModifier, canvas.mapFromScene(canvas.source_point(5,4)))
    assert w.fields['row2'].text() == '5' and w.fields['column2'].text() == '4'
    assert '행 5, 열 4' in w.v2_map_status.text()
    assert canvas.selected_cell == (5,4)
    w.invalidate()
    assert w.v2_map.payload is None and canvas.item is None
    assert '확인' in w.v2_map.caption.text()
