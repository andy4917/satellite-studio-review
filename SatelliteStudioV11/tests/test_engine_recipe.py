"""Fail closed on bad install resources; activity reports are evidence-based."""
import json
import os
from pathlib import Path
import shutil

import pytest

from satellite_studio_v4.app import engine_install, engine_lock


ROOT = Path(__file__).resolve().parents[1]


def test_shipped_locked_recipes_pass_integrity_and_platform_check():
    conda, pip = engine_lock.verified_locks(ROOT)
    assert conda.name == 'conda-win-64.lock'
    assert pip.name == 'pip-win-64.lock'


def test_modified_recipe_fails_before_any_package_install(tmp_path):
    dest = tmp_path / 'assets/engine'
    dest.mkdir(parents=True)
    for filename in engine_lock.LOCK_HASHES:
        shutil.copy2(ROOT / 'assets/engine' / filename, dest / filename)
    with (dest / 'conda-win-64.lock').open('a') as stream:
        stream.write('\nhttps://example.invalid/unverified-package.conda\n')
    with pytest.raises(RuntimeError, match='무결성'):
        engine_lock.verified_locks(tmp_path)


def test_unsupported_architecture_stops_before_install(monkeypatch):
    monkeypatch.setattr(engine_lock.platform, 'machine', lambda: 'ARM64')
    with pytest.raises(RuntimeError, match='x64'):
        engine_lock.verified_locks(ROOT)


def test_quiet_process_is_not_reported_as_hung(tmp_path, monkeypatch):
    path = tmp_path / 'activity.json'
    monkeypatch.setattr(engine_install, 'activity_path', lambda: path)
    record = dict(parent_pid=os.getpid(), started=101, updated=200,
                  state='quiet', seconds_since_output=90, cpu_delta_seconds=0.0)
    path.write_text(json.dumps(record))
    hint = engine_install.activity_hint(100, now=201)
    assert '새 로그 출력 없음' in hint
    assert '정지로 단정하지 않습니다' in hint
    record['cpu_delta_seconds'] = 1.2
    path.write_text(json.dumps(record))
    assert 'CPU 활동 확인' in engine_install.activity_hint(100, now=201)


def test_stale_and_foreign_activity_cannot_claim_current_progress(tmp_path, monkeypatch):
    path = tmp_path / 'activity.json'
    monkeypatch.setattr(engine_install, 'activity_path', lambda: path)
    record = dict(parent_pid=os.getpid(), started=101, updated=150,
                  state='running', seconds_since_output=1, cpu_delta_seconds=2.0)
    path.write_text(json.dumps(record))
    assert '확인할 수 없습니다' in engine_install.activity_hint(100, now=200)
    record['parent_pid'] += 1
    path.write_text(json.dumps(record))
    assert engine_install.activity_hint(100, now=200) == ''
