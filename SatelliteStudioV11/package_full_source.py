"""Create the editable V11 source archive and its file manifest."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import zipfile
from satellite_studio_v4.app import __version__

ROOT = Path(__file__).resolve().parent
OUTPUT = ROOT / 'release' / 'SatelliteStudio-v11.0.0-Full-Resources.zip'
INCLUDE = ('satellite_studio_v4', 'engine_bridge', 'assets', 'docs', 'tests', 'third_party_licenses', 'vendor', 'tools')
SINGLES = ('launcher.py', 'build_visual.py', 'package_full_source.py', 'package_release.py', 'collect_notices.py',
           'SatelliteStudioV11.spec', 'StudioV11.iss', 'requirements-build.txt',
           'Guide-v11.html', 'README.md')
AGENT_RESOURCES = ('docs/AI-Agent-Guide.md', 'tools/studio_agent_client.py',
                   'satellite_studio_v4/app/live_control.py',
                   'satellite_studio_v4/app/agent_connection.py',
                   'satellite_studio_v4/app/codex_session.py', 'satellite_studio_v4/app/codex_chat.py')


def main() -> None:
    missing = [name for name in AGENT_RESOURCES if not (ROOT / name).is_file()]
    if missing:
        raise RuntimeError('Incomplete V11 AI control resources: ' + ', '.join(missing))
    files = [ROOT / name for name in SINGLES]
    for folder in INCLUDE:
        files.extend(path for path in (ROOT / folder).rglob('*') if path.is_file())
    files = sorted(path for path in files if '__pycache__' not in path.parts
                   and path.suffix not in ('.pyc', '.pyo', '.pyd')
                   and not (path.relative_to(ROOT).parts[0] == 'tests' and path.suffix != '.py'))
    python_count = sum(path.suffix == '.py' for path in files)
    application_count = sum(path.suffix == '.py' and
                            (path.name == 'launcher.py' or path.relative_to(ROOT).parts[0]
                             in ('satellite_studio_v4', 'engine_bridge')) for path in files)
    if application_count < 177:
        raise RuntimeError(f'Incomplete V11 application: {application_count} Python files')
    manifest = {'schema': 'SatelliteStudioV11.Source/1', 'application_version': __version__,
                'application_python_files': application_count,
                'total_python_files': python_count,
                'agent_resources': list(AGENT_RESOURCES),
                'first_party_pyd_files': 0, 'files': {}}
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    temporary = OUTPUT.with_suffix('.zip.partial')
    with zipfile.ZipFile(temporary, 'w', zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        for path in files:
            name = path.relative_to(ROOT).as_posix()
            raw = path.read_bytes()
            manifest['files'][name] = {'sha256': hashlib.sha256(raw).hexdigest(),
                                       'bytes': len(raw)}
            archive.writestr('SatelliteStudioV11/' + name, raw)
        archive.writestr('SatelliteStudioV11/Source-Manifest.json',
                         json.dumps(manifest, ensure_ascii=False, indent=2))
    with zipfile.ZipFile(temporary) as archive:
        if archive.testzip():
            raise RuntimeError('Source ZIP CRC check failed')
    temporary.replace(OUTPUT)
    (ROOT / 'Source-Manifest.json').write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({'status': 'passed', 'path': str(OUTPUT),
                      'application_python_files': application_count,
                      'bytes': OUTPUT.stat().st_size}, ensure_ascii=False))


if __name__ == '__main__':
    main()
