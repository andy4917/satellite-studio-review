"""Overlong Windows working paths fail before any input or output is written."""
import hashlib
import os
from pathlib import Path

import pytest

from satellite_studio_v4.core.workflow import scan, stage
from test_full_scene_input import SCENE, write_pair


@pytest.mark.skipif(os.name != 'nt', reason='Windows path limit')
def test_long_working_path_explains_remedy_without_partial_staging(tmp_path):
    source = tmp_path / 'source'
    original = write_pair(source / SCENE)
    before = hashlib.sha256(original.read_bytes()).hexdigest()
    report = scan(source)
    assert report['status'] == 'READY'
    output = tmp_path / ('output_' + 'o' * 90) / ('run_' + 'r' * 90)
    with pytest.raises(OSError, match='Windows 경로 길이 제한') as error:
        stage(report, str(output), None, 4, '')
    assert '더 짧은 경로' in str(error.value)
    assert '260자' in str(error.value)
    assert not output.parent.exists()
    assert hashlib.sha256(original.read_bytes()).hexdigest() == before


def test_short_working_path_still_stages_normally(tmp_path):
    source = tmp_path / 's'
    write_pair(source / SCENE)
    report = scan(source)
    result = stage(report, str(tmp_path / 'o'), None, 4, '')
    assert Path(result['config']).is_file()
    assert scan(Path(result['cwd']) / 'inputs_source')['status'] == 'READY'
