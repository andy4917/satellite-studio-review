"""Collapsible native-cell region palette; no historical boundaries are loaded."""
from __future__ import annotations
from satellite_studio_v4.app.agent_files import open_data_file, save_data_file
from satellite_studio_v4.core.form_scroll import FormScrollArea
import numpy as np
import json
from copy import deepcopy
from pathlib import Path
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QFormLayout, 
    QLabel, QPushButton, QComboBox, QSpinBox, QCheckBox, QSlider, QListWidget,
    QListWidgetItem, QLineEdit, QSizePolicy, QFileDialog, QDoubleSpinBox)
from .region_model import RegionModel
from .spatial_canvas import SpatialCanvas


TEXT = {
    'ko': {
        'title':'구역 팔레트', 'show':'도구 열기', 'hide':'도구 접기', 'mode':'지도 동작',
        'pan':'지도 이동', 'inspect':'구역 선택', 'paint':'초록 경계 칠하기', 'erase':'경계 지우기',
        'brush':'브러시 (격자 수)', 'undo':'되돌리기', 'redo':'다시 실행', 'clear':'경계 모두 지우기',
        'repair':'대각선 경계 연결', 'repaired':'대각선 틈 {count}격자를 연결했습니다. 되돌리기로 취소할 수 있습니다.',
        'corner_hint':'모서리로만 이어진 대각선 틈 때문에 구역이 닫히지 않았습니다. 도구의 ‘대각선 경계 연결’로 기존 선을 연결할 수 있습니다.',
        'open_hint':'닫힌 구역이 없습니다. 경계를 시작점까지 이어 내부를 둘러싸세요. 경계 안에 유효한 변위 격자가 있어야 합니다.',
        'empty_hint':'초록 경계 칠하기를 선택하고 경계를 닫아 그리세요. 마우스를 놓으면 내부 구역과 번호가 자동 표시됩니다.',
        'osm':'배경지도 표시', 'grid':'원본 격자선', 'opacity':'변위 불투명도', 'fit':'전체 범위',
        'rules':'원본 격자에 경계를 칠하세요. 완전히 둘러싸인 내부의 유효 셀만 구역이 됩니다. 지도 외곽·결측·대각선 틈은 경계로 대신하지 않습니다.',
        'name':'선택 구역 이름', 'rename':'이름 변경', 'apply':'이 구역 적용',
        'empty':'결과보기에서 현재 InSAR 격자를 가져오세요. 과거 구역은 자동으로 불러오지 않습니다.',
        'summary':'{regions}개 닫힌 구역 · 내부 {cells:,}격자 · 경계 {boundary:,}격자',
        'source':'{w} × {h} 원본 격자 · {dates}시점 · {valid:,}유효셀 · 마지막 관측값 표시 ({unit})',
        'item':'{id} · {name}  ({count:,}격자)', 'change':'구역 변경: ',
        'new':'새 구역', 'split':'분할', 'merge':'병합', 'changed':'범위 변경', 'removed':'구역 제거',
        'name_error':'구역 이름은 1–80자로 입력하세요.', 'no_closed_regions':'완전히 닫힌 유효 구역이 없습니다.',
        'different_grid':'저장된 구역의 원본 격자가 현재 자료와 다릅니다.', 'invalid_state':'구역 저장 자료가 원본 격자 또는 닫힌 경계와 일치하지 않습니다.',
        'applied':'닫힌 구역을 적용했습니다. 원본 변위값은 변경하지 않았습니다.',
        'legend':'초록: 칠한 경계 · 색면/번호: 닫힌 내부 · Shift + 왼쪽 드래그: 지도 이동',
    },
    'en': {
        'title':'Region palette', 'show':'Show tools', 'hide':'Hide tools', 'mode':'Map interaction',
        'pan':'Pan map', 'inspect':'Select region', 'paint':'Paint green boundary', 'erase':'Erase boundary',
        'brush':'Brush width (cells)', 'undo':'Undo', 'redo':'Redo', 'clear':'Clear all boundaries',
        'repair':'Connect diagonal boundary', 'repaired':'Connected {count} diagonal gap cells. Use Undo to revert.',
        'corner_hint':'Corner-only diagonal contacts leave this boundary open. Use “Connect diagonal boundary” in the tools to repair the existing line.',
        'open_hint':'No closed region. Join the boundary back to its start to enclose an interior containing valid displacement cells.',
        'empty_hint':'Choose Paint green boundary and draw a closed loop. Interior regions and IDs appear when you release the mouse.',
        'osm':'Show basemap', 'grid':'Native grid lines', 'opacity':'Displacement opacity', 'fit':'Fit extent',
        'rules':'Paint native cells. Only valid cells inside a complete green enclosure enter a region. Raster edges, missing data and diagonal gaps cannot substitute for a painted boundary.',
        'name':'Selected region name', 'rename':'Rename', 'apply':'Apply these regions',
        'empty':'Send a current InSAR grid from Results. Historical regions are never loaded automatically.',
        'summary':'{regions} closed regions · {cells:,} interior cells · {boundary:,} boundary cells',
        'source':'{w} × {h} native cells · {dates} dates · {valid:,} valid cells · last observation shown ({unit})',
        'item':'{id} · {name}  ({count:,} cells)', 'change':'Region changes: ',
        'new':'new', 'split':'split', 'merge':'merge', 'changed':'extent changed', 'removed':'removed',
        'name_error':'Use a region name of 1–80 characters.', 'no_closed_regions':'There are no fully enclosed valid regions.',
        'different_grid':'The saved regions belong to a different source grid.', 'invalid_state':'The saved regions do not match the native grid or closed boundaries.',
        'applied':'Closed regions applied. Source displacement values remain unchanged.',
        'legend':'Green: painted boundary · fills/IDs: enclosed interiors · Shift + left drag: pan',
    }
}


