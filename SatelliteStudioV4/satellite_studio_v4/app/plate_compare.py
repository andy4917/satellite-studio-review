"""Explicitly aligned settlement-plate / selected InSAR-cell comparison.

No extrapolation, automatic LOS=vertical assumption, or percent error is used.
CSV interpolation flags survive ingestion and are excluded by default.
"""
from __future__ import annotations
from pathlib import Path
import csv
import datetime as dt
import json
import re
import numpy as np


def _day(value):
    if isinstance(value, bytes): value = value.decode('utf-8')
    value = str(value).strip()
    if re.fullmatch(r'\d{8}', value): value = value[:4] + '-' + value[4:6] + '-' + value[6:]
    return np.datetime64(dt.date.fromisoformat(value[:10]), 'D')


def read_plate_csv(path):
    path = Path(path)
    try: content = path.read_text(encoding='utf-8-sig')
    except UnicodeDecodeError: content = path.read_text(encoding='cp949')
    reader = csv.DictReader(content.splitlines())
    required = {'gauge_id', 'date', 'ground_mm'}
    if not reader.fieldnames or not required.issubset(reader.fieldnames):
        raise ValueError('CSV 필수 열: gauge_id, date, ground_mm. 선택 열: is_actual, row, col, lat, lon.')
    records = []
    for number, row in enumerate(reader, 2):
        try:
            identifier = row['gauge_id'].strip()
            value = float(row['ground_mm'])
            date = _day(row['date'])
            if not identifier or not np.isfinite(value): raise ValueError()
            raw_flag = str(row.get('is_actual', '')).strip().lower()
            actual = True if raw_flag in ('1', 'true', 'yes') else False if raw_flag in ('0', 'false', 'no') else None
            record = dict(row, gauge_id=identifier, date=date, ground_mm=value, actual=actual)
            records.append(record)
        except (ValueError, TypeError) as exc:
            raise ValueError(f'CSV {number}행의 ID, 날짜 또는 ground_mm 값을 확인하세요.') from exc
    if not records: raise ValueError('CSV에 관측 데이터가 없습니다.')
    return records


def _insar_mm(values, unit):
    value = str(unit).strip().lower()
    scales = {'m': 1000., 'meter': 1000., 'metre': 1000., 'mm': 1., 'millimeter': 1., 'cm': 10.}
    if value not in scales: raise ValueError(f'누적 변위 단위를 확인하세요: {unit}. 속도(m/yr)는 누적 침하와 직접 비교할 수 없습니다.')
    return np.asarray(values, dtype=float) * scales[value]


