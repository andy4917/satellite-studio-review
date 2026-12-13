"""Regressions at the data-check, staging and native validation boundary."""
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
import rasterio
from rasterio.transform import Affine, from_origin

from engine_bridge import preflight
from satellite_studio_v4.core.area import plan_area
from satellite_studio_v4.core.workflow import scan, stage
from test_full_scene_input import SCENE, SECOND, write_pair


def write_two_pairs(tmp_path, *, first_components=False, second_components=False):
    source = tmp_path / 'source'
    first = write_pair(source / SCENE, components=first_components)
    second = write_pair(source / SECOND, SECOND, components=second_components)
    return source, first, second


@pytest.mark.parametrize('change,expected_grid', [
    ('fractional_origin', 'ALIGNMENT_REQUIRED'),
    ('different_crs', 'REPROJECT_REQUIRED'),
    ('different_spacing', 'REPROJECT_REQUIRED'),
    ('no_overlap', 'BLOCKED'),
    ('rotation', 'BLOCKED'),
])
def test_incompatible_equal_size_rasters_cannot_reach_mintpy(tmp_path, change, expected_grid):
    source, _, second = write_two_pairs(tmp_path)
    for path in second.parent.glob('*.tif'):
        with rasterio.open(path, 'r+') as dataset:
            if change == 'fractional_origin':
                dataset.transform = from_origin(500040, 4000000, 80, 80)
            elif change == 'different_crs':
                dataset.crs = 'EPSG:32612'
            elif change == 'different_spacing':
                dataset.transform = from_origin(500000, 4000000, 40, 40)
            elif change == 'no_overlap':
                dataset.transform = from_origin(600000, 4000000, 80, 80)
            else:
                dataset.transform = Affine(80, 1, 500000, 0, -80, 4000000)
    report = scan(source)
    assert report['grid']['status'] == expected_grid
    assert report['status'] == 'BLOCKED'
    with pytest.raises(ValueError, match='READY'):
        stage(report, str(tmp_path / 'output'), None, 2, '')
    assert not (tmp_path / 'output').exists()


def test_integer_grid_offset_requires_explicit_lossless_common_area(tmp_path):
    source, _, second = write_two_pairs(tmp_path)
    for path in second.parent.glob('*.tif'):
        with rasterio.open(path, 'r+') as dataset:
            dataset.transform = from_origin(500080, 4000000, 80, 80)
    report = scan(source)
    assert report['grid']['status'] == 'CROP_ONLY'
    assert report['status'] == 'PREPROCESSING REQUIRED'
    selection = plan_area(report, report['grid']['common_bounds'])
    cropped = scan(source, selection=selection)
    assert cropped['status'] == 'READY'
    result = stage(cropped, str(tmp_path / 'output'), None, 2, '')
    prepared = scan(Path(result['cwd']) / 'inputs_source')
    assert prepared['grid']['status'] == 'EXACT_MATCH'
    assert prepared['count'] == 2
    assert prepared['width'] == 11


def test_contradictory_relative_orbit_remains_blocked(tmp_path):
    source, _, second = write_two_pairs(tmp_path)
    metadata = second.with_name(SECOND + '.txt')
    metadata.write_text(metadata.read_text().replace(
        'Secondary Orbit Number: 28143', 'Secondary Orbit Number: 28144'), encoding='utf-8')
    report = scan(source)
    assert report['status'] == 'BLOCKED'
    assert any(message['code'] == 'RELATIVE_ORBIT' and message['severity'] == 'ERROR'
               for message in report['messages'])


def test_partial_optional_labels_do_not_remove_interferograms_or_feed_short_list(tmp_path):
    source, _, _ = write_two_pairs(tmp_path, first_components=True)
    report = scan(source)
    assert report['status'] == 'READY'
    assert report['component_count'] == 1
    result = stage(report, str(tmp_path / 'output'), None, 2, '')
    assert 'mintpy.load.connCompFile = no' in Path(result['config']).read_text()
    copied_phases = list((Path(result['cwd']) / 'inputs_source').rglob('*_unw_phase.tif'))
    assert len(copied_phases) == 2
    assert report['count'] == 2


@pytest.mark.parametrize('setting', [
    'mintpy.networkInversion.maskDataset = connectComponent',
    'mintpy.unwrapError.method = bridging',
    'mintpy.unwrapError.method = phase_closure',
    'mintpy.unwrapError.method = bridging+phase_closure',
])
def test_partial_labels_still_reject_explicit_component_processing(tmp_path, setting):
    source, _, _ = write_two_pairs(tmp_path, first_components=True)
    with pytest.raises(ValueError, match='conncomp'):
        stage(scan(source), str(tmp_path / 'output'), None, 2, setting)
    assert not (tmp_path / 'output').exists()


def test_complete_labels_are_loaded(tmp_path):
    source, _, _ = write_two_pairs(tmp_path, first_components=True, second_components=True)
    result = stage(scan(source), str(tmp_path / 'output'), None, 2, '')
    assert '*/*_conncomp.tif' in Path(result['config']).read_text()


@pytest.mark.parametrize('end,expected', [
    ('load_data', ['load_data']),
    ('modify_network', ['load_data', 'modify_network']),
    ('reference_point', ['load_data', 'modify_network', 'reference_point']),
    ('velocity', ['load_data', 'modify_network', 'reference_point']),
])
def test_preflight_does_not_execute_beyond_selected_end(tmp_path, monkeypatch, end, expected):
    config = tmp_path / 'studio.cfg'
    config.write_text('mintpy.plot = no\n', encoding='utf-8')
    executed = []

    def execute_step():
        current = sys.argv[-1]
        assert current in expected, 'Executed a step outside the requested validation scope'
        executed.append(current)

    entry = SimpleNamespace(name='smallbaselineApp.py', module='fixture', load=lambda: execute_step)
    monkeypatch.setattr(preflight.importlib.metadata, 'version', lambda name: '1.6.4')
    monkeypatch.setattr(sys, 'argv', list(sys.argv))
    preflight.run(entry, {'cwd': str(tmp_path), 'args': [str(config), '--end', end]})
    report = json.loads((tmp_path / 'mintpy_validation.json').read_text())
    assert executed == expected
    assert report['status'] == 'PASS'
    assert [record['name'] for record in report['stages']] == expected
