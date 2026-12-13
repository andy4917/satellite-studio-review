"""Physical and mesh invariants for the slope analysis model."""
import json

import numpy as np
import pytest

from satellite_studio_v4.analysis.slope_model import (
    SlopeSource,SlopeInputError,build_pair,build_range,
)


DATES=('20200101','20200113','20200125')
TRANSFORM=(20.,0.,290000.,0.,-20.,4163000.)


def source(up=None,**kwargs):
    if up is None:up=np.zeros((3,5,4))
    return SlopeSource(up,DATES,TRANSFORM,'EPSG:32652',**kwargs)


def test_pair_differential_settlement_and_absolute_endpoint_motion():
    up=np.zeros((3,5,4));up[1,0,0]=-.6;up[1,4,0]=-.2
    up[2,0,0]=-.9;up[2,4,0]=-.5
    model=build_pair(source(up),[(0,0),(4,0)],distance=20,height=10)
    np.testing.assert_array_equal(model.baseline,[[0,0,10],[20,0,0]])
    # Reference is fixed, neither endpoint is pinned back to an axis each frame.
    np.testing.assert_allclose(model.points(1)[:,2],[9.4,-.2])
    one=model.metrics(1);two=model.metrics(2)
    assert one['height_difference_m']==pytest.approx(9.6)
    assert one['angle_deg']==pytest.approx(np.degrees(np.arctan2(9.6,20)))
    assert two['angle_deg']==pytest.approx(one['angle_deg'])
    assert two['point_b_m'][2]==-.5


def test_common_translation_leaves_inclination_and_length_unchanged():
    up=np.zeros((3,5,4));up[1]=-.8;up[2]=-2.
    east=np.zeros_like(up);east[1]=.6;east[2]=1.1
    model=build_pair(source(up,east=east),[(0,0),(4,0)],distance=80,height=40)
    before=model.metrics(0);after=model.metrics(2)
    assert after['angle_deg']==pytest.approx(before['angle_deg'],abs=1e-7)
    # Equal geographical East at separate latitudes differs below a micrometre
    # when expressed in the local projected frame.
    assert after['length_m']==pytest.approx(before['length_m'],abs=1e-6)
    assert np.linalg.norm(model.displacement[2,0,:2])==pytest.approx(1.1,abs=1e-6)


def test_cumulative_observations_are_referenced_once_and_exaggeration_is_display_only():
    up=np.ones((3,5,4));up[1]*=3;up[2]*=6
    model=build_pair(source(up),[(0,0),(4,0)],reference_index=1)
    np.testing.assert_allclose(model.displacement[:,0,2],[-2,0,3])
    original=model.metrics(2)
    shown=model.points(2,scale=30)
    np.testing.assert_allclose(shown[:,2],model.baseline[:,2]+90)
    assert model.metrics(2)==original
    with pytest.raises(SlopeInputError):model.points(2,scale=0)


def test_no_implicit_los_conversion_and_no_unknown_or_non_displacement_component():
    raw=np.full((3,5,4),-.5)
    with pytest.raises(SlopeInputError,match='LOS is not vertical'):
        SlopeSource.from_component(raw,'LOS',DATES,TRANSFORM,'EPSG:32652')
    with pytest.raises(SlopeInputError):
        SlopeSource.from_component(raw,'LOS',DATES,TRANSFORM,'EPSG:32652',assume_vertical=True)
    with pytest.raises(SlopeInputError):
        SlopeSource.from_component(raw,'east',DATES,TRANSFORM,'EPSG:32652')
    with pytest.raises(SlopeInputError):source(provenance={'unit':'m/year'})
    converted=SlopeSource.from_component(raw,'LOS',DATES,TRANSFORM,'EPSG:32652',assume_vertical=True,incidence_deg=60)
    np.testing.assert_allclose(converted.up,-1.)
    assert converted.provenance['vertical_assumption']
    assert converted.provenance['zero_horizontal_components']==['east','north']
    for invalid in (90,-1,np.nan):
        with pytest.raises(SlopeInputError):
            SlopeSource.from_component(raw,'LOS',DATES,TRANSFORM,'EPSG:32652',assume_vertical=True,incidence_deg=invalid)
    np.testing.assert_array_equal(raw,np.full((3,5,4),-.5))


