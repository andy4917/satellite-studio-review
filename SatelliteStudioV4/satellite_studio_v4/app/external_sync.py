"""Explicit Save mirrors managed project files to linked external folders.

The fixed project remains authoritative. A file is replaced only when its
previously recorded external version is unchanged. Unmanaged files and files
removed from the source are retained. The caller freezes source writers until
``finished``; every copy also checks that the source stayed unchanged.
"""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
import json
import os
import shutil
import stat
import tempfile

from PySide6.QtCore import QObject, QThread, Signal

from .project_import import _inventory, _is_link, _within, _read_project, _rewrite_json, _relocate_file, _staging_directory

STATE_FILE = ".satellite-studio-sync.json"
SCHEMA = "SatelliteStudioV4.ExternalSync.1"


def _signature(path):
    info = Path(path).stat()
    return {"size": info.st_size, "mtime_ns": info.st_mtime_ns}


def _stat_link(info):
    return stat.S_ISLNK(info.st_mode) or getattr(info, "st_reparse_tag", 0) in (0xA0000003, 0xA000000C)


def _scan_source(root):
    """Linear cached-stat inventory; never resolve every regular file path."""
    folders, files = [], []
    def visit(directory, relative):
        folders.append(relative)
        with os.scandir(directory) as iterator:
            entries = sorted(iterator, key=lambda entry: entry.name)
        for entry in entries:
            info = entry.stat(follow_symlinks=False)
            child = relative / entry.name
            if _stat_link(info):
                raise ValueError(f"Linked project member / 연결된 프로젝트 파일: {entry.path}")
            if stat.S_ISDIR(info.st_mode):
                visit(Path(entry.path), child)
            elif stat.S_ISREG(info.st_mode):
                files.append((child, info.st_size, info.st_mtime_ns))
            else:
                raise ValueError(f"Unsupported project member: {entry.path}")
    visit(root, Path())
    return folders, files


def _json_bytes(value):
    return json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False).encode("utf-8")


def _atomic_json(path, value):
    path = Path(path)
    # Repeating the full destination name plus a UUID can make an otherwise
    # valid Windows path exceed MAX_PATH during this temporary write.
    descriptor, temporary = tempfile.mkstemp(prefix='.s-', suffix='.tmp', dir=path.parent)
    temp = Path(temporary)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(_json_bytes(value))
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, path)
    finally:
        if temp.exists():
            temp.unlink()


def _lexical_member(root, relative):
    name = str(relative)
    parts = PurePosixPath(name).parts
    if (not parts or "\\" in name or ":" in name or name.startswith("/")
            or any(part in ("", ".", "..") for part in parts)):
        raise ValueError(f"Invalid managed path / 잘못된 관리 파일 경로: {name}")
    return root.joinpath(*parts)


def _member(root, relative):
    """Reject absolute/traversal members and links along an existing path."""
    candidate = _lexical_member(root, relative)
    if not _within(candidate, root):
        raise ValueError(f"Managed path leaves project / 프로젝트 밖의 관리 파일: {relative}")
    current = root
    for part in candidate.relative_to(root).parts:
        current = current / part
        if _is_link(current):
            raise ValueError(f"Linked external file is not replaced / 연결된 외부 파일은 바꾸지 않습니다: {current}")
    return candidate


def _target_signature(root, name, checked_dirs):
    destination = _lexical_member(root, name)
    current = root
    for part in destination.relative_to(root).parts[:-1]:
        current = current / part
        if current in checked_dirs:
            continue
        try:
            info = current.lstat()
        except FileNotFoundError:
            return None
        if _stat_link(info) or not stat.S_ISDIR(info.st_mode):
            raise ValueError(f"External parent is not a regular directory: {current}")
        checked_dirs.add(current)
    try:
        info = destination.lstat()
    except FileNotFoundError:
        return None
    if _stat_link(info) or not stat.S_ISREG(info.st_mode):
        raise ValueError(f"External target is not a regular file: {destination}")
    return {"size": info.st_size, "mtime_ns": info.st_mtime_ns}


def _shortcut(data):
    name = data.get("v4", {}).get("project_shortcut", "")
    return name if isinstance(name, str) and Path(name).name == name and name.lower().endswith(".lnk") else ""


def linked_targets(project):
    """Read the current in-memory links when a Project object is available."""
    data = project.data if hasattr(project, "data") else _read_project(Path(project))
    values = data.get("v4", {}).get("external_sync_targets", [])
    if not isinstance(values, list):
        raise ValueError("Invalid external save links / 외부 저장 연결 정보가 올바르지 않습니다.")
    answer, seen = [], set()
    for value in values:
        if not isinstance(value, dict) or not value.get("project_path") or value.get("project_id") != data.get("id"):
            raise ValueError("External save project identity differs / 외부 저장 프로젝트 ID가 다릅니다.")
        path = Path(value["project_path"]).expanduser()
        if not path.is_absolute() or path.name != "project.json":
            raise ValueError("External link must name an absolute project.json path.")
        key = str(path).casefold()
        if key not in seen:
            seen.add(key)
            answer.append(dict(value))
    return answer


