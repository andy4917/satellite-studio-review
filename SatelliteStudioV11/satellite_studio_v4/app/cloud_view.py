"""Local project library with one row per project and its results inside it."""
from __future__ import annotations
from dataclasses import replace
from pathlib import Path
import html

from PySide6.QtCore import Qt, Signal, QObject, QRunnable, QThreadPool, QTimer, QUrl, QRect, QSize
from PySide6.QtGui import QDesktopServices, QFontMetrics
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QLineEdit, QListWidget, QListWidgetItem, QSplitter, QComboBox, QFrame, QMenu, QMessageBox)

from .library import default_project_root, scan_library, inspect_result
from .map_canvas import ProviderGeoRasterCanvas
from .map_controls import ProviderControls


class _Signals(QObject):
    done = Signal(object, str)


class _Scan(QRunnable):
    def __init__(self, root):
        super().__init__(); self.root = root; self.signals = _Signals()
    def run(self):
        try: self.signals.done.emit(scan_library(self.root), '')
        except Exception as exc: self.signals.done.emit([], str(exc))


class _InspectSignals(QObject):
    done = Signal(int, object)


class _Inspect(QRunnable):
    def __init__(self, token, entry):
        super().__init__()
        self.token = token; self.entry = entry; self.signals = _InspectSignals()

    def run(self):
        try:
            entry = inspect_result(self.entry)
        except Exception as exc:
            entry = replace(self.entry, ready=False, footprint=(), status='확인 필요', note=str(exc))
        self.signals.done.emit(self.token, entry)


class _Delete(QRunnable):
    def __init__(self, plan):
        super().__init__(); self.plan = plan; self.signals = _Signals()

    def run(self):
        from .library_delete import recycle_project
        try: self.signals.done.emit(recycle_project(self.plan), '')
        except Exception as exc: self.signals.done.emit('', str(exc))


