"""Selection caches must preserve projection and per-sector NaN-aware means."""
from collections import OrderedDict
from types import SimpleNamespace
from unittest.mock import patch
import numpy as np
from satellite_studio_v4.app import settlement_data as sd
from satellite_studio_v4.app.spatial_results import SpatialResultView


def test_projection_reuses_operation_but_obeys_changed_coordinates_and_mask():
    from pyproj import Transformer
    grid=SimpleNamespace(crs='EPSG:4326',transform=(1,0,120,0,-1,40),shape=(3,3),
                         valid_mask=np.ones((3,3),bool))
    plate={'lon':120.5,'lat':39.5}
    sd._plate_transformer.cache_clear()
    with patch('pyproj.Transformer.from_crs',wraps=Transformer.from_crs) as factory:
        assert sd.plate_cell(plate,grid)==(0,0)
        plate['lon']=121.5
        assert sd.plate_cell(plate,grid)==(0,1)
        grid.valid_mask[0,1]=False
        assert sd.plate_cell(plate,grid) is None
        assert factory.call_count==1
        grid.crs='EPSG:3857'
        assert sd.plate_cell(plate,grid) is None
        assert factory.call_count==2


def test_group_mean_reuses_reduction_and_keeps_sector_and_grid_isolation():
    values=np.array([[[1.,2.],[10.,20.]],[[np.nan,np.nan],[30.,40.]]])
    sectors=np.array([[1,1],[2,2]])
    grid=SimpleNamespace(values=values,sector_ids=sectors)
    owner=SimpleNamespace(grid=grid,_group_means=OrderedDict())
    labels=np.ones((2,2),int)
    for array in (values,sectors,labels):array.setflags(write=False)
    call=lambda r,c,key:SpatialResultView._group_mean(owner,r,c,labels,key)
    with patch('numpy.nansum',wraps=np.nansum) as reduction:
        first=call(0,0,'groups')
        np.testing.assert_allclose(first,[1.5,np.nan],equal_nan=True)
        assert call(0,1,'groups') is first
        assert reduction.call_count==1
        np.testing.assert_allclose(call(1,0,'groups'),[15,35])
        np.testing.assert_allclose(call(0,0,'regions'),[8.25,35])
        assert not first.flags.writeable
        grid.values=values+2;grid.values.setflags(write=False)
        np.testing.assert_allclose(call(0,0,'groups'),[3.5,np.nan],equal_nan=True)
        grid.sector_ids=np.ones((2,2),int);grid.sector_ids.setflags(write=False)
        np.testing.assert_allclose(call(0,0,'groups'),[10.25,37])
        owner.grid=SimpleNamespace(values=values+1,sector_ids=sectors)
        np.testing.assert_allclose(call(0,0,'groups'),[2.5,np.nan],equal_nan=True)
        assert reduction.call_count==6


def test_editable_group_arrays_never_reuse_stale_means():
    grid=SimpleNamespace(values=np.array([[[1.,3.]]]),sector_ids=np.ones((1,2),int))
    grid.values.setflags(write=False);grid.sector_ids.setflags(write=False)
    labels=np.ones((1,2),int)
    owner=SimpleNamespace(grid=grid,_group_means=OrderedDict())
    mean=lambda:SpatialResultView._group_mean(owner,0,0,labels,'groups')
    np.testing.assert_equal(mean(),[2.])
    labels[0,1]=2
    np.testing.assert_equal(mean(),[1.])
    assert not owner._group_means


def test_reloaded_payload_invalidates_group_means():
    # show_record replaces even reused mutable payloads before redrawing.
    from PySide6.QtWidgets import QApplication
    app=QApplication.instance() or QApplication([])
    view=SpatialResultView();view.osm.setChecked(False)
    view.populate_layers=lambda:None
    view._group_means['old']=object()
    view.show_record({'kind':'regions'}, {'grid':None})
    assert not view._group_means
    view.close()
