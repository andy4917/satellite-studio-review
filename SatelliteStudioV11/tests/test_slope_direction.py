import os,time
os.environ.setdefault('QT_QPA_PLATFORM','windows')
from types import SimpleNamespace
from pathlib import Path
import h5py
import numpy as np
import pytest
from affine import Affine
from PySide6.QtWidgets import QApplication
from satellite_studio_v4.app.slope_panel import SlopePanel,resolve_range_direction,direction_endpoints,direction_edge_cells,straight_upper_line,range_from_upper_line
from satellite_studio_v4.platform.project import Project
from satellite_studio_v4.analysis.slope_model import SlopeSource,build_range


@pytest.fixture(scope='module')
def app():return QApplication.instance() or QApplication([])


def wait(app,predicate):
    end=time.monotonic()+20
    while not predicate():
        app.processEvents();time.sleep(.003)
        if time.monotonic()>end:raise AssertionError('direction UI timeout')
    app.processEvents()


def data(transform=None):
    return SimpleNamespace(crs='EPSG:32652',transform=transform or Affine(20,0,289000,0,-20,4162000))


@pytest.mark.parametrize('bounds,expected',[
    ((1,4,2,7),'cols'), # User's 3-row by 5-column selection.
    ((1,6,2,5),'rows'),
    ((1,4,2,5),'rows'),
    ((1,2,2,7),'cols'),
    ((1,6,2,3),'rows'),
])
def test_automatic_direction_uses_long_selected_axis(bounds,expected):
    assert resolve_range_direction(data(),bounds,'auto')==expected


def test_auto_compares_ground_distance_not_just_number_of_cells():
    # Three 100m rows span more ground than five 10m columns.
    assert resolve_range_direction(data(Affine(10,0,289000,0,-100,4162000)),(1,4,2,7))=='rows'


@pytest.mark.parametrize('direction,start,end',[
    ('rows',(1,4),(3,4)),('rows_reverse',(3,4),(1,4)),
    ('cols',(2,2),(2,6)),('cols_reverse',(2,6),(2,2)),
])
def test_explicit_high_side_overrides_long_axis_and_reverses_endpoints(direction,start,end):
    bounds=(1,4,2,7)
    assert resolve_range_direction(data(),bounds,direction)==direction
    assert direction_endpoints(bounds,direction)==(start,end)


def test_direction_changes_geometry_orientation_not_observations():
    values=np.arange(2*3*5,dtype=float).reshape(2,3,5)/100
    values[0]=0
    source=SlopeSource(values,('20200101','20200113'),tuple(data().transform)[:6],data().crs)
    unchanged=source.up.copy()
    direction=resolve_range_direction(data(),(0,3,0,5),'auto')
    forward=build_range(source,(0,3,0,5),direction=direction,ratio=.25)
    reverse=build_range(source,(0,3,0,5),direction='cols_reverse',ratio=.25)
    assert forward.strip_count==reverse.strip_count==3
    records=forward.metrics(1)['per_strip'];backwards=reverse.metrics(1)['per_strip']
    assert records[0]['initial_distance_m']==pytest.approx(80,rel=.001)
    assert records[0]['displacement_a_m'][2]==pytest.approx(values[1,0,0])
    assert records[0]['displacement_b_m'][2]==pytest.approx(values[1,0,-1])
    assert backwards[0]['displacement_a_m'][2]==pytest.approx(values[1,0,-1])
    assert backwards[0]['displacement_b_m'][2]==pytest.approx(values[1,0,0])
    np.testing.assert_array_equal(source.up,unchanged)


@pytest.mark.parametrize('direction',['rows','rows_reverse','cols','cols_reverse'])
def test_red_and_orange_sample_lines_match_model_strip_endpoints(direction):
    source=SlopeSource(np.zeros((2,8,10)),('20200101','20200113'),tuple(data().transform)[:6],data().crs)
    bounds=(1,4,2,7)
    geometry=build_range(source,bounds,direction=direction)
    high,low=direction_edge_cells(bounds,direction)
    cells=np.asarray(geometry.metadata['source_cells'])
    np.testing.assert_array_equal(high,cells[0])
    np.testing.assert_array_equal(low,cells[-1])


@pytest.fixture
def panel(app,tmp_path,monkeypatch):
    from satellite_studio_v4.app.map_canvas import ProviderGeoRasterCanvas
    monkeypatch.setattr(ProviderGeoRasterCanvas,'pump',lambda self:None)
    source=tmp_path/'timeseries.h5'
    with h5py.File(source,'w') as h:
        h.create_dataset('timeseries',data=np.zeros((2,8,10),dtype='f4'))
        h.create_dataset('date',data=np.array(['20200101','20200113'],dtype='S8'))
        h.attrs.update(FILE_TYPE='timeseries',UNIT='m',V3_COMPONENT='up',X_FIRST=289000,Y_FIRST=4162000,X_STEP=20,Y_STEP=-20,EPSG='32652')
    project=Project.create(tmp_path/'project','Direction QA')
    workspace=SimpleNamespace(project=project,viewer=SimpleNamespace(info=None),v3_results=SimpleNamespace(key='current'),v3_multi=SimpleNamespace(result=None))
    p=SlopePanel(workspace,SimpleNamespace());p.resize(1400,900);p.show();p.map.basemap.setChecked(False)
    p.load_file(str(source));wait(app,lambda:not p.busy());assert p.data is not None
    yield p
    p.geometry=None;p.shutdown();p.close();p.deleteLater();app.processEvents()


