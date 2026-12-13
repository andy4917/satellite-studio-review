"""Build the Windows CPython 3.11 wheel lock from a validated engine, read-only.

The engine and pip HTTP cache are never changed. Cached PyPI Simple responses
provide the original official URLs and published SHA256 values; cached wheel
bytes and installed metadata must agree before any release artifact is written.
Run with the build interpreter (requires packaging), not inside a user's engine.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
import email
import gzip
import hashlib
from importlib import metadata
import json
from pathlib import Path
import re
from urllib.parse import unquote, urlparse
import zipfile

from packaging.markers import default_environment
from packaging.requirements import Requirement
from packaging.specifiers import SpecifierSet
from packaging.tags import compatible_tags, cpython_tags
from packaging.utils import canonicalize_name, parse_wheel_filename
from packaging.version import Version


def sha256(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def official_wheel(entry):
    parsed = urlparse(entry['url'])
    assert parsed.scheme == 'https' and parsed.hostname == 'files.pythonhosted.org'
    assert parsed.username is None and parsed.password is None
    assert not parsed.query and not parsed.fragment
    assert unquote(Path(parsed.path).name) == entry['filename']
    assert entry['filename'].endswith('.whl')
    assert re.fullmatch(r'[0-9a-f]{64}', entry['hashes']['sha256'])
    assert not entry.get('yanked'), entry['filename'] + ' has been yanked'


def cache_wheels(cache):
    """Return cached wheel data matched to a published PyPI index entry."""
    entries = {}
    bodies = list(Path(cache).rglob('*.body'))
    for path in bodies:
        with path.open('rb') as stream:
            header = stream.read(2)
        if header != b'\x1f\x8b':
            continue
        try:
            index = json.loads(gzip.decompress(path.read_bytes()))
        except (OSError, ValueError):
            continue
        for entry in index.get('files', []):
            if entry.get('filename', '').endswith('.whl'):
                digest = entry.get('hashes', {}).get('sha256')
                if digest:
                    entries[digest] = entry
    wheels = {}
    for path in bodies:
        with path.open('rb') as stream:
            header = stream.read(4)
        if header != b'PK\x03\x04':
            continue
        digest = sha256(path)
        assert digest in entries, f'Cached wheel lacks a published hash: {path.name}'
        entry = entries[digest]
        official_wheel(entry)
        with zipfile.ZipFile(path) as archive:
            assert archive.testzip() is None, entry['filename']
            names = [n for n in archive.namelist() if n.endswith('.dist-info/METADATA')]
            assert len(names) == 1, entry['filename']
            record = email.message_from_bytes(archive.read(names[0]))
            wheel_name, wheel_version, _, tags = parse_wheel_filename(entry['filename'])
            assert canonicalize_name(record['Name']) == wheel_name
            assert Version(record['Version']) == wheel_version
            supported = set(cpython_tags((3, 11), platforms=['win_amd64']))
            supported.update(compatible_tags((3, 11), interpreter='cp311', platforms=['win_amd64']))
            assert tags & supported, f'Wheel is not CPython3.11 Windows x64: {entry["filename"]}'
            wheels[(wheel_name, str(wheel_version))] = dict(
                entry=entry, cache_body=path, metadata=record, sha256=digest)
    return wheels


def installed_distributions(prefix):
    site = Path(prefix) / 'Lib/site-packages'
    installed = {}
    for distribution in metadata.distributions(path=[str(site)]):
        name = canonicalize_name(distribution.metadata['Name'])
        assert name not in installed, f'Duplicate installed distribution: {name}'
        installer = (distribution.read_text('INSTALLER') or '').strip()
        installed[name] = dict(version=distribution.version,
            metadata=distribution.metadata, installer=installer,
            path=Path(distribution._path))
    return installed


def verify_dependencies(installed, python_version):
    """Validate active base/extra requirements using the target's marker values."""
    env = default_environment()
    env.update(implementation_name='cpython', implementation_version=python_version,
               os_name='nt', platform_machine='AMD64', platform_python_implementation='CPython',
               platform_release='10', platform_system='Windows', platform_version='10.0',
               python_full_version=python_version, python_version='3.11', sys_platform='win32')
    extras = defaultdict(set)
    for name in installed:
        extras[name].add('')
    todo = list(installed)
    edges = set()
    while todo:
        name = todo.pop()
        for raw in installed[name]['metadata'].get_all('Requires-Dist', []):
            requirement = Requirement(raw)
            active = (requirement.marker is None or any(
                requirement.marker.evaluate(dict(env, extra=extra)) for extra in extras[name]))
            if not active:
                continue
            dependency = canonicalize_name(requirement.name)
            assert dependency in installed, f'Missing dependency: {name}: {raw}'
            assert requirement.specifier.contains(installed[dependency]['version'], prereleases=True), (
                f'Wrong dependency version: {name}: {raw}; installed {installed[dependency]["version"]}')
            edges.add((name, dependency, raw))
            needed = set(requirement.extras) - extras[dependency]
            if needed:
                extras[dependency].update(needed)
                todo.append(dependency)
    return [dict(package=name, dependency=dependency, requirement=raw)
            for name, dependency, raw in sorted(edges)]


