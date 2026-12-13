"""Undo a verified native Codex file update observed in the active project."""
from collections import OrderedDict
from contextlib import contextmanager
from dataclasses import dataclass
from hashlib import sha256
import os
from pathlib import Path
import re
import stat

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import QPushButton


LIMIT = 256 * 1024
HUNK = re.compile(r'@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@(?: .*)?')


def patch_result(original, patch):
    """Compute the exact expected post-image using ordered, numbered unified hunks."""
    if not patch or len(patch) > LIMIT or '\x00' in patch or b'\x00' in original:
        raise ValueError
    text = original.decode('utf-8')
    ending = '\r\n' if '\r\n' in text else '\n'
    text = text.replace(ending, '\n')
    if '\r' in text or (ending == '\r\n' and b'\n' in original.replace(b'\r\n', b'')):
        raise ValueError
    if text and not text.endswith('\n'):
        raise ValueError
    source = text.split('\n')[:-1]
    lines = patch.removesuffix('\n').split('\n')
    cursor = index = 0
    result = []
    while index < len(lines):
        header = HUNK.fullmatch(lines[index])
        if not header:
            raise ValueError
        old, old_count, new, new_count = (int(value or '1') for value in header.groups())
        old_start = old - int(old_count > 0)
        new_start = new - int(new_count > 0)
        if not cursor <= old_start <= len(source):
            raise ValueError
        result.extend(source[cursor:old_start])
        if len(result) != new_start:
            raise ValueError
        cursor = old_start
        index += 1
        while index < len(lines) and not lines[index].startswith('@@ '):
            line = lines[index]
            if not line or line[0] not in ' +-':
                raise ValueError
            if line[0] in ' -':
                if cursor >= len(source) or source[cursor] != line[1:]:
                    raise ValueError
                cursor += 1
            if line[0] in ' +':
                result.append(line[1:])
            index += 1
        if cursor != old_start + old_count or len(result) != new_start + new_count:
            raise ValueError
    result.extend(source[cursor:])
    return (ending.join(result) + (ending if result else '')).encode('utf-8')


def project_file(root, name):
    if not root or not isinstance(name, str) or not name:
        raise ValueError
    root = Path(root).resolve(strict=True)
    path = root / name
    # Disallow a redirected path, alternate stream, or hard-linked file.
    if any(':' in part for part in path.parts[1:]) or path.resolve(strict=True) != path or not path.is_relative_to(root):
        raise ValueError
    info = path.stat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > LIMIT:
        raise ValueError
    return path


@contextmanager
def locked_file(path):
    """Pin the target and deny competing writers/renames while verifying and restoring."""
    if os.name == 'nt':
        import ctypes
        from ctypes import wintypes
        import msvcrt
        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        open_file = kernel.CreateFileW
        open_file.restype = wintypes.HANDLE
        open_file.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                              wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
        handle = open_file(str(path), 0xc0000000, 0, None, 3, 0x00200000, None)
        if handle == wintypes.HANDLE(-1).value:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            descriptor = msvcrt.open_osfhandle(handle, os.O_BINARY | os.O_RDWR)
        except Exception:
            kernel.CloseHandle(wintypes.HANDLE(handle))
            raise
        with os.fdopen(descriptor, 'r+b', buffering=0) as stream:
            yield stream
    else:
        import fcntl
        with os.fdopen(os.open(path, os.O_RDWR | os.O_NOFOLLOW), 'r+b', buffering=0) as stream:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
            yield stream


@dataclass
class SavedChange:
    path: Path
    original: bytes
    patch: str
    digest: bytes
    identity: tuple = ()