def test_map_arrow_high_side_and_saved_automatic_choice(panel,app):
    p=panel;original=Path(p.data.info.path).read_bytes()
    assert p.direction.currentData()=='rows'
    p.set_selection_mode('range');p.preview_upper((1,2),(3,2));p.preview_from_upper((7,6),final=True);app.processEvents()
    assert p.resolved_direction()=='cols'
    assert '사면 길이: 가로 · 폭: 세로' in p.direction_preview.text()
    labels=[item.text() for item in p._overlays if hasattr(item,'text')]
    assert labels==['A 상단 · 높음','B 하단 · 낮음']
    assert p._direction_edges['high']==[(1,2),(2,2),(3,2)]
    assert p._direction_edges['low']==[(1,6),(2,6),(3,6)]
    assert p.capture()['direction_mode']=='cols' and p.capture()['direction']=='cols'
    p.direction.setCurrentIndex(p.direction.findData('cols_reverse'));app.processEvents()
    assert '오른쪽 → 왼쪽' in p.direction_preview.text()
    assert p._direction_edges['high']==[(1,6),(2,6),(3,6)]
    assert p._direction_edges['low']==[(1,2),(2,2),(3,2)]
    assert p.capture()['direction']=='cols_reverse'
    assert Path(p.data.info.path).read_bytes()==original


def test_executed_auto_direction_is_saved_and_legacy_manual_is_preserved(panel,app):
    p=panel;p.set_selection_mode('range');p.select_bounds((1,2),(3,6))
    p.geometry=object()
    p._model_args=dict(mode='range',bounds=p.bounds,cells=(),ratio=.5,distance=None,height=None,
        direction='cols',direction_mode='auto',reference_index=0,assume_vertical=False,incidence_mode=0,manual_incidence=None)
    p.direction.setCurrentIndex(p.direction.findData('rows_reverse'))
    saved=p.capture()
    assert saved['direction']=='cols' and saved['direction_mode']=='auto'
    p.w.project.data['slope_analysis']={'direction':'rows_reverse','ratio_n':2}
    q=SlopePanel(p.w,SimpleNamespace())
    assert q.direction.currentData()=='rows_reverse'
    q.shutdown();q.close();q.deleteLater();app.processEvents()


@pytest.mark.parametrize('start,stop,click,upper,expected_direction,expected_bounds',[
    ((1,2),(2,6),(5,8),((1,2),(1,6)),'rows',(1,6,2,7)),
    ((5,6),(4,2),(1,0),((5,6),(5,2)),'rows_reverse',(1,6,2,7)),
    ((1,2),(6,3),(0,7),((1,2),(6,2)),'cols',(1,7,2,8)),
    ((6,7),(1,6),(7,2),((6,7),(1,7)),'cols_reverse',(1,7,2,8)),
])
def test_first_drag_stays_straight_and_second_click_only_extends_perpendicular(start,stop,click,upper,expected_direction,expected_bounds):
    line,axis=straight_upper_line(start,stop,(8,10))
    assert line==upper
    assert range_from_upper_line(line,axis,click,(8,10))==(expected_bounds,expected_direction)


def mouse_hover(panel,app,row,col):
    """Deliver the same no-button move as a real cursor after a click."""
    from PySide6.QtCore import Qt,QEvent,QPointF
    from PySide6.QtGui import QMouseEvent
    canvas=panel.map.canvas;viewport=canvas.viewport()
    position=canvas.mapFromScene(canvas.source_point(row,col))
    event=QMouseEvent(QEvent.MouseMove,QPointF(position),QPointF(viewport.mapToGlobal(position)),Qt.NoButton,Qt.NoButton,Qt.NoModifier)
    QApplication.sendEvent(viewport,event);app.processEvents()