def test_missing_incidence_pixel_stays_missing_without_discarding_neighbours():
    angles=np.full((5,4),60.);angles[2,1]=np.nan
    converted=SlopeSource.from_component(np.full((3,5,4),-.5),'LOS',DATES,TRANSFORM,'EPSG:32652',
        assume_vertical=True,incidence_deg=angles)
    assert np.isnan(converted.up[:,2,1]).all()
    assert not converted.valid_mask[:,2,1].any()
    np.testing.assert_allclose(converted.up[:,2,2],-1.)
    assert converted.provenance['invalid_incidence_pixels']==1


def test_east_motion_is_transverse_to_a_north_south_slope_not_implicitly_along_it():
    up=np.zeros((3,5,4));east=np.zeros_like(up);east[1]=1.
    north_south=build_pair(source(up,east=east),[(0,0),(4,0)])
    east_west=build_pair(source(up,east=east),[(0,0),(0,3)])
    ns=north_south.displacement[1,0];ew=east_west.displacement[1,0]
    assert abs(ns[1])>.99 and abs(ns[0])<.03
    assert ew[0]>.99 and abs(ew[1])<.03


def test_pair_true_slope_includes_transverse_motion_separately_from_xz_projection():
    up=np.zeros((3,5,4));east=np.zeros_like(up);east[1,4,0]=10.
    model=build_pair(source(up,east=east),[(0,0),(4,0)],distance=20,height=10)
    p=model.points(1);delta=p[1]-p[0]
    expected=np.degrees(np.arctan2(-delta[2],np.hypot(delta[0],delta[1])))
    projected=np.degrees(np.arctan2(-delta[2],abs(delta[0])))
    assert model.metrics(1)['angle_deg']==pytest.approx(expected)
    assert abs(expected-projected)>2
    assert abs(model.metrics(1)['displacement_b_m'][1])>9.9


@pytest.mark.parametrize('direction,strip_count',[
    ('rows',4),('rows_reverse',4),('cols',5),('cols_reverse',5),
])
def test_range_directions_native_width_and_shared_mesh(direction,strip_count):
    model=build_range(source(),(0,5,0,4),direction=direction,ratio=.5)
    assert model.strip_count==strip_count
    assert np.all(np.asarray(model.metadata['native_strip_width_m'])>19.9)
    assert np.all(np.asarray(model.metadata['native_strip_width_m'])<20.1)
    assert set(model.face_strips)==set(range(strip_count))
    assert model.face_valid(0).all()
    # Adjacent strips reference exactly the same seam vertices, not overlapping
    # or independently translated duplicate edges.
    for strip in range(strip_count-1):
        left=set(model.faces[model.face_strips==strip].ravel())
        right=set(model.faces[model.face_strips==strip+1].ravel())
        assert len(left&right)==model.metadata['vertex_grid_shape'][0]
    for metric in model.metrics(0)['per_strip']:
        assert metric['angle_deg']==pytest.approx(np.degrees(np.arctan(.5)),abs=2e-6)


