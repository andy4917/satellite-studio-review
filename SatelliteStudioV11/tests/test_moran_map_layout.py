"""Small-window Moran controls stay separate, reachable and inside their rows."""
import os
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
import numpy as np
import pytest
from PySide6.QtCore import QPoint,Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication,QLabel
from satellite_studio_v4.input.maps import MapView


@pytest.fixture(scope='module')
def app():
    return QApplication.instance() or QApplication([])


@pytest.mark.parametrize('width',[420,620,900])
def test_compact_controls_do_not_overlap_at_laptop_widths(app,width):
    view=MapView(compact_controls=True);view.resize(width,500)
    view.basemap.setChecked(False);view.show()
    values=np.arange(80,dtype=float).reshape(8,10)
    payload=dict(values=values,stride=1,row_offset=0,col_offset=0,
                 rendered_rgba=np.full((8,10,4),255,dtype=np.uint8),color_range=(0,79),
                 legend='0 — 79 m · 원본 지도 색상/마스크 · 표시 간격 1')
    view.show_data(payload,'LOS displacement · 20260213 · EPSG:32652','m')
    app.processEvents()
    assert view.options.isHidden() and view.cmap.isHidden()
    collapsed_height=view.canvas.viewport().height()
    QTest.mouseClick(view.tools_button,Qt.LeftButton);app.processEvents()
    assert view.options.isVisible() and view.provider_controls.isVisible()
    controls=(view.basemap,view.grid,view.opacity)
    boxes=[]
    for control in controls:
        origin=control.mapTo(view,QPoint(0,0));box=control.rect().translated(origin)
        assert view.rect().contains(box)
        for other in boxes:assert not box.intersects(other)
        boxes.append(box)
    assert view.opacity.width()>=90
    assert view.coordinates.y()>=view.opacity.y()+view.opacity.height()
    for label in view.findChildren(QLabel):
        if label.isVisible() and label.wordWrap():
            assert label.height()>=label.heightForWidth(label.width())
    view.grid.setChecked(False);assert not view.canvas.grid_visible
    QTest.mouseClick(view.tools_button,Qt.LeftButton);app.processEvents()
    assert view.canvas.viewport().height()>=collapsed_height
    view.canvas.clear_data();view.close();view.deleteLater();app.processEvents()


def test_default_mapview_controls_are_not_collapsed(app):
    view=MapView();view.resize(1000,600);view.show();app.processEvents()
    assert not hasattr(view,'tools_button') and view.provider_controls.isVisible()
    assert view.coordinates.isVisible() and view.cmap.isVisible()
    view.close();view.deleteLater();app.processEvents()