class FileUndo(QObject):
    changed = Signal()

    def __init__(self, dock):
        super().__init__(dock)
        self.dock = dock
        self.pending = OrderedDict()
        self.ready = OrderedDict()
        dock.session.file_event.connect(self.observe)

    def observe(self, uid, item, complete):
        project = self.dock.project_key
        if not project or item.get('type') != 'fileChange':
            return
        key = (project, uid)
        change = self.pending.pop(key, None)
        changes = item.get('changes') or []
        if len(changes) != 1 or not isinstance(changes[0], dict) or not uid:
            return
        update = changes[0]
        kind = update.get('kind') or {}
        if not isinstance(kind, dict) or kind.get('type') != 'update' or kind.get('move_path') or kind.get('movePath'):
            return
        try:
            path = project_file(self.dock.connection.window.project.root, update.get('path'))
            with path.open('rb') as stream:
                value = stream.read(LIMIT + 1)
                info = os.fstat(stream.fileno())
            if len(value) > LIMIT or info.st_nlink != 1:
                return
            patch = update.get('diff')
            if not complete and item.get('status') == 'inProgress':
                expected = patch_result(value, patch)
                if expected != value and len(expected) <= LIMIT:
                    self.pending[key] = SavedChange(path, value, patch, sha256(expected).digest())
                    if len(self.pending) > 16:
                        self.pending.popitem(last=False)
            elif (complete and item.get('status') == 'completed' and change and change.path == path
                  and change.patch == patch and change.digest == sha256(value).digest()):
                change.identity = (info.st_dev, info.st_ino)
                self.ready[key] = change
                if len(self.ready) > 16:
                    self.ready.popitem(last=False)
                body = self.dock.progress_blocks.get(uid)
                if body:
                    self.attach(body, uid)
                self.changed.emit()
        except (OSError, ValueError, TypeError, OverflowError, RuntimeError):
            return

    def attach(self, body, uid):
        key = (self.dock.project_key, uid)
        group = getattr(body, 'activity_group', None)
        if key in self.ready and group is not None and not hasattr(body, 'undo_button'):
            button = UndoButton(self, key, self.ready[key].path.name)
            body.undo_button = button
            group.details.insertWidget(group.details.indexOf(body) + 1, button, 0, Qt.AlignmentFlag.AlignLeft)
            body.destroyed.connect(button.deleteLater)

    def restore(self, key):
        change = self.ready.get(key)
        if not change or key[0] != self.dock.project_key:
            return False
        try:
            project_file(self.dock.connection.window.project.root, str(change.path))
            with locked_file(change.path) as stream:
                info = os.fstat(stream.fileno())
                current = stream.read(LIMIT + 1)
                if ((info.st_dev, info.st_ino) != change.identity or info.st_nlink != 1 or
                        sha256(current).digest() != change.digest):
                    raise ValueError
                def write_all(content):
                    stream.seek(0)
                    if stream.write(content) != len(content):
                        raise OSError('Incomplete write')
                    stream.truncate()
                    os.fsync(stream.fileno())
                try:
                    write_all(change.original)
                except OSError:
                    write_all(current)
                    raise
        except OSError:
            return False
        except (ValueError, RuntimeError):
            self.ready.pop(key, None)
            self.changed.emit()
            return False
        self.ready.pop(key)
        self.changed.emit()
        return True


class UndoButton(QPushButton):
    def __init__(self, history, key, name):
        self.history, self.key = history, key
        tr = history.dock.connection.text
        super().__init__(tr('파일 변경 실행 취소', 'Undo file change'))
        description = tr(f'{name} 변경 실행 취소', f'Undo changes to {name}')
        self.setToolTip(description)
        self.setAccessibleName(description)
        self.clicked.connect(self.restore_file)
        history.changed.connect(self.refresh)

    def refresh(self):
        self.setEnabled(self.key in self.history.ready)

    def restore_file(self):
        tr = self.history.dock.connection.text
        if self.history.restore(self.key):
            self.setText(tr('파일 복원 완료', 'File restored'))
        else:
            self.setText(tr('파일 상태 확인 필요', 'Check file state'))
            self.setToolTip(tr('파일이 변경되었거나 잠겨 있습니다.', 'The file changed or is locked.'))
