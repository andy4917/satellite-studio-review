"""V11 regression cases. All observations are synthetic and temporary."""
from pathlib import Path
from types import SimpleNamespace
import json

import h5py
import numpy as np
import pytest

from docs.nisar_engine import dem_corrected
from satellite_studio_v4.analysis.multigeometry import load_mintpy_stack
from satellite_studio_v4.core import raster, result_files, workflow, view_masks
from satellite_studio_v4.core.network_quality import connected_patterns, inversion_support, point_supported
from satellite_studio_v4.input.products import check_retrieval_quality, batch_check
from satellite_studio_v4.platform.spatial.data import load_layer
from satellite_studio_v4.platform.spatial.core import period_displacement, period_velocity


@pytest.fixture
def observations(tmp_path):
    root = tmp_path
    (root / 'inputs').mkdir()
    attrs = dict(EPSG=32652, X_FIRST=500000., Y_FIRST=4100000., X_STEP=20., Y_STEP=-20.,
                 UNIT='m', REF_Y=0, REF_X=0, WIDTH=3, LENGTH=2)
    dates = np.array(['20240101','20240113','20240125','20240206'], dtype='S8')
    def write(name, kind, **data):
        with h5py.File(root / name, 'w') as f:
            f.attrs.update(attrs)
            f.attrs['FILE_TYPE'] = kind
            for k,v in data.items():
                f[k] = v
    write('timeseries.h5','timeseries',date=dates,timeseries=np.zeros((4,2,3)))
    write('numInvIfgram.h5','mask',mask=[[4,3,0],[2,4,4]])
    write('maskTempCoh.h5','mask',mask=[[1,1,1],[1,0,1]])
    pairs = dates[[[0,1],[1,2],[0,2],[2,3],[0,3]]]
    phase = np.full((5,2,3),4.)
    phase[:,0,0] = 2.
    phase[3,0,1] = 2.  # Engine drops exact zero *after* referencing. 3 edges, 2 components.
    phase[:,0,2] = 0.
    phase[1:3,1,0] = 0.
    write('inputs/ifgramStack.h5','ifgramStack', date=pairs, unwrapPhase=phase,
          dropIfgram=np.array([1,1,1,1,0],bool))
    write('inputs/geometryGeo.h5','geometry',incidenceAngle=np.full((2,3),35.),
          azimuthAngle=np.full((2,3),78.))
    return root / 'timeseries.h5'


def test_network_excludes_only_verified_gaps_and_preserves_true_zero(observations):
    before = observations.read_bytes()
    raw = raster.inspect(str(observations))
    checked = view_masks.for_analysis(raw)
    assert raw.view_mask is None
    assert checked.network_quality == dict(missing=1, disconnected=2, unknown=0)
    np.testing.assert_array_equal(checked.view_mask, [[1,0,0],[0,1,1]])
    for row,col in np.ndindex(checked.view_mask.shape):
        assert point_supported(raw,row,col) == checked.view_mask[row,col]
    view = view_masks.attach(raw,'temporal')
    np.testing.assert_array_equal(view.view_mask, [[1,0,0],[0,0,1]])
    assert raster.preview(view,'timeseries')[1,2] == 0
    assert observations.read_bytes() == before


def test_spatial_endpoint_and_trend_share_network_support(observations):
    layer = load_layer(observations, 'timeseries', keep_zero=True)
    expected = [[1,0,0],[0,1,1]]
    assert layer.report['network_quality']['disconnected'] == 2
    np.testing.assert_array_equal(layer.valid, expected)
    for fn in (period_displacement, period_velocity):
        out = fn(layer,'20240101','20240206')
        np.testing.assert_array_equal(out.valid, expected)


def test_geometry_intersection_and_legacy_studio_guard(observations):
    root = observations.parent
    geom = root / 'inputs/geometryGeo.h5'
    stack = load_mintpy_stack(observations,geom,mask_path=root/'maskTempCoh.h5')
    np.testing.assert_array_equal(stack.valid[0], [[1,0,0],[0,0,1]])
    request = dict(kind='GUNW',loader_commit='9e0d46b2593483ba89452102efd21c1575662190')
    (root/'request.json').write_text(json.dumps(request))
    with pytest.raises(ValueError,match='90'):
        load_mintpy_stack(observations,geom)
    with h5py.File(geom,'a') as f:
        f.attrs['STUDIO_LOS_AZIMUTH'] = 'corrected'
    assert load_mintpy_stack(observations,geom).valid[0].sum() == 3


def test_missing_or_inconsistent_evidence_is_explicit(observations):
    counts = observations.parent/'numInvIfgram.h5'
    raw = raster.inspect(str(observations))
    with h5py.File(counts,'a') as f:
        f['mask'][0,1] = 4
    valid, report = inversion_support(raw)
    assert report['unknown'] == 1 and valid[0,1]
    with h5py.File(counts,'a') as f:
        f.attrs['X_FIRST'] += 20.
    with pytest.raises(ValueError,match='numInvIfgram'):
        inversion_support(raw)
    counts.unlink()
    assert inversion_support(raw) == (None, {'unavailable':True})


def test_union_find_matches_graph_traversal():
    edges = np.array([(i,j) for i in range(7) for j in range(i+1,7)])
    masks = np.random.default_rng(321).random((len(edges),131)) < .34
    def bfs(mask):
        seen = {0}
        pending = [0]
        while pending:
            here = pending.pop()
            for a,b in edges[mask]:
                if here in (a,b) and a+b-here not in seen:
                    pending.append(a+b-here)
                    seen.add(a+b-here)
        return len(seen) == 7
    np.testing.assert_array_equal(connected_patterns(masks,edges,7), [bfs(x) for x in masks.T])


