import os
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QLabel, QWidget

from test_live_control import app
from satellite_studio_v4.app.chat_activity import ActivityGroup
from satellite_studio_v4.app.chat_undo import FileUndo, patch_result


class Session(QObject):
    file_event = Signal(str, object, bool)


PATCH = '@@ -1,3 +1,3 @@\n first\n-old\n+new\n last\n'
BEFORE = b'first\r\nold\r\nlast\r\n'
AFTER = b'first\r\nnew\r\nlast\r\n'


@pytest.fixture
def history(tmp_path, app):
    dock = QWidget()
    dock.project_key = 'project'
    dock.session = Session(dock)
    dock.connection = SimpleNamespace(window=SimpleNamespace(project=SimpleNamespace(root=tmp_path)),
                                      text=lambda ko, en: en)
    dock.progress_blocks = {}
    history = FileUndo(dock)
    yield history
    dock.deleteLater()
    app.processEvents()


def emit(history, uid, path, completed, *, status=None, kind='update', patch=PATCH):
    item = dict(type='fileChange', id=uid, status=status or ('completed' if completed else 'inProgress'),
                changes=[dict(path=str(path), kind={'type': kind}, diff=patch)])
    history.dock.session.file_event.emit(uid, item, completed)


def change_file(history, path, uid='turn/edit'):
    path.write_bytes(BEFORE)
    emit(history, uid, path, False)
    path.write_bytes(AFTER)
    emit(history, uid, path, True)
    return 'project', uid


def test_canonical_row_controls_restore_only_their_own_file(history, tmp_path):
    first, second = tmp_path/'one.txt', tmp_path/'two.txt'
    key = change_file(history, first)
    change_file(history, second, 'turn/second')
    group = ActivityGroup(history.dock.connection.text)
    original, canonical, other = QLabel(), QLabel(), QLabel()
    for body, uid in [(original, key[1]), (canonical, key[1]), (other, 'turn/second')]:
        group.add(body, 'File changes')
        history.attach(body, uid)
        assert 'Undo changes to' in body.undo_button.accessibleName()
    history.dock.project_key = 'different'
    assert not history.restore(key)
    assert first.read_bytes() == AFTER
    history.dock.project_key = 'project'
    canonical.undo_button.click()
    assert first.read_bytes() == BEFORE and second.read_bytes() == AFTER
    assert not original.undo_button.isEnabled() and not canonical.undo_button.isEnabled()
    assert other.undo_button.isEnabled() and not history.restore(key)


def test_content_or_identity_changed_blocks_undo(history, tmp_path):
    path = tmp_path/'one.txt'
    key = change_file(history, path)
    path.write_text('unrelated edit')
    assert not history.restore(key) and path.read_text() == 'unrelated edit'
    key = change_file(history, path)
    moved = path.with_suffix('.old')
    path.rename(moved)
    path.write_bytes(AFTER)
    assert not history.restore(key) and path.read_bytes() == AFTER


def test_incomplete_unmatched_and_external_events_hidden(history, tmp_path):
    path = tmp_path/'one.txt'
    path.write_bytes(AFTER)
    emit(history, 'a', path, True)
    emit(history, 'a', path, False)
    emit(history, 'a', path, True)
    path.write_bytes(BEFORE)
    emit(history, 'b', path, False)
    path.write_bytes(AFTER)
    emit(history, 'b', path, True, status='failed')
    path.write_bytes(BEFORE)
    emit(history, 'c', path, False)
    path.write_bytes(AFTER + b'concurrent edit\n')
    emit(history, 'c', path, True)
    path.write_bytes(BEFORE)
    emit(history, 'd', path, False, kind='delete')
    file_link = tmp_path/'hardlink.txt'
    os.link(path, file_link)
    emit(history, 'e', file_link, False)
    subproject = tmp_path/'subproject'
    subproject.mkdir()
    history.dock.connection.window.project.root = subproject
    emit(history, 'f', path, False)
    assert not history.ready and not history.pending


def test_numbered_hunks_and_context_checked():
    source = b'a\nb\nc\nd\ne\n'
    diff = '@@ -1,1 +1,2 @@\n a\n+x\n@@ -4,1 +5,1 @@\n-d\n+y\n'
    assert patch_result(source, diff) == b'a\nx\nb\nc\ny\ne\n'
    for invalid in [diff.replace('+5,1', '+4,1'), diff.replace('-d', '-foo'), diff.replace('+1,2', '+1,3')]:
        with pytest.raises(ValueError):
            patch_result(source, invalid)
