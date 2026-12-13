"""Integrity of the distributable solver-free Conda archive list."""
import hashlib
import importlib.util
import json
from pathlib import Path
import re
from urllib.parse import urlsplit

import pytest


ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / 'assets/engine'


def manifest():
    return json.loads((ASSETS / 'engine-lock.json').read_text(encoding='utf-8'))


def generator():
    spec = importlib.util.spec_from_file_location('build_engine_lock', ROOT / 'docs/build_engine_lock.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_explicit_archive_list_and_manifest_are_identical_and_hashed():
    record = manifest()
    raw = (ASSETS / record['lock_file']).read_bytes()
    assert hashlib.sha256(raw).hexdigest() == record['lock_sha256']
    lines = [line for line in raw.decode('utf-8').splitlines() if line and not line.startswith('#')]
    assert lines.pop(0) == '@EXPLICIT'
    expected = [p['url'] + '#sha256:' + p['sha256'] for p in record['packages']]
    assert lines == expected
    assert len(set(lines)) == len(lines) == record['package_count']
    assert record['total_archive_bytes'] == sum(p['bytes'] for p in record['packages'])


def test_lock_has_complete_native_dependency_names_and_no_host_paths():
    record = manifest()
    names = {p['name'] for p in record['packages']}
    virtual = {d.split()[0] for d in record['virtual_package_requirements']}
    assert virtual == {'__win'}
    for package in record['packages']:
        for dependency in package['depends']:
            assert dependency.split()[0] in names | virtual
    assert record['target'] == {'subdir': 'win-64', 'os': 'windows',
                                'architecture': 'x86_64', 'minimum_windows_major': 10}
    assert record['audit']['package_archives_sha256_verified'] is True
    assert record['audit']['conda_python_payload_hashes_checked'] > 0
    for file in ('engine-lock.json', 'conda-win-64.lock'):
        contents = (ASSETS / file).read_text(encoding='utf-8')
        assert 'C:\\Users' not in contents and '/Users/' not in contents
        assert 'file://' not in contents


def test_every_archive_is_official_with_sha256_and_supported_platform():
    record = manifest()
    module = generator()
    for package in record['packages']:
        url = urlsplit(package['url'])
        assert url.netloc == 'conda.anaconda.org'
        assert package['subdir'] in {'win-64', 'noarch'}
        assert re.fullmatch('[0-9a-f]{64}', package['sha256'])
        converted = dict(package, fn=package['filename'])
        assert module.checked_url(converted) == package['url']


@pytest.mark.parametrize('change', [
    {'url': 'http://conda.anaconda.org/conda-forge/win-64/demo-1-0.conda'},
    {'url': 'https://untrusted.example/conda-forge/win-64/demo-1-0.conda'},
    {'url': 'https://conda.anaconda.org/conda-forge/win-64/demo-1-0.conda?token=secret'},
    {'url': 'https://user:secret@conda.anaconda.org/conda-forge/win-64/demo-1-0.conda'},
    {'sha256': 'a' * 32},
    {'subdir': 'linux-64'},
    {'fn': '../demo-1-0.conda'},
])
def test_generator_rejects_changed_origin_platform_and_weak_hash(change):
    record = dict(name='demo', fn='demo-1-0.conda', subdir='win-64', sha256='a' * 64,
                  url='https://conda.anaconda.org/conda-forge/win-64/demo-1-0.conda')
    record.update(change)
    with pytest.raises(ValueError):
        generator().checked_url(record)


def test_python_audit_checks_lowercase_lib_and_detects_same_version_overwrite(tmp_path):
    path = tmp_path / 'lib/site-packages/demo-1.0.dist-info/METADATA'
    path.parent.mkdir(parents=True)
    original = b'Name: demo\nVersion: 1.0\nSummary: native baseline\n'
    path.write_bytes(original)
    record = dict(name='demo', version='1.0', paths_data={'paths': [dict(
        _path='lib/site-packages/demo-1.0.dist-info/METADATA',
        sha256_in_prefix=hashlib.sha256(original).hexdigest())]})
    checked, distributions = generator().python_file_audit(tmp_path, [record])
    assert checked == 1 and distributions == [dict(name='demo', version='1.0', conda_package='demo')]
    path.write_bytes(original.replace(b'native baseline', b'pip replacement'))
    with pytest.raises(ValueError, match='modified or missing'):
        generator().python_file_audit(tmp_path, [record])