def test_east_up_solution_and_explicit_condition_limit():
    from satellite_studio_v4.analysis import multigeometry as mg
    dates = ('20240101','20240113','20240125')
    grid = mg.GridSpec((5,5),(20,0,500000,0,-20,4100000),'EPSG:32652')
    ref = np.zeros(grid.shape,bool)
    ref[1,1] = True
    config = mg.DecompositionConfig('ASC',dates,dates[0],ref,'known stable pixel')
    stacks = []
    for azimuth in (-78.,78.):
        inc,az = np.deg2rad([35.,azimuth])
        los = -.012*np.sin(inc)*np.sin(az)-.025*np.cos(inc)
        values = np.zeros((3,5,5))
        values[:,2,2] = np.array([0.,.5,1.])*los
        stacks.append(mg.LOSStack(values,dates,grid,35.,azimuth))
    result = mg.run_decomposition(*stacks,config)
    np.testing.assert_allclose([result.east[-1,1,1],result.up[-1,1,1]], [.012,-.025])
    config.max_condition_number = 1.01
    with pytest.raises(ValueError,match='No solvable'):
        mg.run_decomposition(*stacks,config)


def test_observation_selection_uses_saved_threshold_and_dropped_pairs(observations):
    with h5py.File(observations,'a') as f:
        f.attrs['mintpy.networkInversion.maskDataset'] = 'coherence'
        f.attrs['mintpy.networkInversion.maskThreshold'] = '0.4'
    with h5py.File(observations.parent/'inputs/ifgramStack.h5','a') as f:
        coh = np.full(f['unwrapPhase'].shape,.4)
        coh[3,1,2] = .39
        f['coherence'] = coh
    with h5py.File(observations.parent/'numInvIfgram.h5','a') as f:
        f['mask'][1,2] = 3
    valid, report = inversion_support(raster.inspect(str(observations)))
    assert not valid[1,2] and valid[1,1]
    assert report == dict(disconnected=3,missing=1,unknown=0)


def test_opera_selection_cannot_fall_back_to_raw(tmp_path):
    (tmp_path/'timeseries.h5').touch()
    cfg = tmp_path/'studio.cfg'
    cfg.write_text('mintpy.troposphericDelay.method=opera\n')
    assert result_files.final_timeseries(tmp_path) is None
    final = tmp_path/'timeseries_OPERA.h5'
    final.touch()
    assert result_files.final_timeseries(tmp_path) == final
    cfg.write_text('mintpy.troposphericDelay.method=unknown\n')
    assert result_files.final_timeseries(tmp_path) is None
    assert result_files.missing_timeseries_message(tmp_path)


def test_dem_label_applies_only_to_final_products(tmp_path):
    for name in ('timeseries.h5','timeseries_demErr.h5','velocity.h5'):
        assert dem_corrected(tmp_path/name,tmp_path,True)
        assert not dem_corrected(tmp_path/name,tmp_path,False)
        assert not dem_corrected(tmp_path/'uncorrected'/name,tmp_path,True)
    raw = tmp_path/'timeseries_before_dem_error.h5'
    assert not dem_corrected(raw,tmp_path,True)
    assert result_files.is_intermediate_series(raw)


def test_sme2_requires_identified_retrieval_quality():
    layer = SimpleNamespace(path='grid/soilMoisture',quality='',quality_rule='unknown')
    with pytest.raises(ValueError, match='SME2'):
        check_retrieval_quality(layer)
    layer.quality = 'retrievalQualFlag'
    layer.quality_rule = 'recommended_bit0'
    check_retrieval_quality(layer)


def test_reversed_gunw_edge_is_duplicate():
    def product(a,b):
        md = dict.fromkeys(('trackNumber','frameNumber','orbitPassDirection','lookDirection',
                            'productVersion','productSpecificationVersion','processingType'),'fixed')
        md.update(referenceZeroDopplerStartTime=a,secondaryZeroDopplerStartTime=b)
        layer = SimpleNamespace(path='HH',same_grid=lambda other:True)
        return SimpleNamespace(metadata=md,layers=[layer],kind='GUNW',unchanged=lambda:None)
    a,b = '2024-01-01','2024-01-13'
    with pytest.raises(ValueError,match='중복'):
        batch_check([product(a,b),product(b,a)])


def test_hyp3_without_ionstack_stops_before_staging(tmp_path,monkeypatch):
    report = dict(status='READY',analysis_support='ENABLED',fingerprint='test',pairs=[],root=str(tmp_path))
    monkeypatch.setattr(workflow,'scan',lambda *args,**kwargs:report)
    with pytest.raises(ValueError,match='ionStack'):
        workflow.stage(report,str(tmp_path/'run'),.5,4,'mintpy.ionosphericDelay.method = split_spectrum')
    assert not (tmp_path/'run').exists()


def test_ionosphere_legacy_selection_and_default_preserved():
    from PySide6.QtWidgets import QApplication
    from satellite_studio_v4.analysis.mintpy_settings import MintPySettingsEditor
    app = QApplication.instance() or QApplication([])
    editor = MintPySettingsEditor()
    key = 'mintpy.ionosphericDelay.method'
    control = editor.controls[key]
    assert control.currentText() == 'no'
    assert control.model().item(control.findText('split_spectrum')).isEnabled()
    editor.set_config(key+' = split_spectrum',existing=True)
    assert key+' = split_spectrum' in editor.toPlainText()
    control.setCurrentText('no')
    assert key+' = no' in editor.toPlainText()
    editor.deleteLater()
    app.processEvents()