def register_external_link(fixed_project, external_project):
    """Initialize ownership immediately after Save As created the whole copy.

    This function is for a newly created export, never a directory discovered by
    scanning user data. It cannot adopt an existing untracked export implicitly.
    """
    fixed_project, external_project = Path(fixed_project).resolve(), Path(external_project).resolve()
    fixed, external = _read_project(fixed_project), _read_project(external_project)
    if fixed["id"] != external["id"] or external.get("v4", {}).get("library_project_id") != fixed["id"]:
        raise ValueError("Export project ID differs / 외부 사본의 프로젝트 ID가 다릅니다.")
    target = external_project.parent
    state_path = target / STATE_FILE
    if state_path.exists():
        raise FileExistsError(f"Sync ownership already exists / 외부 관리 정보가 이미 있습니다: {state_path}")
    _, files = _scan_source(fixed_project.parent)
    managed = {}
    skip = {"project.json", STATE_FILE, _shortcut(fixed)}
    for relative, _, _ in files:
        name = relative.as_posix()
        if name in skip:
            continue
        destination = _member(target, name)
        if not destination.is_file():
            raise FileNotFoundError(f"Exported file is missing / 외부 사본 파일이 없습니다: {destination}")
        managed[name] = {"source": _signature(fixed_project.parent / relative), "target": _signature(destination)}
    now = datetime.now(timezone.utc).isoformat()
    state = {"schema": SCHEMA, "project_id": fixed["id"], "library_project_path": str(fixed_project),
             "synced_at": now, "files": managed}
    external["v4"]["external_save_mode"] = "linked_manual_save"
    external["v4"].pop("external_sync_targets", None)
    # State exists before the fixed manifest advertises a usable link.
    _atomic_json(state_path, state)
    _atomic_json(external_project, external)
    fixed.setdefault("v4", {})["external_sync_targets"] = [{"project_path": str(external_project),
        "project_id": fixed["id"], "linked_at": now}]
    _atomic_json(fixed_project, fixed)


def _load_target(source_manifest, source_data, target_manifest):
    target_manifest = Path(target_manifest).expanduser()
    if _is_link(target_manifest) or _is_link(target_manifest.parent):
        raise ValueError("Linked external project folder is not supported.")
    target_manifest = target_manifest.resolve()
    target = target_manifest.parent
    source = source_manifest.parent
    if _within(source, target) or _within(target, source):
        raise ValueError("External and fixed projects overlap / 외부·고정 저장 위치가 겹칩니다.")
    target_data = _read_project(target_manifest)
    if (target_data["id"] != source_data["id"]
            or target_data.get("v4", {}).get("library_project_id") != source_data["id"]):
        raise ValueError("External folder belongs to another project / 외부 폴더가 다른 프로젝트입니다.")
    state_path = _member(target, STATE_FILE)
    state = json.loads(state_path.read_text("utf-8"))
    if (state.get("schema") != SCHEMA or state.get("project_id") != source_data["id"]
            or Path(state.get("library_project_path", "")).resolve() != source_manifest
            or not isinstance(state.get("files"), dict)):
        raise ValueError("External sync ownership differs / 외부 파일 관리 정보가 다릅니다.")
    for name, value in state["files"].items():
        _lexical_member(target, name)
        if not isinstance(value, dict) or not all(isinstance(value.get(k), dict) for k in ("source", "target")):
            raise ValueError("Invalid managed-file version record.")
    return target_manifest, target_data, state


