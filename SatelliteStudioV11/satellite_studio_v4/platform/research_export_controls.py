"""Download selection and saved-area export in the research workspace."""
from satellite_studio_v4.core.folder_picker import choose_directory
from collections import deque
from concurrent.futures import CancelledError
from datetime import datetime
import hashlib
from pathlib import Path
from threading import Event
import time
from uuid import uuid4

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout,
                               QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout, QWidget)

from satellite_studio_v4.core.jobs import background
from .research_files import extracted_source
from .transfer_progress import duration


def area_choices(records, current):
    from .research_export import rectangle_geometry

    choices = []
    def bounds(value):
        if not value:
            return None
        try:
            return rectangle_geometry(value).bounds
        except ValueError:
            return None

    originals = [record.get('search_aoi') for record in records]
    first = bounds(originals[0]) if originals else None
    if first and all(bounds(value) == first for value in set(originals)):
        choices.append(('선택한 자료의 검색 범위', originals[0], first))
    saved = bounds(current)
    if saved and (not choices or saved != choices[0][2]):
        choices.append(('현재 프로젝트의 저장 범위', current, saved))
    return choices


def export_selection(records):
    if not records:
        raise ValueError('다운로드 목록에서 내보낼 간섭쌍 ZIP을 선택하세요. 여러 개는 Ctrl 또는 Shift로 선택할 수 있습니다.')
    for record in records:
        if record.get('status') not in ('Complete', 'Extracted') or not record.get('sha256'):
            raise ValueError('선택한 자료 모두 다운로드 및 무결성 검사를 마쳐야 합니다.')
        if Path(record.get('path', '')).suffix.lower() != '.zip':
            raise ValueError('내보낼 수 있는 자료는 지리좌표가 있는 HyP3 간섭쌍 ZIP입니다.')
    return [dict(r) for r in records]


def verified_sources(records, cancelled, progress):
    paths = []
    for i, record in enumerate(records):
        if cancelled():
            raise CancelledError()
        path = Path(record['path'])
        if path.is_file():
            info = path.stat()
            if info.st_size != record.get('size'):
                raise ValueError(f'다운로드 후 파일 크기가 달라졌습니다. 다시 검증하세요. {path.name}')
            if info.st_mtime_ns != record.get('verified_mtime_ns'):
                progress(i, len(records), f'원본 무결성 확인 · {path.name}')
                digest = hashlib.sha256()
                with path.open('rb') as src:
                    for chunk in iter(lambda: src.read(4 * 1024 * 1024), b''):
                        if cancelled():
                            raise CancelledError()
                        digest.update(chunk)
                if digest.hexdigest() != record['sha256']:
                    raise ValueError(f'다운로드 후 ZIP 내용이 변경되었습니다. {path.name}')
        else:
            extracted = extracted_source(record)
            if extracted is None:
                raise ValueError(f'선택한 원본을 찾을 수 없습니다. {path}')
            path = extracted
        paths.append(path)
    return paths