def generate(prefix, cache, destination, cache_map=None):
    prefix, cache, destination = map(Path, (prefix, cache, destination))
    records = [json.loads(p.read_text(encoding='utf-8')) for p in (prefix / 'conda-meta').glob('*.json')]
    python_version = next(r['version'] for r in records if r['name'] == 'python')
    assert python_version.startswith('3.11.'), python_version
    conda_owned = {str(name).replace('\\', '/').casefold()
                   for record in records for name in record.get('files', [])}
    installed = installed_distributions(prefix)
    pip_only = {n: d for n, d in installed.items() if d['installer'] == 'pip'}
    assert pip_only.get('mintpy', {}).get('version') == '1.6.4'
    cached = cache_wheels(cache)
    packages, local_map = [], {}
    for name, distribution in sorted(pip_only.items()):
        relative = distribution['path'].relative_to(prefix).as_posix().casefold() + '/'
        assert not any(p.startswith(relative) for p in conda_owned), f'Conda metadata overlaid by pip: {name}'
        key = (name, distribution['version'])
        assert key in cached, f'No verified wheel for {name}=={distribution["version"]}'
        wheel = cached[key]
        record, entry = wheel['metadata'], wheel['entry']
        with zipfile.ZipFile(wheel['cache_body']) as archive:
            for member in archive.namelist():
                if member.endswith('/'):
                    continue
                parts = member.split('/')
                if parts[0].endswith('.data'):
                    target = {'purelib': 'Lib/site-packages/', 'platlib': 'Lib/site-packages/',
                              'scripts': 'Scripts/', 'data': ''}.get(parts[1])
                    if target is None:
                        continue
                    target += '/'.join(parts[2:])
                else:
                    target = 'Lib/site-packages/' + member
                assert target.casefold() not in conda_owned, f'Wheel overwrites a Conda file: {name}: {target}'
        required_python = record.get('Requires-Python') or ''
        assert not required_python or SpecifierSet(required_python).contains(python_version)
        assert sorted(record.get_all('Requires-Dist', [])) == sorted(
            distribution['metadata'].get_all('Requires-Dist', [])), f'Metadata differs for {name}'
        package = dict(name=name, version=distribution['version'], filename=entry['filename'],
            url=entry['url'], sha256=wheel['sha256'], bytes=wheel['cache_body'].stat().st_size,
            requires_python=required_python, requires_dist=record.get_all('Requires-Dist', []))
        assert package['bytes'] == entry['size'], entry['filename']
        packages.append(package)
        local_map[entry['filename']] = dict(cache_body=str(wheel['cache_body']),
            sha256=wheel['sha256'], name=name, version=distribution['version'])
    edges = verify_dependencies(installed, python_version)
    lines = ['# Satellite Studio V7.2 - verified CPython 3.11 / Windows x64 wheels',
             '# Direct official wheel URLs; install with --no-deps --require-hashes --only-binary=:all: --no-index.',
             '# Conda-provided packages are intentionally excluded; install the matching Conda lock first.']
    lines.extend(f'{p["name"]} @ {p["url"]} --hash=sha256:{p["sha256"]}' for p in packages)
    text = '\n'.join(lines) + '\n'
    manifest = dict(schema='SatelliteStudio.PipWheelLock/1', platform='win-64',
        python='3.11', validated_python=python_version, mintpy='1.6.4',
        provenance='Validated installed environment; wheel bytes verified against cached official PyPI Simple SHA256 metadata.',
        install_options=['--no-deps', '--require-hashes', '--only-binary=:all:', '--no-index'],
        package_count=len(packages), download_bytes=sum(p['bytes'] for p in packages),
        lock_sha256=hashlib.sha256(text.encode('utf-8')).hexdigest(), packages=packages,
        conda_python_distributions=[dict(name=n, version=d['version'])
            for n, d in sorted(installed.items()) if n not in pip_only],
        validated_dependency_edges=edges,
        audit=dict(all_wheels_verified=True, conda_distribution_overlays=[],
                   conda_payload_file_overlaps=[],
                   active_requirements_satisfied=True, source_builds_required=False))
    destination.mkdir(parents=True, exist_ok=True)
    (destination / 'pip-win-64.lock').write_text(text, encoding='utf-8', newline='\n')
    (destination / 'pip-lock.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    if cache_map is not None:
        Path(cache_map).write_text(json.dumps(local_map, ensure_ascii=False, indent=2), encoding='utf-8')
    return dict(packages=len(packages), download_bytes=manifest['download_bytes'],
                dependency_edges=len(edges), conda_python_distributions=len(manifest['conda_python_distributions']))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--prefix', required=True, type=Path)
    parser.add_argument('--cache', required=True, type=Path)
    parser.add_argument('--destination', required=True, type=Path)
    parser.add_argument('--cache-map', type=Path,
                        help='Optional local QA mapping; never include this user-path file in a release')
    args = parser.parse_args()
    print(json.dumps(generate(args.prefix, args.cache, args.destination, args.cache_map)))