def test_actual_mouse_three_click_selection_and_escape(panel,app):
    from PySide6.QtTest import QTest
    from PySide6.QtCore import Qt
    p=panel;p.set_selection_mode('range');app.processEvents()
    canvas=p.map.canvas;viewport=canvas.viewport()
    at=lambda r,c:canvas.mapFromScene(canvas.source_point(r,c))
    QTest.mousePress(viewport,Qt.LeftButton,Qt.NoModifier,at(1,2))
    QTest.mouseMove(viewport,at(2,6),10)
    QTest.mouseRelease(viewport,Qt.LeftButton,Qt.NoModifier,at(2,6));app.processEvents()
    assert p.selector.phase=='drawing','Releasing a drag must not commit the upper line'
    assert p.range_upper==((1,2),(1,6)) and p.bounds is None
    assert p._direction_edges['high']==[(1,c) for c in range(2,7)] and not p._direction_edges['low']
    QTest.mouseClick(viewport,Qt.LeftButton,Qt.NoModifier,at(2,6));app.processEvents()
    assert p.selector.phase=='width' and p.bounds is None
    # Moving diagonally must retain the first line's columns; only rows widen.
    assert canvas.hasMouseTracking() and viewport.hasMouseTracking()
    mouse_hover(p,app,5,8)
    assert p.bounds==(1,6,2,7)
    p.execute();assert p.geometry is None and '한 번 더 클릭' in p.status.text()
    QTest.mouseClick(viewport,Qt.LeftButton,Qt.NoModifier,at(5,8));app.processEvents()
    assert p.selector.phase=='done' and p.bounds==(1,6,2,7)
    assert p.resolved_direction()=='rows'
    assert p._direction_edges['high']==[(1,c) for c in range(2,7)]
    assert p._direction_edges['low']==[(5,c) for c in range(2,7)]
    QTest.keyClick(canvas,Qt.Key_Escape);app.processEvents()
    assert p.selector.phase=='idle' and p.bounds is None and not p._overlays


@pytest.mark.parametrize('start,upper_end,lower,direction,bounds',[
    ((1,2),(1,6),(5,8),'rows',(1,6,2,7)),
    ((1,6),(1,2),(5,0),'rows',(1,6,2,7)),
    ((5,2),(5,6),(1,8),'rows_reverse',(1,6,2,7)),
    ((5,6),(5,2),(1,0),'rows_reverse',(1,6,2,7)),
    ((1,2),(6,2),(0,7),'cols',(1,7,2,8)),
    ((6,2),(1,2),(7,7),'cols',(1,7,2,8)),
    ((1,7),(6,7),(0,2),'cols_reverse',(1,7,2,8)),
    ((6,7),(1,7),(7,2),'cols_reverse',(1,7,2,8)),
])
def test_click_move_click_supports_both_upper_axes_and_both_lower_sides(panel,app,start,upper_end,lower,direction,bounds):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    p=panel;source_before=Path(p.data.info.path).read_bytes()
    p.set_selection_mode('range');app.processEvents()
    canvas=p.map.canvas;viewport=canvas.viewport()
    at=lambda cell:canvas.mapFromScene(canvas.source_point(*cell))
    # This starts with an ordinary click/release, exactly the user workflow
    # that previously jumped straight into width selection (vertical only).
    QTest.mouseClick(viewport,Qt.LeftButton,Qt.NoModifier,at(start));app.processEvents()
    assert p.selector.phase=='drawing' and p.bounds is None
    mouse_hover(p,app,*upper_end)
    assert p.selector.phase=='drawing' and p.bounds is None
    assert p.range_upper==(start,upper_end)
    assert not p._direction_edges['low']
    QTest.mouseClick(viewport,Qt.LeftButton,Qt.NoModifier,at(upper_end));app.processEvents()
    assert p.selector.phase=='width' and p.bounds is None
    high_before=list(p._direction_edges['high'])
    mouse_hover(p,app,*lower)
    assert p.selector.phase=='width' and p.bounds==bounds
    assert p._direction_edges['high']==high_before
    QTest.mouseClick(viewport,Qt.LeftButton,Qt.NoModifier,at(lower));app.processEvents()
    assert p.selector.phase=='done' and p.bounds==bounds
    assert p.resolved_direction()==direction
    high,low=direction_edge_cells(bounds,direction)
    assert p._direction_edges=={'high':high,'low':low}
    source=SlopeSource(np.zeros((2,8,10)),('20200101','20200113'),tuple(p.data.transform)[:6],p.data.crs)
    geometry=build_range(source,bounds,direction=direction)
    source_cells=np.asarray(geometry.metadata['source_cells'])
    np.testing.assert_array_equal(high,source_cells[0]);np.testing.assert_array_equal(low,source_cells[-1])
    assert Path(p.data.info.path).read_bytes()==source_before


def test_first_release_keeps_horizontal_upper_editable_until_explicit_click(panel,app):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    p=panel;p.set_selection_mode('range');app.processEvents()
    canvas=p.map.canvas;viewport=canvas.viewport()
    at=lambda r,c:canvas.mapFromScene(canvas.source_point(r,c))
    QTest.mouseClick(viewport,Qt.LeftButton,Qt.NoModifier,at(2,2));app.processEvents()
    mouse_hover(p,app,2,4)
    assert p.range_upper==((2,2),(2,4)) and p.selector.phase=='drawing'
    mouse_hover(p,app,2,7)
    assert p.range_upper==((2,2),(2,7)) and p.bounds is None
    # Before confirming the upper edge, its orientation may still change.
    mouse_hover(p,app,6,2)
    assert p.range_upper==((2,2),(6,2)) and p.selector.phase=='drawing'
    assert p.bounds is None and not p._direction_edges['low']
    p.execute();assert p.geometry is None
