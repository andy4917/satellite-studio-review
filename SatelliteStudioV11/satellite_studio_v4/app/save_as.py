"""Save As keeps the active copy in the fixed local Cloud project library.

Only Save As creates a project. Ordinary Save and autosave are owned by the
window / spatial workflow and are fully drained before this module copies.
"""
from __future__ import annotations

from satellite_studio_v4.core.folder_picker import choose_directory
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
import json
import shutil
import uuid

from PySide6.QtCore import QObject, QThread, QTimer, Signal, Qt
from PySide6.QtWidgets import QFileDialog, QInputDialog, QProgressDialog
from satellite_studio_v4.platform.project import validate_project_name

from .library import default_project_root
from .project_import import (_inventory, _is_link, _within, _read_project,
                             _rewrite_json, _relocate_file, _staging_directory)
from .project_shortcut import create_project_shortcut


@dataclass(frozen=True)
class SaveAsResult:
    fixed_project: Path
    external_project: Path | None = None
    external_error: str = ""


def _unique_target(root, name):
    target = root / name
    number = 2
    while target.exists():
        target = root / f"{name} ({number})"
        number += 1
    return target


def _copy_snapshot(source_manifest, target, name, *, new_identity, cloud_path, progress):
    """Publish a complete copy or leave only the unchanged source."""
    supplied = Path(source_manifest).expanduser()
    if _is_link(supplied) or _is_link(supplied.parent):
        raise ValueError("Linked project sources are not supported / 링크 프로젝트는 저장할 수 없습니다.")
    source_manifest = supplied.resolve()
    source, target = source_manifest.parent, Path(target).resolve()
    if target == source or _within(target, source) or _within(source, target):
        raise ValueError("Source and destination overlap / 원본과 저장 폴더가 겹칩니다.")
    if target.exists():
        raise FileExistsError(f"Destination already exists / 이미 있는 폴더입니다: {target}")
    if _is_link(target.parent):
        raise ValueError("Linked destination is not supported / 링크 저장 폴더는 사용할 수 없습니다.")
    original_manifest = source_manifest.read_bytes()
    data = _read_project(source_manifest, original_manifest)
    folders, files = _inventory(source)
    total = sum(size for _, size, _ in files)
    target.parent.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(target.parent).free < total + 64 * 1024 * 1024:
        raise OSError("Insufficient free space for the complete project / 프로젝트 전체를 저장할 여유 공간이 부족합니다.")
    parent = target.parent.resolve()
    # Cloud's existing scanner excludes .importing-* until publication.
    staging = _staging_directory(parent)
    copied = 0
    inherited_shortcut = data.get("v4", {}).get("project_shortcut", "") if isinstance(data.get("v4"), dict) else ""
    # Only a generated, root-level .lnk named in our metadata is regenerated.
    if Path(inherited_shortcut).name != inherited_shortcut or not inherited_shortcut.lower().endswith(".lnk"):
        inherited_shortcut = ""
    try:
        for relative in folders:
            destination = staging / relative
            if not _within(destination, staging):
                raise ValueError("Invalid project-relative folder.")
            destination.mkdir(parents=True, exist_ok=True)
        for relative, size, _ in files:
            src, dst = source / relative, staging / relative
            if _is_link(src) or not _within(src, source):
                raise ValueError("Project source changed while copying / 복사 중 원본이 변경되었습니다.")
            if str(relative) != inherited_shortcut:
                shutil.copy2(src, dst)
            copied += size
            progress(min(99, int(copied * 100 / max(total, 1))))
        if _inventory(source) != (folders, files) or source_manifest.read_bytes() != original_manifest:
            raise ValueError("Project source changed while copying / 복사 중 원본이 변경되었습니다.")
        # HDF5 / GeoTIFF / NPZ remain byte-for-byte copies. Paths embedded in
        # spatial NPZ describe provenance; its raster arrays are self-contained.
        for relative, _, _ in files:
            if str(relative) != inherited_shortcut:
                _relocate_file(staging / relative, source, target)
        relocated = _rewrite_json(data, source, target)
        now = datetime.now(timezone.utc).isoformat()
        relocated.update(name=name, application_version="4.0.0", updated=now)
        if new_identity:
            relocated["id"] = str(uuid.uuid4())
        if not isinstance(relocated.get("v4"), dict):
            relocated["v4"] = {}
        if new_identity:
            relocated["v4"]["saved_as_from"] = {"project_path": str(source_manifest),
                "project_id": data["id"], "saved_at": now}
            # A new project cannot write its predecessor's linked exports.
            relocated["v4"].pop("external_sync_targets", None)
        relocated["v4"]["cloud_project_path"] = str(cloud_path)
        relocated["v4"]["library_project_path"] = str(cloud_path)
        relocated["v4"]["library_project_id"] = relocated["id"]
        if not new_identity:
            relocated["v4"]["external_copy_at"] = now
        relocated["v4"]["project_shortcut"] = create_project_shortcut(staging, target / "project.json")
        manifest = staging / "project.json"
        manifest.write_text(json.dumps(relocated, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
        if source_manifest.name != "project.json":
            old = staging / source_manifest.name
            if old.is_file():
                old.unlink()
        if target.exists() or target.parent.resolve() != parent:
            raise FileExistsError(f"Destination changed while copying / 복사 중 대상 폴더가 변경되었습니다: {target}")
        # Windows directory rename fails instead of replacing a concurrent target.
        staging.rename(target)
        progress(100)
        return target / "project.json"
    except BaseException:
        resolved = staging.resolve()
        if staging.exists() and not _is_link(staging) and resolved.parent == parent and resolved.name.startswith(".importing-"):
            shutil.rmtree(resolved)
        raise


def save_as_project(source_manifest, name, external_parent=None, *, root=None,
                    progress=lambda phase, value: None):
    """Create a unique Cloud project first, then an optional named external copy.

    An external-copy error is returned with the successfully published Cloud
    project; it never rolls that project back. Existing folders are not replaced.
    """
    validate_project_name(name)
    source_manifest = Path(source_manifest).expanduser()
    if _is_link(source_manifest) or _is_link(source_manifest.parent):
        raise ValueError("Linked project sources are not supported / 링크 프로젝트는 저장할 수 없습니다.")
    source_manifest = source_manifest.resolve()
    original_root = source_manifest.parent
    root = Path(root).expanduser() if root is not None else default_project_root()
    if _is_link(root):
        raise ValueError("Cloud root cannot be a link / 클라우드 저장 위치는 링크일 수 없습니다.")
    root = root.resolve()
    if _within(root, original_root):
        raise ValueError("Cloud root cannot be inside the source project / 저장 위치가 원본 프로젝트 내부입니다.")
    root.mkdir(parents=True, exist_ok=True)
    target = _unique_target(root, name)
    fixed = _copy_snapshot(source_manifest, target, target.name, new_identity=True,
                           cloud_path=target / "project.json", progress=lambda value: progress("cloud", value))
    if external_parent is None or Path(external_parent).expanduser().resolve() == root:
        return SaveAsResult(fixed)
    try:
        external_parent = Path(external_parent).expanduser()
        if _is_link(external_parent):
            raise ValueError("External destination cannot be a link / 외부 저장 위치는 링크일 수 없습니다.")
        external = external_parent.resolve() / name
        # Do not add files inside the original project even when the user picks
        # it as the export directory. The original Save As source stays intact.
        if _within(external, original_root) or _within(original_root, external):
            raise ValueError("External copy overlaps the original project / 외부 복사 위치가 원본과 겹칩니다.")
        exported = _copy_snapshot(fixed, external, name, new_identity=False,
                                  cloud_path=fixed, progress=lambda value: progress("external", value))
        from .external_sync import register_external_link
        register_external_link(fixed, exported)
        return SaveAsResult(fixed, exported)
    except Exception as exc:
        return SaveAsResult(fixed, external_error=str(exc))


class _CopyJob(QThread):
    progress = Signal(str, int)
    completed = Signal(object)
    failed = Signal(str)

    def __init__(self, source, name, external_parent, parent):
        super().__init__(parent)
        self.source, self.name, self.external_parent = source, name, external_parent

    def run(self):
        try:
            result = save_as_project(self.source, self.name, self.external_parent,
                                     progress=self.progress.emit)
            self.completed.emit(result)
        except Exception as exc:
            self.failed.emit(str(exc))


class SaveAsController(QObject):
    """Serialize the current UI state before an off-UI staged project copy."""

    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.job = None
        self.dialog = None
        self._active = False
        self._result = None
        self._error = ""
        self._phase = "flush"
        self._language = getattr(getattr(window, "language", None), "lang", "ko")
        self.poll = QTimer(self)
        self.poll.setInterval(75)
        self.poll.timeout.connect(self._after_flush)

    def text(self, ko, en):
        return en if self._language == "en" else ko

    def set_language(self, code):
        self._language = "en" if code == "en" else "ko"
        self.window.project_files.save_action.setText(self.text("다른 이름으로 저장…", "Save As…"))
        if self.dialog:
            self.dialog.setWindowTitle(self.text("다른 이름으로 저장", "Save As"))
            self._progress(self._phase, self.dialog.value())

    def busy(self):
        return self._active

    def _can_start(self):
        w = self.window
        if self.busy() or getattr(w.project_files, "job", None) is not None or not w.project:
            return False
        sync = getattr(w, "v4_external_sync", None)
        if sync is not None and sync.busy():
            raise ValueError(self.text("외부 저장 갱신이 끝난 뒤 다른 이름으로 저장하세요.", "Wait for the external save update before using Save As."))
        if getattr(w, "_importing_project", False) or getattr(w, "inspecting", False):
            raise ValueError(self.text("불러오기·자료 확인이 끝난 뒤 저장하세요.", "Wait for import / data checking before saving."))
        for _, space in w.sessions.values():
            flow = getattr(space, "v4_spatial_workflow", None)
            plates = getattr(space, "v3_plates", None)
            if (space.busy() or getattr(space.viewer, "v2_pending", 0)
                    or getattr(plates, "worker", None) is not None
                    or getattr(getattr(space, "spatial", None), "running", False)
                    or (flow and flow.loading)):
                raise ValueError(self.text("분석·다운로드·불러오기가 끝난 뒤 저장하세요.", "Wait for analysis, downloads and loading before saving."))
        return True

    def save_as(self):
        try:
            if not self._can_start():
                return
            w = self.window
            self.set_language(getattr(getattr(w, "language", None), "lang", self._language))
            name, accepted = QInputDialog.getText(w, self.text("다른 이름으로 저장", "Save As"),
                self.text("새 프로젝트 이름", "New project name"),
                text=w.project.data["name"] + self.text(" 사본", " copy"))
            if not accepted:
                return
            validate_project_name(name)
            parent = choose_directory(w,
                self.text("저장 폴더 선택 · 외부 폴더를 골라도 클라우드 사본이 유지됩니다", "Choose folder · a Cloud copy is kept even for external locations"),
                str(default_project_root()))
            if parent:
                self.start(name, parent)
        except Exception as exc:
            self.window.error(exc)

    def start(self, name, external_parent=None):
        """Programmatic equivalent of the prompts; no copy until Save completes."""
        try:
            if not self._can_start():
                return False
            validate_project_name(name)
            w = self.window
            self.source_project = w.project
            self.source_workspace = w.insar
            self.source_engine = w.insar.python_path.text() if hasattr(w.insar, "python_path") else None
            self.name, self.external_parent = name, external_parent
            self._active = True
            self._result, self._error, self._phase = None, "", "flush"
            # The legacy relocation timer and close guard also see the lock while
            # the spatial writer is draining (before a QThread exists).
            w.project_files.job = self
            self.dialog = QProgressDialog("", "", 0, 0, w)
            self.dialog.setProperty("localeKeep", True)
            self.dialog.setWindowTitle(self.text("다른 이름으로 저장", "Save As"))
            self.dialog.setCancelButton(None)
            self.dialog.setWindowModality(Qt.WindowModality.ApplicationModal)
            self.dialog.setAutoClose(False)
            self.dialog.setMinimumDuration(0)
            self._progress("flush", 0)
            self.dialog.show()
            # Window.save captures the project and queues its spatial snapshot.
            # Its async completion / failure fields are checked by the timer.
            w.save()
            self.poll.start()
            return True
        except Exception as exc:
            self._release()
            self.window.error(exc)
            return False

    def _after_flush(self):
        if not self._active or self.job is not None:
            return
        w = self.window
        if w.project is not self.source_project or w.insar is not self.source_workspace:
            self._abort(self.text("저장 중 프로젝트가 바뀌었습니다.", "The project changed while saving."))
            return
        flow = getattr(self.source_workspace, "v4_spatial_workflow", None)
        if flow and (flow.busy() or getattr(flow, "_manual_record", None)):
            return
        if flow and getattr(flow, "_manual_failed", False):
            self._abort(self.text("현재 공간분석 저장에 실패하여 복사를 시작하지 않았습니다. ", "Current spatial save failed; copying was not started. ") + str(getattr(flow, "_save_error", "")))
            return
        self.poll.stop()
        self.job = _CopyJob(self.source_project.path, self.name, self.external_parent, self)
        w.project_files.job = self.job
        self.job.progress.connect(self._progress)
        self.job.completed.connect(self._completed)
        self.job.failed.connect(self._failed)
        self.job.finished.connect(self._finished)
        self.job.start()

    def _progress(self, phase, value):
        self._phase = phase
        if not self.dialog:
            return
        labels = {
            "flush": ("현재 설정·공간분석을 저장하고 있습니다…", "Saving current settings and spatial work…"),
            "cloud": ("고정 클라우드 위치에 새 프로젝트를 저장하고 있습니다…", "Saving a new project in the fixed Cloud folder…"),
            "external": ("클라우드 사본 저장 완료 · 외부 폴더로 복사 중…", "Cloud copy saved · copying to the external folder…"),
        }
        self.dialog.setLabelText(self.text(*labels[phase]))
        self.dialog.setRange(0, 0 if phase == "flush" else 100)
        if phase != "flush":
            self.dialog.setValue(value)

    def _completed(self, result):
        self._result = result

    def _failed(self, error):
        self._error = error

    def _release(self):
        self.poll.stop()
        if self.window.project_files.job is self or self.window.project_files.job is self.job:
            self.window.project_files.job = None
        self._active = False
        if self.dialog:
            self.dialog.close()
            self.dialog.deleteLater()
            self.dialog = None

    def _abort(self, message):
        self._release()
        self.window.error(message)

    def _finished(self):
        result, error = self._result, self._error
        self._release()
        job, self.job = self.job, None
        if job:
            job.deleteLater()
        if result is None:
            self.window.error(error or self.text("새 프로젝트를 저장하지 못했습니다.", "The new project could not be saved."))
            return
        # Both V4 and legacy switch guards must be released before loading.
        self.window.load_project(str(result.fixed_project))
        if self.source_engine and self.window.insar and hasattr(self.window.insar, "python_path"):
            self.window.insar.python_path.setText(self.source_engine)
        message = self.text("다른 이름으로 저장 완료 · 클라우드: ", "Save As complete · Cloud: ") + str(result.fixed_project.parent)
        if result.external_project:
            message += self.text(" · 외부 사본: ", " · External copy: ") + str(result.external_project.parent)
        self.window.statusBar().showMessage(message, 20000)
        if result.external_error:
            self.window.error(self.text("클라우드 프로젝트는 저장되었습니다. 외부 복사만 실패했습니다.\n클라우드: ",
                "The Cloud project was saved. Only the external copy failed.\nCloud: ") + str(result.fixed_project.parent) + "\n" + result.external_error)


def install(window):
    if getattr(window, "v4_save_as", None) is not None:
        return window.v4_save_as
    controller = SaveAsController(window)
    action = window.project_files.save_action
    action.triggered.disconnect(window.project_files.save_as)
    action.triggered.connect(controller.save_as)
    # Also route direct callers of the old helper through the V4 invariant.
    window.project_files.save_as = controller.save_as
    window.v4_save_as = controller
    controller.set_language(getattr(getattr(window, "language", None), "lang", "ko"))
    return controller
