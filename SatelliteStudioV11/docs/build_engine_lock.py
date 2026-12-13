"""Generate the solver-free win-64 Conda lock from a validated engine.

Run with the private Miniforge Python (its conda.models matcher is required):
  python -I -B docs/build_engine_lock.py --engine <engine> --cache <pkgs> \
      --output assets/engine

The engine and package cache are read-only inputs. Generation fails on missing
dependencies, non-official URLs, archive corruption, or modified Conda-owned
Python files. No installation, solve, network access, or environment mutation
is performed. Pip-only packages must be locked separately.
"""
from __future__ import annotations

import argparse
import email
import hashlib
import json
from pathlib import Path
import re
from urllib.parse import urlsplit


REQUESTED = ('python=3.11', 'pip', 'numpy<2', 'scipy', 'h5py', 'rasterio', 'gdal',
             'proj', 'proj-data', 'pyproj', 'matplotlib-base', 'tk', 'cvxopt',
             'pysolid', 'pygrib')
SHA256 = re.compile(r'^[0-9a-f]{64}$')


def digest(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def checked_url(record: dict) -> str:
    url = record['url']
    parts = urlsplit(url)
    subdir, filename = record['subdir'], record['fn']
    expected = f'/conda-forge/{subdir}/{filename}'
    if (parts.scheme != 'https' or parts.netloc != 'conda.anaconda.org'
            or parts.path != expected or parts.query or parts.fragment
            or subdir not in ('win-64', 'noarch')
            or '/' in filename or '\\' in filename or '..' in filename
            or not filename.endswith(('.conda', '.tar.bz2'))
            or not SHA256.fullmatch(record.get('sha256', ''))):
        raise ValueError(f'Invalid official package URL/checksum: {record["name"]}')
    return url


def dependency_audit(records: list[dict]) -> int:
    # This exact check uses Conda's own version/build semantics, not PEP 440.
    from conda.models.match_spec import MatchSpec
    from conda.models.records import PackageRecord

    by_name = {r['name']: PackageRecord.from_objects(r) for r in records}
    if len(by_name) != len(records):
        raise ValueError('Duplicate package names in baseline')
    by_name['__win'] = PackageRecord(name='__win', version='10.0', build='0',
                                   build_number=0, channel='@', subdir='win-64')
    checked = 0
    for record in records:
        for dependency in record.get('depends', []):
            spec = MatchSpec(dependency)
            name = spec.get_exact_value('name')
            if name not in by_name or not spec.match(by_name[name]):
                raise ValueError(f'{record["name"]} has unsatisfied dependency: {dependency}')
            checked += 1
        for constraint in record.get('constrains', []):
            spec = MatchSpec(constraint)
            name = spec.get_exact_value('name')
            if name in by_name and not spec.match(by_name[name]):
                raise ValueError(f'{record["name"]} has violated constraint: {constraint}')
    for requested in REQUESTED:
        spec = MatchSpec(requested)
        if not spec.match(by_name[spec.get_exact_value('name')]):
            raise ValueError(f'Baseline does not satisfy {requested}')
    return checked


def python_file_audit(engine: Path, records: list[dict]) -> tuple[int, list[dict]]:
    checked = 0
    distributions = []
    for record in records:
        for entry in record.get('paths_data', {}).get('paths', []):
            relative = entry['_path'].replace('\\', '/')
            if relative.lower().startswith('site-packages/'):
                relative = 'Lib/' + relative
            if not relative.lower().startswith('lib/site-packages/') or relative.endswith('.pyc'):
                continue
            expected = entry.get('sha256_in_prefix') or entry.get('sha256')
            if expected is None:
                continue  # Generated entry points/bytecode are not archive payloads.
            path = engine / relative
            if not path.is_file() or digest(path) != expected:
                raise ValueError(f'Conda-owned Python file modified or missing: {record["name"]}: {relative}')
            checked += 1
            parts = Path(relative).parts
            if len(parts) == 4 and parts[-1] in ('METADATA', 'PKG-INFO'):
                metadata = email.message_from_bytes(path.read_bytes())
                if metadata['Version'] != record['version']:
                    raise ValueError(f'Conda/Pip distribution version mismatch: {record["name"]}')
                distributions.append(dict(name=metadata['Name'], version=metadata['Version'],
                                          conda_package=record['name']))
    return checked, sorted(distributions, key=lambda r: r['name'].lower())


def build(engine: Path, cache: Path, output: Path) -> dict:
    records = sorted((json.loads(p.read_text(encoding='utf-8'))
                      for p in (engine / 'conda-meta').glob('*.json')), key=lambda r: r['name'])
    if not records:
        raise ValueError('No conda-meta records in the supplied engine')
    dependency_count = dependency_audit(records)
    checked_files, distributions = python_file_audit(engine, records)
    packages = []
    for record in records:
        url = checked_url(record)
        archive = cache / record['fn']
        if not archive.is_file() or digest(archive) != record['sha256']:
            raise ValueError(f'Original package archive missing or corrupt: {record["fn"]}')
        size = archive.stat().st_size
        if record.get('size') != size:
            raise ValueError(f'Archive size differs from package metadata: {record["fn"]}')
        packages.append(dict(name=record['name'], version=record['version'],
            build=record['build'], build_number=record['build_number'], subdir=record['subdir'],
            filename=record['fn'], url=url, sha256=record['sha256'], bytes=size,
            depends=record.get('depends', []), constrains=record.get('constrains', [])))
    header = ('# Satellite Studio 7.2 / verified Windows x86_64 native engine\n'
              '# Python 3.11; exact Conda archives; SHA-256 checked.\n'
              '# Install with conda create --prefix <private-prefix> --file <this-file>.\n'
              '# Pip-only dependencies are provided by the separate pip lock.\n'
              '@EXPLICIT\n')
    content = header + ''.join(f'{p["url"]}#sha256:{p["sha256"]}\n' for p in packages)
    manifest = dict(schema='SatelliteStudio.EngineCondaLock/1', engine_release='7.2.0',
        provenance=dict(baseline_application_series='SatelliteStudioV7',
                        source='validated installed engine and verified original package archives'),
        target=dict(subdir='win-64', os='windows', architecture='x86_64', minimum_windows_major=10),
        lock_file='conda-win-64.lock', lock_sha256=hashlib.sha256(content.encode()).hexdigest(),
        package_count=len(packages), total_archive_bytes=sum(p['bytes'] for p in packages),
        virtual_package_requirements=sorted({d for p in packages for d in p['depends'] if d.startswith('__')}),
        audit=dict(dependency_edges_checked=dependency_count,
                   conda_python_payload_hashes_checked=checked_files,
                   conda_python_distributions=distributions,
                   package_archives_sha256_verified=True),
        requested_specs=list(REQUESTED), packages=packages)
    output.mkdir(parents=True, exist_ok=True)
    (output / 'conda-win-64.lock').write_text(content, encoding='utf-8', newline='\n')
    (output / 'engine-lock.json').write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + '\n',
                                          encoding='utf-8', newline='\n')
    return manifest


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--engine', type=Path, required=True)
    parser.add_argument('--cache', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    result = build(args.engine, args.cache, args.output)
    print(json.dumps({key: result[key] for key in
                     ('package_count', 'total_archive_bytes', 'lock_sha256', 'virtual_package_requirements')}))
