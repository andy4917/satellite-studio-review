"""Release wheel lock integrity and target-platform dependency checks."""
import email
import hashlib
import importlib.util
import json
from pathlib import Path

import pytest
from packaging.requirements import Requirement
from packaging.tags import compatible_tags, cpython_tags
from packaging.utils import canonicalize_name, parse_wheel_filename
from packaging.version import Version


ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / 'assets/engine'
spec = importlib.util.spec_from_file_location('build_pip_lock', ROOT / 'docs/build_pip_lock.py')
generator = importlib.util.module_from_spec(spec)
spec.loader.exec_module(generator)


def test_exact_wheel_lock_matches_manifest_and_only_official_targets():
    manifest = json.loads((ASSETS / 'pip-lock.json').read_text(encoding='utf-8'))
    raw = (ASSETS / 'pip-win-64.lock').read_bytes()
    assert hashlib.sha256(raw).hexdigest() == manifest['lock_sha256']
    requirements = [line for line in raw.decode().splitlines() if line and not line.startswith('#')]
    packages = manifest['packages']
    assert len(requirements) == len(packages) == manifest['package_count']
    assert sum(p['bytes'] for p in packages) == manifest['download_bytes']
    assert set(manifest['install_options']) == {'--no-deps', '--require-hashes', '--only-binary=:all:', '--no-index'}
    assert len({p['name'] for p in packages}) == len(packages)
    supported = set(cpython_tags((3, 11), platforms=['win_amd64']))
    supported.update(compatible_tags((3, 11), interpreter='cp311', platforms=['win_amd64']))
    for line, package in zip(requirements, packages):
        requirement, digest = line.split(' --hash=sha256:')
        parsed = Requirement(requirement)
        assert canonicalize_name(parsed.name) == package['name']
        assert parsed.url == package['url']
        assert digest == package['sha256']
        generator.official_wheel(dict(url=package['url'], filename=package['filename'], hashes={'sha256': digest}))
        name, version, _, tags = parse_wheel_filename(package['filename'])
        assert name == package['name'] and version == Version(package['version'])
        assert tags & supported
    assert manifest['audit']['conda_distribution_overlays'] == []
    assert manifest['audit']['conda_payload_file_overlaps'] == []
    assert manifest['audit']['source_builds_required'] is False


def test_locked_dependency_edges_match_both_package_sets():
    manifest = json.loads((ASSETS / 'pip-lock.json').read_text(encoding='utf-8'))
    pip = {p['name']: p['version'] for p in manifest['packages']}
    conda = {p['name']: p['version'] for p in manifest['conda_python_distributions']}
    assert not pip.keys() & conda.keys()
    versions = dict(conda, **pip)
    for edge in manifest['validated_dependency_edges']:
        requirement = Requirement(edge['requirement'])
        assert canonicalize_name(requirement.name) == edge['dependency']
        assert edge['package'] in versions
        assert requirement.specifier.contains(versions[edge['dependency']], prereleases=True)
    assert pip['mintpy'] == '1.6.4'
    assert conda['numpy'] == '1.26.4'


def test_shipped_manifest_has_no_build_machine_paths():
    text = (ASSETS / 'pip-lock.json').read_text(encoding='utf-8')
    assert 'cache_body' not in text
    assert 'C:\\' not in text and 'C:/' not in text
    assert 'Users' not in text


def distribution(version, requirements=()):
    record = email.message.Message()
    for item in requirements:
        record['Requires-Dist'] = item
    return dict(version=version, metadata=record)


def test_dependency_verification_targets_windows_python311_and_activates_extras():
    installed = {
        'root': distribution('1', ['network[http]>=2; sys_platform == "win32"',
                                  'not-installed; python_version >= "3.12"']),
        'network': distribution('2', ['transport>=3; extra == "http"']),
        'transport': distribution('3'),
    }
    edges = generator.verify_dependencies(installed, '3.11.18')
    assert {(e['package'], e['dependency']) for e in edges} == {('root', 'network'), ('network', 'transport')}


def test_dependency_verification_rejects_missing_or_incompatible_packages():
    with pytest.raises(AssertionError, match='Missing dependency'):
        generator.verify_dependencies({'root': distribution('1', ['missing>=1'])}, '3.11.18')
    with pytest.raises(AssertionError, match='Wrong dependency version'):
        generator.verify_dependencies({'root': distribution('1', ['dep>=2']), 'dep': distribution('1')}, '3.11.18')


def test_official_wheel_guard_rejects_untrusted_and_yanked_urls():
    entry = dict(url='https://files.pythonhosted.org/packages/example-1-py3-none-any.whl',
                 filename='example-1-py3-none-any.whl', hashes={'sha256': 'a' * 64})
    generator.official_wheel(entry)
    with pytest.raises(AssertionError):
        generator.official_wheel(dict(entry, url='https://example.org/example-1-py3-none-any.whl'))
    with pytest.raises(AssertionError):
        generator.official_wheel(dict(entry, yanked=True))