def compare_series(insar_dates, insar_values, plate_records, *, unit='m', component='LOS',
                   convert_los=False, incidence_deg=None, insar_positive='up', plate_positive='up',
                   include_interpolated=False, reference_date=None):
    dates = np.asarray([_day(d) for d in insar_dates])
    values = _insar_mm(insar_values, unit)
    if values.ndim != 1 or len(values) != len(dates): raise ValueError('선택 InSAR 격자의 날짜와 변위 배열 길이가 다릅니다.')
    good = np.isfinite(values)
    dates, values = dates[good], values[good]
    order = np.argsort(dates); dates, values = dates[order], values[order]
    if len(dates) < 2 or np.any(np.diff(dates).astype(int) <= 0):
        raise ValueError('유효한 InSAR 관측이 2개 이상 필요하며 중복 날짜가 없어야 합니다.')
    component_key = str(component).upper()
    if 'LOS' in component_key:
        if not convert_los:
            raise ValueError('LOS와 침하판 수직 변위는 직접 비교할 수 없습니다. 입사각과 수평 변위 0 가정을 선택해야 합니다.')
        if incidence_deg is None or not np.isfinite(incidence_deg) or not 0 <= incidence_deg < 85:
            raise ValueError('수직 환산 입사각은 0° 이상 85° 미만이어야 합니다.')
        values = values / np.cos(np.deg2rad(incidence_deg))
    elif component_key not in ('VERTICAL', 'UP', 'U', 'DOWN', '수직'):
        raise ValueError('수직 변위 또는 LOS만 침하판과 비교할 수 있습니다. 동서 성분은 지원하지 않습니다.')
    if insar_positive not in ('up', 'down') or plate_positive not in ('up', 'down'):
        raise ValueError('상향/하향 부호를 명시해야 합니다.')
    # Common comparison axis: settlement positive downward in millimetres.
    values = values * (-1 if insar_positive == 'up' else 1)
    selected = [row for row in plate_records if include_interpolated or row.get('actual') is not False]
    if not selected: raise ValueError('선택 계측기에 비교할 실제 관측이 없습니다. 보간행 포함 옵션은 참고 비교용입니다.')
    selected.sort(key=lambda row: row['date'])
    ground_dates = np.asarray([_day(row['date']) for row in selected])
    ground_values = np.asarray([row['ground_mm'] for row in selected], dtype=float) * (-1 if plate_positive == 'up' else 1)
    if len(ground_dates) > 1 and np.any(np.diff(ground_dates).astype(int) <= 0):
        raise ValueError('침하판에 중복 날짜가 있습니다. 중복 관측을 정리한 CSV를 사용하세요.')
    within = (ground_dates >= dates[0]) & (ground_dates <= dates[-1]) & np.isfinite(ground_values)
    outside_count = int((~within).sum())
    ground_dates, ground_values = ground_dates[within], ground_values[within]
    flags = np.asarray([row.get('actual') for row in selected], dtype=object)[within]
    if not len(ground_dates):
        raise ValueError('선택한 침하판 관측과 InSAR의 공통 관측 기간이 없습니다. 외삽은 하지 않습니다.')
    reference = ground_dates[0] if reference_date is None else _day(reference_date)
    reference_indices = np.flatnonzero(ground_dates == reference)
    if not len(reference_indices): raise ValueError('기준일은 공통 기간 안의 침하판 관측일이어야 합니다.')
    x = dates.astype('int64'); gx = ground_dates.astype('int64')
    interpolated = np.interp(gx, x, values)
    reference_index = int(reference_indices[0])
    ground_relative = ground_values - ground_values[reference_index]
    insar_relative = interpolated - interpolated[reference_index]
    residual = insar_relative - ground_relative
    exact = np.isin(ground_dates, dates)
    metrics = None
    if len(residual) >= 3:
        corr = float(np.corrcoef(insar_relative, ground_relative)[0, 1]) if np.std(insar_relative) > 1e-12 and np.std(ground_relative) > 1e-12 else None
        metrics = dict(n=len(residual), rmse_mm=float(np.sqrt(np.mean(residual**2))),
                       mae_mm=float(np.mean(np.abs(residual))), bias_mm=float(np.mean(residual)), correlation=corr)
    curve_mask = (dates >= ground_dates[0]) & (dates <= ground_dates[-1])
    return dict(dates=ground_dates, insar_mm=insar_relative, ground_mm=ground_relative,
                residual_mm=residual, flags=flags, reference_date=str(reference), metrics=metrics,
                insar_curve_dates=dates[curve_mask], insar_curve_mm=values[curve_mask]-interpolated[reference_index],
                insar_interpolated_count=int((~exact).sum()), excluded_outside_count=outside_count,
                actual_count=sum(flag is True for flag in flags), interpolated_ground_count=sum(flag is False for flag in flags),
                unknown_ground_count=sum(flag is None for flag in flags),
                assumption='수평 변위 0 가정 · LOS / cos(입사각)' if 'LOS' in component_key else '수직 성분 직접 비교')


from PySide6.QtCore import Qt, Signal, QSignalBlocker
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QLabel, QPushButton,
    QComboBox, QCheckBox, QDoubleSpinBox, QFileDialog, QFrame)
from matplotlib.figure import Figure
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg


