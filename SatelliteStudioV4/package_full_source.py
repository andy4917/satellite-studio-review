"""Create the editable V4 source archive and its file manifest."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import zipfile

ROOT = Path(__file__).resolve().parent
OUTPUT = ROOT / 'release' / 'SatelliteStudio-v4.0-Full-Resources.zip'
INCLUDE = ('satellite_studio_v4', 'engine_bridge', 'assets', 'docs')
SINGLES = ('launcher.py', 'build_visual.py', 'package_full_source.py', 'package_release.py',
           'SatelliteStudioV4.spec', 'StudioV4.iss', 'requirements-build.txt',
           'Guide-v4.html', 'README.md')


def main() -> None:
    files = [ROOT / name for name in SINGLES]
    for folder in INCLUDE:
        files.extend(path for path in (ROOT / folder).rglob('*') if path.is_file())
    files = sorted(path for path in files if '__pycache__' not in path.parts
                   and path.suffix not in ('.pyc', '.pyo', '.pyd'))
    python_count = sum(path.suffix == '.py' for path in files)
    application_count = sum(path.suffix == '.py' and
                            (path.name == 'launcher.py' or path.relative_to(ROOT).parts[0]
                             in ('satellite_studio_v4', 'engine_bridge')) for path in files)
    if application_count != 177:
        raise RuntimeError(f'Incomplete V4 application: {application_count} Python files')
    manifest = {'schema': 'SatelliteStudioV4.Source/1',
                'application_python_files': application_count,
                'total_python_files': python_count,
                'first_party_pyd_files': 0, 'files': {}}
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    temporary = OUTPUT.with_suffix('.zip.partial')
    with zipfile.ZipFile(temporary, 'w', zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        for path in files:
            name = path.relative_to(ROOT).as_posix()
            raw = path.read_bytes()
            manifest['files'][name] = {'sha256': hashlib.sha256(raw).hexdigest(),
                                       'bytes': len(raw)}
            archive.writestr('SatelliteStudioV4/' + name, raw)
        archive.writestr('SatelliteStudioV4/Source-Manifest.json',
                         json.dumps(manifest, ensure_ascii=False, indent=2))
    with zipfile.ZipFile(temporary) as archive:
        if archive.testzip():
            raise RuntimeError('Source ZIP CRC check failed')
    temporary.replace(OUTPUT)
    print(json.dumps({'status': 'passed', 'path': str(OUTPUT),
                      'application_python_files': application_count,
                      'bytes': OUTPUT.stat().st_size}, ensure_ascii=False))


if __name__ == '__main__':
    main()
