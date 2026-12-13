from concurrent.futures import CancelledError
import hashlib

import pytest
from shapely.geometry import Point, box
from satellite_studio_v4.platform.research_export_controls import area_choices, export_selection, verified_sources


def test_original_area_and_current_area_are_separate_and_points_are_never_expanded():
    original = box(126, 37, 126.1, 37.1).wkt
    current = box(126.01, 37, 126.02, 37.1).wkt
    point = Point(126, 37).wkt
    records = [{'search_aoi': original}, {'search_aoi': original}]
    assert [c[1] for c in area_choices(records, current)] == [original, current]
    assert len(area_choices(records, original)) == 1
    records[0]['search_aoi'] = point
    assert [c[1] for c in area_choices(records, current)] == [current]
    assert area_choices(records, point) == []
    assert area_choices([{}], point) == []


def test_unverified_partial_mixed_and_raw_inputs_cannot_be_accepted():
    good = dict(status='Complete', path='one.zip', sha256='test', size=4)
    for rows in ([], [good, dict(good, status='Verifying')], [dict(good, sha256='')], [dict(good, path='raw.tiff')]):
        with pytest.raises(ValueError):
            export_selection(rows)
    selected = export_selection([good])
    good['path'] = 'other.zip'
    assert selected[0]['path'] == 'one.zip'


def test_legacy_hash_checked_and_missing_changed_or_cancelled_input_rejected(tmp_path):
    path = tmp_path / 'example.zip'
    path.write_bytes(b'old')
    record = dict(status='Complete', path=str(path), size=3, sha256=hashlib.sha256(b'old').hexdigest())
    args = (lambda: False, lambda *args: None)
    assert verified_sources([record], *args) == [path]
    with pytest.raises(CancelledError):
        verified_sources([record], lambda: True, args[1])
    path.write_bytes(b'bad')
    with pytest.raises(ValueError, match='ZIP'):
        verified_sources([record], *args)
    path.unlink()
    with pytest.raises(ValueError, match='원본'):
        verified_sources([record], *args)


def test_second_project_window_cannot_replace_or_append_to_download_journal(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QApplication
    from satellite_studio_v4.platform import qt_tasks
    from satellite_studio_v4.platform.data_research import DataResearch
    from satellite_studio_v4.platform.project import Project
    monkeypatch.setattr(qt_tasks, 'defer', lambda *args: None)
    app = QApplication.instance() or QApplication([])
    project = Project.create(tmp_path / 'project', 'Download lock', 'insar')
    first, second = DataResearch(), DataResearch()
    try:
        first.bind_project(project)
        second.bind_project(Project.open(project.path))
        assert not first.download_read_only and second.download_read_only
        first.records = [dict(id='original', status='Cancelled', name='original.zip', path='original.zip')]
        first.save()
        path = project.root / 'working/research-downloads.json'
        original = path.read_bytes()
        assert not second.queue_catalog([dict(name='other.zip')])
        second.save()
        second.shutdown()
        assert path.read_bytes() == original and not second.records
    finally:
        if not second.closed:
            second.shutdown()
        first.shutdown()
        second.deleteLater()
        first.deleteLater()
        app.processEvents()