class CloudView(QWidget):
    open_result = Signal(str, str)  # project.json, selected result path
    resume_project = Signal(str, str)  # project.json, preferred saved work
    project_delete_started = Signal(str)
    project_delete_finished = Signal(str, bool)

    def __init__(self, root=None, parent=None):
        super().__init__(parent)
        self.root = Path(root) if root is not None else default_project_root()
        self.entries = []; self.current_entry = None; self._scan = None
        self._language = 'ko'; self._display_entry = None
        self._selection_token = 0; self._inspect = None; self._pending_inspection = None
        self._map_footprint = None; self._item_size_key = None
        self._delete_job = None; self._delete_started = False
        self.delete_guard = lambda *_: '프로젝트 상태를 확인할 수 없습니다. / Project state is unavailable.'
        self.prepare_delete = lambda *_: True
        self._delete_poll = QTimer(self); self._delete_poll.setInterval(200)
        self._delete_poll.timeout.connect(self._start_deletion)
        self.setObjectName('v4CloudView')
        layout = QVBoxLayout(self); layout.setContentsMargins(18, 12, 18, 12); layout.setSpacing(10)
        heading = QHBoxLayout()
        title = QLabel('최근 작업물'); title.setObjectName('pageTitle'); heading.addWidget(title)
        subtitle = QLabel('내 컴퓨터에 저장된 프로젝트'); subtitle.setObjectName('mutedText'); heading.addWidget(subtitle, 1)
        self.refresh_button = QPushButton('새로고침'); heading.addWidget(self.refresh_button)
        layout.addLayout(heading)
        self.root_label = QLabel('해석 결과 위치  ' + str(self.root)); self.root_label.setObjectName('mutedText')
        self.root_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse); self.root_label.setWordWrap(True)
        layout.addWidget(self.root_label)
        self.splitter = QSplitter(Qt.Orientation.Horizontal); layout.addWidget(self.splitter, 1)
        self.splitter.setHandleWidth(6)
        left = QWidget(); column = QVBoxLayout(left); column.setContentsMargins(0, 0, 16, 0)
        self.search = QLineEdit(); self.search.setPlaceholderText('프로젝트 · ASC/DESC · 관측 기간 검색')
        self.search.setClearButtonEnabled(True); column.addWidget(self.search)
        self.count = QLabel('저장된 프로젝트를 찾는 중…'); column.addWidget(self.count)
        self.count.setProperty('localeRawContent', True)
        self.list = QListWidget(); self.list.setObjectName('cloudResults'); self.list.setSpacing(5)
        from .theme import apply_list_style
        apply_list_style(self.list)
        self.list.setWordWrap(True); self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.setTextElideMode(Qt.TextElideMode.ElideNone)
        self.list.setMinimumWidth(235); column.addWidget(self.list, 1)
        hint = QLabel('프로젝트마다 하나씩 표시됩니다.\n자동저장과 분석 결과는 해당 프로젝트 안에 보관됩니다.')
        hint.setWordWrap(True); hint.setObjectName('mutedText'); column.addWidget(hint)
        self.splitter.addWidget(left)
        right = QWidget(); detail = QVBoxLayout(right); detail.setContentsMargins(16, 0, 0, 0); detail.setSpacing(8)
        selection_bar = QHBoxLayout(); detail.addLayout(selection_bar)
        self.selection_title = QLabel('프로젝트를 선택하세요'); self.selection_title.setObjectName('sectionTitle'); selection_bar.addWidget(self.selection_title, 1)
        self.selection_title.setWordWrap(True); self.selection_title.setTextFormat(Qt.TextFormat.PlainText)
        badges = QHBoxLayout()
        self.processing_badge = QLabel('처리 상태 미확인')
        self.scientific_badge = QLabel('과학적 품질 미판정')
        for badge in (self.processing_badge, self.scientific_badge):
            badge.setTextFormat(Qt.TextFormat.PlainText)
            badges.addWidget(badge)
        badges.addStretch(); detail.addLayout(badges)
        self.summary = QLabel('프로젝트별 결과와 관측 위치를 한곳에서 확인할 수 있습니다.'); self.summary.setWordWrap(True); detail.addWidget(self.summary)
        self.summary.setTextFormat(Qt.TextFormat.PlainText)
        map_bar = QHBoxLayout()
        self.canvas = ProviderGeoRasterCanvas(); self.canvas.setMinimumSize(260, 230)
        self.provider_controls = ProviderControls(self.canvas); map_bar.addWidget(self.provider_controls, 1)
        self.fit_button = QPushButton('범위 맞춤'); map_bar.addWidget(self.fit_button); detail.addLayout(map_bar)
        detail.addWidget(self.canvas, 1)
        self.attribution = QLabel(self.canvas.attribution()); self.attribution.setWordWrap(True); self.attribution.setOpenExternalLinks(True)
        self.attribution.setObjectName('mapAttribution'); detail.addWidget(self.attribution)
        self.map_status = QLabel('주황선은 잘라낸 결과 래스터의 범위입니다. ASF 원본 장면 전체 범위와 다를 수 있습니다.')
        self.map_status.setWordWrap(True); self.map_status.setObjectName('mutedText'); detail.addWidget(self.map_status)
        self.boundary_note = QLabel('배경사진은 위치 참고용이며 해석에 사용된 SAR 관측일 영상이 아닙니다.'); self.boundary_note.setWordWrap(True)
        self.boundary_note.setObjectName('mutedText'); detail.addWidget(self.boundary_note)
        file_bar = QHBoxLayout(); file_bar.addWidget(QLabel('프로젝트 안의 결과'))
        self.result_picker = QComboBox(); self.result_picker.setMinimumWidth(150); file_bar.addWidget(self.result_picker, 1)
        self.result_picker.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.result_picker.setMinimumContentsLength(14)
        self.folder_button = QPushButton('폴더'); file_bar.addWidget(self.folder_button)
        self.earth_button = QPushButton('KMZ 열기'); file_bar.addWidget(self.earth_button)
        self.open_button = QPushButton('결과보기  →'); self.open_button.setObjectName('primaryAction'); file_bar.addWidget(self.open_button)
        self.open_button.setProperty('localeRawContent', True)
        self.resume_button = QPushButton('프로젝트 열기'); self.resume_button.setObjectName('primaryAction'); selection_bar.addWidget(self.resume_button)
        self.resume_button.setProperty('localeRawContent', True); self.resume_button.hide()
        # The hub's Cloud dialog has no open project session. Protect literal
        # names and result labels here too, independent of session adapters.
        for widget in (self.selection_title, self.list, self.result_picker):
            widget.setProperty('localeKeep', True); widget.setProperty('localeRawContent', True)
        detail.addLayout(file_bar)
        self.note = QLabel(); self.note.setWordWrap(True); self.note.setObjectName('mutedText'); detail.addWidget(self.note)
        self.note.setTextFormat(Qt.TextFormat.PlainText); self.note.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.mask_note = QLabel(); self.mask_note.setWordWrap(True); self.mask_note.setTextFormat(Qt.TextFormat.PlainText)
        self.mask_note.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse); detail.addWidget(self.mask_note)
        self.splitter.addWidget(right); self.splitter.setStretchFactor(0, 0); self.splitter.setStretchFactor(1, 1)
        self.splitter.setSizes([295, 950]); self.splitter.setCollapsible(0, False); self.splitter.setCollapsible(1, False)
        self.splitter.splitterMoved.connect(lambda *_: self._resize_items())
        self.refresh_button.clicked.connect(self.refresh); self.search.textChanged.connect(self.filter)
        self.list.currentItemChanged.connect(self.select_item)
        self.list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self.context_menu)
        self.list.itemDoubleClicked.connect(lambda *_: self.resume_selected())
        self.result_picker.currentIndexChanged.connect(self.select_file)
        self.open_button.clicked.connect(self.open_selected); self.fit_button.clicked.connect(self.canvas.fit)
        self.resume_button.clicked.connect(self.resume_selected)
        self.folder_button.clicked.connect(self.open_folder); self.earth_button.clicked.connect(self.open_kmz)
        self.canvas.map_status.connect(self.map_status.setText); self.canvas.attribution_changed.connect(self.attribution.setText)
        self._enable(False)
        self._resize_timer = QTimer(self); self._resize_timer.setSingleShot(True)
        self._resize_timer.timeout.connect(self._resize_items)
        self.refresh_timer = QTimer(self); self.refresh_timer.setInterval(15000); self.refresh_timer.timeout.connect(self.refresh)

    def _enable(self, value):
        if self._delete_job is not None:
            for widget in (self.open_button, self.resume_button, self.result_picker, self.folder_button, self.earth_button): widget.setEnabled(False)
            return
        project_row = bool(self.current_entry and self.current_entry.is_project)
        self.resume_button.setVisible(project_row)
        self.resume_button.setEnabled(self._can_resume_project(self.current_entry))
        self.open_button.setVisible(not project_row or bool(self.current_entry.files))
        self.open_button.setEnabled(bool(value or self._can_open_project(self.current_entry)))
        self._open_button_text()
        self.result_picker.setEnabled(bool(self.current_entry and self.current_entry.files))
        self.folder_button.setEnabled(self.current_entry is not None)
        selected = self._display_entry
        self.earth_button.setEnabled(bool(value and selected and selected.result_path and not selected.kind
                                        and (selected.result_path.parent / 'velocity.kmz').is_file()))

    @staticmethod
    def _can_resume_project(entry):
        return bool(entry is not None and entry.is_project and entry.status != '프로젝트 확인 필요'
                    and entry.project_path.is_file())

    @staticmethod
    def _can_open_project(entry):
        # Only the scanner's real pre-analysis project rows may open without a
        # result. A corrupt project or an invalid/missing result remains blocked.
        return bool(entry is not None and entry.result_path is None and not entry.files
                    and not entry.kind and entry.status in ('해석 대기', '결과 생성 전')
                    and entry.project_path.is_file())

    def _caption(self,ko,en,ja):
        if getattr(self,'_display_code',None)=='ja':return ja
        return ko if self._language=='ko' else en

    def _open_button_text(self):
        self.resume_button.setText(self._caption('프로젝트 열기','Open project','プロジェクトを開く'))
        if self._can_open_project(self.current_entry):
            self.open_button.setText(self._caption('프로젝트 열기','Open project','プロジェクトを開く'))
        else:
            self.open_button.setText(self._caption('선택 결과 보기','View selected result','選択した結果を表示'))

    def entry_label(self, entry, language=None, translator=None):
        """Translate UI fields only; saved project / record names stay literal."""
        ko = (language or self._language) != 'en'
        period = entry.period if entry.start_date else ('관측 기간 미확인' if ko else 'Observation period unavailable')
        track = entry.track if entry.track != '미확인' or ko else 'Unknown'
        if entry.is_project:
            state = ('프로젝트 확인 필요' if ko else 'Project needs attention') if entry.status == '프로젝트 확인 필요' else (
                ('저장된 프로젝트 · 이어서 작업' if ko else 'Saved project · Continue work') if entry.files else
                ('프로젝트 · 해석 전' if ko else 'Project · before analysis'))
            return f'{entry.project_name}\n{track} · {period}\n{state}'
        title = entry.run_name or entry.module
        if entry.kind:
            kinds = {'regions': ('구역 설정', 'Regions'), 'skater': ('SKATER 그룹', 'SKATER groups'),
                     'plates': ('실측값 데이터 배치', 'Plate placement'), 'moran': ('Moran · 공간통계', 'Moran / spatial statistics')}
            kind = kinds.get(entry.kind, (entry.module, entry.module))[0 if ko else 1]
            title = kind + (' · ' + entry.run_name if entry.run_name else '')
            status = (('저장 기록 확인' if ko else 'Saved record checked') if entry.ready else
                      ('저장 기록 확인 필요' if ko else 'Saved record needs attention'))
            status += '  ·  ' + ('과학적 품질 미판정' if ko else 'Scientific quality not assessed')
        elif self._can_open_project(entry):
            title = '프로젝트 · 해석 전' if ko else 'Project · before analysis'
            status = '프로젝트 열기 · 입력·설정 이어서 작업' if ko else 'Open project · Continue inputs and settings'
        else:
            tr = translator or (lambda value: value)
            status = tr(entry.processing_label) + '  ·  ' + tr(entry.scientific_label)
        return f'{entry.project_name}  ·  {track}\n{title}\n{period}\n{status}'

    def refresh(self):
        if self._scan is not None or self._delete_job is not None: return
        self.refresh_button.setEnabled(False)
        self._scan = _Scan(self.root)
        self._scan.signals.done.connect(self._loaded)
        QThreadPool.globalInstance().start(self._scan)

    def _loaded(self, entries, error):
        self._scan = None
        if self._delete_job is not None:
            self._start_deletion(); return
        self.refresh_button.setEnabled(True)
        def signature(items):
            return [(str(e.project_path), str(e.result_path), e.project_name, e.updated,
                     e.status, e.size_bytes, e.files, e.width, e.height, e.period, e.run_name,
                     e.processing_state, e.exit_code, e.scientific_status, e.note, e.diagnostic_mask,
                     e.kind, e.spatial_record_id, e.footprint,
                     tuple((str(child.result_path), child.run_name, child.updated, child.ready,
                            child.kind, child.note, child.footprint) for child in e.result_entries)) for e in items]
        unchanged = signature(entries) == signature(self.entries)
        self.entries = entries
        if not unchanged or not entries: self.filter()
        if error: self.count.setText('목록 읽기 실패 · ' + error)

    def filter(self, *_):
        def key(entry):
            return (str(entry.project_path), '' if entry.is_project else str(entry.result_path))
        selected = key(self.current_entry) if self.current_entry else None
        scroll = self.list.verticalScrollBar().value()
        query = self.search.text().strip().casefold()
        filtered = [entry for entry in self.entries if query in entry.search_text]
        self.list.blockSignals(True); self.list.clear()
        chosen = 0
        for index, entry in enumerate(filtered):
            label = self.entry_label(entry)
            item = QListWidgetItem(label); item.setData(Qt.ItemDataRole.UserRole, entry)
            item.setToolTip(html.escape(entry.note + '\n' + str(entry.result_path or entry.project_path)).replace('\n', '<br>')); self.list.addItem(item)
            if key(entry) == selected: chosen = index
        self.list.blockSignals(False)
        self._item_size_key = None
        self._resize_items()
        self._set_count(len({str(e.project_path) for e in filtered}))
        if filtered:
            self.list.setCurrentRow(chosen)
            if selected is not None and key(filtered[chosen]) == selected:
                self.list.verticalScrollBar().setValue(scroll)
        else:
            self._selection_token += 1; self._pending_inspection = None
            self.current_entry = None; self._enable(False); self.canvas.clear_data(); self.result_picker.clear()
            self._display_entry = None; self._map_footprint = None
            self.selection_title.setText(
                self._caption('검색 결과가 없습니다', 'No search results', '検索結果がありません') if query else
                self._caption('첫 번째 분석을 시작해 보세요', 'Start your first analysis', '最初の解析を開始'))
            self.summary.setText('데이터 인풋에서 프로젝트를 만들면 이곳에 하나씩 표시됩니다.')
            self.note.clear(); self.mask_note.clear()
            self.processing_badge.clear(); self.scientific_badge.clear()

    def _set_count(self, count):
        self.count.setText(self._caption(f'{count}개 프로젝트',f'{count} projects',f'プロジェクト {count} 件'))

    def _file_label(self, entry, filename):
        path = Path(filename)
        if not entry.is_project: return path.name
        ko = self._language == 'ko'
        if path.parent.name == 'spatial_v4' and path.stem == 'workspace':
            return '최근 저장 작업' if ko else 'Latest saved work'
        child = next((child for child in entry.result_entries if str(path) in child.files), None)
        if child and child.kind:
            names = {'regions': ('구역 설정', 'Regions'), 'skater': ('SKATER 그룹', 'SKATER groups'),
                     'plates': ('실측값 데이터 배치', 'Plate placement'), 'moran': ('Moran · 공간통계', 'Moran / spatial statistics')}
            title = names.get(child.kind, (child.module, child.module))[0 if ko else 1]
            return title + (' · ' + child.run_name if child.run_name else '')
        return (child.run_name + ' / ' if child and child.run_name else '') + path.name

    @staticmethod
    def _file_entry(entry, filename):
        path = Path(filename)
        child = next((child for child in entry.result_entries if str(path) in child.files), entry)
        return replace(child, result_path=path)

    def _resize_items(self):
        # Qt's default wrapped item hint can elide the last status line after a
        # long run name. Reserve the measured height at the actual column width.
        metrics = QFontMetrics(self.list.font())
        width = max(100, self.list.viewport().width() - 20)
        key = (width, self.list.count(), self.list.font().toString())
        if key == self._item_size_key: return
        self._item_size_key = key
        for index in range(self.list.count()):
            item = self.list.item(index)
            bounds = metrics.boundingRect(QRect(0, 0, width, 10000), int(Qt.TextFlag.TextWordWrap), item.text())
            # The application stylesheet also contributes vertical item padding.
            # Reserve it explicitly so Qt does not elide the fourth status line.
            item.setSizeHint(QSize(width, max(120, bounds.height() + 48)))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._resize_timer.start(0)

    def select_item(self, current, previous=None):
        if current is None: return
        entry = current.data(Qt.ItemDataRole.UserRole)
        same = bool(self.current_entry and self.current_entry.project_path == entry.project_path
                    and (entry.is_project or self.current_entry.result_path == entry.result_path))
        selected_filename = self.result_picker.currentData() if same else None
        self._selection_token += 1; self._pending_inspection = None
        self.current_entry = entry
        self.selection_title.setText(entry.project_name + ('\n' + entry.run_name if entry.run_name else ''))
        self.result_picker.blockSignals(True); self.result_picker.clear()
        for filename in entry.files: self.result_picker.addItem(self._file_label(entry, filename), filename)
        if same and selected_filename is not None:
            index = self.result_picker.findData(selected_filename)
            if index >= 0: self.result_picker.setCurrentIndex(index)
        self.result_picker.blockSignals(False)
        if not same and entry.result_path is not None:
            index = self.result_picker.findData(str(entry.result_path))
            if index >= 0:
                self.result_picker.blockSignals(True); self.result_picker.setCurrentIndex(index); self.result_picker.blockSignals(False)
        if self.result_picker.currentData() and Path(self.result_picker.currentData()) != entry.result_path:
            self.select_file()
        else:
            selected = self._file_entry(entry, entry.result_path) if entry.is_project and entry.result_path else entry
            self._present(selected)

    def _present(self, entry):
        self._display_entry = entry
        for label in (self.summary, self.note, self.boundary_note, self.map_status, self.processing_badge, self.scientific_badge):
            label.setProperty('localeRawContent', bool(entry.kind))
        self.processing_badge.setText(entry.processing_label)
        self.scientific_badge.setText(entry.scientific_label)
        processing_color = '#9a432d' if '실패' in entry.processing_label else '#315c79'
        scientific_color = '#9a432d' if entry.scientific_status == 'airport_quality_failed' else '#805e29'
        for badge, color in ((self.processing_badge, processing_color), (self.scientific_badge, scientific_color)):
            badge.setStyleSheet(f'background:{color}; color:white; border-radius:6px; padding:6px 9px; font-weight:600;')
        self.processing_badge.setToolTip('저장된 실행 상태입니다. 출력 파일과 과학적 품질은 각각 확인합니다.')
        self.scientific_badge.setToolTip('프로젝트에 저장된 품질 기록입니다. 라이브러리가 물리적 정확성을 새로 판정하지 않습니다.')
        self._summary_text(entry)
        self.note.setText(entry.note)
        self.mask_note.setText('등록된 진단 마스크: ' + entry.diagnostic_mask.name + '\n변위 결과와 별도 파일입니다.' if entry.diagnostic_mask else '')
        self.mask_note.setToolTip(str(entry.diagnostic_mask or ''))
        self._enable(entry.ready)
        if self._map_footprint != entry.footprint:
            self.canvas.set_footprint(entry.footprint)
            self._map_footprint = entry.footprint
        if entry.footprint:
            self.map_status.setText('주황선: 실제 결과 래스터 범위 · ASF 원본 장면 전체 범위와 다를 수 있습니다.')
        if entry.kind:
            self._spatial_text(entry)
        else:
            self.boundary_note.setText('배경사진은 위치 참고용이며 해석에 사용된 SAR 관측일 영상이 아닙니다.')

    def _summary_text(self,entry):
        from .localization import translate
        code=getattr(self,'_display_code',self._language)
        tr=lambda value:translate(value,code)
        dims=(f'{entry.width:,} × {entry.height:,}' if entry.width else self._caption('격자 미확인','Grid unavailable','格子情報なし'))
        period=entry.period if entry.start_date else self._caption('관측 기간 미확인','Unknown observation period','観測期間不明')
        count=self._caption(f'{entry.date_count}시점',f'{entry.date_count} dates',f'{entry.date_count} 時点')
        self.summary.setProperty('localeRawContent',True)
        self.summary.setText(f'{entry.module}  ·  {tr(entry.track)}  ·  {tr(entry.status)}\n{period}  ·  {count}  ·  {dims}  ·  {entry.crs or tr("좌표계 미확인")}')

    def set_language(self, code):
        self._display_code=code
        self._language = 'en' if code in ('en','ja') else 'ko'
        if not self.current_entry:
            self.selection_title.setText(self._caption('프로젝트를 선택하세요', 'Select a project', 'プロジェクトを選択'))
        self.root_label.setText(self._caption('해석 결과 위치  ','Analysis results location  ','解析結果の保存先  ')+str(self.root))
        self._open_button_text()
        self._set_count(len({str(self.list.item(i).data(Qt.UserRole).project_path) for i in range(self.list.count())}))
        if self.current_entry:
            self.result_picker.blockSignals(True)
            for index in range(self.result_picker.count()):
                self.result_picker.setItemText(index, self._file_label(self.current_entry, self.result_picker.itemData(index)))
            self.result_picker.blockSignals(False)
        for index in range(self.list.count()):
            item = self.list.item(index); entry = item.data(Qt.ItemDataRole.UserRole)
            if entry is not None: item.setText(self.entry_label(entry))
        self._item_size_key = None
        self._resize_items()
        if self._display_entry is not None and self._display_entry.kind:
            self._spatial_text(self._display_entry)
        elif self._display_entry is not None:self._summary_text(self._display_entry)

    def _spatial_text(self, entry):
        ko = self._language == 'ko'
        names = {'regions': ('구역 설정', 'Regions'), 'skater': ('SKATER 그룹', 'SKATER groups'),
                 'plates': ('실측값 데이터 배치', 'Plate placement'), 'moran': ('Moran · 공간통계', 'Moran / spatial statistics')}
        module = names.get(entry.kind, (entry.module, entry.module))[0 if ko else 1]
        period = entry.period if entry.start_date else ('관측 기간 미확인' if ko else 'Observation period unavailable')
        self.processing_badge.setText(('저장 기록 확인' if ko else 'Saved record checked') if entry.ready else ('저장 기록 확인 필요' if ko else 'Saved record needs attention'))
        self.scientific_badge.setText('과학적 품질 미판정' if ko else 'Scientific quality not assessed')
        dims = f'{entry.width:,} × {entry.height:,}'
        self.summary.setText(f'{module} · {entry.track}\n{period} · {entry.date_count} ' + ('시점' if ko else 'dates') + f' · {dims} · {entry.crs or ("좌표계 미확인" if ko else "CRS unavailable")}')
        if entry.ready:
            note = ('저장된 공간분석 메타데이터를 확인했습니다. 결과보기에서 이 기록을 열고 공간분석에서 이어서 작업할 수 있습니다.'
                    if ko else 'Saved spatial metadata checked. Open this record in Results and continue editing in Spatial Analysis.')
            if entry.kind == 'moran':
                note = ('저장된 Moran 결과를 결과보기에서 확인할 수 있습니다.' if ko else 'The saved Moran result is available in Results.')
            self.note.setText(note + (' 배열 내용·과학적 정확성을 새로 검증한 것은 아닙니다.' if ko else 'Array contents and scientific accuracy were not revalidated.'))
        else: self.note.setText(entry.note)
        self.boundary_note.setText('표시 범위는 저장된 원본 격자입니다. 구역 경계·군집·실측값 데이터는 결과보기에서 확인하세요.' if ko else 'This outline is the saved native grid extent. View regions, groups and plates in Results.')
        self.map_status.setText(('주황선: 저장된 원본 격자 범위' if ko else 'Orange outline: saved native grid extent') if entry.footprint else
                                ('좌표 정보가 없어 지도 위치를 추정하지 않습니다.' if ko else 'Location is not guessed when coordinates are unavailable.'))

    def select_file(self, *_):
        if not self.current_entry or not self.result_picker.currentData(): return
        self._selection_token += 1
        selected = self._file_entry(self.current_entry, self.result_picker.currentData())
        selected.ready = False
        self._pending_inspection = self._selection_token, selected
        self._enable(False)
        self.note.setText('결과 파일을 확인하는 중…' if self._language == 'ko' else 'Checking result file…')
        self._start_inspection()

    def _start_inspection(self):
        # One active read plus the newest request prevents rapid selection from
        # filling the shared worker pool with discarded HDF5 opens.
        if self._inspect is not None or self._pending_inspection is None: return
        token, entry = self._pending_inspection; self._pending_inspection = None
        self._inspect = _Inspect(token, entry)
        self._inspect.signals.done.connect(self._inspected)
        QThreadPool.globalInstance().start(self._inspect)

    def _inspected(self, token, entry):
        self._inspect = None
        if token == self._selection_token: self._present(entry)
        self._start_inspection()
        self._start_deletion()

    def context_menu(self, position):
        if self._delete_job is not None: return
        item = self.list.itemAt(position)
        if item is None: return
        self.list.setCurrentItem(item)
        menu = QMenu(self)
        action = menu.addAction('프로젝트 전체 삭제…' if self._language == 'ko' else 'Delete entire project…')
        if menu.exec(self.list.viewport().mapToGlobal(position)) is action:
            self.delete_selected_project()

    def delete_selected_project(self):
        if self.current_entry is None or self._delete_job is not None: return
        from .library_delete import prepare_project_deletion
        ko = self._language == 'ko'; entry = self.current_entry
        title = '프로젝트 전체 삭제' if ko else 'Delete entire project'
        try:
            plan = prepare_project_deletion(self.root, entry.project_path)
            reason = self.delete_guard(plan.project_path, plan.folder, 'project')
            if reason: raise ValueError(reason)
        except Exception as exc:
            QMessageBox.warning(self, title, str(exc)); return
        message = ((f'“{entry.project_name}” 프로젝트 전체를 휴지통으로 이동합니다.\n\n'
                    '프로젝트 안의 입력·분석 결과·공간분석 작업이 모두 포함됩니다.\n'
                    '열려 있는 프로젝트는 작업을 중단하고 닫은 뒤 삭제합니다.\n'
                    '저장·파일 읽기가 진행 중이면 완료 후 자동으로 삭제합니다.\n'
                    '다른 이름으로 저장한 외부 복사본은 유지됩니다.\n\n' if ko else
                    f'Move the entire “{entry.project_name}” project to the Recycle Bin?\n\n'
                    'This includes all inputs, analysis results and spatial work inside the project.\n'
                    'An open project will be stopped and closed. Active saves and reads finish before deletion.\n'
                    'External Save As copies will remain.\n\n') + str(plan.folder))
        answer = QMessageBox.question(self, title, message, QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                      QMessageBox.StandardButton.No)
        if answer != QMessageBox.StandardButton.Yes: return
        # A nested confirmation dialog processes events; recheck live sessions
        # and the folder identity before submitting the filesystem operation.
        try:
            reason = self.delete_guard(plan.project_path, plan.folder, 'project')
            if reason: raise ValueError(reason)
            current = prepare_project_deletion(self.root, entry.project_path)
            if current != plan: raise ValueError('프로젝트 경로가 변경되었습니다. / Project path changed.')
        except Exception as exc:
            QMessageBox.warning(self, title, str(exc)); return
        self._selection_token += 1; self._pending_inspection = None
        self._delete_job = _Delete(plan)
        self.list.setEnabled(False); self.search.setEnabled(False); self.refresh_button.setEnabled(False); self._enable(False)
        self.note.setText('프로젝트를 휴지통으로 이동하는 중…' if ko else 'Moving project to the Recycle Bin…')
        self._delete_job.signals.done.connect(self._deleted)
        self.project_delete_started.emit(str(plan.project_path))
        self._delete_poll.start()
        self._start_deletion()

    def _start_deletion(self):
        # The library's own readers may still have HDF5/NPZ handles open.
        # Release those before asking Windows to recycle the whole folder.
        if self._delete_job is None or self._delete_started or self._scan is not None or self._inspect is not None: return
        try:
            if not self.prepare_delete(self._delete_job.plan.project_path):
                self.note.setText('작업 중단·파일 정리 후 자동으로 삭제합니다…' if self._language=='ko' else 'Stopping work and releasing files before deletion…')
                return
        except Exception as exc:
            self._deleted('',str(exc));return
        self._delete_poll.stop()
        self._delete_started = True
        QThreadPool.globalInstance().start(self._delete_job)

    def _deleted(self, folder, error):
        self._delete_poll.stop()
        plan = self._delete_job.plan; self._delete_job = None; self._delete_started = False
        self.list.setEnabled(True); self.search.setEnabled(True); self.refresh_button.setEnabled(True)
        self.project_delete_finished.emit(str(plan.project_path), not bool(error))
        if error:
            QMessageBox.warning(self, '프로젝트 삭제 실패' if self._language == 'ko' else 'Project deletion failed', error)
            self._enable(bool(self._display_entry and self._display_entry.ready))
        else:
            self.entries = [entry for entry in self.entries if entry.project_path != plan.project_path]
            self.filter()
        self.refresh()

    def open_selected(self):
        if not self.current_entry or not self.open_button.isEnabled(): return
        if self._can_open_project(self.current_entry):
            self.open_result.emit(str(self.current_entry.project_path), '')
            return
        result = self.result_picker.currentData()
        if result and Path(result).is_file(): self.open_result.emit(str(self.current_entry.project_path), str(result))

    def resume_selected(self):
        entry = self.current_entry
        if entry is not None and not entry.is_project:
            self.open_selected(); return
        if self._delete_job is None and self._can_resume_project(entry):
            preferred = entry.result_path if entry.ready and entry.result_path and entry.result_path.is_file() else None
            self.resume_project.emit(str(entry.project_path), str(preferred or ''))

    def open_folder(self):
        if self.current_entry:
            folder = self.current_entry.project_path.parent if self.current_entry.is_project else (
                self.current_entry.result_path.parent if self.current_entry.result_path else self.current_entry.project_path.parent)
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    def open_kmz(self):
        if self._display_entry and self._display_entry.result_path:
            path = self._display_entry.result_path.parent / 'velocity.kmz'
            if path.is_file(): QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    def showEvent(self, event):
        super().showEvent(event); self.refresh(); self.refresh_timer.start()

    def hideEvent(self, event):
        self.refresh_timer.stop(); super().hideEvent(event)
