import os
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
from types import SimpleNamespace
import numpy as np
import pytest
from PySide6.QtWidgets import QApplication,QWidget,QMessageBox
from satellite_studio_v4.analysis.plates import PlateGrid
from satellite_studio_v4.app.region_model import RegionModel
from satellite_studio_v4.app.replace_guard import palette_edit_token,confirm_palette_replacement
from satellite_studio_v4.app.spatial_workflow import SpatialWorkflow


@pytest.fixture(scope='module')
def app():return QApplication.instance() or QApplication([])


def setup_flow(edited=True):
    grid=PlateGrid(np.zeros((3,5,6)),np.ones((5,6),bool),(20,0,288000,0,-20,4162000),'EPSG:32652',('20200101','20210101','20220101'),'m')
    model=RegionModel(grid)
    if edited:model.paint_cells([(1,1),(1,2),(1,3)])
    calls=[]
    palette=SimpleNamespace(model=model,grid=grid,set_grid=lambda value:calls.append(value))
    flow=SimpleNamespace(w=SimpleNamespace(v4_palette=palette,v4_go=lambda key:None,v3_plates=SimpleNamespace(worker=None)),
        lang='ko',text=lambda ko,en:ko,status=SimpleNamespace(setText=lambda text:calls.append(text)),
        draft_timer=SimpleNamespace(stop=lambda:None),save_draft=lambda:None,loading=False)
    return flow,palette,grid,calls


def test_empty_grid_does_not_prompt_or_count_as_region_work(monkeypatch):
    flow,palette,grid,calls=setup_flow(False)
    assert palette_edit_token(palette) is None
    monkeypatch.setattr('satellite_studio_v4.app.replace_guard.confirm_palette_replacement',lambda *a:pytest.fail('Unexpected prompt'))
    assert SpatialWorkflow.accept_grid(flow,grid)
    assert calls[0] is grid


def test_cancel_preserves_model_boundaries_and_undo(monkeypatch):
    flow,palette,grid,calls=setup_flow()
    before=palette_edit_token(palette);boundary=palette.model.boundary.copy()
    monkeypatch.setattr('satellite_studio_v4.app.replace_guard.confirm_palette_replacement',lambda *a:False)
    assert SpatialWorkflow.accept_grid(flow,grid) is False
    assert palette_edit_token(palette)==before
    np.testing.assert_array_equal(boundary,palette.model.boundary)
    assert not any(item is grid for item in calls)


def test_async_load_permission_is_rechecked_if_user_edited(monkeypatch):
    flow,palette,grid,calls=setup_flow();approved=palette_edit_token(palette)
    prompts=[]
    monkeypatch.setattr('satellite_studio_v4.app.replace_guard.confirm_palette_replacement',lambda *a:prompts.append(True) or False)
    assert SpatialWorkflow.accept_grid(flow,grid,approved)
    assert not prompts
    palette.model.paint_cells([(2,3)])
    assert not SpatialWorkflow.accept_grid(flow,grid,approved)
    assert prompts==[True]


def test_file_load_cancel_stops_before_read_or_replacement(monkeypatch):
    flow,palette,grid,calls=setup_flow();token=palette_edit_token(palette)
    monkeypatch.setattr('satellite_studio_v4.app.replace_guard.confirm_palette_replacement',lambda *a:False)
    monkeypatch.setattr('satellite_studio_v4.core.jobs.background',lambda *a:pytest.fail('File read after cancel'))
    SpatialWorkflow.load_file(flow,'not-read.h5')
    assert not flow.loading and palette_edit_token(palette)==token


def test_dialog_defaults_to_keep_and_replacement_is_explicit(app,monkeypatch):
    _,palette,_,_=setup_flow();parent=QWidget();seen=[]
    def keep(dialog):
        seen.append(dialog.text())
        assert dialog.defaultButton().text()=='기존 작업 유지'
        assert dialog.escapeButton() is dialog.defaultButton()
        dialog.defaultButton().click()
        return 0
    monkeypatch.setattr(QMessageBox,'exec',keep)
    assert not confirm_palette_replacement(parent,palette)
    assert '버리고 새 InSAR 결과' in seen[0]
    def discard(dialog):
        next(b for b in dialog.buttons() if dialog.buttonRole(b)==QMessageBox.DestructiveRole).click()
        return 0
    monkeypatch.setattr(QMessageBox,'exec',discard)
    assert confirm_palette_replacement(parent,palette)
