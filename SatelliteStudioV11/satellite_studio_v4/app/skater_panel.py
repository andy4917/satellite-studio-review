"""V4 current-data SKATER and editable, variable-radius plate workspace."""
from __future__ import annotations

from satellite_studio_v4.core.form_scroll import FormCheckBox, FormScrollArea
from dataclasses import replace
from pathlib import Path
import csv
import json
import threading
import logging
import multiprocessing
import time

import numpy as np
from PySide6.QtCore import Qt, Signal, Slot, QThread
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QFormLayout, QLabel,
    QPushButton, QComboBox, QListWidget, QAbstractItemView, QFileDialog,
    QSplitter, QPlainTextEdit, QProgressBar, QDoubleSpinBox, QSpinBox,
    QLineEdit, QTabWidget, QTableWidget, QTableWidgetItem, QHeaderView)
from matplotlib.figure import Figure
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg, NavigationToolbar2QT

from satellite_studio_v4.analysis.plates import PlateGrid, PlateInputError, Cancelled, load_grid, _validate_labels, year_end_feature_indices
from .plate_edit import (normalize_stations, add_station, remove_station,
                        set_station_radius, run_spatial_job)
from .spatial_canvas import SpatialCanvas
from .spatial_controls import replace_choices


class _Worker(QThread):
    succeeded = Signal(object)
    failed = Signal(str)
    cancelled = Signal()
    update = Signal(int, int, str)

    def __init__(self, kind, arguments, parent):
        super().__init__(parent)
        self.kind,self.arguments=kind,arguments
        self.cancel_event = threading.Event()
        self.process=None

    def run(self):
        context=multiprocessing.get_context('spawn')
        reader,writer=context.Pipe(duplex=False)
        cancelled=context.Event();answer=None;received=False;error=None
        try:
            self.process=context.Process(target=run_spatial_job,args=(writer,self.kind,self.arguments,cancelled))
            self.process.start();writer.close();cancel_started=None
            while self.process.is_alive() or reader.poll():
                if self.cancel_event.is_set():
                    cancelled.set()
                    cancel_started=cancel_started or time.monotonic()
                    if time.monotonic()-cancel_started>.5 and self.process.is_alive():
                        self.process.terminate()  # This owned process only computes; it writes no project files.
                if reader.poll(.05):
                    try:kind,value=reader.recv()
                    except EOFError:break
                    if kind=='progress':self.update.emit(*value)
                    elif kind=='result':answer=value;received=True;break
                    elif kind=='error':error=value;break
                    elif kind=='cancelled':self.cancel_event.set();break
            self.process.join()
            if self.cancel_event.is_set():self.cancelled.emit()
            elif self.process.exitcode!=0:
                self.failed.emit(f'Calculation process exited ({self.process.exitcode}). Previous results are preserved; retry the analysis.')
            elif error:self.failed.emit(error)
            elif received:self.succeeded.emit(answer)
            else:self.failed.emit('Calculation ended without a result. Retry the analysis.')
        except Exception as exc:
            logging.exception('Spatial worker process failed: %s',self.kind)
            self.failed.emit(str(exc))
        finally:
            reader.close();writer.close()
            if self.process is not None and self.process.pid:
                if self.process.is_alive():self.process.terminate()
                self.process.join();self.process.close()
            self.arguments=None


