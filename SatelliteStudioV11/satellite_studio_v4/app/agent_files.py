"""One project data-file choice supplied to a synchronous native UI action."""
from contextlib import contextmanager
from contextvars import ContextVar
from fnmatch import fnmatch
from pathlib import Path
import re
from PySide6.QtWidgets import QFileDialog

_choice = ContextVar('studio_file_choice', default=None)
_DATA = {'.h5','.he5','.hdf5','.tif','.tiff','.json','.geojson','.csv','.tsv','.xlsx','.xls',
         '.npz','.png','.jpeg','.jpg','.svg','.pdf','.txt','.kmz','.kml','.zip','.nc'}

@contextmanager
def project_choice(root, path, mode):
    target = (Path(root) / path).resolve()
    if not target.is_relative_to(Path(root).resolve()) or target.suffix.lower() not in _DATA:
        raise ValueError('Select a supported data file inside this project.')
    if mode == 'open' and not target.is_file():
        raise ValueError('Input file does not exist.')
    if mode == 'save' and (target.exists() or not target.parent.is_dir()):
        raise ValueError('Choose a new file in an existing project folder.')
    state = dict(path=target, mode=mode, used=False, error=None)
    token = _choice.set(state)
    try:
        yield state
    finally:
        _choice.reset(token)

def _choose(mode, native, *args, **kwargs):
    state = _choice.get()
    if state is None:
        return native(*args, **kwargs)
    filters = args[3] if len(args)>3 else kwargs.get('filter','')
    patterns = re.findall(r'\*\.[a-zA-Z0-9]+', filters)
    path = state['path']
    if (state['used'] or mode != state['mode'] or
            (patterns and not any(fnmatch(path.name.lower(), p.lower()) for p in patterns))):
        state['error'] = 'File choice does not match this native dialog.'
        return '', ''
    state['used'] = True
    return str(path), ''

def open_data_file(*args, **kwargs):
    return _choose('open', QFileDialog.getOpenFileName, *args, **kwargs)

def save_data_file(*args, **kwargs):
    return _choose('save', QFileDialog.getSaveFileName, *args, **kwargs)