class RegionPalette(QWidget):
    applied = Signal(object)
    changed = Signal(object)
    edit_save_requested = Signal()
    results_apply_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('v4RegionPalette'); self.language = 'ko'; self.model = None; self.grid = None
        self._selected = None
        self._boundary_diagnostics = None
        self.settlement_state = {}
        root = QVBoxLayout(self); root.setContentsMargins(6, 6, 6, 6); root.setSpacing(5)
        self.title = QLabel()
        self.toggle = QPushButton()
        self.toggle.setCheckable(True)
        root.addWidget(self.toggle,0,Qt.AlignRight)
        self.source_status = QLabel(); self.source_status.setWordWrap(True)
        from .panel_splitter import PanelSplitter
        viewer = QWidget(); vl = QVBoxLayout(viewer); vl.setContentsMargins(0, 0, 0, 0); vl.setSpacing(3)
        self.canvas = SpatialCanvas(); self.canvas.setMinimumSize(240, 240); vl.addWidget(self.canvas, 1)
        self.legend = QLabel(); self.legend.setWordWrap(True)
        self.attribution = QLabel(self.canvas.attribution()); self.attribution.setWordWrap(True); self.attribution.setOpenExternalLinks(True); vl.addWidget(self.attribution)
        self.map_status = QLabel(); self.map_status.setWordWrap(True)
        self.drawer = FormScrollArea(); self.drawer.setWidgetResizable(True)
        self.drawer.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.splitter = PanelSplitter(viewer, self.drawer, 290)
        root.addWidget(self.splitter, 1)
        controls = QWidget(); self.drawer.setWidget(controls); form = QFormLayout(controls)
        form.setContentsMargins(8, 8, 8, 8); form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        self.tools_form=form
        form.addRow(self.title)
        form.addRow(self.source_status)
        self.mode_label = QLabel(); self.mode = QComboBox()
        for key in ('pan', 'inspect', 'paint', 'erase'): self.mode.addItem('', key)
        form.addRow(self.mode_label, self.mode)
        self.brush_label = QLabel(); self.brush = QSpinBox(); self.brush.setRange(1, 31); self.brush.setValue(1); form.addRow(self.brush_label, self.brush)
        history = QHBoxLayout(); self.undo_button = QPushButton(); self.redo_button = QPushButton()
        history.addWidget(self.undo_button); history.addWidget(self.redo_button); form.addRow(history)
        self.clear_button = QPushButton(); form.addRow(self.clear_button)
        self.repair_button = QPushButton(); form.addRow(self.repair_button)
        self.osm = QCheckBox(); self.osm.setChecked(True); form.addRow(self.osm)
        from .map_controls import ProviderControls
        self.provider_controls = ProviderControls(self.canvas); form.addRow(self.provider_controls)
        self.insar_toggle = QCheckBox(); self.insar_toggle.setChecked(True); form.addRow(self.insar_toggle)
        self.grid_toggle = QCheckBox(); self.grid_toggle.setChecked(True); form.addRow(self.grid_toggle)
        self.regions_toggle=QCheckBox();self.regions_toggle.setChecked(True);form.addRow(self.regions_toggle)
        self.names_toggle=QCheckBox();self.names_toggle.setChecked(True);form.addRow(self.names_toggle)
        self.measured_toggle = QCheckBox(); self.measured_toggle.setChecked(True); form.addRow(self.measured_toggle)
        self.radius_toggle = QCheckBox(); self.radius_toggle.setChecked(True); form.addRow(self.radius_toggle)
        self.measured_choice = QComboBox(); form.addRow(self.measured_choice)
        self.measured_radius = QDoubleSpinBox(); self.measured_radius.setRange(0, 100000); self.measured_radius.setDecimals(1)
        self.measured_radius.setValue(30); self.measured_radius.setSuffix(' m'); form.addRow(self.measured_radius)
        self.radius_apply = QPushButton(); form.addRow(self.radius_apply)
        self.regions_toggle.toggled.connect(lambda:self._refresh());self.names_toggle.toggled.connect(lambda:self._refresh())
        self.opacity_label = QLabel(); self.opacity = QSlider(Qt.Orientation.Horizontal); self.opacity.setRange(0, 100); self.opacity.setValue(62); form.addRow(self.opacity_label, self.opacity)
        self.fit_button = QPushButton(); form.addRow(self.fit_button)
        self.rules = QLabel(); self.rules.setWordWrap(True); form.addRow(self.rules)
        self.summary = QLabel(); self.summary.setWordWrap(True); form.addRow(self.summary)
        self.regions = QListWidget(); self.regions.setMinimumHeight(130); self.regions.setMaximumHeight(240); form.addRow(self.regions)
        self.name_label = QLabel(); self.name_edit = QLineEdit(); self.name_edit.setMaxLength(80)
        self.name_edit.setMinimumWidth(0); self.name_edit.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed); form.addRow(self.name_label, self.name_edit)
        self.rename_button = QPushButton(); form.addRow(self.rename_button)
        self.change_note = QLabel(); self.change_note.setWordWrap(True); form.addRow(self.change_note)
        files=QHBoxLayout();self.save_boundary=QPushButton();self.open_boundary=QPushButton()
        files.addWidget(self.save_boundary);files.addWidget(self.open_boundary);form.addRow(files)
        self.save_boundary.clicked.connect(self.edit_save_requested.emit);self.open_boundary.clicked.connect(self.open_boundary_file)
        self.detection_note = QLabel(); self.detection_note.setWordWrap(True); form.addRow(self.detection_note)
        actions=QHBoxLayout()
        self.apply_button = QPushButton(); self.apply_button.setObjectName('primaryAction');actions.addWidget(self.apply_button)
        self.analysis_save_button=QPushButton();actions.addWidget(self.analysis_save_button);form.addRow(actions)
        self.results_apply_button = QPushButton(); actions.addWidget(self.results_apply_button)
        self.status = QLabel(); self.status.setWordWrap(True); form.addRow(self.status)
        form.addRow(self.legend)
        form.addRow(self.map_status)
        self.toggle.toggled.connect(self._toggle_tools)
        self.mode.currentIndexChanged.connect(lambda: self.canvas.set_mode(self.mode.currentData()))
        self.brush.valueChanged.connect(self.canvas.set_brush_size)
        self.canvas.painted.connect(self._paint); self.canvas.cell_clicked.connect(self._cell_clicked)
        self.canvas.attribution_changed.connect(self.attribution.setText); self.canvas.map_status.connect(self._map_status)
        self.canvas.provider_changed.connect(self._display_changed)
        self.undo_button.clicked.connect(lambda: self._history('undo')); self.redo_button.clicked.connect(lambda: self._history('redo'))
        self.clear_button.clicked.connect(self.clear_boundary)
        self.repair_button.clicked.connect(self.repair_boundary)
        self.osm.toggled.connect(self.canvas.set_basemap); self.grid_toggle.toggled.connect(self.canvas.set_grid)
        self.insar_toggle.toggled.connect(self.canvas.set_insar_visible)
        for widget in (self.osm, self.grid_toggle, self.insar_toggle, self.measured_toggle, self.radius_toggle):
            widget.toggled.connect(self._display_changed)
        self.radius_apply.clicked.connect(self._apply_measured_radius)
        self.measured_choice.currentIndexChanged.connect(self._measured_selected)
        self.results_apply_button.clicked.connect(self.results_apply_requested.emit)
        self.opacity.valueChanged.connect(self.canvas.set_opacity); self.fit_button.clicked.connect(self.canvas.fit)
        self.regions.currentItemChanged.connect(self._list_selected)
        self.rename_button.clicked.connect(self.rename_selected); self.name_edit.returnPressed.connect(self.rename_selected)
        self.apply_button.clicked.connect(self.apply_regions)
        self.undo_shortcut = QShortcut(QKeySequence.StandardKey.Undo, self); self.undo_shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self.redo_shortcut = QShortcut(QKeySequence.StandardKey.Redo, self); self.redo_shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self.undo_shortcut.activated.connect(lambda: self._history('undo')); self.redo_shortcut.activated.connect(lambda: self._history('redo'))
        self.set_language('ko')

    def tr_text(self, key): return TEXT[self.language][key]

    def set_language(self, code):
        self.language = 'en' if code == 'en' else 'ko'; self.canvas.set_language(self.language)
        self.analysis_save_button.setText('분석결과 저장' if self.language=='ko' else 'Save analysis result')
        self.results_apply_button.setText('분석결과 적용' if self.language=='ko' else 'Apply to analysis results')
        for widget,ko,en in ((self.regions_toggle,'자동 구역 표시','Show detected regions'),(self.names_toggle,'번호·이름 표시','Show IDs / names'),
            (self.insar_toggle,'InSAR 데이터 표시','Show InSAR data'),
            (self.measured_toggle,'실측값 데이터 표시','Show measured plates'),
            (self.radius_toggle,'실측값 데이터 반경 표시','Show measured plate radii'),
            (self.radius_apply,'반경 적용 (표시 범위)','Apply display radius'),
            (self.save_boundary,'편집 저장','Save edit'),(self.open_boundary,'편집 불러오기','Load edit')):
            widget.setText(ko if self.language=='ko' else en)
        for widget, key in ((self.title, 'title'), (self.mode_label, 'mode'), (self.brush_label, 'brush'),
                (self.undo_button, 'undo'), (self.redo_button, 'redo'), (self.clear_button, 'clear'),
                (self.repair_button, 'repair'),
                (self.osm, 'osm'), (self.grid_toggle, 'grid'), (self.opacity_label, 'opacity'),
                (self.fit_button, 'fit'), (self.rules, 'rules'), (self.name_label, 'name'),
                (self.rename_button, 'rename'), (self.apply_button, 'apply'), (self.legend, 'legend')):
            widget.setText(self.tr_text(key))
        for index in range(self.mode.count()): self.mode.setItemText(index, self.tr_text(self.mode.itemData(index)))
        self._toggle_tools(self.toggle.isChecked()); self._refresh(redraw=False)
        self.status.clear(); self.map_status.clear()

    def _toggle_tools(self, visible):
        self.drawer.setVisible(visible); self.toggle.setText(self.tr_text('hide' if visible else 'show'))

    def _map_status(self, text):
        if self.language == 'ko': self.map_status.setText(text); return
        if '실패' in text: self.map_status.setText('Basemap request failed; existing map and source data are retained.')
        elif '꺼짐' in text: self.map_status.setText('Basemap off')
        elif '불러오는' in text: self.map_status.setText('Loading basemap…')
        elif '좌표' in text: self.map_status.setText('The raster coordinate system could not be used for a basemap.')
        else: self.map_status.setText(self.canvas.provider.upper()+' · orange outline: native raster extent · background date may differ from SAR observations')

    def set_grid(self, grid):
        self.model = RegionModel(grid); self.grid = grid; self._selected = None
        self._boundary_diagnostics = None
        self.canvas.set_plate_grid(grid); self.status.clear(); self._refresh()

    def _refresh(self, redraw=True):
        model = self.model
        available = model is not None
        if available:
            previous = self._boundary_diagnostics
            if previous is None or not np.array_equal(previous[0], model.boundary):
                self._boundary_diagnostics = (model.boundary.copy(), model.diagonal_gap_cells())
            gaps = self._boundary_diagnostics[1]
        else: gaps = []
        self.repair_button.setVisible(bool(gaps)); self.repair_button.setEnabled(bool(gaps))
        hint = 'corner_hint' if gaps else 'open_hint' if available and np.any(model.boundary) and not model.names else 'empty_hint' if available and not np.any(model.boundary) else None
        self.detection_note.setText(self.tr_text(hint) if hint else '')
        self.detection_note.setVisible(hint is not None)
        for widget in (self.mode, self.brush, self.clear_button, self.name_edit): widget.setEnabled(available)
        self.undo_button.setEnabled(bool(available and model.undo_stack)); self.redo_button.setEnabled(bool(available and model.redo_stack))
        self.apply_button.setEnabled(bool(available and model.names)); self.rename_button.setEnabled(bool(available and self._selected in model.names))
        result_ready = bool(available and (model.names or self.settlement_state.get('data', {}).get('plates')))
        self.analysis_save_button.setEnabled(result_ready); self.results_apply_button.setEnabled(result_ready)
        self.regions.blockSignals(True); self.regions.clear()
        if model is None:
            self.source_status.setText(self.tr_text('empty')); self.summary.clear(); self.change_note.clear()
        else:
            grid = model.grid
            self.source_status.setText(self.tr_text('source').format(w=grid.shape[1], h=grid.shape[0], dates=len(grid.dates), valid=int(model.valid.sum()), unit=grid.unit))
            self.summary.setText(self.tr_text('summary').format(regions=len(model.names), cells=int(np.count_nonzero(model.sectors)), boundary=int(model.boundary.sum())))
            for index, name in sorted(model.names.items()):
                item = QListWidgetItem(self.tr_text('item').format(id=index, name=name, count=int(np.count_nonzero(model.sectors == index))))
                item.setData(Qt.ItemDataRole.UserRole, index); self.regions.addItem(item)
                if index == self._selected: self.regions.setCurrentItem(item)
            if self._selected not in model.names: self._selected = None; self.name_edit.clear()
            else: self.name_edit.setText(model.names[self._selected])
            changes = [f"{self.tr_text(change['kind'])} {change['id']}" + (f" ← {','.join(map(str, change['previous']))}" if change['previous'] else '') for change in model.changes]
            self.change_note.setText(self.tr_text('change') + '; '.join(changes) if changes else '')
            if redraw: self.canvas.show_layers(model.sectors if self.regions_toggle.isChecked() else None,
                model.boundary,model.names if self.names_toggle.isChecked() else {},sector_labels=model.sectors)
        self.regions.blockSignals(False)

    def _mutated(self):
        self.status.clear(); self._refresh(); self.changed.emit(self.export_state())

    def _paint(self, cells, erase, size):
        if self.model and self.model.paint_cells(cells, erase, size): self._mutated()

    def _history(self, operation):
        if self.model and getattr(self.model, operation)(): self._mutated()

    def clear_boundary(self):
        if self.model and np.any(self.model.boundary):
            self.model.paint_cells(np.argwhere(self.model.boundary), erase=True); self._mutated()

    def repair_boundary(self):
        if self.model is None: return
        count = self.model.repair_diagonal_gaps()
        if count:
            self._mutated()
            self.status.setText(self.tr_text('repaired').format(count=count))

    def _cell_clicked(self, row, col):
        if self.model is None: return
        index = int(self.model.sectors[row, col])
        if index:
            for n in range(self.regions.count()):
                item = self.regions.item(n)
                if item.data(Qt.ItemDataRole.UserRole) == index: self.regions.setCurrentItem(item); break

    def _list_selected(self, current, previous=None):
        if current is None or self.model is None: return
        self._selected = current.data(Qt.ItemDataRole.UserRole)
        self.name_edit.setText(self.model.names[self._selected]); self.rename_button.setEnabled(True)
        cells = np.argwhere(self.model.sectors == self._selected)
        if len(cells):
            centre = cells.mean(axis=0); row, col = cells[np.argmin(np.sum((cells-centre)**2, axis=1))]
            self.canvas.mark(int(row), int(col))

    def rename_selected(self):
        if self.model is None or self._selected is None: return
        try:
            if self.model.rename(self._selected, self.name_edit.text()): self._mutated()
        except ValueError: self.status.setText(self.tr_text('name_error'))

    def apply_regions(self):
        if self.model is None: return
        try: payload = self.model.apply_payload()
        except ValueError: self.status.setText(self.tr_text('no_closed_regions')); return
        self.applied.emit(payload); self.status.setText(self.tr_text('applied'))

    def set_settlement_state(self, state):
        self.settlement_state = deepcopy(state or {})
        visible = self.settlement_state.get('visible', {})
        for widget, value in ((self.measured_toggle, visible.get('plates', True)),
                              (self.radius_toggle, visible.get('radii', True))):
            widget.blockSignals(True); widget.setChecked(bool(value)); widget.blockSignals(False)
        self.measured_choice.blockSignals(True); self.measured_choice.clear()
        self.measured_choice.addItem('전체 실측값 데이터' if self.language=='ko' else 'All plates', None)
        for plate in self.settlement_state.get('data', {}).get('plates', []):
            self.measured_choice.addItem(f"{plate['id']} · {plate.get('name', '')}", plate['id'])
        self.measured_choice.blockSignals(False)
        self.canvas.show_measured_plates(self.settlement_state); self._refresh()

    def _measured_selected(self):
        plate_id = self.measured_choice.currentData()
        if plate_id is not None: self.measured_radius.setValue(self.settlement_state.get('radii', {}).get(plate_id, 30.0))

    def _apply_measured_radius(self):
        selected = self.measured_choice.currentData(); radii = self.settlement_state.setdefault('radii', {})
        for plate in self.settlement_state.get('data', {}).get('plates', []):
            if selected is None or plate['id'] == selected: radii[plate['id']] = self.measured_radius.value()
        self._display_changed()

    def _display_changed(self, *_):
        self.settlement_state['visible'] = dict(plates=self.measured_toggle.isChecked(), radii=self.radius_toggle.isChecked())
        self.canvas.show_measured_plates(self.settlement_state)
        self.changed.emit(self.export_state())

    def export_state(self):
        state = self.model.export_state() if self.model else {}
        state['settlement_state'] = deepcopy(self.settlement_state)
        state['display'] = dict(osm=self.osm.isChecked(), provider=self.canvas.provider, insar=self.insar_toggle.isChecked(), grid=self.grid_toggle.isChecked(),
                                regions=self.regions_toggle.isChecked(), names=self.names_toggle.isChecked(), opacity=self.opacity.value())
        return state

    def save_boundary_file(self):
        if self.model is None:return
        path,_=save_data_file(self,'Save boundary edit','','JSON (*.json)')
        if path:
            try:Path(path).write_text(json.dumps({k:v for k,v in self.export_state().items() if k!='settlement_state'},ensure_ascii=False),encoding='utf-8')
            except Exception as exc:self.status.setText(str(exc))

    def open_boundary_file(self):
        if self.model is None:return
        path,_=open_data_file(self,'Load boundary edit','','JSON (*.json)')
        if path:
            try:
                state=json.loads(Path(path).read_text(encoding='utf-8'))
                self.restore_state(dict(state,settlement_state=self.settlement_state))
                self.changed.emit(self.export_state())
            except Exception as exc:self.status.setText(str(exc))

    def restore_state(self, state):
        if self.model is None: raise ValueError(self.tr_text('different_grid'))
        try: self.model.restore_state(state)
        except ValueError as exc: raise ValueError(TEXT[self.language].get(str(exc), self.tr_text('invalid_state'))) from exc
        self.set_settlement_state(state.get('settlement_state', {}))
        display = state.get('display', {})
        self.canvas.restore_provider(display.get('provider'))
        for key, widget in (('osm', self.osm), ('insar', self.insar_toggle), ('grid', self.grid_toggle),
                            ('regions', self.regions_toggle), ('names', self.names_toggle)):
            if key in display: widget.setChecked(bool(display[key]))
        if 'opacity' in display: self.opacity.setValue(int(display['opacity']))
        self._selected = None; self.status.clear(); self._refresh()
