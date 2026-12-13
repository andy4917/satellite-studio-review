"""Recent project tracking and independent project copies; no analysis changes."""
from satellite_studio_v4.core.folder_picker import choose_directory
from pathlib import Path
import copy
import json
import shutil
import uuid
from PySide6.QtCore import QObject, QThread, QTimer, Signal, Qt, QUrl
from PySide6.QtGui import QAction, QDesktopServices
from PySide6.QtWidgets import QMenu, QFileDialog, QInputDialog, QProgressDialog
from satellite_studio_v4.platform.project import Project, validate_project_name


def identity(path):
    stat = Path(path).stat()
    return [stat.st_dev, stat.st_ino] if stat.st_ino else None


def rebase_paths(value, source, destination):
    if isinstance(value, dict):
        return {k: rebase_paths(v, source, destination) for k, v in value.items()}
    if isinstance(value, list):
        return [rebase_paths(v, source, destination) for v in value]
    if isinstance(value, str):
        candidate = Path(value)
        if candidate.is_absolute():
            try:
                return str(destination / candidate.relative_to(source))
            except ValueError:
                pass
    return value


class RecentIndex:
    def __init__(self, state):
        self.state = state
        try:
            self.records = json.loads(str(state.value('recent_identity', '{}')))
        except (ValueError, TypeError):
            self.records = {}
        if not isinstance(self.records, dict):
            self.records = {}

    def entries(self, paths):
        entries, updated, records = [], [], {}
        for original in paths:
            path = Path(original)
            previous = self.records.get(original, {})
            if not isinstance(previous, dict):
                previous = {}
            if not path.is_file() and previous.get('identity'):
                # Same directory file rename, or project folder rename within its parent.
                candidates = []
                try:
                    candidates.extend(path.parent.glob('*.json'))
                    candidates.extend(path.parent.parent.glob('*/*.json'))
                except OSError:
                    pass
                matches = []
                for candidate in candidates:
                    try:
                        same_file = identity(candidate) == previous['identity']
                        candidate_data = json.loads(candidate.read_text(encoding='utf-8'))
                        if not isinstance(candidate_data, dict):
                            continue
                        same_project = candidate_data.get('id') == previous.get('id') if previous.get('id') else same_file
                        if same_project:
                            matches.append(candidate)
                    except (OSError, ValueError, UnicodeError):
                        pass
                if len(set(matches)) == 1:
                    path = matches[0]
            key = str(path)
            if key.casefold() in {p.casefold() for p in updated}:
                continue
            updated.append(key)
            try:
                data = json.loads(path.read_text(encoding='utf-8'))
                if not isinstance(data, dict):
                    raise ValueError('Project manifest must be a JSON object')
                valid = data.get('schema_version') == 1 and data.get('module', 'insar') in ('insar', 'nisar', 'moran')
                label = data['name']
                if previous.get('data_name') == label:
                    label = previous.get('display_name', label)
                    if previous.get('folder') and path.parent.name != previous['folder']:
                        label = path.parent.name
                    elif previous.get('filename') and path.name != previous['filename']:
                        label = path.stem
                records[key] = dict(identity=identity(path), id=data['id'], data_name=data['name'],
                                    display_name=label, folder=path.parent.name, filename=path.name)
                entries.append((label, key, valid))
            except (OSError, ValueError, KeyError, TypeError):
                records[key] = previous
                entries.append((previous.get('display_name', path.parent.name), key, False))
        if records != self.records:
            self.state.setValue('recent_identity', json.dumps(records, ensure_ascii=False))
        self.records = records
        if updated != paths:
            self.state.setValue('recent', json.dumps(updated, ensure_ascii=False))
        return entries

    def remove(self, paths, path=None):
        remaining = [p for p in paths if path is not None and p.casefold() != str(path).casefold()]
        self.state.setValue('recent', json.dumps(remaining, ensure_ascii=False))
        self.records = {p: value for p, value in self.records.items() if p in remaining}
        self.state.setValue('recent_identity', json.dumps(self.records, ensure_ascii=False))