class PlateComparePanel(QWidget):
    analysis_save_requested = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._language = 'ko'
        self.records = []; self.insar = None; self.comparison = None; self.csv_path = None
        layout = QVBoxLayout(self); layout.setContentsMargins(14, 10, 14, 10)
        top = QHBoxLayout(); title = QLabel('침하판 · InSAR 시계열 비교'); title.setObjectName('sectionTitle'); top.addWidget(title, 1)
        self.load_button = QPushButton('침하판 CSV 열기'); top.addWidget(self.load_button); layout.addLayout(top)
        self.export_button = QPushButton('비교 CSV 저장'); self.export_button.setEnabled(False); top.addWidget(self.export_button)
        self.analysis_save_button = QPushButton('분석결과 저장'); self.analysis_save_button.setEnabled(False)
        self.analysis_save_button.setProperty('localeRawContent', True); top.addWidget(self.analysis_save_button)
        self.source_label = QLabel('결과보기에서 비교할 InSAR 격자를 선택하세요.'); self.source_label.setWordWrap(True); layout.addWidget(self.source_label)
        self.csv_label = QLabel('CSV: gauge_id, date, ground_mm · 선택 열 is_actual (1 실제 / 0 보간)'); self.csv_label.setWordWrap(True); layout.addWidget(self.csv_label)
        settings = QGridLayout(); layout.addLayout(settings)
        self.gauge = QComboBox(); settings.addWidget(QLabel('침하판'), 0, 0); settings.addWidget(self.gauge, 0, 1)
        self.actual_only = QCheckBox('보간 침하판 행 제외'); self.actual_only.setChecked(True); settings.addWidget(self.actual_only, 0, 2, 1, 2)
        self.plate_sign = QComboBox(); self.plate_sign.addItem('상향 + / 침하 -', 'up'); self.plate_sign.addItem('침하 + / 상향 -', 'down')
        settings.addWidget(QLabel('침하판 부호'), 1, 0); settings.addWidget(self.plate_sign, 1, 1)
        self.insar_sign = QComboBox(); self.insar_sign.addItem('위성 방향 / 상향 +', 'up'); self.insar_sign.addItem('위성 반대 / 하향 +', 'down')
        settings.addWidget(QLabel('InSAR 부호'), 1, 2); settings.addWidget(self.insar_sign, 1, 3)
        self.convert_los = QCheckBox('LOS 수직 환산 · 수평 변위 0 가정'); settings.addWidget(self.convert_los, 2, 0, 1, 2)
        self.incidence = QDoubleSpinBox(); self.incidence.setRange(-1, 84.9); self.incidence.setDecimals(2); self.incidence.setSuffix('°'); self.incidence.setSpecialValueText('입력 필요'); self.incidence.setValue(-1)
        self.incidence.setToolTip('선택 격자의 실제 입사각을 확인하여 설정하세요. 입사각을 임의로 추정하지 않습니다.')
        settings.addWidget(QLabel('입사각 (확인 필요)'), 2, 2); settings.addWidget(self.incidence, 2, 3)
        self.reference = QComboBox(); self.reference.addItem('공통 기간 첫 침하판 관측일', None)
        settings.addWidget(QLabel('공통 기준일'), 3, 0); settings.addWidget(self.reference, 3, 1, 1, 3)
        self.status = QLabel('침하판 파일과 선택한 InSAR 격자를 함께 지정하면 비교할 수 있습니다.'); self.status.setWordWrap(True); layout.addWidget(self.status)
        self.metrics_label = QLabel('RMSE · MAE · 편향 · 상관계수'); self.metrics_label.setObjectName('comparisonMetrics'); self.metrics_label.setWordWrap(True); layout.addWidget(self.metrics_label)
        self.figure = Figure(figsize=(8, 4), tight_layout=True); self.chart = FigureCanvasQTAgg(self.figure); layout.addWidget(self.chart, 1)
        self.note = QLabel('비교축: 침하 +, mm · 두 자료를 동일 기준일로 재영점 · InSAR만 관측 기간 안에서 선형 보간 · 외삽 없음')
        self.note.setWordWrap(True); self.note.setObjectName('mutedText'); layout.addWidget(self.note)
        self.load_button.clicked.connect(self.choose_csv)
        self.export_button.clicked.connect(self.choose_export)
        self.analysis_save_button.clicked.connect(self.request_analysis_save)
        for widget in (self.gauge, self.plate_sign, self.insar_sign): widget.currentIndexChanged.connect(self._settings_changed)
        self.actual_only.toggled.connect(self._settings_changed); self.convert_los.toggled.connect(self.update_comparison)
        self.incidence.valueChanged.connect(self.update_comparison); self.reference.currentIndexChanged.connect(self.update_comparison)
        self._draw_empty()

    def set_language(self, code):
        self._language = code
        self.analysis_save_button.setText('Save analysis result' if code == 'en' else '분석결과 저장')

    @staticmethod
    def _snapshot_value(value):
        """Copy editable state using only types supported by SpatialStore."""
        if isinstance(value, (np.datetime64, dt.date, dt.datetime)): return str(value)
        if isinstance(value, np.ndarray):
            if value.dtype.hasobject:
                return PlateComparePanel._snapshot_value(value.tolist())
            return value.copy()
        if isinstance(value, np.generic): return PlateComparePanel._snapshot_value(value.item())
        if isinstance(value, dict): return {str(k): PlateComparePanel._snapshot_value(v) for k, v in value.items()}
        if isinstance(value, (list, tuple)): return [PlateComparePanel._snapshot_value(v) for v in value]
        if isinstance(value, Path): return str(value)
        if value is None or isinstance(value, (str, int, float, bool)): return value
        raise TypeError('Unsupported comparison snapshot value: ' + type(value).__name__)

    def export_state(self):
        """Return a complete comparison that can be reopened without its CSV."""
        self.update_comparison()
        if self.comparison is None:
            raise ValueError('A valid comparison is required before saving an analysis result.' if self._language == 'en'
                             else '유효한 비교 결과가 있어야 분석결과를 저장할 수 있습니다.')
        return self._snapshot_value(dict(comparison=self.comparison, records=self.records, insar=self.insar,
            settings=dict(gauge_id=self.gauge.currentText(), actual_only=self.actual_only.isChecked(),
                plate_positive=self.plate_sign.currentData(), insar_positive=self.insar_sign.currentData(),
                convert_los=self.convert_los.isChecked(), incidence_deg=self.incidence.value(),
                reference_date=self.reference.currentData()), csv_path=self.csv_path))

    def request_analysis_save(self):
        if self.comparison is not None:
            self.analysis_save_requested.emit(self.export_state())

    def restore_state(self, payload):
        """Restore saved input data and controls; source paths are provenance only."""
        state = self._snapshot_value(payload)
        records = state.get('records')
        insar = state.get('insar')
        if not isinstance(records, list) or not records or not isinstance(insar, dict):
            raise ValueError('Saved comparison input data are incomplete.')
        records = [dict(row, date=_day(row['date'])) for row in records]
        insar = dict(insar, values=np.asarray(insar['values'], dtype=float).copy())
        insar['dates'] = [str(_day(date)) for date in insar['dates']]
        controls = (self.gauge, self.actual_only, self.plate_sign, self.insar_sign,
                    self.convert_los, self.incidence, self.reference)
        blockers = [QSignalBlocker(widget) for widget in controls]
        try:
            self.records = records; self.insar = insar
            self.csv_path = Path(state['csv_path']) if state.get('csv_path') else None
            settings = state.get('settings', {})
            self.gauge.clear(); self.gauge.addItems(sorted({row['gauge_id'] for row in records}))
            self.gauge.setCurrentText(settings.get('gauge_id', self.gauge.currentText()))
            self.actual_only.setChecked(settings.get('actual_only', True))
            for widget, key in ((self.plate_sign, 'plate_positive'), (self.insar_sign, 'insar_positive')):
                widget.setCurrentIndex(max(0, widget.findData(settings.get(key, 'up'))))
            self.convert_los.setEnabled('LOS' in str(insar['component']).upper())
            self.convert_los.setChecked(settings.get('convert_los', False))
            self.incidence.setValue(settings.get('incidence_deg', -1))
            self.reference.clear(); self.reference.addItem('공통 기간 첫 침하판 관측일', None)
            reference = settings.get('reference_date')
            if reference:
                self.reference.addItem(str(reference), str(reference)); self.reference.setCurrentIndex(1)
            self._update_source_label(); self._update_csv_label()
        finally:
            for blocker in blockers: blocker.unblock()
        self._settings_changed()
        return self.comparison is not None

    def _update_csv_label(self):
        actual = sum(r['actual'] is True for r in self.records); interpolated = sum(r['actual'] is False for r in self.records)
        name = self.csv_path.name if self.csv_path else ('Saved observations' if self._language == 'en' else '저장된 관측 자료')
        self.csv_label.setText(f'{name}  ·  {len(self.records):,}행 / {self.gauge.count()}개 계측기  ·  실제 {actual:,} / 보간 {interpolated:,} / 구분 없음 {len(self.records)-actual-interpolated:,}')

    def _update_source_label(self):
        metadata = self.insar.get('metadata', {})
        point = ', '.join(f'{key}={metadata[key]}' for key in ('row', 'col', 'lat', 'lon') if key in metadata)
        self.source_label.setText(f'선택 InSAR: {self.insar["component"]} · {self.insar["unit"]} · {len(self.insar["dates"])}시점  |  {point or metadata.get("source", "선택 격자")}\n'
                                  '침하판 위치에 해당하는 격자를 직접 선택하여 비교하세요.')

    def choose_csv(self):
        path, _ = QFileDialog.getOpenFileName(self, '침하판 CSV', '', 'CSV (*.csv)')
        if path: self.load_csv(path)

    def load_csv(self, path):
        try: records = read_plate_csv(path)
        except (OSError, ValueError) as exc:
            self.records = []; self.csv_path = None; self.comparison = None
            self.export_button.setEnabled(False); self.analysis_save_button.setEnabled(False); self.gauge.clear()
            self.csv_label.setText('CSV 읽기 실패 · 파일을 확인하고 다시 여세요.')
            self.status.setText(str(exc)); self.metrics_label.setText('비교 통계 산출 안 함'); self._draw_empty('CSV could not be loaded')
            return False
        self.records = records; self.csv_path = Path(path)
        self.gauge.blockSignals(True); self.gauge.clear(); self.gauge.addItems(sorted({r['gauge_id'] for r in records})); self.gauge.blockSignals(False)
        self._update_csv_label()
        self._settings_changed(); return True

    def set_insar(self, dates, values, unit='m', component='LOS', metadata=None):
        metadata = dict(metadata or {})
        self.insar = dict(dates=list(dates), values=np.asarray(values, dtype=float).copy(), unit=unit, component=component, metadata=metadata)
        self.convert_los.setChecked(False)
        self.convert_los.setEnabled('LOS' in str(component).upper())
        self.incidence.setValue(-1)
        if metadata.get('incidence') is not None:
            try: self.incidence.setValue(float(metadata['incidence']))
            except (ValueError, TypeError): pass
        self._update_source_label()
        self._settings_changed()

    def _selected_records(self):
        return [r for r in self.records if r['gauge_id'] == self.gauge.currentText()]

    def _settings_changed(self, *_):
        current = self.reference.currentData()
        self.reference.blockSignals(True); self.reference.clear(); self.reference.addItem('공통 기간 첫 침하판 관측일', None)
        records = [r for r in self._selected_records() if not self.actual_only.isChecked() or r.get('actual') is not False]
        if self.insar:
            try:
                dates = [_day(d) for d in self.insar['dates']]
                dates = [d for d, v in zip(dates, self.insar['values']) if np.isfinite(v)]
                if dates:
                    for date in sorted({str(r['date']) for r in records if min(dates) <= r['date'] <= max(dates)}):
                        self.reference.addItem(date, date)
            except (ValueError, TypeError): pass
        index = self.reference.findData(current)
        self.reference.setCurrentIndex(max(0, index)); self.reference.blockSignals(False)
        self.update_comparison()

    def _draw_empty(self, message='Select an InSAR cell and load a settlement-plate CSV'):
        self.figure.clear(); axis = self.figure.add_subplot(111); axis.text(.5, .5, message, ha='center', va='center', transform=axis.transAxes)
        axis.set_axis_off(); self.chart.draw_idle()

    def update_comparison(self, *_):
        self.comparison = None
        self.export_button.setEnabled(False)
        self.analysis_save_button.setEnabled(False)
        if not self.insar or not self.records:
            self.metrics_label.setText('비교 대기 · CSV와 InSAR 격자가 필요합니다.'); return
        selected = self._selected_records()
        try:
            result = compare_series(self.insar['dates'], self.insar['values'], selected,
                unit=self.insar['unit'], component=self.insar['component'], convert_los=self.convert_los.isChecked(),
                incidence_deg=self.incidence.value(), insar_positive=self.insar_sign.currentData(),
                plate_positive=self.plate_sign.currentData(), include_interpolated=not self.actual_only.isChecked(),
                reference_date=self.reference.currentData())
        except (ValueError, TypeError) as exc:
            actual = sum(r.get('actual') is True for r in selected)
            self.status.setText(str(exc) + f' · 선택 계측기 실제 관측 {actual}개')
            self.metrics_label.setText('비교 통계 산출 안 함'); self._draw_raw(selected); return
        self.comparison = result
        self.export_button.setEnabled(True)
        self.analysis_save_button.setEnabled(True)
        caveat = '보간 침하판 포함 · 독립 검증 통계로 해석하지 마세요.' if result['interpolated_ground_count'] else '실제 관측 기준' if not result['unknown_ground_count'] else '관측/보간 구분 없는 행 포함'
        self.status.setText(f'기준일 {result["reference_date"]}  ·  {result["assumption"]}\n'
                            f'침하판 실제 {result["actual_count"]} / 보간 {result["interpolated_ground_count"]} / 구분 없음 {result["unknown_ground_count"]}개'
                            f'  ·  InSAR 날짜 보간 {result["insar_interpolated_count"]}개  ·  기간 밖 제외 {result["excluded_outside_count"]}개\n{caveat}')
        m = result['metrics']
        if m:
            corr = f'{m["correlation"]:.3f}' if m['correlation'] is not None else '정의 불가 (변동 없음)'
            self.metrics_label.setText(f'n={m["n"]}  |  RMSE {m["rmse_mm"]:.2f} mm  |  MAE {m["mae_mm"]:.2f} mm  |  편향 {m["bias_mm"]:+.2f} mm  |  r {corr}')
        else: self.metrics_label.setText('유효한 공통 관측 3개 미만 · 비교 통계 산출 안 함')
        self.figure.clear(); axis = self.figure.add_subplot(111)
        axis.plot(result['insar_curve_dates'], result['insar_curve_mm'], color='#239db2', label='InSAR vertical')
        axis.plot(result['dates'], result['insar_mm'], 'o', color='#239db2', markersize=3, label='InSAR at gauge dates')
        actual = np.array([v is not False for v in result['flags']])
        if actual.any(): axis.plot(result['dates'][actual], result['ground_mm'][actual], 'o-', color='#e89638', markersize=4, label='Plate observations')
        if (~actual).any(): axis.plot(result['dates'][~actual], result['ground_mm'][~actual], 'o--', color='#e89638', markerfacecolor='none', markersize=4, label='Plate interpolated')
        axis.set_ylabel('Settlement + downward (mm)'); axis.set_xlabel('Date'); axis.grid(alpha=.2); axis.legend(fontsize=8)
        self.figure.autofmt_xdate(); self.chart.draw_idle()

    def choose_export(self):
        if self.comparison is None: return
        path, _ = QFileDialog.getSaveFileName(self, '침하판 비교 CSV 저장', 'plate-insar-comparison.csv', 'CSV (*.csv)')
        if not path: return
        try:
            saved = self.export_comparison(path)
            self.status.setText(self.status.text() + '\n저장: ' + str(saved))
        except (OSError, ValueError) as exc: self.status.setText('저장 실패: ' + str(exc))

    def export_comparison(self, path):
        """Export only the current aligned comparison, with its exact assumptions."""
        # Recompute from current controls so a direct API call cannot export a
        # previous gauge, reference date or invalidated LOS assumption.
        self.update_comparison()
        if self.comparison is None or self.insar is None or self.csv_path is None:
            raise ValueError('유효한 공통 기간의 비교 결과가 있어야 CSV로 저장할 수 있습니다.')
        path = Path(path).resolve(); metadata = self.insar['metadata']
        sources = [self.csv_path]
        sources.extend(Path(metadata[key]) for key in ('source', 'path') if isinstance(metadata.get(key), str) and metadata[key])
        if any(path == source.resolve() for source in sources):
            raise ValueError('원자료 파일을 덮어쓸 수 없습니다. 다른 저장 이름을 선택하세요.')
        result = self.comparison; metrics = result['metrics'] or {}
        valid_dates = [_day(date) for date, value in zip(self.insar['dates'], self.insar['values']) if np.isfinite(value)]
        exact_dates = set(map(str, valid_dates)); los = 'LOS' in str(self.insar['component']).upper()
        provenance = dict(gauge_id=self.gauge.currentText(), comparison_unit='mm', comparison_positive='down',
            reference_date=result['reference_date'], comparison_start=str(result['dates'][0]), comparison_end=str(result['dates'][-1]),
            insar_start=str(min(valid_dates)), insar_end=str(max(valid_dates)), insar_component=self.insar['component'],
            insar_input_unit=self.insar['unit'], insar_input_positive=self.insar_sign.currentData(), plate_input_unit='mm',
            plate_input_positive=self.plate_sign.currentData(), los_to_vertical=int(los and self.convert_los.isChecked()),
            incidence_deg=self.incidence.value() if los else '', assumption=result['assumption'],
            include_interpolated_plate=int(not self.actual_only.isChecked()), insar_interpolation='linear within observed period; no extrapolation',
            excluded_outside_count=result['excluded_outside_count'], actual_count=result['actual_count'],
            interpolated_plate_count=result['interpolated_ground_count'], unknown_plate_count=result['unknown_ground_count'],
            plate_csv_source=str(self.csv_path.resolve()), insar_source=str(metadata.get('source', metadata.get('path', ''))),
            insar_row=metadata.get('row', ''), insar_col=metadata.get('col', ''), insar_lat=metadata.get('lat', ''), insar_lon=metadata.get('lon', ''),
            insar_metadata_json=json.dumps(metadata, ensure_ascii=False, default=str),
            metric_n=metrics.get('n', ''), rmse_mm=metrics.get('rmse_mm', ''), mae_mm=metrics.get('mae_mm', ''),
            bias_mm=metrics.get('bias_mm', ''), correlation=metrics.get('correlation') if metrics.get('correlation') is not None else '',
            validation_note=('Interpolated plate rows included; not independent validation.' if result['interpolated_ground_count'] else
                             'Observation/interpolation flag unknown for some rows.' if result['unknown_ground_count'] else
                             'Actual plate observations; spatial correspondence must be checked by the user.'))
        fields = ['date', 'insar_settlement_mm', 'plate_settlement_mm', 'residual_insar_minus_plate_mm', 'is_actual', 'insar_date_interpolated', *provenance]
        with path.open('w', encoding='utf-8-sig', newline='') as stream:
            writer = csv.DictWriter(stream, fieldnames=fields); writer.writeheader()
            for date, insar, ground, residual, actual in zip(result['dates'], result['insar_mm'], result['ground_mm'], result['residual_mm'], result['flags']):
                writer.writerow(dict(provenance, date=str(date), insar_settlement_mm=float(insar), plate_settlement_mm=float(ground),
                    residual_insar_minus_plate_mm=float(residual), is_actual=1 if actual is True else 0 if actual is False else '',
                    insar_date_interpolated=int(str(date) not in exact_dates)))
        return path

    def _draw_raw(self, records):
        self.figure.clear()
        try:
            a = self.figure.add_subplot(211); b = self.figure.add_subplot(212)
            a.plot([_day(d) for d in self.insar['dates']], _insar_mm(self.insar['values'], self.insar['unit']), color='#239db2')
            a.set_ylabel(f'InSAR {self.insar["component"]} (mm)'); a.grid(alpha=.2)
            selected = [r for r in records if not self.actual_only.isChecked() or r.get('actual') is not False]
            selected.sort(key=lambda r: r['date'])
            b.plot([r['date'] for r in selected], [r['ground_mm'] for r in selected], 'o-', color='#e89638', markersize=3)
            b.set_ylabel('Plate, original sign (mm)'); b.grid(alpha=.2)
            a.set_title('Original series shown separately; comparison not yet aligned', fontsize=9)
            self.figure.autofmt_xdate(); self.chart.draw_idle()
        except (ValueError, TypeError): self._draw_empty('Check dates and displacement units')