def sync_external_project(source_project, external_project, progress=lambda value, total: None):
    """Update changed managed files, with rollback on a publication error."""
    supplied = Path(source_project).expanduser()
    if _is_link(supplied) or _is_link(supplied.parent):
        raise ValueError("Linked fixed project folder is not supported.")
    source_manifest = supplied.resolve()
    source = source_manifest.parent
    source_bytes = source_manifest.read_bytes()
    data = _read_project(source_manifest, source_bytes)
    target_manifest, target_data, state = _load_target(source_manifest, data, external_project)
    target = target_manifest.parent
    original_manifest = target_manifest.read_bytes()
    original_state = (target / STATE_FILE).read_bytes()
    folders, files = _scan_source(source)
    skip = {"project.json", STATE_FILE, _shortcut(data)}
    source_files = {relative.as_posix(): {"size": size, "mtime_ns": modified}
                    for relative, size, modified in files if relative.as_posix() not in skip}
    changes = []
    managed = dict(state["files"])
    expected_targets = {}
    checked_dirs = {target}
    for name, signature in source_files.items():
        destination = _lexical_member(target, name)
        old = managed.get(name)
        actual = _target_signature(target, name, checked_dirs)
        if actual is not None:
            if old is None:
                raise FileExistsError(f"Unmanaged external file would be overwritten / 외부 사용자 파일과 충돌합니다: {destination}")
            if actual != old["target"]:
                raise ValueError(f"External file was edited; preserving it / 외부에서 수정한 파일을 보존합니다: {destination}")
        if old is None or signature != old["source"] or actual is None:
            changes.append(name)
            expected_targets[name] = actual
    needed = sum(source_files[name]["size"] for name in changes)
    if shutil.disk_usage(target).free < needed + 64 * 1024 * 1024:
        raise OSError(f"Insufficient external free space / 외부 저장 공간이 부족합니다: {target}")
    transaction = _staging_directory(target, '.studio-sync-')
    staging, backups = transaction / "new", transaction / "old"
    staging.mkdir(); backups.mkdir()
    names = [*changes, STATE_FILE, 'project.json']
    # Unique indices avoid collisions and do not repeat long project-relative
    # directory trees in the transaction. Text suffixes keep relocation intact.
    slots = {name: f'{index:x}' + (Path(name).suffix if len(Path(name).suffix) <= 12 else '')
             for index, name in enumerate(names)}
    slots['project.json'] = 'project.json'
    journal = []
    keep_recovery = False
    try:
        # Persist the original-name mapping before staging/committing so a
        # retained transaction remains understandable if rollback itself fails.
        (transaction / 'recovery.json').write_bytes(_json_bytes(dict(
            source_project=str(source_manifest), external_project=str(target_manifest),
            files={name: {'staged': 'new/' + slot, 'backup': 'old/' + slot} for name, slot in slots.items()})))
        for number, name in enumerate(changes, 1):
            src, staged = _member(source, name), staging / slots[name]
            if _signature(src) != source_files[name]:
                raise ValueError("Fixed project changed during external save / 외부 저장 중 고정 프로젝트가 바뀌었습니다.")
            shutil.copy2(src, staged)
            _relocate_file(staged, source, target)
            managed[name] = {"source": source_files[name], "target": _signature(staged)}
            progress(number, max(len(changes), 1))
        if _scan_source(source) != (folders, files) or source_manifest.read_bytes() != source_bytes:
            raise ValueError("Fixed project changed during external save / 외부 저장 중 고정 프로젝트가 바뀌었습니다.")
        now = datetime.now(timezone.utc).isoformat()
        updated = _rewrite_json(data, source, target)
        updated["name"] = target_data["name"]
        updated.setdefault("v4", {}).update(library_project_id=data["id"], library_project_path=str(source_manifest),
            cloud_project_path=str(source_manifest), external_copy_at=now, external_save_mode="linked_manual_save")
        updated["v4"].pop("external_sync_targets", None)
        if _shortcut(target_data):
            updated["v4"]["project_shortcut"] = _shortcut(target_data)
        state.update(files=managed, synced_at=now)
        (staging / slots[STATE_FILE]).write_bytes(_json_bytes(state))
        (staging / slots['project.json']).write_bytes(_json_bytes(updated))
        if target_manifest.read_bytes() != original_manifest or (target / STATE_FILE).read_bytes() != original_state:
            raise ValueError("External project changed during save / 저장 중 외부 프로젝트가 바뀌었습니다.")
        # Keep old files beside the staging files until project.json commits.
        # The last manifest switch exposes the latest workspace/settings together.
        for name in names:
            destination, staged, old = _member(target, name), staging / slots[name], backups / slots[name]
            if name in expected_targets:
                actual = _signature(destination) if destination.is_file() else None
                if actual != expected_targets[name]:
                    raise ValueError(f"External file changed before publication / 교체 직전 외부 파일이 바뀌었습니다: {destination}")
            destination.parent.mkdir(parents=True, exist_ok=True)
            row = {"name": name, "backed_up": False, "installed": False}
            journal.append(row)
            if destination.exists():
                os.replace(destination, old)
                row["backed_up"] = True
            os.replace(staged, destination)
            row["installed"] = True
        return {"project_path": str(target_manifest), "status": "synced", "copied_files": len(changes),
            "copied_bytes": needed, "unchanged_files": len(source_files) - len(changes),
            "preserved_missing_source_files": len(set(managed) - set(source_files))}
    except BaseException as exc:
        rollback_errors = []
        for row in reversed(journal):
            try:
                destination = _member(target, row["name"])
                old = backups / slots[row['name']]
                if row["backed_up"]:
                    os.replace(old, destination)
                elif row["installed"] and destination.is_file():
                    destination.unlink()
            except Exception as rollback_error:
                rollback_errors.append(str(rollback_error))
        if rollback_errors:
            keep_recovery = True
            raise OSError(f"External save failed; recovery files retained at {transaction}: {exc}; " + "; ".join(rollback_errors)) from exc
        raise
    finally:
        resolved = transaction.resolve()
        if (not keep_recovery and transaction.exists() and not _is_link(transaction)
                and resolved.parent == target and resolved.name.startswith(".studio-sync-")):
            shutil.rmtree(resolved)


