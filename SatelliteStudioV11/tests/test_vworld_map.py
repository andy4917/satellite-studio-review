import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import time
from pathlib import Path

import numpy as np
import pytest
from affine import Affine
from PySide6.QtCore import QByteArray
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QApplication, QInputDialog

from satellite_studio_v4.app import map_keys
from satellite_studio_v4.app.map_canvas import ProviderGeoRasterCanvas, vworld_tile_url, M
from satellite_studio_v4.app.map_controls import ProviderControls


@pytest.fixture(autouse=True)
def isolated_provider_preference(tmp_path,monkeypatch):
    from PySide6.QtCore import QSettings
    from satellite_studio_v4.app import map_canvas
    monkeypatch.setattr(map_canvas,'QSettings',lambda *args: QSettings(str(tmp_path/'map.ini'),QSettings.IniFormat))


@pytest.fixture(scope='module')
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def canvas(app, monkeypatch):
    monkeypatch.setattr(map_keys, '_vworld_key', 'test-key')
    view = ProviderGeoRasterCanvas()
    view.resize(800, 600)
    view.show()
    monkeypatch.setattr(view, 'pump', lambda: None)
    payload = dict(values=np.arange(120, dtype=float).reshape(10,12), stride=1,
                   row_offset=0, col_offset=0,
                   transform=Affine(.001, 0, 127.0, 0, -.001, 37.0), crs='EPSG:4326')
    view.set_data(payload)
    view.timer.stop()
    yield view
    view.close()
    view.deleteLater()


def test_vworld_matrix_row_column_and_limits():
    assert vworld_tile_url('sample/key', 11, 1746, 793).endswith('/sample%2Fkey/Satellite/11/793/1746.jpeg')
    for args in ((5,0,0), (20,0,0), (11,-1,0), (11,0,2048)):
        with pytest.raises(ValueError): vworld_tile_url('test', *args)


def test_windows_encrypted_store_roundtrip(tmp_path, monkeypatch):
    if os.name != 'nt': pytest.skip('Windows DPAPI integration')
    target = tmp_path/'vworld.dpapi'
    monkeypatch.setattr(map_keys, 'credential_path', lambda: target)
    monkeypatch.setattr(map_keys, '_vworld_key', None)
    monkeypatch.delenv('SATELLITE_STUDIO_VWORLD_KEY', raising=False)
    map_keys.set_vworld_api_key('unit-test-secret')
    assert b'unit-test-secret' not in target.read_bytes()
    map_keys._vworld_key = None
    assert map_keys.vworld_api_key() == 'unit-test-secret'
    map_keys.forget_vworld_api_key()
    assert not target.exists()
    assert not map_keys.vworld_api_key()


def test_provider_change_preserves_native_values_coordinates_and_grid(canvas):
    payload = canvas.source_payload
    source = payload['values'].copy()
    before = canvas.source_point(5,7)
    canvas.set_grid(False)
    assert canvas.set_provider('vworld')
    canvas.refresh_tiles()
    assert canvas.provider == 'vworld'
    assert canvas.source_payload is payload
    np.testing.assert_array_equal(payload['values'], source)
    assert canvas.source_point(5,7) == before
    assert canvas.source_cell(before) == (5,7)
    assert not canvas.grid.isVisible()
    assert canvas.wanted and all(6 <= z <= 19 for z,x,y in canvas.wanted)
    assert '브이월드' in canvas.attribution()


def test_tile_position_uses_mercator_and_top_left_row(canvas):
    canvas.set_provider('vworld')
    pixmap = QPixmap(256,256)
    key = (11,1746,793)
    canvas.wanted = {key}
    canvas._add_tile(key,pixmap)
    item = canvas.tiles[key]
    span = 2*M/2**11
    assert item.pos().x() == pytest.approx(-M+1746*span)
    assert item.pos().y() == pytest.approx(-M+793*span)
    assert item.scale() == pytest.approx(span/256)
    canvas.set_provider('osm')
    assert not canvas.tiles
    assert 'OpenStreetMap' in canvas.attribution()


class PendingReply:
    def __init__(self): self.aborted=False;self.deleted=False
    def abort(self): self.aborted=True
    def deleteLater(self): self.deleted=True


