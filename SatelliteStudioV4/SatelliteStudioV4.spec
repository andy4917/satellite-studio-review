# -*- mode: python ; coding: utf-8 -*-
"""Fresh PyInstaller build from V1 + V2/V3/V4 Python sources.

No first-party Nuitka .pyd is collected. External scientific/Qt extensions
remain ordinary third-party runtime dependencies.
"""
from pathlib import Path
from PyInstaller.utils.hooks import collect_all, collect_submodules, copy_metadata

root = Path(SPECPATH)
datas = []
datas.append((str(root / 'Guide-v4.html'), '.'))
for folder in ('assets', 'docs', 'engine_bridge'):
    for path in (root / folder).rglob('*'):
        if path.is_file() and '__pycache__' not in path.parts and path.suffix != '.pyc':
            datas.append((str(path), folder + '/' + path.relative_to(root / folder).parent.as_posix()))
extra_datas, binaries, hidden = collect_all('rasterio')
datas += extra_datas
hidden += ['matplotlib.backends.backend_qtagg', 'matplotlib.backends.backend_pdf',
           'matplotlib.backends.backend_svg', 'vtkmodules.vtkInteractionStyle',
           'PySide6.QtPdf','PySide6.QtPdfWidgets',
           'vtkmodules.vtkRenderingOpenGL2', 'vtkmodules.vtkRenderingFreeType',
           'vtkmodules.qt.QVTKRenderWindowInteractor']
for package in ('satellite_studio_v4',):
    hidden += collect_submodules(package)
for package in ('esda', 'libpysal', 'scipy', 'geopandas', 'scikit-learn',
                'pandas', 'pyproj', 'pyogrio'):
    datas += copy_metadata(package)

a = Analysis([str(root / 'launcher.py')], pathex=[str(root)],
             binaries=binaries, datas=datas, hiddenimports=hidden,
             hookspath=[], hooksconfig={}, runtime_hooks=[], excludes=['tkinter'],
             noarchive=False, optimize=0)
forbidden = ('satellite_studio.cp312-win_amd64.pyd',
             'studio_platform.cp312-win_amd64.pyd', 'bridge.cp311-win_amd64.pyd')
assert not any(Path(entry[1]).name in forbidden for entry in a.binaries), 'Protected application .pyd included'
# Keep every editable application module available in the EXE, including modules
# loaded dynamically by the UI and optional QA. Unused historical modules remain
# identifiable in the source atlas and do not run automatically.
pure_by_name = {entry[0]: entry for entry in a.pure}
for package in ('satellite_studio_v4',):
    for path in (root / package).rglob('*.py'):
        parts = path.relative_to(root).with_suffix('').parts
        name = '.'.join(parts[:-1] if parts[-1] == '__init__' else parts)
        pure_by_name[name] = (name, str(path), 'PYMODULE')
a.pure = list(pure_by_name.values())
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True,
          name='SatelliteStudio-v4.0', debug=False, strip=False,
          upx=False, console=False)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False,
               name='Satellite Studio V4')