def copy_project(source, destination, name, data, progress=lambda value: None):
    """Stage a full project directory copy, publish only when complete."""
    source, destination = Path(source).resolve(), Path(destination).resolve()
    validate_project_name(name)
    if destination == source or destination.is_relative_to(source) or source.is_relative_to(destination):
        raise ValueError('원본 프로젝트와 겹치지 않는 새 폴더를 선택하세요.')
    if destination.exists():
        raise ValueError('이미 있는 폴더입니다. 다른 이름을 사용하세요.')
    destination.parent.mkdir(parents=True, exist_ok=True)
    total = sum(p.stat().st_size for p in source.rglob('*') if p.is_file())
    if shutil.disk_usage(destination.parent).free < total + 64 * 1024 * 1024:
        raise ValueError('프로젝트 전체를 저장할 여유 공간이 부족합니다.')
    staging = destination.parent / ('.studio-copy-' + uuid.uuid4().hex)
    copied = 0
    def transfer(src, dst):
        nonlocal copied
        if Path(src).is_symlink():
            raise ValueError('연결된 폴더·파일은 일반 파일로 옮긴 뒤 저장하세요.')
        shutil.copy2(src, dst)
        copied += Path(src).stat().st_size
        progress(min(99, int(copied * 100 / max(total, 1))))
        return dst
    try:
        if any(p.is_symlink() or (hasattr(p, 'is_junction') and p.is_junction()) for p in source.rglob('*')):
            raise ValueError('연결된 폴더·파일은 일반 파일로 옮긴 뒤 저장하세요.')
        shutil.copytree(source, staging, copy_function=transfer)
        record = copy.deepcopy(data)
        record.update(id=str(uuid.uuid4()), name=name, application_version='2.0.0')
        # Rebase only absolute paths inside this project, including engine manifests.
        # Relative project locations already remain portable. External source paths stay unchanged.
        def rebase(value):
            return rebase_paths(value, source, destination)
        record = rebase(record)
        for path in staging.rglob('*.json'):
            if path.name == 'project.json' or path == staging / Path(data.get('_project_filename', 'project.json')):
                continue
            try:
                original = json.loads(path.read_text(encoding='utf-8'))
                rebased = rebase(original)
                if rebased != original:
                    path.write_text(json.dumps(rebased, ensure_ascii=False, indent=2), encoding='utf-8')
            except (OSError, ValueError, UnicodeError):
                pass
        record.pop('_project_filename', None)
        old_manifest = staging / data.get('_project_filename', 'project.json')
        if old_manifest.name != 'project.json' and old_manifest.is_file():
            old_manifest.unlink()
        Project(staging / 'project.json', record).save()
        # Windows rename fails if another process created the destination meanwhile.
        staging.rename(destination)
        progress(100)
        return destination / 'project.json'
    except BaseException:
        if staging.exists() and staging.parent == destination.parent and staging.name.startswith('.studio-copy-'):
            shutil.rmtree(staging)
        raise


class CopyJob(QThread):
    progress = Signal(int)
    completed = Signal(str)
    failed = Signal(str)
    def __init__(self, project, destination, name, parent):
        super().__init__(parent)
        self.source, self.destination, self.name = project.root, destination, name
        self.data = copy.deepcopy(project.data)
        self.data['_project_filename'] = project.path.name
    def run(self):
        try:
            path = copy_project(self.source, self.destination, self.name, self.data, self.progress.emit)
            self.completed.emit(str(path))
        except Exception as exc:
            self.failed.emit(str(exc))