def test_pan_releases_stale_requests_and_ignores_late_reply(canvas):
    canvas.set_provider('vworld')
    reply = PendingReply()
    canvas.pending[(6,0,0)] = reply
    canvas.refresh_tiles()
    assert reply.aborted
    assert not canvas.pending
    # No image decode or late tile insertion from an obsolete viewport.
    canvas._received((6,0,0), reply, canvas.generation)
    assert reply.deleted
    assert not canvas.tiles


def test_provider_switch_ignores_old_generation(canvas):
    reply = PendingReply()
    canvas.pending[(6,0,0)] = reply
    generation = canvas.generation
    canvas.set_provider('vworld')
    assert reply.aborted
    canvas._received((6,0,0),reply,generation)
    assert reply.deleted and not canvas.tiles


def test_vworld_cache_obeys_server_headers(canvas):
    canvas.set_provider('vworld')
    class Headers:
        def __init__(self, value): self.value=value
        def rawHeader(self,name): return QByteArray(self.value if name == 'Cache-Control' else b'')
    pixmap=QPixmap(256,256)
    key=(11,1746,793)
    canvas._cache_tile(key,pixmap,Headers(b'no-store'))
    assert canvas._cached_tile(key) is None
    canvas._cache_tile(key,pixmap,Headers(b'max-age=120'))
    assert canvas._cached_tile(key) is not None
    assert canvas.tile_stats['cache_hits'] == 1
    assert canvas.tile_cache_bytes <= canvas.tile_cache_limit


def test_cancel_key_dialog_keeps_existing_provider(canvas, monkeypatch):
    monkeypatch.setattr(map_keys,'_vworld_key','')
    monkeypatch.setattr(QInputDialog,'getText', lambda *args: ('',False))
    controls=ProviderControls(canvas)
    controls.combo.setCurrentIndex(controls.combo.findData('vworld'))
    assert canvas.provider == 'osm'
    assert controls.combo.currentData() == 'osm'
    controls.close()


def test_spatial_provider_selection_roundtrip_preserves_grid(app, monkeypatch):
    from satellite_studio_v4.analysis.plates import PlateGrid
    from satellite_studio_v4.app.region_palette import RegionPalette
    from satellite_studio_v4.app.spatial_results import SpatialResultView
    from satellite_studio_v4.app.skater_panel import SkaterPanel
    monkeypatch.setattr(map_keys,'_vworld_key','test-key')
    values=np.arange(27,dtype=float).reshape(3,3,3)
    grid=PlateGrid(values,np.ones((3,3),bool),(.001,0,126.6,0,-.001,37.6),'EPSG:4326',('20240101','20250101','20260101'),'m')
    palette=RegionPalette();palette.set_grid(grid)
    palette.provider_controls.combo.setCurrentIndex(palette.provider_controls.combo.findData('vworld'))
    state=palette.export_state()
    assert state['display']['provider']=='vworld'
    palette.canvas.set_provider('osm');palette.restore_state(state)
    assert palette.provider_controls.combo.currentData()=='vworld'
    result=SpatialResultView()
    result.show_record(dict(kind='regions',title='Regions'),dict(grid=grid,palette_state=state,sectors=grid.sector_ids))
    assert result.provider_controls.combo.currentData()=='vworld'
    assert result.export_view_snapshot()['palette_state']['display']['provider']=='vworld'
    panel=SkaterPanel();panel.set_grid_object(grid)
    panel.provider_controls.combo.setCurrentIndex(panel.provider_controls.combo.findData('vworld'))
    saved=panel.export_state();panel.map.set_provider('osm');panel.restore_state(saved)
    assert panel.provider_controls.combo.currentData()=='vworld'
    np.testing.assert_array_equal(grid.values,values)
    for widget in (palette,result,panel):widget.canvas.clear_data();widget.close()


def test_explicit_provider_survives_older_saved_maps(app,monkeypatch):
    monkeypatch.setattr(map_keys,'_vworld_key','test-key')
    result=ProviderGeoRasterCanvas()
    analysis=ProviderGeoRasterCanvas()
    controls=ProviderControls(result)
    controls.combo.setCurrentIndex(controls.combo.findData('vworld'))
    assert analysis.provider=='vworld'
    analysis.restore_provider('osm')
    reopened=ProviderGeoRasterCanvas()
    assert analysis.provider==reopened.provider=='vworld'
    controls.combo.setCurrentIndex(controls.combo.findData('osm'))
    assert analysis.provider==reopened.provider=='osm'
    for item in (controls,result,analysis,reopened):item.close()
