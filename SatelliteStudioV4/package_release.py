"""Build the four V4 deliverables from the canonical source build."""
from __future__ import annotations

import hashlib
import marshal
import os
from pathlib import Path
import shutil
import subprocess
import types
import argparse

from PyInstaller.archive.readers import CArchiveReader
from PyInstaller.archive.writers import CArchiveWriter

ROOT = Path(__file__).resolve().parent
DIST = ROOT / 'dist' / 'Satellite Studio V4'
OUTPUT = ROOT / 'release' / 'v4-four'
BUILD = ROOT / 'build' / 'portable-release'
EXE = 'SatelliteStudio-v4.0.exe'
SETUP = 'SatelliteStudioSetup-v4.0.exe'


class StreamWriter(CArchiveWriter):
    def _write_entry(self, stream, entry):
        name, data, compress, kind = entry
        if isinstance(data, bytes):
            return self._write_blob(stream, data, name, kind, compress=compress)
        return super()._write_entry(stream, entry)


def normalized(code):
    if isinstance(code, types.CodeType):
        return code.replace(co_filename='<source>',
                            co_consts=tuple(normalized(x) for x in code.co_consts))
    return code


def verify_code(executable: Path):
    archive = CArchiveReader(str(executable))
    pyz = archive.open_embedded_archive('PYZ.pyz')
    count = 0
    for path in sorted((ROOT / 'satellite_studio_v4').rglob('*.py')):
        parts = path.relative_to(ROOT).with_suffix('').parts
        module = '.'.join(parts[:-1] if parts[-1] == '__init__' else parts)
        actual = pyz.extract(module)
        expected = compile(path.read_bytes(), module.replace('.', '/')+'.py',
                           'exec', dont_inherit=True)
        if normalized(actual) != normalized(expected):
            raise RuntimeError('Executable/source mismatch: ' + module)
        count += 1
    if count != 172:
        raise RuntimeError(f'Expected 172 package Python files, found {count}')
    scripts = [name for name, entry in archive.toc.items()
               if entry[-1] == 's' and name == 'launcher']
    if len(scripts) != 1 or normalized(marshal.loads(archive.extract('launcher'))) != normalized(
            compile((ROOT/'launcher.py').read_bytes(), 'launcher.py', 'exec', dont_inherit=True)):
        raise RuntimeError('Launcher/source mismatch')
    return count + 1


def portable():
    source = DIST / EXE
    internal = DIST / '_internal'
    if not source.is_file() or not (internal/'python312.dll').is_file():
        raise FileNotFoundError('Fresh onedir V4 build is incomplete')
    forbidden = ('satellite_studio.cp312-win_amd64.pyd',
                 'studio_platform.cp312-win_amd64.pyd', 'bridge.cp311-win_amd64.pyd')
    if any(path.name in forbidden for path in internal.rglob('*.pyd')):
        raise RuntimeError('Protected first-party .pyd leaked into the build')
    if not (internal/'engine_bridge/bridge.py').is_file():
        raise RuntimeError('Uncompiled MintPy bridge missing')
    verify_code(source)
    archive = CArchiveReader(str(source))
    entries = [(option, b'', False, 'o') for option in archive.options
               if not option.startswith('pyi-contents-directory')]
    names = set()
    for name, entry in archive.toc.items():
        names.add(name)
        entries.append((name, archive.extract(name), bool(entry[3]), entry[-1]))
    runtime_count = 0
    for path in sorted(internal.rglob('*')):
        if not path.is_file():
            continue
        name = path.relative_to(internal).as_posix()
        if name in names:
            raise RuntimeError('Duplicate runtime entry: ' + name)
        kind = 'b' if path.suffix.lower() in ('.dll', '.pyd', '.exe') else 'x'
        entries.append((name, str(path), True, kind))
        runtime_count += 1
    OUTPUT.mkdir(parents=True, exist_ok=True)
    BUILD.mkdir(parents=True, exist_ok=True)
    package = BUILD / 'portable.pkg'
    StreamWriter(str(package), entries, 'python312.dll')
    temporary = BUILD / (EXE + '.partial')
    with source.open('rb') as old, temporary.open('wb') as new:
        remaining = archive._start_offset
        while remaining:
            block = old.read(min(1024*1024, remaining))
            if not block:
                raise EOFError('Bootloader copy ended early')
            new.write(block)
            remaining -= len(block)
        with package.open('rb') as payload:
            shutil.copyfileobj(payload, new, 1024*1024)
    bundled = CArchiveReader(str(temporary))
    if any(option.startswith('pyi-contents-directory') for option in bundled.options):
        raise RuntimeError('Portable EXE retained an external runtime option')
    bundled_names = {name.replace('\\', '/'): name for name in bundled.toc}
    if any(name in bundled_names for name in forbidden):
        raise RuntimeError('Protected first-party .pyd in portable EXE')
    for key in ('python312.dll','engine_bridge/bridge.py',
                'PySide6/QtWebEngineProcess.exe','Guide-v4.html'):
        expected = (internal/key).read_bytes()
        if hashlib.sha256(bundled.extract(bundled_names[key])).digest() != hashlib.sha256(expected).digest():
            raise RuntimeError('Portable resource mismatch: '+key)
    verify_code(temporary)
    shutil.copy2(temporary, OUTPUT / EXE)
    return runtime_count


def installer():
    compiler = Path(os.environ.get('INNO_SETUP_COMPILER',shutil.which('ISCC.exe') or 'ISCC.exe'))
    if not compiler.is_file():
        raise FileNotFoundError('Inno Setup compiler')
    command = [str(compiler), '/Qp', '/DSourceRoot='+str(DIST),
               '/DReleaseOutput='+str(OUTPUT), str(ROOT/'StudioV4.iss')]
    result = subprocess.run(command, text=True, capture_output=True)
    BUILD.mkdir(parents=True, exist_ok=True)
    (BUILD/'installer.log').write_text(result.stdout+'\n'+result.stderr,encoding='utf-8')
    if result.returncode or not (OUTPUT/SETUP).is_file():
        raise RuntimeError('Installer build failed; see build/portable-release/installer.log')


def main():
    global OUTPUT
    parser=argparse.ArgumentParser()
    parser.add_argument('--output',type=Path,default=OUTPUT)
    args=parser.parse_args();OUTPUT=args.output.resolve()
    runtime_count = portable()
    installer()
    for name, source in (("SatelliteStudio-v4.0-Full-Resources.zip",
                          ROOT/'release'/'SatelliteStudio-v4.0-Full-Resources.zip'),
                         ("SatelliteStudio-v4.0-VisualScripting.html",
                          ROOT/'SatelliteStudio-v4.0-VisualScripting.html')):
        shutil.copy2(source, OUTPUT/name)
    print(f'passed: code={verify_code(OUTPUT/EXE)} runtime={runtime_count} four_files={OUTPUT}')


if __name__ == '__main__':
    main()
