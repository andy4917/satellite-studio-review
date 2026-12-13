"""Resolve the folder the Results button should open without changing project state."""
from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QMessageBox


def _existing(value, *, file=False):
    if not value:
        return None
    try:
        path = Path(value)
        # Empty or relative saved paths must never open the process working directory.
        if not path.is_absolute():
            return None
        if file:
            return path.parent if path.is_file() else None
        return path if path.is_dir() else None
    except (TypeError, ValueError, OSError):
        return None


def _saved_folder(project, value):
    if isinstance(value, dict):
        try:
            value = project.resolve(value)
        except (KeyError, ValueError, TypeError, OSError, RuntimeError):
            return None
    return _existing(value)


def _result_candidates(workspace, nisar):
    project = getattr(workspace, 'project', None)
    root = _existing(getattr(project, 'root', None))
    job = getattr(workspace, 'job', None)
    last = getattr(workspace, 'last_run', None)
    if getattr(job, 'active', False):
        yield _existing(getattr(job, 'folder', None) if nisar else last)

    # A highlighted entry can precede the double-click that loads its raster.
    # Ignore old list selections once the list has been hidden.
    listing = getattr(workspace, 'results', None)
    if listing is not None and listing.isVisible():
        item = listing.currentItem()
        if item is not None and item.isSelected():
            yield _existing(item.data(Qt.ItemDataRole.UserRole), file=True)

    results = getattr(workspace, 'v3_results', None)
    component = getattr(results, 'key', None)
    if component in ('east', 'up'):
        paths = getattr(getattr(workspace, 'v3_multi', None), 'paths', None) or {}
        yield _existing(paths.get(component), file=True)

    products = getattr(getattr(workspace, 'v4_result_ui', None), 'products', None)
    yield _existing(getattr(products, 'companion', None), file=True)
    info = getattr(getattr(workspace, 'viewer', None), 'info', None)
    selected = _existing(getattr(info, 'path', None), file=True)
    if nisar:
        kind = getattr(workspace, '_v6_result_kind', None)
        if kind and hasattr(info, 'attrs'):
            from ..app.nisar_result_kind import kind_for_info
            if kind_for_info(info) != kind:
                selected = None
        yield selected
        state = getattr(workspace, '_v6_results_by_kind', {}).get(kind, {})
        yield _existing(state.get('path'), file=True)
        saved = getattr(project, 'data', {}).get('nisar', {})
        if not kind:
            inputs = getattr(workspace, 'products', None)
            if inputs:
                kind = 'soil' if inputs[0].kind == 'SME2' else 'displacement'
        if kind != 'soil':
            yield _saved_folder(project, saved.get('last_mintpy'))
        if kind != 'displacement':
            yield _saved_folder(project, saved.get('last_sme2'))
    else:
        tracks = getattr(workspace, 'v3_tracks', None)
        track = getattr(tracks, 'active', None)
        opposite = None
        if root and track in ('ASC', 'DESC'):
            opposite = root / 'analysis' / ('DESC' if track == 'ASC' else 'ASC')
        # The viewer retains the previous raster when the input track changes.
        if selected and not (opposite and selected.is_relative_to(opposite)
                             and component not in ('ASC', 'DESC')):
            yield selected
        state = getattr(tracks, 'state', {}).get(track, {})
        yield _saved_folder(project, state.get('last_run'))
        previous = _existing(last)
        if previous and not (opposite and previous.is_relative_to(opposite)):
            yield previous
        output = getattr(workspace, 'output_path', None)
        if output is not None:
            yield _existing(output.text())
    if root:
        yield _existing(root / 'analysis')
        yield root


def result_folder(workspace, *, nisar=False):
    return next((p for p in _result_candidates(workspace, nisar) if p is not None), None)


def open_results_folder(workspace, *, nisar=False):
    folder = result_folder(workspace, nisar=nisar)
    if folder is not None:
        try:
            if QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder))):
                return True
        except (OSError, RuntimeError):
            pass
    from ..input.language import active_language
    lang = getattr(active_language(), 'lang', 'ko')
    message = {'ko':'결과 폴더를 열 수 없습니다.', 'ja':'結果フォルダーを開けません。',
               'en':'Could not open the results folder.'}
    QMessageBox.warning(workspace, 'Satellite Studio',
                        message.get(lang,message['ko']) + ('\n'+str(folder) if folder else ''))
    return False