class ExportControls(QWidget):
    def __init__(self, owner):
        super().__init__(owner)
        self.owner = owner
        self.running = False
        self.stop = Event()
        self.output = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        row = QHBoxLayout()
        self.start = QPushButton('저장 범위로 내보내기')
        self.start.clicked.connect(self.choose)
        self.cancel = QPushButton('내보내기 취소')
        self.cancel.clicked.connect(self.request_cancel)
        self.open = QPushButton('데이터 인풋으로 열기')
        self.open.clicked.connect(self.open_output)
        for button in (self.start, self.cancel, self.open):
            row.addWidget(button)
        row.addStretch(1)
        layout.addLayout(row)
        self.status = QLabel()
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.timer = QTimer(self)
        self.timer.setInterval(175)
        self.timer.timeout.connect(self.tick)
        self.cancel.hide()
        self.open.hide()
        self.status.hide()

    def message(self, text):
        self.status.setText(text)
        self.status.show()

    def choose(self):
        if self.running or not self.owner.project:
            return
        try:
            records = export_selection(self.owner.selected())
            saved = self.owner.project.data.get('research', {}).get('search_aoi')
            choices = area_choices(records, saved)
            if not choices:
                raise ValueError('지도 검색에서 내보낼 사각형을 그려 저장하세요. 점 검색은 자를 면적이 없습니다.')
        except ValueError as exc:
            self.message(str(exc))
            return
        dialog = QDialog(self)
        dialog.setWindowTitle('간섭쌍 범위 내보내기')
        form = QFormLayout(dialog)
        area = QComboBox()
        for label, wkt, (w, s, e, n) in choices:
            area.addItem(f'{label}  ({w:.6f}, {s:.6f}) → ({e:.6f}, {n:.6f})', wkt)
        form.addRow('범위 (경도, 위도)', area)
        directory = QLineEdit(str(self.owner.project.root / 'exports'))
        choose_dir = QPushButton('폴더 선택')
        def browse():
            path = choose_directory(dialog, '내보내기 상위 폴더', directory.text())
            if path:
                directory.setText(path)
        choose_dir.clicked.connect(browse)
        row = QHBoxLayout()
        row.addWidget(directory, 1)
        row.addWidget(choose_dir)
        form.addRow('저장할 상위 폴더', row)
        form.addRow(QLabel(f'선택한 제품 {len(records)}개를 공통 격자에 맞춰 새 폴더에 저장합니다.'))
        actions = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        actions.button(QDialogButtonBox.StandardButton.Ok).setText('내보내기')
        actions.accepted.connect(dialog.accept)
        actions.rejected.connect(dialog.reject)
        form.addRow(actions)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        parent = Path(directory.text().strip())
        if not parent.is_absolute():
            self.message('저장할 상위 폴더의 전체 경로를 입력하세요.')
            return
        name = datetime.now().strftime('HyP3_AOI_%Y%m%d_%H%M%S_') + uuid4().hex[:6]
        self.run(records, area.currentData(), parent / name)

    def run(self, records, aoi, destination):
        if self.running:
            return
        from .research_export import export_aoi_products
        self.running = True
        self.stop = Event()
        self.output = None
        self.updates = deque([(0, len(records), '제품 준비')], maxlen=1)
        self.start_time = time.monotonic()
        self.start.setEnabled(False)
        self.open.hide()
        self.cancel.setEnabled(True)
        self.cancel.show()
        self.tick()
        self.timer.start()
        cancelled = self.stop.is_set
        updates = self.updates
        def progress(done, total, text):
            updates.append((done, total, text))
        def work():
            sources = verified_sources(records, cancelled, progress)
            return export_aoi_products(sources, destination, aoi, cancelled=cancelled, progress=progress)
        background(work, self.finished, self.failed)

    def request_cancel(self):
        self.stop.set()
        self.cancel.setEnabled(False)
        self.tick()

    def tick(self):
        done, total, message = self.updates[-1]
        stage = '취소 중' if self.stop.is_set() else message
        self.message(f'{stage} · {done}/{total} · 경과 {duration(time.monotonic() - self.start_time)}')

    def reset(self):
        self.running = False
        if self.owner.closed:
            return False
        self.timer.stop()
        self.start.setEnabled(True)
        self.cancel.hide()
        return True

    def finished(self, result):
        if not self.reset():
            return
        self.output = Path(result['folder'])
        self.open.show()
        clipping = ' · 공통 피복에 맞춰 범위 일부 잘림' if result.get('clipped') else ''
        warnings = ' · '.join(result.get('input_warnings') or [])
        if result.get('input_status') not in (None, 'READY'):
            warnings = 'MintPy 실행 전 입력 확인 필요 · ' + (warnings or str(result['input_status']))
        self.message(f"저장 완료 · 간섭쌍 {result['pairs']}개 · {result['width']} × {result['height']} · "
                     f"{result['crs']}{clipping}\n{self.output}" + ('\n' + warnings if warnings else ''))

    def failed(self, error):
        if self.reset():
            self.message('내보내기를 취소했습니다.' if error.startswith('CancelledError') else f'내보내기 실패 · {error}')

    def open_output(self):
        if self.output and self.output.is_dir():
            self.owner.input_ready.emit(str(self.output))
        else:
            self.message('저장된 내보내기 폴더를 찾을 수 없습니다.')