class ProjectFiles(QObject):
    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.index = RecentIndex(window.state)
        self.job = None
        self.retired = []
        window.hub.recent.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        window.hub.recent.customContextMenuRequested.connect(self.context_menu)
        menu = window.editor_menus[0]
        action = QAction('다른 이름으로 저장…', window)
        action.setShortcut('Ctrl+Shift+S')
        # Shift+S was Save All; keep that action under a separate shortcut.
        for existing in menu.actions():
            if existing.shortcut().toString() == 'Ctrl+Shift+S':
                existing.setShortcut('Ctrl+Alt+S')
        action.triggered.connect(self.save_as)
        menu.insertAction(next((a for a in menu.actions() if 'Save All' in a.text()), None), action)
        window.project_actions.append(action)
        self.save_action = action
        self.timer = QTimer(self)
        self.timer.setInterval(2000)
        self.timer.timeout.connect(self.refresh)
        self.last_entries = None
        self.timer.start()

    def refresh(self):
        entries = self.index.entries(self.window.recent_paths())
        self.relocate_sessions(entries)
        if entries != self.last_entries:
            self.last_entries = entries
            self.window.refresh_recent()

    def relocate_sessions(self, entries):
        """Reopen an idle renamed workspace so later saves never recreate the old folder."""
        w = self.window
        if self.job is not None or getattr(w, 'inspecting', False):
            return
        for key, (project, workspace) in list(w.sessions.items()):
            if project.path.is_file() or workspace.busy() or getattr(workspace.viewer, 'v2_pending', 0):
                continue
            matches = [(name, Path(path)) for name, path, valid in entries if valid and self.index.records.get(path, {}).get('id') == project.data['id']]
            if len(matches) != 1:
                continue
            name, path = matches[0]
            old_root = project.root
            # Capture portable settings without writing to the vanished filename.
            save = project.save
            project.save = lambda **kwargs: None
            try:
                workspace.capture()
            finally:
                project.save = save
            project.path, project.root = path.resolve(), path.parent.resolve()
            project.data = rebase_paths(project.data, old_root, project.root)
            project.data['name'] = name
            project.save()
            active = w.insar is workspace
            if active and getattr(w, '_studio_expansion', None):
                w._studio_expansion.restore()
            engine = workspace.python_path.text() if hasattr(workspace, 'python_path') else None
            workspace.viewer.animation.stop()
            if hasattr(workspace, 'shutdown'):
                workspace.shutdown()
            else:
                workspace.viewer.terrain.shutdown()
                workspace.research.shutdown()
            w.session_stack.removeWidget(workspace)
            workspace.hide()
            self.retired.append(workspace)
            # Drain queued startup/result callbacks before destroying their Qt targets.
            QTimer.singleShot(1000, self.release_retired)
            del w.sessions[key]
            if active:
                w.insar = w.project = None
                w.bind(project)
                if engine and hasattr(w.insar, 'python_path'):
                    w.insar.python_path.setText(engine)
            else:
                w.refresh_switcher()
            w.statusBar().showMessage('프로젝트 이름·저장 위치를 갱신했습니다: ' + name, 5000)

    def release_retired(self):
        for workspace in list(self.retired):
            if workspace.busy() or getattr(workspace.viewer, 'v2_pending', 0):
                continue
            self.retired.remove(workspace)
            workspace.deleteLater()
        if self.retired:
            QTimer.singleShot(1000, self.release_retired)

    def context_menu(self, pos):
        w = self.window
        item = w.hub.recent.itemAt(pos)
        if item is None:
            return
        path = item.data(Qt.ItemDataRole.UserRole)
        menu = QMenu(w)
        menu.addAction('열기', lambda: w.load_project(path)).setEnabled(Path(path).is_file())
        menu.addAction('저장 폴더 열기', lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(path).parent))))
        if not Path(path).is_file():
            menu.addAction('파일 위치 다시 연결…', lambda: self.relink(path))
        menu.addSeparator()
        menu.addAction('Recent에서 삭제', lambda: self.remove(path))
        menu.addAction('Recent 전체 비우기', lambda: self.remove())
        menu.exec(w.hub.recent.viewport().mapToGlobal(pos))

    def remove(self, path=None):
        self.index.remove(self.window.recent_paths(), path)
        self.window.refresh_recent()

    def relink(self, old_path):
        path, _ = QFileDialog.getOpenFileName(self.window, '이동한 프로젝트 파일 선택', str(Path(old_path).parent.parent), '프로젝트 (*.json)')
        if not path:
            return
        try:
            data = json.loads(Path(path).read_text(encoding='utf-8'))
            previous = self.index.records.get(old_path, {})
            if data.get('schema_version') != 1 or not data.get('id') or (previous.get('id') and previous['id'] != data['id']):
                raise ValueError('같은 프로젝트의 이동된 파일을 선택하세요.')
            self.index.records[str(Path(path))] = previous
            paths = [str(Path(path)) if p == old_path else p for p in self.window.recent_paths()]
            self.window.state.setValue('recent', json.dumps(paths, ensure_ascii=False))
            self.window.refresh_recent()
        except Exception as exc:
            self.window.error(exc)

    def save_as(self):
        w = self.window
        if not w.project or self.job is not None:
            return
        if getattr(w, 'inspecting', False) or any(space.busy() or getattr(space.viewer, 'v2_pending', 0) for project, space in w.sessions.values()):
            w.error('분석·다운로드가 끝난 뒤 다른 이름으로 저장하세요.')
            return
        name, accepted = QInputDialog.getText(w, '다른 이름으로 저장', '새 프로젝트 이름', text=w.project.data['name'] + ' 사본')
        if not accepted:
            return
        try:
            validate_project_name(name)
        except Exception as exc:
            w.error(exc)
            return
        parent = choose_directory(w, '새 프로젝트를 저장할 폴더', str(w.project.root.parent))
        if not parent:
            return
        try:
            w.insar.capture()
            destination = Path(parent) / name
            if destination.exists():
                raise ValueError('이미 있는 폴더입니다. 다른 이름을 사용하세요.')
            self.start_copy(destination, name)
        except Exception as exc:
            w.error(exc)

    def start_copy(self, destination, name):
        w = self.window
        self.source_engine = w.insar.python_path.text() if hasattr(w.insar, 'python_path') else None
        self.dialog = QProgressDialog('설정과 분석 결과를 새 프로젝트에 저장하고 있습니다.', '', 0, 100, w)
        self.dialog.setWindowTitle('다른 이름으로 저장')
        self.dialog.setCancelButton(None)
        self.dialog.setWindowModality(Qt.WindowModality.ApplicationModal)
        self.dialog.setMinimumDuration(0)
        self.job = CopyJob(w.project, destination, name, self)
        self.job.progress.connect(self.dialog.setValue)
        self.job.completed.connect(self.completed)
        self.job.failed.connect(self.failed)
        self.job.finished.connect(self.finished)
        self.dialog.show()
        self.job.start()

    def completed(self, path):
        self.dialog.close()
        self.window.load_project(path)
        if self.source_engine and hasattr(self.window.insar, 'python_path'):
            self.window.insar.python_path.setText(self.source_engine)
        self.window.statusBar().showMessage('다른 이름으로 저장 완료: ' + str(Path(path).parent), 10000)

    def failed(self, message):
        self.dialog.close()
        self.window.error(message)

    def finished(self):
        self.job.deleteLater()
        self.job = None