def sync_linked_projects(project_path, progress=lambda path, value, total: None):
    project_path = Path(project_path).resolve()
    result = {"project_path": str(project_path), "status": "no_targets", "errors": [],
              "targets": [], "copied_files": 0, "copied_bytes": 0}
    try:
        targets = linked_targets(project_path)
        for link in targets:
            path = link["project_path"]
            try:
                item = sync_external_project(project_path, path, lambda value, total: progress(path, value, total))
                result["targets"].append(item)
                result["copied_files"] += item["copied_files"]
                result["copied_bytes"] += item["copied_bytes"]
            except Exception as exc:
                result["errors"].append(f"{path}\n{exc}")
                result["targets"].append({"project_path": path, "status": "failed", "error": str(exc)})
        if targets:
            result["status"] = "failed" if result["errors"] else "synced"
    except Exception as exc:
        result["status"] = "failed"
        result["errors"].append(f"{project_path}\n{exc}")
    return result


class _SyncJob(QThread):
    completed = Signal(object)
    progress = Signal(str, int, int)

    def __init__(self, path, parent):
        super().__init__(parent)
        self.path = path
        self.result = None

    def run(self):
        try:
            self.result = sync_linked_projects(self.path, self.progress.emit)
        except Exception as exc:
            self.result = _failed_result(self.path, exc)
        self.completed.emit(self.result)


def _failed_result(path, error):
    return {"project_path": str(path), "status": "failed", "errors": [f"{path}\n{error}"],
            "targets": [], "copied_files": 0, "copied_bytes": 0}


class ExternalSyncController(QObject):
    finished = Signal(object)

    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.job = None
        self.queue = []
        self.last_result = None
        self.last_error = ""
        self._language = getattr(getattr(window, "language", None), "lang", "ko")

    def set_language(self, code):
        self._language = "en" if code == "en" else "ko"

    def text(self, ko, en):
        return en if self._language == "en" else ko

    @staticmethod
    def _path(project):
        return Path(project.path if hasattr(project, "path") else project).resolve()

    def busy(self, project=None):
        if project is None:
            return self.job is not None or bool(self.queue)
        path = self._path(project)
        return path in self.queue or (self.job is not None and self.job.path == path)

    def request(self, project):
        path = self._path(project)
        try:
            if not linked_targets(path):
                return False
        except Exception:
            # The worker reports malformed persistent links through the same
            # finished/error route, so the caller can release its source lock.
            pass
        if not self.busy(path):
            self.queue.append(path)
        self._start()
        return True

    def _start(self):
        if self.job is not None or not self.queue:
            return
        path = self.queue.pop(0)
        self.job = _SyncJob(path, self)
        self.job.progress.connect(self._progress)
        self.job.finished.connect(self._finished)
        self.window.statusBar().showMessage(self.text("클라우드 저장 완료 · 외부 폴더 갱신 중…", "Cloud saved · updating linked external folder…"))
        self.job.start()

    def _progress(self, path, value, total):
        self.window.statusBar().showMessage(self.text("외부 저장 갱신 중 · ", "Updating external save · ") + f"{value}/{total} · {Path(path).parent}")

    def _finished(self):
        job, self.job = self.job, None
        result = job.result
        if not isinstance(result, dict) or not {"project_path", "status", "errors", "targets", "copied_files", "copied_bytes"} <= result.keys():
            result = _failed_result(job.path, "External worker did not return a complete result / 외부 저장 작업 결과가 없습니다.")
        self.last_result = result
        self.last_error = "\n\n".join(result["errors"])
        job.deleteLater()
        # Emit after removing this project from busy(), before the next project.
        self.finished.emit(result)
        if result["errors"]:
            self.window.error(self.text("클라우드의 최신 작업은 저장되었습니다. 외부 갱신에 실패했습니다.\n", "Latest Cloud work is saved. External update failed.\n") + "\n\n".join(result["errors"]))
        else:
            self.window.statusBar().showMessage(self.text("클라우드·외부 저장 갱신 완료 · ", "Cloud and external save updated · ")
                + f"{result['copied_files']} " + self.text("변경 파일", "changed files"), 12000)
        self._start()


def install(window):
    if getattr(window, "v4_external_sync", None) is None:
        window.v4_external_sync = ExternalSyncController(window)
    return window.v4_external_sync