def test_part_overrides_preserve_centerline_ratios_and_map_distance_provenance():
    groups=[{'id':'g1','name':'사면부분 1','strips':[0,1],'ratio':.25},
            {'id':'g2','name':'사면부분 2','strips':[3],'distance':50,'height':20}]
    model=build_range(source(),(0,5,0,4),ratio=.5,groups=groups)
    metrics=model.metrics(0)['per_strip']
    assert metrics[0]['initial_height_m']/metrics[0]['initial_distance_m']==pytest.approx(.25,abs=1e-8)
    assert metrics[1]['initial_height_m']/metrics[1]['initial_distance_m']==pytest.approx(.25,abs=1e-8)
    assert metrics[2]['initial_height_m']/metrics[2]['initial_distance_m']==pytest.approx(.5,abs=1e-8)
    assert metrics[3]['initial_distance_m']==pytest.approx(50,abs=1e-6)
    assert metrics[3]['initial_height_m']==20
    assert model.metadata['groups'][1]['original_map_distance_m'][0]>79.9
    assert model.metadata['groups'][1]['input_distance_m']==[50]
    assert model.metadata['strip_groups']==[0,0,-1,1]
    # Source samples remain centreline vertices, not overwritten by smoothing.
    shape=model.metadata['vertex_grid_shape'];points=model.baseline.reshape(*shape,3)
    for strip in range(model.strip_count):
        expected=(1-np.linspace(0,1,shape[0]))*metrics[strip]['initial_height_m']
        np.testing.assert_allclose(points[:,2*strip+1,2],expected,atol=1e-6)
    json.dumps(model.metadata,allow_nan=False);json.dumps(model.metrics(1),allow_nan=False)
    with pytest.raises(SlopeInputError,match='overlap'):
        build_range(source(),(0,5,0,4),groups=groups+[{'strips':[1],'ratio':.8}])


def test_invalid_source_samples_are_not_bridged_and_faces_keep_stable_ids():
    up=np.zeros((3,5,4));up[1,2,1]=np.nan
    mask=np.ones((5,4),bool);mask[1,3]=False
    model=build_range(source(up,valid_mask=mask),(0,5,0,4))
    rows,cols=model.metadata['vertex_grid_shape']
    # Interior source node and both adjacent shared boundary nodes are absent.
    valid=model.valid.reshape(3,rows,cols)
    assert not valid[1,2,2:5].any()
    assert valid[0,2,2:5].all()
    assert not model.face_valid(1).all()
    faces=model.faces.copy();model.points(0);model.points(2)
    np.testing.assert_array_equal(faces,model.faces)
    assert np.isnan(model.points(1)[2*cols+3]).all()
    assert model.metrics(1)['per_strip'][3]['valid']  # Interior gaps do not invent endpoint gaps.
    bad_up=up.copy();bad_up[0,0,0]=np.nan
    with pytest.raises(SlopeInputError,match='reference date'):
        build_pair(source(bad_up),[(0,0),(4,0)])


def test_missing_endpoint_marks_metric_unavailable_and_zero_displacement_remains_valid():
    up=np.zeros((3,5,4));up[1,4,0]=np.nan
    model=build_pair(source(up),[(0,0),(4,0)])
    assert model.metrics(0)['valid']
    assert not model.metrics(1)['valid']
    assert model.metrics(1)['angle_deg'] is None
    assert model.metrics(2)['valid']
    json.dumps(model.metrics(1),allow_nan=False)


def test_single_strip_and_geographic_grid_are_supported_without_assumed_twenty_metres():
    up=np.zeros((3,4,1))
    src=SlopeSource(up,DATES,(.001,0,127.0,0,-.001,37.0),'EPSG:4326')
    model=build_range(src,(0,4,0,1))
    assert model.strip_count==1 and model.faces.shape==(12,3)
    assert 80<model.metadata['native_strip_width_m'][0]<100
    assert 320<model.metadata['original_map_distance_m'][0]<345
    assert model.face_valid(0).all()


def test_source_and_geometry_input_validation():
    with pytest.raises(SlopeInputError):build_pair(source(),[(0,0),(0,0)])
    with pytest.raises(SlopeInputError):build_pair(source(),[(0,0),(9,0)])
    with pytest.raises(SlopeInputError):build_range(source(),(0,1,0,4))
    with pytest.raises(SlopeInputError):build_range(source(),(0,5,0,4),groups=[{'strips':[1],'distance':4}])
    with pytest.raises(SlopeInputError):build_range(source(),(0,5,0,4),ratio=-.5)
    with pytest.raises(SlopeInputError):SlopeSource(np.zeros((3,5,4)),DATES[::-1],TRANSFORM,'EPSG:32652')
    with pytest.raises(SlopeInputError):source(east=np.zeros((2,5,4)))
    with pytest.raises(SlopeInputError):source(valid_mask=np.full((5,4),2))
    with pytest.raises(SlopeInputError):build_pair(source(),[(0,0),(4,0)],reference_index=4)