class SkaterPanel(QWidget):
    result_ready = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.grid = None
        self.initial_labels = self.grouping = self.plan = None
        self.stations = []
        self.boundary = None
        self.names = {}
        self.worker = None
        self._language = "ko"
        self._texts = []
        self._combos = []
        self._status_key = "empty"
        self._status_detail = ""
        self._override_spins = {}
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        top = QHBoxLayout()
        self.title = self._label("SKATER · 실측값 데이터 계획", "SKATER · plate planning")
        top.addWidget(self.title, 1)
        self.open_button = self._button("격자 열기", "Open grid", self.open_grid)
        top.addWidget(self.open_button)
        self.tools_toggle = self._button("설정 접기", "Hide settings", self.toggle_tools)
        top.addWidget(self.tools_toggle)
        layout.addLayout(top)
        self.input_status = QLabel()
        self.input_status.setWordWrap(True)
        layout.addWidget(self.input_status)
        splitter = QSplitter(Qt.Orientation.Horizontal)
        layout.addWidget(splitter, 1)
        self.views = QTabWidget()
        map_page = QWidget()
        ml = QVBoxLayout(map_page)
        ml.setContentsMargins(0, 0, 0, 0)
        self.layer_choice = self._combo([("병합 후 군집", "Final groups", "after"),
            ("병합 전 군집", "Before merge", "before"), ("적용한 구역", "Applied sectors", "sectors")])
        self.layer_choice.currentIndexChanged.connect(self.draw)
        ml.addWidget(self.layer_choice)
        self.map = SpatialCanvas()
        self.canvas = self.map
        self.map.set_mode("inspect")
        self.map.cell_clicked.connect(self._cell_clicked)
        map_bar=QHBoxLayout()
        self.osm=self._check('배경지도 표시','Show basemap');self.osm.setChecked(True);map_bar.addWidget(self.osm)
        self.grid_lines=self._check('격자선','Grid lines');self.grid_lines.setChecked(True);map_bar.addWidget(self.grid_lines)
        fit=self._button('구역 전체 보기','Fit regions',lambda:self.map.fit_labels(self.grid.sector_ids) if self.grid is not None else None)
        map_bar.addWidget(fit);map_bar.addStretch();ml.addLayout(map_bar)
        self.osm.toggled.connect(self.map.set_basemap);self.grid_lines.toggled.connect(self.map.set_grid)
        from .map_controls import ProviderControls
        self.provider_controls=ProviderControls(self.map);ml.addWidget(self.provider_controls)
        ml.addWidget(self.map, 1)
        self.map_legend=self._label('초록: 경계 · 원: 실측값 데이터 반경 · 붉은 사선: 미피복 격자',
            'Green: boundary · circles: plate radii · red hatching: uncovered cells')
        ml.addWidget(self.map_legend)
        self.pan_hint=self._label('Shift + 왼쪽 드래그: 지도 이동', 'Shift + left drag: pan')
        ml.addWidget(self.pan_hint)
        self.attribution=QLabel(self.map.attribution());self.attribution.setOpenExternalLinks(True)
        self.attribution.setWordWrap(True);ml.addWidget(self.attribution)
        self.map.attribution_changed.connect(self.attribution.setText)
        self.views.addTab(map_page, "")
        plot_page = QWidget()
        pl = QVBoxLayout(plot_page)
        self.group_choice = QComboBox()
        self.group_choice.currentIndexChanged.connect(self._plot_group)
        pl.addWidget(self.group_choice)
        self.figure = Figure(figsize=(6, 4), constrained_layout=True)
        self.plot_canvas = FigureCanvasQTAgg(self.figure)
        pl.addWidget(NavigationToolbar2QT(self.plot_canvas, self))
        pl.addWidget(self.plot_canvas, 1)
        self.views.addTab(plot_page, "")
        self.views.currentChanged.connect(lambda index: self._plot_group() if index == 1 else None)
        self.group_table = QTableWidget(0, 6)
        self.group_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.group_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.group_table.cellClicked.connect(self._table_group_clicked)
        self.views.addTab(self.group_table, "")
        splitter.addWidget(self.views)
        self.controls = FormScrollArea()
        self.controls.setWidgetResizable(True)
        self.controls.setMinimumWidth(280)
        self.controls.setMaximumWidth(370)
        container = QWidget()
        form = QFormLayout(container)
        form.setContentsMargins(8, 6, 8, 6)
        form.setRowWrapPolicy(QFormLayout.WrapAllRows)
        form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        self.start_year = QSpinBox(); self.start_year.setRange(1900, 2200); self.start_year.setValue(2019)
        self.end_year = QSpinBox(); self.end_year.setRange(1900, 2200); self.end_year.setValue(2025)
        self._row(form, "분석 시작 연도", "First analysis year", self.start_year)
        self._row(form, "분석 종료 연도", "Last analysis year", self.end_year)
        self.features = QListWidget()
        self.features.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.features.setMaximumHeight(100)
        self._row(form, "MST 연결망에 사용할 누적변위 관측일", "Cumulative dates for MST connections", self.features)
        self.year_end_dates = self._button("연도별 마지막 관측일 선택", "Select last observation of each year", self._select_year_ends)
        form.addRow(self.year_end_dates)
        self.start_year.valueChanged.connect(lambda: self._select_year_ends(quiet=True))
        self.end_year.valueChanged.connect(lambda: self._select_year_ends(quiet=True))
        self.all_dates = self._button("관측일 전체 선택", "Select all dates", self.features.selectAll)
        form.addRow(self.all_dates)
        hint = self._label("연결망은 선택한 누적변위 이력으로 만듭니다. SSE 절단과 병합에는 종료 연도 한 해의 연간변위를 동일하게 사용합니다.",
            "MST distances use selected cumulative observations. SSE cuts and merging both use the last analysis year annual displacement.")
        form.addRow(hint)
        self.k = QSpinBox()
        self.k.setRange(1, 100000)
        self.k.setValue(3)
        self._row(form, "구역별 기본 군집 수", "Default groups per sector", self.k)
        self.sector_table = QTableWidget(0, 2)
        self.sector_table.setObjectName('v4SectorOverrides')
        self.sector_table.verticalHeader().hide()
        self.sector_table.verticalHeader().setMinimumSectionSize(48)
        self.sector_table.verticalHeader().setDefaultSectionSize(48)
        self.sector_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.sector_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Fixed)
        self.sector_table.setColumnWidth(1, 144)
        self.sector_table.setMinimumHeight(138)
        self.sector_table.setMaximumHeight(226)
        self.sector_table.setAlternatingRowColors(True)
        self.sector_table.setWordWrap(False)
        # Override inherited form padding inside short table rows. Palette
        # colors follow both application themes; six-digit values stay visible.
        self.sector_table.setStyleSheet('''
            QTableWidget#v4SectorOverrides::item { padding: 4px 6px; }
            QSpinBox#v4SectorGroupCount {
                padding: 0px 22px 0px 6px; margin: 4px;
                min-height: 30px; font-size: 14px; font-weight: 600;
                border-radius: 4px;
            }
            QSpinBox#v4SectorGroupCount::up-button,
            QSpinBox#v4SectorGroupCount::down-button { width: 20px; }
        ''')
        self._row(form, "구역별 변경 (0 = 기본)", "Overrides (0 = default)", self.sector_table)
        self.reuse = self._check("입력된 초기 군집 사용", "Use supplied initial groups")
        form.addRow(self.reuse)
        self.merge = self._check("마지막 해 연간 변위 차이로 인접 군집 병합", "Merge adjacent groups by last-year annual displacement")
        self.merge.setChecked(True)
        form.addRow(self.merge)
        self.threshold = self._double(0, 1e8, 2.5, 4, " cm/년")
        self.merge.toggled.connect(lambda checked: self.threshold.setEnabled(checked and self.worker is None))
        self._row(form, "병합 기준 (차이 < 기준)", "Merge threshold (difference < value)", self.threshold)
        form.addRow(self._label("마지막 해 연간값 = 종료 연도 다음 1월 1일 − 종료 연도 1월 1일. 예: 2025년은 2026.01.01 − 2025.01.01. 관측 사이 경계만 보간하며 외삽하지 않습니다. SSE와 병합 모두 이 값을 사용하고, 병합 후 셀 수로 가중 평균합니다. 인접 그룹만 병합하며 수직환산하지 않습니다.",
            "Last-year change = next January 1 minus January 1 of the end year. Interpolate bracketed boundaries only; no extrapolation. Both SSE and merging use this value. Merge adjacent groups only and update means by cell counts. No vertical conversion."))
        self.group_button = self._button("1  군집 계산", "1  Calculate groups", self.run_grouping)
        form.addRow(self.group_button)
        self.distance_crs = QLineEdit()
        self.distance_crs.setPlaceholderText("EPSG:32652")
        self._row(form, "거리 계산 CRS (미터)", "Distance CRS (metres)", self.distance_crs)
        self.radius = self._double(.001, 1e7, 120, 3, " m")
        self._row(form, "새 실측값 데이터 기본 반경", "Default radius for new plates", self.radius)
        self.mode = self._combo([("격자 전체 (네 꼭짓점)", "Whole cell (four corners)", "cell"),
            ("격자 중심", "Cell centre", "center")])
        self._row(form, "커버리지 기준", "Coverage rule", self.mode)
        self.mode.currentIndexChanged.connect(self._coverage_mode_changed)
        self.time_limit = self._double(.1, 60, 5, 1, " s")
        self._row(form, "군집별 최적화 제한 시간", "Solver limit per group", self.time_limit)
        self.scope = self._combo([("전체 구역", "All sectors", "all"), ("선택 구역", "Selected sector", "selected")])
        self.sector_choice = QComboBox()
        self._row(form, "자동 배치 범위", "Automatic placement scope", self.scope)
        self._row(form, "대상 구역", "Target sector", self.sector_choice)
        self.plan_button = self._button("2  자동 배치 (수동 실측값 데이터 유지)", "2  Auto-place (keep manual plates)", self.run_plan)
        form.addRow(self.plan_button)
        self.edit_mode = self._combo([("셀·실측값 데이터 선택", "Inspect cells / plates", "inspect"),
            ("클릭하여 수동 실측값 데이터 추가", "Click to add manual plate", "add"),
            ("클릭하여 실측값 데이터 삭제", "Click to remove any plate", "remove")])
        self._row(form, "지도 클릭", "Map click", self.edit_mode)
        self.station_choice = QComboBox()
        self.station_choice.currentIndexChanged.connect(self._station_selected)
        self._row(form, "실측값 데이터 선택", "Select plate", self.station_choice)
        self.station_radius = self._double(.001, 1e7, 120, 3, " m")
        self._row(form, "선택 실측값 데이터 반경", "Selected plate radius", self.station_radius)
        buttons = QHBoxLayout()
        self.apply_radius = self._button("반경 적용·고정", "Apply radius / fix", self._apply_radius)
        self.remove_button = self._button("선택 실측값 데이터 삭제", "Remove selected", self._remove_selected)
        buttons.addWidget(self.apply_radius)
        buttons.addWidget(self.remove_button)
        form.addRow(buttons)
        self.remove_all_button = self._button("실측값 데이터 전체 삭제", "Remove all plates", self._remove_all)
        form.addRow(self.remove_all_button)
        form.addRow(self._label("수동 추가·반경 변경한 실측값 데이터는 다음 자동 배치에서 유지됩니다. 반경은 사용자가 정한 기하학적 가정입니다. 다른 군집의 실측값 데이터는 커버리지에 포함하지 않습니다.",
            "Manual or edited plates stay fixed during auto-placement. Radius is a geometric assumption. Coverage never crosses groups."))
        form.addRow(self._label("후보 위치는 유효 셀의 중심입니다. 변수 반경 고정점은 탐욕 보완하며 최소 개수를 보장하지 않습니다. 지리 좌표 셀의 곡선 모서리는 검증하지 않습니다.",
            "Candidates are valid cell centres. Variable fixed radii use greedy completion, without a minimum guarantee. Curved geographic-cell edges are not certified."))
        self.controls.setWidget(container)
        splitter.addWidget(self.controls)
        splitter.setStretchFactor(0, 1)
        splitter.setSizes([1100, 320])
        self.report = QPlainTextEdit()
        self.report.setReadOnly(True)
        self.report.setMaximumHeight(80)
        layout.addWidget(self.report)
        bottom = QHBoxLayout()
        self.progress = QProgressBar()
        self.progress.setRange(0, 1)
        self.progress.setValue(0)
        bottom.addWidget(self.progress, 1)
        self.stop = self._button("취소", "Cancel", self.cancel)
        bottom.addWidget(self.stop)
        self.save = self._button("보고서·좌표 저장", "Save report / coordinates", self.save_result)
        bottom.addWidget(self.save)
        self.analysis_save_button=self._button("분석결과 저장", "Save analysis result", lambda:None)
        bottom.addWidget(self.analysis_save_button)
        layout.addLayout(bottom)
        self.set_language("ko")
        self._busy(False)

    def _label(self, ko, en):
        label = QLabel(ko)
        label.setWordWrap(True)
        self._texts.append((label, ko, en))
        return label

    def _button(self, ko, en, callback):
        button = QPushButton(ko)
        button.clicked.connect(callback)
        self._texts.append((button, ko, en))
        return button

    def _check(self, ko, en):
        box = FormCheckBox(ko)
        self._texts.append((box, ko, en))
        return box

    def _row(self, form, ko, en, control):
        form.addRow(self._label(ko, en), control)

    def _combo(self, entries):
        combo = QComboBox()
        for ko, en, key in entries:
            combo.addItem(ko, key)
        self._combos.append((combo, entries))
        return combo

    @staticmethod
    def _double(minimum, maximum, value, decimals, suffix):
        spin = QDoubleSpinBox()
        spin.setDecimals(decimals)
        spin.setRange(minimum, maximum)
        spin.setValue(value)
        spin.setSuffix(suffix)
        return spin

    def _tr(self, ko, en):
        return en if self._language == "en" else ko

    def set_language(self, code):
        self._language = "en" if code == "en" else "ko"
        for widget, ko, en in self._texts:
            widget.setText(self._tr(ko, en))
        for combo, entries in self._combos:
            combo.blockSignals(True)
            for index, (ko, en, _) in enumerate(entries):
                combo.setItemText(index, self._tr(ko, en))
            combo.blockSignals(False)
        for index, texts in enumerate((("지도", "Map"), ("군집 시계열", "Group time series"), ("군집·커버리지", "Groups / coverage"))):
            self.views.setTabText(index, self._tr(*texts))
        self.sector_table.setHorizontalHeaderLabels([self._tr("구역", "Sector"), self._tr("군집 수", "Groups")])
        for spin in self._override_spins.values():
            spin.setToolTip(self._tr('0 = 기본 군집 수 사용 · 직접 입력하거나 화살표로 변경',
                                    '0 = use default groups · type a value or use the arrows'))
        self.group_table.setHorizontalHeaderLabels([self._tr("구역", "Sector"), self._tr("군집", "Group"),
            self._tr("셀 수", "Cells"), self._tr("마지막 해 평균 (cm/년)", "Last-year mean (cm/year)"),
            self._tr("커버 셀 / 전체", "Covered / total"), self._tr("실측값 데이터", "Plates")])
        self.threshold.setSuffix(self._tr(" cm/년", " cm/year"))
        self._set_toggle_text()
        self._input_text()
        detail=self._status_detail
        if self._status_key=='plan' and self.plan is not None:
            detail=self._tr(f"실측값 데이터 {len(self.stations)}개 · 피복 {int(self.plan['covered'].sum())}셀",
                f"{len(self.stations)} plates · {int(self.plan['covered'].sum())} covered cells")
        elif self._status_key=='groups' and self.grouping is not None:
            detail=self._tr(f"군집 {len(self.grouping['groups'])}개",f"{len(self.grouping['groups'])} groups")
        if self.grouping is not None and self.grouping.get('metadata',{}).get('method_version') != 'last-year-sse-merge-20261030':
            detail += self._tr(" · 이전 방식의 저장 결과: 마지막 해 SSE·병합은 재계산 필요",
                               " · Saved previous-method result: recalculate to apply the annual method")
        self._status(self._status_key, detail)
        self._refresh_stations()
        self._plot_group()

    def _set_toggle_text(self):
        shown = not self.controls.isHidden()
        self.tools_toggle.setText(self._tr("설정 접기", "Hide settings") if shown else self._tr("설정 펼치기", "Show settings"))

    def toggle_tools(self):
        self.controls.setVisible(self.controls.isHidden())
        self._set_toggle_text()

    def _input_text(self):
        if self.grid is None:
            self.input_status.setText(self._tr("팔레트에서 구역을 적용하거나 현재 결과 격자를 여세요.", "Apply sectors from the palette or open a current grid."))
        else:
            g = self.grid
            component = g.source.get("component", self._tr("성분 미지정", "unspecified component"))
            self.input_status.setText(self._tr(
                f"{component} · {len(g.dates)}개 관측 · {g.shape[1]} × {g.shape[0]} 셀 · {g.crs} · m · 원본 값·마스크 유지",
                f"{component} · {len(g.dates)} observations · {g.shape[1]} × {g.shape[0]} cells · {g.crs} · m · original values / mask retained"))

    def _status(self, key, detail=""):
        self._status_key, self._status_detail = key, detail
        text = {
            "empty": ("관측일과 구역별 군집 수를 설정하세요.", "Choose observations and groups per sector."),
            "busy": ("계산 중입니다. 취소할 수 있습니다.", "Computing; cancellation is available."),
            "cancel": ("취소 요청됨. 현재 최적화 호출의 제한 시간 이내에 중지합니다.", "Cancellation requested; waits at most for the current bounded solver call."),
            "cancelled": ("계산을 취소했습니다. 이전 완료 결과를 유지합니다.", "Calculation cancelled; previous completed results retained."),
            "error": ("설정·자료 확인이 필요합니다: ", "Review settings / data: "),
            "groups": ("군집 계산 완료. 지도에서 병합 전·후를 비교하고 시계열 탭에서 관측값을 확인하세요.", "Groups ready. Compare before / after on the map and inspect observed time series."),
            "plan": ("커버리지 계산 완료. 군집·커버리지 탭에서 포함 셀 수와 실측값 데이터 수를 확인하세요.", "Coverage ready. Inspect cell counts and plate counts in Groups / coverage."),
            "edit": ("실측값 데이터 편집 저장됨. 커버리지를 다시 계산합니다.", "Plate edit saved. Recomputing coverage."),
            "saved": ("보고서·좌표·군집 시계열을 저장했습니다: ", "Saved report, coordinates and group time series: "),
            "inspect": ("선택: ", "Selected: "),
        }.get(key, (key, key))
        self.report.setPlainText(self._tr(*text) + ("\n" + str(detail) if detail else ""))

    def set_grid(self, values, valid_mask, transform, crs, dates, unit="m", sector_ids=None, initial_labels=None, source=None):
        if self.worker is not None:
            raise PlateInputError("Wait for the current task before replacing its grid.")
        candidate = PlateGrid(values, valid_mask, tuple(transform)[:6], str(crs), tuple(dates), unit, sector_ids, source or {})
        self.set_grid_object(candidate, initial_labels)

    def set_grid_object(self, grid, initial_labels=None):
        """Use an already validated, read-only grid without copying its cube."""
        self._set_grid_object(grid, initial_labels)

    def _set_grid_object(self, candidate, initial_labels=None, *, refresh=True):
        if self.worker is not None:
            raise PlateInputError("Wait for the current task before replacing its grid.")
        if not isinstance(candidate, PlateGrid) or any(array.flags.writeable for array in
                (candidate.values, candidate.valid_mask, candidate.sector_ids)):
            raise PlateInputError("A validated, read-only PlateGrid is required.")
        labels = _validate_labels(candidate, initial_labels) if initial_labels is not None else None
        self.grid, self.initial_labels = candidate, labels
        self.grouping = self.plan = None
        self.stations = []
        self.names = {}
        self.boundary = np.zeros(candidate.shape, bool)
        self.features.clear()
        self.features.addItems(list(candidate.dates))
        self._select_year_ends(quiet=True)
        self.reuse.setChecked(labels is not None)
        self.distance_crs.setText(candidate.distance_crs or "")
        if refresh:
            self._sector_controls()
            self.map.set_plate_grid(candidate, reset=True)
        self._input_text()
        self._status("empty")
        if refresh: self._refresh_results()
        self._busy(False)

    def set_region_context(self, boundary, names):
        if self.grid is None:
            raise PlateInputError("Load a grid before applying its region context.")
        candidate = np.asarray(boundary, dtype=bool) if boundary is not None else np.zeros(self.grid.shape, bool)
        if candidate.shape != self.grid.shape:
            raise PlateInputError("Boundary must match the source grid shape.")
        first_context = not self.names and bool(names)
        self.boundary = candidate.copy()
        self.names = {int(key): str(value) for key, value in (names or {}).items()}
        self._sector_controls()
        self._refresh_results()
        if first_context: self.map.fit_labels(self.grid.sector_ids)

    def _sector_controls(self):
        overrides = self._overrides()
        selected = self.sector_choice.currentData()
        # Replacement widgets are deleted later by Qt; hide them immediately
        # so repeated restore/language updates cannot leave ghost editors.
        for spin in self._override_spins.values():spin.hide()
        self.sector_table.setRowCount(0)
        self._override_spins = {}
        entries=[]
        sectors = sorted(np.unique(self.grid.sector_ids[self.grid.sector_ids > 0]).tolist()) if self.grid else []
        self.sector_table.setRowCount(len(sectors))
        for row, sector in enumerate(sectors):
            name = self.names.get(sector, f"S{sector}")
            item = QTableWidgetItem(name)
            item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            item.setToolTip(name)
            self.sector_table.setItem(row, 0, item)
            spin = QSpinBox()
            spin.setObjectName('v4SectorGroupCount')
            spin.setAlignment(Qt.AlignmentFlag.AlignCenter)
            spin.setMinimumWidth(136)
            spin.setMinimumHeight(40)
            spin.setRange(0, 100000)
            spin.setValue(overrides.get(sector, 0))
            spin.setToolTip(self._tr('0 = 기본 군집 수 사용 · 직접 입력하거나 화살표로 변경',
                                    '0 = use default groups · type a value or use the arrows'))
            self._override_spins[sector] = spin
            self.sector_table.setCellWidget(row, 1, spin)
            entries.append((name,sector))
        replace_choices(self.sector_choice,entries,selected)

    def _overrides(self):
        return {key: spin.value() for key, spin in self._override_spins.items() if spin.value() > 0}

    def _indices(self):
        indices = sorted(self.features.row(item) for item in self.features.selectedItems())
        if not indices:
            raise PlateInputError("Select at least one observed date.")
        return indices

    def _select_year_ends(self, _checked=False, *, quiet=False):
        if self.grid is None: return
        self.features.clearSelection()
        try:
            indices = year_end_feature_indices(self.grid, self.start_year.value(), self.end_year.value())
            for index in indices: self.features.item(int(index)).setSelected(True)
        except PlateInputError as exc:
            # A different observation period requires an explicit year/date choice.
            if not quiet: self._status("error", str(exc))

    def _metric_grid(self):
        distance_crs = self.distance_crs.text().strip() or None
        if distance_crs == self.grid.distance_crs:
            self.grid.metric_crs()
            return self.grid
        candidate = replace(self.grid, distance_crs=distance_crs)
        candidate.metric_crs()
        if candidate.distance_crs != self.grid.distance_crs:
            self.grid = candidate
            self.map.set_plate_grid(candidate, reset=False)
        return candidate

    def run_grouping(self):
        if self.grid is None or self.worker is not None:
            return
        try:
            selected = self._indices()
            grid, initial = self.grid, self.initial_labels if self.reuse.isChecked() else None
            k, overrides = self.k.value(), self._overrides()
            threshold = self.threshold.value()/100.0 if self.merge.isChecked() else None
            self._start('groups',dict(grid=grid,default_k=k,overrides=overrides,feature_indices=selected,
                initial_labels=initial,threshold_m=threshold,
                start_year=self.start_year.value(),end_year=self.end_year.value()))
        except Exception as exc:
            self._status("error", str(exc))

    def run_plan(self):
        if self.grouping is None or self.worker is not None:
            return
        try:
            grid = self._metric_grid()
            labels = self.grouping["labels"]
            stations = [dict(s) for s in self.stations]
            scope = None if self.scope.currentData() == "all" else [self.sector_choice.currentData()]
            radius, mode, limit = self.radius.value(), self.mode.currentData(), self.time_limit.value()
            self._start('plan',dict(grid=grid,labels=labels,radius_m=radius,coverage_mode=mode,stations=stations,
                selected_sectors=scope,time_limit_s=limit))
        except Exception as exc:
            self._status("error", str(exc))

    def _start(self, kind, arguments):
        self._work_kind=kind
        self.worker = _Worker(kind, arguments, self)
        # Explicit QObject slots keep every widget update on the GUI thread.
        queued=Qt.ConnectionType.QueuedConnection
        self.worker.succeeded.connect(self._work_done,queued)
        self.worker.failed.connect(self._work_failed,queued)
        self.worker.cancelled.connect(self._work_cancelled,queued)
        self.worker.update.connect(self._progress,queued)
        self.worker.finished.connect(self._finished,queued)
        logging.info('Spatial job start: %s; shape=%s; stations=%s',kind,getattr(self.grid,'shape',None),len(self.stations))
        self._busy(True)
        self.progress.setRange(0, 0)
        self._status("busy")
        self.worker.start()

    @Slot(object)
    def _work_done(self,value):
        try:self._done(self._work_kind,value)
        except Exception as exc:
            logging.exception('Spatial result display failed: %s',self._work_kind)
            self._status('error',str(exc))

    @Slot(str)
    def _work_failed(self,message):
        logging.error('Spatial job failed: %s; %s',self._work_kind,message)
        self._status('error',message)

    @Slot()
    def _work_cancelled(self):
        self._status('cancelled')

    @Slot(int,int,str)
    def _progress(self, value, total, message):
        self.progress.setRange(0, max(total, 1))
        self.progress.setValue(value)
        self.progress.setFormat(message + " · %p%")

    def _done(self, kind, value):
        if kind == "groups":
            # A new grouping invalidates old automatic designs; manual sites are
            # retained when still eligible, with explicit accounting if excluded.
            previous = [s for s in self.stations if s["source"] == "manual"]
            eligible = [s for s in previous if value["labels"].ravel()[s["grid_index"]] > 0]
            removed = len(previous) - len(eligible)
            self.grouping, self.plan = value, None
            self.stations = normalize_stations(self.grid, value["labels"], eligible) if eligible else []
            excluded = value["metadata"]["incomplete_feature_cells"]
            detail = self._tr(f"군집 {len(value['groups'])}개 · 결측 관측으로 제외 {excluded}셀 · 새 범위 밖 수동 실측값 데이터 {removed}개 제외",
                f"{len(value['groups'])} groups · {excluded} cells missing selected observations · {removed} manual plates outside new support removed")
            sse = value['metadata'].get('sse_total_m2')
            if sse is not None:
                detail += self._tr(f"\n초기 {len(value['before_groups'])}개 그룹 SSE 합계 {sse:.6f} (m/년)² (구역별 합산, 평균 아님)",
                    f"\nInitial {len(value['before_groups'])} groups: summed SSE {sse:.6f} (m/year)² across sectors (not averaged)")
            self._status("groups", detail)
        else:
            self.plan = value
            self.stations = value["stations"]
            proven = sum(bool(g.get("minimum_proven")) for g in value["groups"])
            detail = self._tr(f"실측값 데이터 {len(self.stations)}개 · 커버 셀 {int(value['covered'].sum())}개 · 유한 후보 내 최소 입증 {proven}/{len(value['groups'])} 군집",
                f"{len(self.stations)} plates · {int(value['covered'].sum())} covered cells · finite-candidate minimum proved for {proven}/{len(value['groups'])} groups")
            self._status("plan", detail)
        self._refresh_results()
        self._emit_result()

    @Slot()
    def _finished(self):
        logging.info('Spatial job finished: %s; stations=%s',self._work_kind,len(self.stations))
        worker, self.worker = self.worker, None
        if worker:
            worker.deleteLater()
        self._busy(False)
        self.progress.setRange(0, 1)
        self.progress.setValue(1)
        self.progress.setFormat("%p%")

    def _busy(self, busy):
        self.controls.widget().setEnabled(not busy)
        self.open_button.setEnabled(not busy)
        self.stop.setEnabled(busy)
        self.reuse.setEnabled(not busy and self.initial_labels is not None)
        self.threshold.setEnabled(not busy and self.merge.isChecked())
        self.group_button.setEnabled(not busy and self.grid is not None)
        self.plan_button.setEnabled(not busy and self.grouping is not None)
        self.save.setEnabled(not busy and self.grouping is not None)
        self.analysis_save_button.setEnabled(not busy and self.grouping is not None)
        self.apply_radius.setEnabled(not busy and bool(self.stations))
        self.remove_button.setEnabled(not busy and bool(self.stations))
        self.remove_all_button.setEnabled(not busy and bool(self.stations))

    def cancel(self):
        if self.worker:
            self.worker.cancel_event.set()
            self._status("cancel")

    def shutdown(self):
        self.cancel()
        # The caller can defer closing while busy; never destroy a running thread.
        return self.worker is None or self.worker.isFinished()

    def closeEvent(self, event):
        if not self.shutdown():
            event.ignore()
        else:
            event.accept()

    def _coverage_mode_changed(self):
        if self.grouping is not None and self.worker is None:
            self._edit(self.stations)

    def _cell_clicked(self, row, col):
        if self.grid is None or self.grouping is None or self.worker is not None:
            return
        if not (0 <= row < self.grid.shape[0] and 0 <= col < self.grid.shape[1]):
            return
        index = row * self.grid.shape[1] + col
        if self.grouping["labels"][row, col] <= 0:
            return
        try:
            station = next((s for s in self.stations if s["grid_index"] == index), None)
            if station:
                self.station_choice.setCurrentIndex(self.station_choice.findData(station["id"]))
            mode = self.edit_mode.currentData()
            if mode == "add":
                self._edit(add_station(self._metric_grid(), self.grouping["labels"], self.stations, index, self.radius.value()))
            elif mode == "remove" and station:
                self._edit(remove_station(self.stations, station["id"]))
            else:
                group = int(self.grouping["labels"][row, col])
                sector = int(self.grid.sector_ids[row, col])
                self.group_choice.setCurrentIndex(self.group_choice.findData((sector, group)))
                self._status("inspect", f"{self.names.get(sector, f'S{sector}')} / G{group} · #{index}")
        except Exception as exc:
            self._status("error", str(exc))

    def _edit(self, stations):
        if self.worker is not None:
            return
        try:
            grid = self._metric_grid()
            stations = normalize_stations(grid, self.grouping["labels"], stations)
            self.stations, self.plan = stations, None
            self._refresh_results()
            self._emit_result()
            labels, mode = self.grouping["labels"], self.mode.currentData()
            self._start('coverage',dict(grid=grid,labels=labels,stations=stations,coverage_mode=mode))
        except Exception as exc:
            self._status("error", str(exc))

    def _station_selected(self):
        identifier = self.station_choice.currentData()
        station = next((s for s in self.stations if s["id"] == identifier), None)
        if station:
            self.station_radius.setValue(station["radius_m"])

    def _apply_radius(self):
        try:
            self._edit(set_station_radius(self.stations, self.station_choice.currentData(), self.station_radius.value()))
        except Exception as exc:
            self._status("error", str(exc))

    def _remove_selected(self):
        try:
            self._edit(remove_station(self.stations, self.station_choice.currentData()))
        except Exception as exc:
            self._status("error", str(exc))

    def _remove_all(self):
        if self.stations and self.grouping is not None and self.worker is None:
            self._edit([])

    def _refresh_stations(self):
        entries=[]
        for s in self.stations:
            source = self._tr("수동·고정", "manual / fixed") if s["source"] == "manual" else self._tr("자동", "auto")
            entries.append((f"{s['name']} · {s['radius_m']:g} m · {source}",s['id']))
        replace_choices(self.station_choice,entries)
        self._station_selected()

    def _refresh_results(self):
        self._refresh_stations()
        groups = self.grouping["groups"] if self.grouping else []
        current = not self.grouping or self.grouping.get('metadata', {}).get('method_version') == 'last-year-sse-merge-20261030'
        self.group_table.setHorizontalHeaderItem(3, QTableWidgetItem(
            self._tr('마지막 해 평균 (cm/년)', 'Last-year mean (cm/year)') if current
            else self._tr('이전 기준 평균 (cm/년)', 'Previous-method mean (cm/year)')))
        entries=[]
        self.group_table.setRowCount(len(groups))
        cover = {(g["sector"], g["group"]): g for g in self.plan["groups"]} if self.plan else {}
        for row, g in enumerate(groups):
            key = g["sector"], g["group"]
            name = self.names.get(g["sector"], f"S{g['sector']}")
            entries.append((f"{name} / G{g['group']} · {g['cells']}",key))
            count = cover.get(key)
            cells = f"{count['covered_count']} / {count['target_count']}" if count else "—"
            plate_count = count["plate_count"] if count else sum((s["sector"], s["group"]) == key for s in self.stations)
            annual = g.get('mean_annual_los_m_per_year')
            annual_text = f"{annual*100:.3f}" if annual is not None else "—"
            for col, value in enumerate((name, g["group"], g["cells"], annual_text, cells, plate_count)):
                self.group_table.setItem(row, col, QTableWidgetItem(str(value)))
        replace_choices(self.group_choice,entries)
        self.group_table.resizeColumnsToContents()
        self.draw()
        self._plot_group()

    def draw(self):
        if self.grid is None:
            return
        choice = self.layer_choice.currentData()
        labels = self.grid.sector_ids
        if self.grouping and choice != "sectors":
            labels = self.grouping["before_labels" if choice == "before" else "labels"]
        self.map.show_layers(labels=labels, boundary=self.boundary, names=self.names,
                             stations=self.stations, sector_labels=self.grid.sector_ids)
        if self.plan is not None and self.grouping is not None:
            self.map.show_coverage(self.plan['covered'],self.grouping['labels']>0)

    def _plot_group(self):
        # A map selection updates the selected group immediately, but building
        # Matplotlib axes is unnecessary while its tab is not visible. The tab
        # change signal renders the latest selection when it is requested.
        if not hasattr(self, "plot_canvas") or self.views.currentIndex() != 1:
            return
        self.figure.clear()
        ax = self.figure.add_subplot(111)
        from .spatial_ui import _korean_font
        font=_korean_font()
        key = self.group_choice.currentData()
        group = next((g for g in (self.grouping or {}).get("groups", []) if (g["sector"], g["group"]) == key), None)
        if group:
            values = np.asarray(group["mean_timeseries_m"], float)
            dates = group["dates"]
            x = np.arange(len(dates))
            ax.plot(x, values, "o-", markersize=3)
            indices = self.grouping["metadata"]["feature_indices"]
            ax.scatter(x[indices], values[indices], marker="s", facecolors="none", edgecolors="#dc6a21",
                       label=self._tr("MST 누적변위 관측일", "Cumulative dates used for MST"))
            stride = max(1, len(dates) // 9)
            ax.set_xticks(x[::stride], dates[::stride], rotation=30, ha="right")
            ax.legend(fontsize=8,prop=font)
            ax.set_title(f"{self.names.get(group['sector'], 'S'+str(group['sector']))} / G{group['group']}",fontproperties=font)
        ax.set_ylabel(self._tr("변위 (m)", "Displacement (m)"),fontproperties=font)
        ax.set_xlabel(self._tr("실제 관측일 · 결측은 빈 구간", "Observed dates · missing values remain gaps"),fontproperties=font)
        ax.grid(alpha=.25)
        self.plot_canvas.draw_idle()

    def _table_group_clicked(self, row, col):
        self.group_choice.setCurrentIndex(row)
        self.views.setCurrentIndex(1)

    def _emit_result(self):
        self.result_ready.emit({"grid": self.grid, "grouping": self.grouping, "plan": self.plan,
            "stations": [dict(s) for s in self.stations], "boundary": self.boundary, "names": dict(self.names)})

    def export_state(self):
        return {"schema": "SatelliteStudioV4.SkaterPanel.1", "grid": self.grid,
            "map_display": {"provider": self.map.provider, "basemap": self.osm.isChecked(), "grid": self.grid_lines.isChecked()},
            "initial_labels": self.initial_labels, "grouping": self.grouping, "plan": self.plan,
            "stations": [dict(s) for s in self.stations], "boundary": self.boundary, "names": dict(self.names),
            "settings": {"selected_dates": self._indices() if self.features.selectedItems() else [],
                "k": self.k.value(), "overrides": self._overrides(), "reuse": self.reuse.isChecked(),
                "merge": self.merge.isChecked(), "threshold_m": self.threshold.value()/100.0,
                "annual_start_year": self.start_year.value(), "annual_end_year": self.end_year.value(),
                "method_version": "last-year-sse-merge-20261030",
                "radius_m": self.radius.value(), "distance_crs": self.distance_crs.text(),
                "coverage_mode": self.mode.currentData(), "time_limit_s": self.time_limit.value(),
                "scope": self.scope.currentData(), "selected_sector": self.sector_choice.currentData(),
                "layer": self.layer_choice.currentData(), "tools_visible": not self.controls.isHidden()}}

    def restore_state(self, state):
        grid = state.get("grid")
        if grid is None:
            return
        if isinstance(grid, dict):
            grid = PlateGrid(**grid)
        if not isinstance(grid, PlateGrid):
            raise PlateInputError("Saved SKATER state has no valid source grid.")
        display=state.get('map_display',{})
        self.map.restore_provider(display.get('provider'))
        self.osm.setChecked(display.get('basemap',True));self.grid_lines.setChecked(display.get('grid',True))
        self._set_grid_object(grid, state.get("initial_labels"), refresh=False)
        boundary = state.get("boundary")
        boundary = np.asarray(boundary, dtype=bool) if boundary is not None else np.zeros(grid.shape, bool)
        if boundary.shape != grid.shape:
            raise PlateInputError("Boundary must match the source grid shape.")
        self.boundary = boundary.copy()
        self.names = {int(key): str(value) for key, value in state.get("names", {}).items()}
        self._sector_controls()
        grouping = state.get("grouping")
        if grouping is not None:
            _validate_labels(grid, grouping["labels"])
            _validate_labels(grid, grouping["before_labels"])
        self.grouping = grouping
        self.stations = normalize_stations(grid, grouping["labels"], state.get("stations", [])) if grouping else []
        self.plan = state.get("plan")
        settings = state.get("settings", {})
        self.features.clearSelection()
        for index in settings.get("selected_dates", range(len(grid.dates))):
            if 0 <= int(index) < self.features.count():
                self.features.item(int(index)).setSelected(True)
        self.k.setValue(settings.get("k", 3))
        for key, value in settings.get("overrides", {}).items():
            if int(key) in self._override_spins:
                self._override_spins[int(key)].setValue(value)
        self.reuse.setChecked(settings.get("reuse", False) and self.initial_labels is not None)
        modern = settings.get('method_version') in ('last-year-sse-merge-20261030', 'annual-los-2.5cm-20261029')
        self.start_year.setValue(settings.get('annual_start_year',2019))
        self.end_year.setValue(settings.get('annual_end_year',2025))
        if modern:
            self.features.clearSelection()
            for index in settings.get('selected_dates',[]):
                if 0 <= int(index) < self.features.count(): self.features.item(int(index)).setSelected(True)
        self.merge.setChecked(settings.get("merge", True) if modern else True)
        self.threshold.setValue(100*settings.get("threshold_m", .025) if modern else 2.5)
        self.radius.setValue(settings.get("radius_m", 120))
        if not modern: self._select_year_ends(quiet=True)
        self.distance_crs.setText(settings.get("distance_crs", grid.distance_crs or ""))
        self.time_limit.setValue(settings.get("time_limit_s", 5))
        for combo, key in ((self.mode, "coverage_mode"), (self.scope, "scope"),
                           (self.sector_choice, "selected_sector"), (self.layer_choice, "layer")):
            combo.blockSignals(True)
            index = combo.findData(settings.get(key))
            if index >= 0:
                combo.setCurrentIndex(index)
            combo.blockSignals(False)
        self.controls.setVisible(settings.get("tools_visible", True))
        self._set_toggle_text()
        self.map.set_plate_grid(grid, reset=True)
        self._refresh_results()
        self._busy(False)
        self._status("plan" if self.plan else "groups" if self.grouping else "empty")
        if grouping is not None and grouping.get('metadata',{}).get('method_version') != 'last-year-sse-merge-20261030':
            self._status("groups", self._tr("이전 방식의 저장 결과입니다. 마지막 해 SSE·병합 기준을 적용하려면 군집을 다시 계산하세요.",
                "Saved results use the previous method. Recalculate groups to apply the annual displacement method."))

    def open_grid(self):
        path, _ = QFileDialog.getOpenFileName(self, self._tr("현재 격자 열기", "Open current grid"), "", "Plate grid (*.npz)")
        if path:
            try:
                grid, labels = load_grid(path)
                self.set_grid(grid.values, grid.valid_mask, grid.transform, grid.crs, grid.dates, grid.unit, grid.sector_ids, labels, grid.source)
                self.distance_crs.setText(grid.distance_crs or "")
            except Exception as exc:
                self._status("error", str(exc))

    def save_result(self):
        path, _ = QFileDialog.getSaveFileName(self, self._tr("군집·실측값 데이터 보고서 저장", "Save grouping / plate report"), "skater-plates.json", "JSON (*.json)")
        if not path:
            return
        try:
            self.export_report(path)
            self._status("saved", path)
        except Exception as exc:
            self._status("error", str(exc))

    def export_report(self, path):
        if self.grid is None or self.grouping is None:
            raise PlateInputError("Calculate groups before exporting a report.")
        def clean(value):
            if isinstance(value, np.ndarray):
                return clean(value.tolist())
            if isinstance(value, np.generic):
                return clean(value.item())
            if isinstance(value, dict):
                return {str(k): clean(v) for k, v in value.items()}
            if isinstance(value, (tuple, list)):
                return [clean(v) for v in value]
            if isinstance(value, float) and not np.isfinite(value):
                return None
            return value
        path = Path(path)
        payload = {"source": self.grid.source, "source_fingerprint": self.grid.fingerprint(),
            "unit": self.grid.unit, "crs": self.grid.crs, "distance_crs": self.grid.distance_crs,
            "transform": self.grid.transform, "names": self.names, "grouping": self.grouping,
            "plan": self.plan, "stations": self.stations, "settings": self.export_state()["settings"]}
        path.write_text(json.dumps(clean(payload), ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
        columns = ["id", "name", "source", "sector", "group", "grid_index", "radius_m", "easting_m", "northing_m"]
        with path.with_suffix(".stations.csv").open("w", newline="", encoding="utf-8-sig") as stream:
            writer = csv.DictWriter(stream, fieldnames=columns, extrasaction="ignore")
            writer.writeheader()
            writer.writerows(self.stations)
        with path.with_suffix(".groups.csv").open("w", newline="", encoding="utf-8-sig") as stream:
            writer = csv.writer(stream)
            writer.writerow(["sector", "group", "date", "mean_displacement_m", "valid_cells", "selected_for_initial_skater"])
            selected = set(self.grouping["metadata"]["feature_indices"])
            for group in self.grouping["groups"]:
                for index, date in enumerate(group["dates"]):
                    value = group["mean_timeseries_m"][index]
                    writer.writerow([group["sector"], group["group"], date, value if np.isfinite(value) else "",
                                     int(group["observation_counts"][index]), index in selected])
        with path.with_suffix(".annual-groups.csv").open("w",newline="",encoding="utf-8-sig") as stream:
            writer=csv.writer(stream)
            writer.writerow(["sector","group","year","annual_los_m","mean_annual_los_m_per_year","cells"])
            for group in self.grouping['groups']:
                for year,value in zip(group.get('annual_years',[]),group.get('annual_los_m') or []):
                    writer.writerow([group['sector'],group['group'],year,value,group['mean_annual_los_m_per_year'],group['cells']])


PlatesPanel = SkaterPanel
