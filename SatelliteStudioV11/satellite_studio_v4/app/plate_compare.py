"""Explicitly aligned settlement-plate / selected InSAR-cell comparison.

No extrapolation, automatic LOS=vertical assumption, or percent error is used.
CSV interpolation flags survive ingestion and are excluded by default.
"""
from __future__ import annotations
from satellite_studio_v4.app.agent_files import open_data_file, save_data_file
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
    """Compatibility entry point; series keep original signs, metrics are sign-aligned."""
    return compare_common_series(insar_dates, insar_values, plate_records, unit=unit,
        component=component, convert_los=False, incidence_deg=None,
        insar_positive=insar_positive, plate_positive=plate_positive,
        include_interpolated=include_interpolated, reference_date=reference_date)


from PySide6.QtCore import Qt, Signal, QSignalBlocker
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QLabel, QPushButton,
    QComboBox, QCheckBox, QDoubleSpinBox, QFileDialog, QFrame)
from matplotlib.figure import Figure
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg


class _LegacyPlateComparePanel(QWidget):
    analysis_save_requested = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._language = 'ko'
        self.records = []; self.insar = None; self.comparison = None; self.csv_path = None
        layout = QVBoxLayout(self); layout.setContentsMargins(14, 10, 14, 10)
        top = QHBoxLayout(); title = QLabel('실측값 데이터 · InSAR 시계열 비교'); title.setObjectName('sectionTitle'); top.addWidget(title, 1)
        self.load_button = QPushButton('실측값 데이터 CSV 열기'); top.addWidget(self.load_button); layout.addLayout(top)
        self.export_button = QPushButton('비교 CSV 저장'); self.export_button.setEnabled(False); top.addWidget(self.export_button)
        self.analysis_save_button = QPushButton('분석결과 저장'); self.analysis_save_button.setEnabled(False)
        self.analysis_save_button.setProperty('localeRawContent', True); top.addWidget(self.analysis_save_button)
        self.source_label = QLabel('결과보기에서 비교할 InSAR 격자를 선택하세요.'); self.source_label.setWordWrap(True); layout.addWidget(self.source_label)
        self.csv_label = QLabel('CSV: gauge_id, date, ground_mm · 선택 열 is_actual (1 실제 / 0 보간)'); self.csv_label.setWordWrap(True); layout.addWidget(self.csv_label)
        settings = QGridLayout(); layout.addLayout(settings)
        self.gauge = QComboBox(); settings.addWidget(QLabel('실측값 데이터'), 0, 0); settings.addWidget(self.gauge, 0, 1)
        self.actual_only = QCheckBox('보간 실측값 데이터 행 제외'); self.actual_only.setChecked(True); settings.addWidget(self.actual_only, 0, 2, 1, 2)
        self.plate_sign = QComboBox(); self.plate_sign.addItem('상향 + / 침하 -', 'up'); self.plate_sign.addItem('침하 + / 상향 -', 'down')
        settings.addWidget(QLabel('실측값 데이터 부호'), 1, 0); settings.addWidget(self.plate_sign, 1, 1)
        self.insar_sign = QComboBox(); self.insar_sign.addItem('위성 방향 / 상향 +', 'up'); self.insar_sign.addItem('위성 반대 / 하향 +', 'down')
        settings.addWidget(QLabel('InSAR 부호'), 1, 2); settings.addWidget(self.insar_sign, 1, 3)
        # Kept as disabled state fields for archive compatibility only.
        self.convert_los = QCheckBox(); self.convert_los.hide(); self.convert_los.setEnabled(False)
        self.incidence = QDoubleSpinBox(); self.incidence.setRange(-1, 84.9); self.incidence.setDecimals(2); self.incidence.setSuffix('°'); self.incidence.setSpecialValueText('입력 필요'); self.incidence.setValue(-1)
        self.incidence.setToolTip('선택 격자의 실제 입사각을 확인하여 설정하세요. 입사각을 임의로 추정하지 않습니다.')
        self.incidence.hide(); self.incidence.setEnabled(False)
        settings.addWidget(QLabel('표시는 원본 부호 · 차이와 통계는 상향 + 로 맞춤 · 각도 환산 없음'), 2, 0, 1, 4)
        self.plate_sign.setEnabled(False); self.insar_sign.setEnabled(False)
        self.reference = QComboBox(); self.reference.addItem('공통 기간 첫 실측값 데이터 관측일', None)
        settings.addWidget(QLabel('공통 기준일'), 3, 0); settings.addWidget(self.reference, 3, 1, 1, 3)
        self.status = QLabel('실측값 데이터 파일과 선택한 InSAR 격자를 함께 지정하면 비교할 수 있습니다.'); self.status.setWordWrap(True); layout.addWidget(self.status)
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
                convert_los=False, incidence_deg=None,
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
            self.convert_los.setEnabled(False)
            self.convert_los.setChecked(False)
            self.incidence.setValue(-1)
            self.reference.clear(); self.reference.addItem('공통 기간 첫 실측값 데이터 관측일', None)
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
                                  '실측값 데이터 위치에 해당하는 격자를 직접 선택하여 비교하세요.')

    def choose_csv(self):
        path, _ = open_data_file(self, '실측값 데이터 CSV', '', 'CSV (*.csv)')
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
        self.convert_los.setEnabled(False)
        self.incidence.setValue(-1)
        if metadata.get('incidence') is not None:
            try: self.incidence.setValue(float(metadata['incidence']))
            except (ValueError, TypeError): pass
        self._update_source_label()
        self._settings_changed()

    def _selected_records(self):
        selected = self.gauge.currentText()
        return [r for r in self.records if r['gauge_id'] == selected]

    def _settings_changed(self, *_):
        current = self.reference.currentData()
        self.reference.blockSignals(True); self.reference.clear(); self.reference.addItem('공통 기간 첫 실측값 데이터 관측일', None)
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
        caveat = '보간 실측값 데이터 포함 · 독립 검증 통계로 해석하지 마세요.' if result['interpolated_ground_count'] else '실제 관측 기준' if not result['unknown_ground_count'] else '관측/보간 구분 없는 행 포함'
        self.status.setText(f'기준일 {result["reference_date"]}  ·  {result["assumption"]}\n'
                            f'실측값 데이터 실제 {result["actual_count"]} / 보간 {result["interpolated_ground_count"]} / 구분 없음 {result["unknown_ground_count"]}개'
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
        path, _ = save_data_file(self, '실측값 데이터 비교 CSV 저장', 'plate-insar-comparison.csv', 'CSV (*.csv)')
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
        provenance = dict(gauge_id=self.gauge.currentText(), comparison_unit='mm', comparison_positive='series shown with original signs; residual and metrics upward-positive',
            reference_date=result['reference_date'], comparison_start=str(result['dates'][0]), comparison_end=str(result['dates'][-1]),
            insar_start=str(min(valid_dates)), insar_end=str(max(valid_dates)), insar_component=self.insar['component'],
            insar_input_unit=self.insar['unit'], insar_input_positive=self.insar_sign.currentData(), plate_input_unit='mm',
            plate_input_positive=self.plate_sign.currentData(), los_to_vertical=0,
            incidence_deg='', assumption=result['assumption'],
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


def compare_common_series(insar_dates, insar_values, plate_records, *, unit='m', component='LOS',
                          convert_los=False, incidence_deg=None, insar_positive='up', plate_positive='down',
                          include_interpolated=False, reference_date=None):
    """Compare at original InSAR dates; only the plate series is interpolated.

    Missing InSAR samples remain missing. Plate measurements outside the displayed
    InSAR range are retained for valid bracketing interpolation at the boundaries.
    """
    from .settlement_data import sample_plate
    dates = np.asarray([_day(d) for d in insar_dates])
    values = _insar_mm(insar_values, unit)
    if values.ndim != 1 or len(values) != len(dates) or not len(dates):
        raise ValueError('InSAR 날짜와 변위 배열을 확인하세요.')
    order = np.argsort(dates); dates, values = dates[order], values[order]
    if np.any(np.diff(dates).astype(int) <= 0): raise ValueError('InSAR 날짜가 중복됩니다.')
    kind = str(component).upper()
    if 'LOS' not in kind and kind not in ('VERTICAL', 'UP', 'U', 'DOWN', '수직'):
        raise ValueError('수직 변위 또는 LOS만 실측값 데이터와 비교할 수 있습니다.')
    if insar_positive not in ('up', 'down') or plate_positive not in ('up', 'down'):
        raise ValueError('상향/하향 부호를 확인하세요.')
    selected = sorted((r for r in plate_records if include_interpolated or r.get('actual') is not False),
                      key=lambda r: _day(r['date']))
    if not selected: raise ValueError('선택한 실측값 데이터의 측정값이 없습니다.')
    records = [dict(date=str(_day(r['date'])), value_mm=float(r['ground_mm']), note=r.get('note', '')) for r in selected]
    ground_dates = np.asarray([_day(r['date']) for r in selected])
    if len(set(map(str, ground_dates))) != len(ground_dates): raise ValueError('실측값 데이터 측정일이 중복됩니다.')
    ground_values = np.asarray([r['value_mm'] for r in records])
    sampled = sample_plate(records, dates)
    pair = np.isfinite(values) & np.isfinite(sampled)
    if not pair.any(): raise ValueError('실측값 데이터 보간 범위에 유효한 InSAR 관측일이 없습니다. 외삽은 하지 않습니다.')
    # A calendar reference may fall between acquisitions. Only its baseline is
    # interpolated; every original acquisition and every measured kink remains.
    valid_dates = dates[np.isfinite(values)]
    start = max(valid_dates[0], ground_dates[0])
    end = min(valid_dates[-1], ground_dates[-1])
    reference = start if reference_date is None else _day(reference_date)
    if not start <= reference <= end:
        raise ValueError('기준일은 두 원자료의 공통 관측 기간 안이어야 합니다. 외삽은 하지 않습니다.')
    ground_zero = float(sample_plate(records, [reference])[0])
    insar_zero = float(np.interp(reference.astype('int64'), dates.astype('int64'), values))
    if reference_date is None and not np.isfinite([ground_zero, insar_zero]).all():
        index = int(np.flatnonzero(pair)[0])
        reference, ground_zero, insar_zero = dates[index], sampled[index], values[index]
    if not np.isfinite([ground_zero, insar_zero]).all():
        raise ValueError('기준일을 끼우는 InSAR 관측값 또는 실측값 데이터 값이 결측입니다.')
    iv = values - insar_zero; gv = sampled - ground_zero
    # Displayed series keep their original signs. Residuals and metrics compare both
    # series in one convention (upward positive), so a settlement-positive plate
    # register is not scored against an upward-positive InSAR series with flipped sign.
    insar_up = iv if insar_positive == 'up' else -iv
    ground_up = gv if plate_positive == 'up' else -gv
    residual = insar_up - ground_up
    metrics = None
    if pair.sum() >= 3:
        delta = residual[pair]
        corr = float(np.corrcoef(insar_up[pair], ground_up[pair])[0, 1]) if np.std(insar_up[pair]) > 1e-12 and np.std(ground_up[pair]) > 1e-12 else None
        metrics = dict(n=int(pair.sum()), rmse_mm=float(np.sqrt(np.mean(delta**2))), mae_mm=float(np.mean(np.abs(delta))),
                       bias_mm=float(np.mean(delta)), correlation=corr)
    lookup = {str(_day(r['date'])): r for r in selected}
    flags = [lookup[str(date)].get('actual') if str(date) in lookup else False for date in dates]
    inside = (ground_dates >= dates[0]) & (ground_dates <= dates[-1])
    curve_dates = np.unique(np.append(dates, reference))
    curve_values = np.interp(curve_dates.astype('int64'), dates.astype('int64'), values) - insar_zero
    line_dates = np.unique(np.concatenate((dates, ground_dates[inside], [reference])))
    line_values = sample_plate(records, line_dates) - ground_zero
    return dict(dates=dates, insar_mm=iv, ground_mm=gv, residual_mm=residual, flags=flags,
        insar_up_mm=insar_up, ground_up_mm=ground_up, metric_positive='up',
        sign_alignment=f'InSAR {insar_positive}-positive, plate {plate_positive}-positive → both upward-positive for residual and metrics',
        reference_date=str(reference), metrics=metrics, insar_curve_dates=curve_dates, insar_curve_mm=curve_values,
        plate_curve_dates=line_dates, plate_curve_mm=line_values,
        reference_interpolated=bool(reference not in dates),
        insar_interpolated_count=0, excluded_outside_count=int((~inside).sum()),
        actual_count=sum(r.get('actual') is True for r in selected),
        interpolated_ground_count=sum(r.get('actual') is False for r in selected),
        unknown_ground_count=sum(r.get('actual') is None for r in selected),
        actual_dates=ground_dates[inside], actual_mm=(ground_values-ground_zero)[inside],
        actual_flags=[r.get('actual') for r, keep in zip(selected, inside) if keep],
        actual_notes=[r.get('note', r.get('비고', '')) for r, keep in zip(selected, inside) if keep],
        target_notes=[lookup[str(date)].get('note', '') if str(date) in lookup else '' for date in dates],
        alignment='plate_linear_at_insar_dates', raw_components=True,
        direction_note='InSAR LOS와 실측값 데이터 수직은 서로 다른 관측 방향입니다. 차이는 동일 방향의 정확도 오차가 아닙니다.' if 'LOS' in kind else '',
        assumption='표시는 원본 부호 / 차이·통계는 양쪽을 상향 + 로 맞춰 계산 / 각도 환산 없음 / 공통 기준일 각각 0')


class PlateComparePanel(_LegacyPlateComparePanel):
    """V5 measured-plate input; independent of SKATER and Moran state."""
    apply_to_palette_requested = Signal(object)

    def __init__(self, parent=None):
        self._hover = None
        self.settlement_state = dict(data=dict(schema_version=1, crs='EPSG:4326', source_path='', plates=[]),
                                     radii={}, visible=dict(plates=True, radii=True), settings={})
        self._is_workbook = False
        super().__init__(parent)
        from PySide6.QtWidgets import QTableWidget, QHeaderView, QSplitter, QAbstractItemView
        layout = self.layout()
        self.title = self.findChild(QLabel, 'sectionTitle')
        self.title.setText('실측값 데이터 입력')
        self.template_button = QPushButton('양식 다운로드')
        layout.itemAt(0).layout().insertWidget(1, self.template_button)
        self.load_button.setText('엑셀 / CSV 가져오기')
        self.mapping_button = QPushButton('좌표 매핑 CSV')
        layout.itemAt(0).layout().addWidget(self.mapping_button)
        self.mapping_button.clicked.connect(self.choose_mapping)
        self.apply_button = QPushButton('구역 팔레트에 적용'); self.apply_button.setEnabled(False)
        self.radius = QDoubleSpinBox(); self.radius.setRange(.1, 100000); self.radius.setDecimals(1)
        self.radius.setSuffix(' m'); self.radius.setValue(30)
        self.radius_label = QLabel('표시 반경')
        self.radius_selected = QPushButton('선택 실측값 데이터 적용')
        self.radius_all = QPushButton('전체 적용')
        radius_row = QHBoxLayout(); radius_row.addWidget(self.radius_label); radius_row.addWidget(self.radius)
        radius_row.addWidget(self.radius_selected); radius_row.addWidget(self.radius_all); radius_row.addStretch(1)
        self.apply_button.hide()
        layout.insertLayout(3, radius_row)
        self.registry = QTableWidget(0, 8)
        self.measurements = QTableWidget(0, 3)
        for table in (self.registry, self.measurements):
            table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
            table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
            table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
            table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
            table.horizontalHeader().setStretchLastSection(True)
            table.verticalHeader().setVisible(False)
            table.setMinimumHeight(105)
        self.tables = QSplitter(Qt.Orientation.Horizontal)
        self.tables.addWidget(self.registry); self.tables.addWidget(self.measurements)
        self.tables.setStretchFactor(0, 3); self.tables.setStretchFactor(1, 2)
        layout.removeWidget(self.chart)
        self.body = QSplitter(Qt.Orientation.Vertical)
        self.body.addWidget(self.tables); self.body.addWidget(self.chart)
        self.body.setStretchFactor(0, 1); self.body.setStretchFactor(1, 3)
        self.body.setSizes([160, 350])
        layout.insertWidget(layout.count()-1, self.body, 1)
        self.template_button.clicked.connect(self.choose_template)
        self.apply_button.clicked.connect(self.apply_to_palette)
        self.radius_selected.clicked.connect(lambda: self.set_radius(False))
        self.radius_all.clicked.connect(lambda: self.set_radius(True))
        self.registry.itemSelectionChanged.connect(self._registry_selected)
        self.plate_sign.setCurrentIndex(self.plate_sign.findData('down'))
        self.reference.setEditable(True)
        self.reference.lineEdit().editingFinished.connect(self.update_comparison)
        self.set_language('ko')
        self.update_comparison()

    def use_as_input(self):
        self.input_only = True
        for widget in (self.export_button, self.source_label, self.metrics_label, self.note):
            widget.hide()
        for index in range(self.layout().count()):
            row = self.layout().itemAt(index).layout()
            if isinstance(row, QGridLayout):
                for i in range(row.count()):
                    field = row.itemAt(i).widget()
                    if field is not None and field not in (self.gauge,self.plate_sign,self.actual_only):
                        if not isinstance(field,QLabel) or field.text() not in ('실측값 데이터','실측값 데이터 부호'):
                            field.hide()
        self.update_comparison()

    def _tr(self, ko, en):
        if self._language=='ja':
            from .localization import translate
            if isinstance(ko,list):return [translate(item,'ja') for item in ko]
            return translate(ko,'ja')
        return en if self._language=='en' else ko

    def set_language(self, code):
        self._language = code
        if not hasattr(self, 'template_button'): return
        labels = [(self.title, '실측값 데이터 입력', 'Settlement plate data'),
            (self.template_button, '양식 다운로드', 'Download template'),
            (self.load_button, '엑셀 / CSV 가져오기', 'Import Excel / CSV'),
            (self.mapping_button, '좌표 매핑 CSV', 'Coordinate mapping CSV'),
            (self.export_button, '비교 CSV 저장', 'Export comparison CSV'),
            (self.analysis_save_button, '데이터 저장', 'Save data'),
            (self.apply_button, '구역 팔레트에 적용', 'Apply to region palette'),
            (self.radius_label, '표시 반경', 'Display radius'),
            (self.radius_selected, '선택 실측값 데이터 적용', 'Apply to selected plate'),
            (self.radius_all, '전체 적용', 'Apply to all'),
            (self.note, '원본 부호, mm · 각도 환산 없음 · 공통 기준일 각각 0 · 관측 사이 기준값은 양쪽 선형보간, 외삽 없음 · LOS와 수직의 차이는 정확도 오차가 아닙니다.',
             'Original signs, mm · No angular conversion · Each series zeroed at the common reference · Bracketed reference values interpolated independently, no extrapolation · LOS and vertical differences are not accuracy errors.')]
        for widget, ko, en in labels:
            widget.setProperty('localeRawContent', True); widget.setText(self._tr(ko, en))
        for widget in (self.csv_label, self.status, self.metrics_label, self.source_label, self.registry, self.measurements):
            widget.setProperty('localeRawContent', True)
        self.registry.setHorizontalHeaderLabels(self._tr(
            ['실측값 데이터 ID', '표시명', '현장명', '경도', '위도', '설치일', '비고', '반경(m)'],
            ['Plate ID', 'Name', 'Site', 'Longitude', 'Latitude', 'Installed', 'Note', 'Radius (m)']))
        self.measurements.setHorizontalHeaderLabels(self._tr(['측정일', '누적침하량(mm)', '비고'], ['Date', 'Settlement (mm)', 'Note']))
        self._update_source_label(); self._update_csv_label(); self.update_comparison()

    def _settings(self):
        return dict(gauge_id=self.gauge.currentText(), actual_only=self.actual_only.isChecked(),
            plate_positive=self.plate_sign.currentData(), insar_positive=self.insar_sign.currentData(),
            convert_los=False, incidence_deg=None,
            reference_date=self._reference_date())

    def _reference_date(self):
        value = self.reference.currentText().strip()
        if re.fullmatch(r'\d{4}-\d{2}-\d{2}|\d{8}', value):
            return value
        return self.reference.currentData()

    def export_settlement_state(self):
        if not self._is_workbook and self.records:
            self.settlement_state['data']['input_positive']=self.plate_sign.currentData()
        self.settlement_state['settings'] = self._settings()
        return self._snapshot_value(self.settlement_state)

    def sync_overlay_state(self, state):
        """Reflect palette radius/visibility edits for this same input dataset.

        Do not replace the selected InSAR series or comparison controls merely
        because a map display setting changed.
        """
        if not isinstance(state, dict) or state.get('data') != self.settlement_state.get('data'):
            return False
        for key in ('radii', 'visible'):
            if isinstance(state.get(key), dict): self.settlement_state[key] = self._snapshot_value(state[key])
        self._refresh_tables()
        return True

    def export_state(self):
        self.update_comparison()
        if not self.settlement_state['data']['plates']:
            raise ValueError(self._tr('먼저 실측값 데이터를 가져오세요.', 'Import plate data first.'))
        return self._snapshot_value(dict(comparison=self.comparison, records=self.records, insar=self.insar,
            settings=self._settings(), csv_path=self.csv_path, settlement_state=self.export_settlement_state(),
            is_workbook=self._is_workbook))

    def request_analysis_save(self):
        if self.settlement_state['data']['plates']:
            self.analysis_save_requested.emit(self.export_state())

    def restore_state(self, payload):
        state = self._snapshot_value(payload)
        settlement = state.get('settlement', state.get('settlement_state'))
        if not isinstance(settlement, dict):
            # V4 comparison archives remain readable without their source CSV.
            records = [dict(r, date=_day(r['date'])) for r in state.get('records', [])]
            if not records: raise ValueError('Saved plate observations are missing.')
            settlement = self._state_from_csv(records, state.get('csv_path'))
        settlement.setdefault('data', dict(schema_version=1, crs='EPSG:4326', source_path='', plates=[]))
        self.settlement_state = settlement
        self.settlement_state.setdefault('radii', {})
        self.settlement_state.setdefault('visible', dict(plates=True, radii=True))
        self._is_workbook = bool(state.get('is_workbook', str(settlement.get('data', {}).get('source_path', '')).lower().endswith('.xlsx')))
        self.records = [dict(r, date=_day(r['date'])) for r in state.get('records', [])]
        if not self.records: self.records = self._records_from_data(settlement['data'])
        self.insar = state.get('insar')
        if self.insar:
            self.insar = dict(self.insar, values=np.asarray(self.insar['values'], dtype=float))
        source_path = state.get('csv_path') or settlement.get('data', {}).get('source_path')
        self.csv_path = Path(source_path) if source_path else None
        settings = state.get('settings', settlement.get('settings', {}))
        widgets = (self.gauge, self.actual_only, self.plate_sign, self.insar_sign, self.convert_los, self.incidence, self.reference)
        blockers = [QSignalBlocker(widget) for widget in widgets]
        try:
            self.gauge.clear(); self.gauge.addItems([p['id'] for p in settlement['data']['plates']])
            self.gauge.setCurrentText(settings.get('gauge_id', self.gauge.currentText()))
            self.actual_only.setChecked(settings.get('actual_only', True))
            self.plate_sign.setCurrentIndex(max(0, self.plate_sign.findData(settlement['data'].get('input_positive', settings.get('plate_positive', 'down')))))
            self.insar_sign.setCurrentIndex(max(0, self.insar_sign.findData(settings.get('insar_positive', 'up'))))
            self.convert_los.setChecked(False)
            self.incidence.setValue(-1)
            self.reference.clear(); self.reference.addItem('', None)
            if settings.get('reference_date'):
                date = settings['reference_date']; self.reference.addItem(date, date); self.reference.setCurrentIndex(1)
        finally:
            for blocker in blockers: blocker.unblock()
        self.plate_sign.setEnabled(not self._is_workbook)
        self.actual_only.setEnabled(not self._is_workbook)
        self._refresh_tables(); self._update_source_label(); self._update_csv_label(); self._settings_changed()
        return bool(self.settlement_state['data']['plates'])

    @staticmethod
    def _records_from_data(data):
        return [dict(gauge_id=p['id'], date=_day(r['date']), ground_mm=float(r['value_mm']), actual=r.get('actual', True),
                     note=r.get('note', '')) for p in data['plates'] for r in p['records']]

    @staticmethod
    def _state_from_csv(records, path):
        plates = []
        for identifier in sorted({r['gauge_id'] for r in records}):
            group = [r for r in records if r['gauge_id'] == identifier]; first = group[0]
            def coordinate(key):
                try:
                    value = float(first.get(key, '')); return value if np.isfinite(value) else None
                except (ValueError, TypeError): return None
            plates.append(dict(id=identifier, name=first.get('name', identifier), site=first.get('site', ''),
                lon=coordinate('lon'), lat=coordinate('lat'), installed=first.get('installed', ''), note=first.get('plate_note', ''),
                records=[dict(date=str(_day(r['date'])), value_mm=float(r['ground_mm']), note=r.get('note', r.get('비고', '')),
                              actual=r.get('actual')) for r in group]))
        return dict(data=dict(schema_version=1, crs='EPSG:4326', source_path=str(path or ''), plates=plates),
                    radii={p['id']:30. for p in plates}, visible=dict(plates=True, radii=True), settings={})

    def choose_csv(self):
        path, _ = open_data_file(self, self._tr('실측값 데이터 가져오기', 'Import settlement plates'), '', 'Excel / CSV (*.xls *.xlsx *.csv)')
        if path: self.load_file(path)

    def load_file(self, path):
        return self.load_workbook(path) if Path(path).suffix.lower() in ('.xls', '.xlsx') else self.load_csv(path)

    def load_workbook(self, path):
        from .settlement_data import load_workbook
        try: data = load_workbook(path)
        except (OSError, ValueError, KeyError) as exc:
            self.status.setText(self._tr('가져오기 실패: ', 'Import failed: ') + str(exc)); return False
        self._is_workbook = True; self.csv_path = Path(path)
        self.settlement_state = dict(data=data, radii={p['id']:30. for p in data['plates']},
                                    visible=dict(plates=True, radii=True), settings={})
        self.records = self._records_from_data(data)
        self.plate_sign.setCurrentIndex(self.plate_sign.findData(data.get('input_positive', 'down')))
        self.plate_sign.setEnabled(False); self.actual_only.setChecked(True); self.actual_only.setEnabled(False)
        self._loaded(); return True

    def load_xlsx(self, path):
        return self.load_workbook(path)

    def load_csv(self, path):
        try: records = read_plate_csv(path)
        except (OSError, ValueError) as exc:
            self.status.setText(self._tr('가져오기 실패: ', 'Import failed: ') + str(exc)); return False
        self.records = records; self.csv_path = Path(path); self._is_workbook = False
        self.settlement_state = self._state_from_csv(records, path)
        self.plate_sign.setCurrentIndex(self.plate_sign.findData("down"))
        self.plate_sign.setEnabled(True); self.actual_only.setEnabled(True)
        self._loaded(); return True

    def choose_mapping(self):
        path, _ = open_data_file(self, self._tr('실측값 데이터 좌표 매핑 CSV', 'Plate coordinate mapping CSV'), '', 'CSV (*.csv)')
        if path: self.load_mapping(path)

    def load_mapping(self, path):
        from .settlement_data import apply_coordinate_mapping
        try:
            data = apply_coordinate_mapping(self.settlement_state['data'], path)
        except (OSError, ValueError, KeyError) as exc:
            self.status.setText(self._tr('좌표 매핑 실패: ', 'Coordinate mapping failed: ') + str(exc)); return False
        self.settlement_state['data'] = data
        self._refresh_tables(); self._update_csv_label()
        info = data['coordinate_mapping']
        self.status.setText(self._tr('좌표 연결 ', 'Coordinates matched ') + f'{info["matched"]}/{info["total"]}' +
            self._tr(' · 미매핑 지점은 측정 목록에 보존하며 지도에서 제외합니다.', ' · Unmapped plates remain in the measurement list and are omitted from the map.'))
        return True

    def _loaded(self):
        blocker = QSignalBlocker(self.gauge)
        self.gauge.clear(); self.gauge.addItems([p['id'] for p in self.settlement_state['data']['plates']]); blocker.unblock()
        self.reference.setCurrentIndex(0)
        self._refresh_tables(); self._update_csv_label(); self._settings_changed()

    def choose_template(self):
        from .settlement_data import write_template
        path, _ = save_data_file(self, self._tr('실측값 데이터 양식 저장', 'Save plate template'), '실측값 데이터_입력양식.xlsx', 'Excel (*.xlsx)')
        if not path: return
        if not Path(path).suffix: path += '.xlsx'
        if self.csv_path and Path(path).resolve() == self.csv_path.resolve():
            self.status.setText(self._tr('가져온 원자료와 다른 이름으로 저장하세요.', 'Choose a different filename from the imported source.')); return
        try:
            write_template(path)
            self.status.setText(self._tr('양식 저장: ', 'Template saved: ') + path + self._tr(' · 예시값을 실제 자료로 교체하세요.', ' · Replace fictional examples with measurements.'))
        except (OSError, ValueError) as exc: self.status.setText(str(exc))

    def _update_csv_label(self):
        plates = self.settlement_state['data']['plates']
        name = self.csv_path.name if self.csv_path else self._tr('저장된 입력 자료', 'Saved input data')
        located = sum(self._valid_location(p) for p in plates)
        source = self.settlement_state['data']
        units = self._tr(' · 누계 cm → mm, 원본 부호', ' · Cumulative cm → mm, original sign') if source.get('input_unit') == 'cm' else self._tr(' · 입력 mm, 원본 부호', ' · Input mm, original sign')
        self.csv_label.setText((f'{name} · {len(plates)} '+self._tr('개 실측값 데이터', 'plates')+f' · {len(self.records)} '+self._tr('개 측정값', 'measurements')+f' · 좌표 {located}/{len(plates)}'+units)
            if plates else self._tr('EPSG:4326 경도·위도 / 침하 + / mm · 양식의 예시값은 실제 자료로 교체하세요.',
                                   'EPSG:4326 longitude / latitude; settlement +; mm. Replace template examples with measured data.'))

    def _update_source_label(self):
        if self.insar:
            metadata = self.insar.get('metadata', {})
            point = ', '.join(f'{key}={metadata[key]}' for key in ('row', 'col', 'lat', 'lon') if key in metadata)
            provenance = ' · '.join(str(metadata[k]) for k in ('orbit_direction','source_reference_date','source') if metadata.get(k))
            self.source_label.setText(f'InSAR: {self.insar["component"]} · {self.insar["unit"]} · {len(self.insar["dates"])} '+self._tr('시점', 'dates')+f' | {point}\n'+provenance)
        else:
            self.source_label.setText(self._tr('엑셀을 가져오고 실측값 데이터를 선택하면 측정기록과 시계열을 볼 수 있습니다.',
                                              'Import a workbook and select a plate to view its measurements and time series.'))

    @staticmethod
    def _set_table_rows(table, rows):
        """Update changed cells once; avoid a full ResizeToContents pass per cell.

        A plate selection changes the small measurement table, not the complete
        registry. Keep its existing items/scroll state. Recompute row values at
        each call so imported data, coordinate edits and radii never go stale.
        """
        from PySide6.QtWidgets import QTableWidgetItem, QHeaderView
        rows = tuple(tuple(str(value) for value in row) for row in rows)
        if getattr(table, '_plate_rows', None) == rows:
            return
        header = table.horizontalHeader()
        modes = [header.sectionResizeMode(col) for col in range(table.columnCount())]
        updates = table.updatesEnabled()
        table.setUpdatesEnabled(False)
        try:
            for col in range(table.columnCount()):
                header.setSectionResizeMode(col, QHeaderView.ResizeMode.Fixed)
            table.setRowCount(len(rows))
            for row, values in enumerate(rows):
                for col, text in enumerate(values):
                    item = table.item(row, col)
                    if item is None:
                        item = QTableWidgetItem(text); table.setItem(row, col, item)
                    elif item.text() != text:
                        item.setText(text)
                    if item.toolTip() != text: item.setToolTip(text)
            table._plate_rows = rows
        finally:
            for col, mode in enumerate(modes): header.setSectionResizeMode(col, mode)
            table.setUpdatesEnabled(updates)

    def _refresh_tables(self):
        if not hasattr(self, 'registry'): return
        plates = self.settlement_state['data']['plates']
        selected = self.gauge.currentText()
        registry_rows = []
        selected_row = -1
        for row, plate in enumerate(plates):
            fields = [plate.get(k, '') for k in ('id', 'name', 'site', 'lon', 'lat', 'installed', 'note')]
            fields.append(self.settlement_state['radii'].get(plate['id'], 30.))
            registry_rows.append(['' if value is None else f'{value:.6f}' if col in (3, 4) and isinstance(value, (int, float)) else str(value)
                                  for col, value in enumerate(fields)])
            if plate['id'] == selected: selected_row = row
        blocker = QSignalBlocker(self.registry)
        try:
            self._set_table_rows(self.registry, registry_rows)
            if selected_row >= 0 and self.registry.currentRow() != selected_row:
                self.registry.selectRow(selected_row)
        finally:
            blocker.unblock()
        records = sorted(self._selected_records(), key=lambda r: r['date'])
        self._set_table_rows(self.measurements, [(str(record['date']), str(record['ground_mm']), record.get('note', record.get('비고', '')))
                                                 for record in records])
        if selected: self.radius.setValue(self.settlement_state['radii'].get(selected, 30.))
        self.apply_button.setEnabled(any(self._valid_location(p) for p in plates))

    @staticmethod
    def _valid_location(plate):
        try:
            lon, lat = float(plate['lon']), float(plate['lat'])
            return np.isfinite(lon) and np.isfinite(lat) and -180 <= lon <= 180 and -90 <= lat <= 90
        except (KeyError, ValueError, TypeError): return False

    def _registry_selected(self):
        row = self.registry.currentRow()
        if row >= 0 and self.registry.item(row, 0): self.gauge.setCurrentText(self.registry.item(row, 0).text())

    def set_radius(self, all_plates=False):
        ids = [p['id'] for p in self.settlement_state['data']['plates']] if all_plates else [self.gauge.currentText()]
        for identifier in ids:
            if identifier: self.settlement_state['radii'][identifier] = float(self.radius.value())
        self._refresh_tables()

    def apply_to_palette(self):
        plates = self.settlement_state['data']['plates']
        if not any(self._valid_location(p) for p in plates):
            self.status.setText(self._tr('좌표 매핑 CSV를 연결하세요. 지도에는 좌표가 있는 지점만 표시합니다.', 'Import coordinate mapping; only located plates appear on the map.')); return
        # Emit a detached snapshot; later edits cannot change an applied result.
        self.apply_to_palette_requested.emit(self.export_settlement_state())
        self.status.setText(self._tr('실측값 데이터를 구역 팔레트로 전달했습니다. 미매핑 지점은 지도에서 제외합니다.', 'Plate data sent to the palette. Unmapped plates are omitted from the map.'))

    def _settings_changed(self, *_):
        from .settlement_data import sample_plate
        current = self._reference_date()
        blocker = QSignalBlocker(self.reference); self.reference.clear()
        self.reference.addItem(self._tr('공통 기간 시작일 (또는 YYYY-MM-DD 입력)', 'Common start (or enter YYYY-MM-DD)'), None)
        records = [r for r in self._selected_records() if not self.actual_only.isChecked() or r.get('actual') is not False]
        if self.insar and records:
            try:
                dates = np.asarray([_day(d) for d in self.insar['dates']])
                sampled = sample_plate([dict(date=str(r['date']), value_mm=r['ground_mm']) for r in records], dates)
                for date in sorted(set(map(str, dates[np.isfinite(sampled) & np.isfinite(self.insar['values'])]))):
                    self.reference.addItem(date, date)
            except (ValueError, TypeError): pass
        elif not self.insar and current:
            # Region archives can contain a reference choice without the
            # selected InSAR cell. Preserve it until a calendar is available.
            self.reference.addItem(str(current), str(current))
        if current and self.reference.findData(current) < 0:
            self.reference.addItem(str(current), str(current))
        self.reference.setCurrentIndex(max(0, self.reference.findData(current))); blocker.unblock()
        self._refresh_tables(); self.update_comparison()

    def _reset_chart(self):
        from .series_hover import SeriesHover
        if self._hover is not None: self._hover.disconnect()
        self.figure.clear(); self._hover = SeriesHover(self.chart)

    def _draw_empty(self, message=None):
        self._reset_chart(); axis = self.figure.add_subplot(111)
        message = message or self._tr('실측값 데이터 엑셀을 가져오세요.', 'Import a settlement-plate workbook.')
        axis.text(.5, .5, message, ha='center', va='center', transform=axis.transAxes); axis.set_axis_off(); self.chart.draw_idle()

    def _plot(self, axis, dates, values, name, kinds=None, notes=None, **kwargs):
        line, = axis.plot(dates, values, label=name, **kwargs)
        self._hover.add_series(line, dates, values, name, kinds=kinds, notes=notes)
        return line

    def update_comparison(self, *_):
        self.comparison = None; self.export_button.setEnabled(False)
        self.analysis_save_button.setEnabled(bool(self.settlement_state['data']['plates']))
        if getattr(self, 'input_only', False):
            self.insar = None
        selected = self._selected_records()
        if not selected:
            self.metrics_label.setText(self._tr('측정값 없음', 'No measurements'))
            self.status.setText(self._tr('실측값 데이터를 선택하거나 데이터를 가져오세요.', 'Select a plate or import data.'))
            self._draw_empty(); return
        if not self.insar:
            self.status.setText(self._tr('선택한 실측값 데이터의 원본 실측 시계열입니다.', 'Original measurements of the selected plate.'))
            self.metrics_label.setText(self._tr('InSAR 격자를 선택하면 공통 관측일 비교가 가능합니다.', 'Select an InSAR cell to compare at common observation dates.'))
            self._draw_raw(selected); return
        try:
            result = compare_common_series(self.insar['dates'], self.insar['values'], selected,
                unit=self.insar['unit'], component=self.insar['component'], convert_los=self.convert_los.isChecked(),
                incidence_deg=self.incidence.value(), insar_positive=self.insar_sign.currentData(),
                plate_positive=self.plate_sign.currentData(), include_interpolated=not self.actual_only.isChecked(),
                reference_date=self._reference_date())
        except (ValueError, TypeError) as exc:
            self.status.setText(str(exc)); self.metrics_label.setText(self._tr('원본 자료를 별도 축으로 표시합니다.', 'Original series shown on separate axes.'))
            self._draw_raw(selected); return
        self.comparison = result; self.export_button.setEnabled(True)
        self.status.setText(self._tr('기준일 ', 'Reference ')+result['reference_date']+' · '+result['assumption']+' · '+
                            self._tr('실측값 데이터 선형보간 / 외삽 없음', 'Plate linear interpolation / no extrapolation')+'\n'+result['direction_note'])
        metrics = result['metrics']
        if metrics:
            correlation = f'{metrics["correlation"]:.3f}' if metrics['correlation'] is not None else 'N/A'
            self.metrics_label.setText(f'n={metrics["n"]} | RMSE {metrics["rmse_mm"]:.2f} mm | MAE {metrics["mae_mm"]:.2f} mm | '+
                self._tr('편향', 'Bias')+f' {metrics["bias_mm"]:+.2f} mm | r {correlation} · '+
                self._tr('방향이 다른 두 자료의 차이 통계', 'Difference statistics for distinct observed directions'))
        else: self.metrics_label.setText(self._tr('유효한 공통 관측 3개 미만 · 통계 없음', 'Fewer than 3 valid pairs; no summary statistics'))
        self._reset_chart(); axis = self.figure.add_subplot(111)
        name = self.gauge.currentText()
        self._plot(axis, result['insar_curve_dates'], result['insar_curve_mm'], 'InSAR '+str(self.insar['component']),
                   kinds=[self._tr('관측값', 'Observation') if d in result['dates'] else self._tr('기준일 선형보간', 'Interpolated reference') for d in result['insar_curve_dates']], color='#239db2', marker='o', markersize=5)
        kinds = [self._tr('실측일과 일치', 'Exact measured date') if f is True else self._tr('선형보간', 'Linear interpolation') for f in result['flags']]
        # Union of common and measured dates preserves each piecewise-linear kink.
        dates = result['plate_curve_dates']
        values = result['plate_curve_mm']
        order = np.argsort(dates, kind='stable')
        self._plot(axis, dates[order], values[order], name, color='#e89638', linewidth=1.2,
                   kinds=self._tr('실측값 데이터 시계열', 'Plate series'))
        self._plot(axis, result['dates'], result['ground_mm'], name+' · '+self._tr('공통일', 'common dates'),
                   kinds=kinds, notes=result['target_notes'], color='#e89638', linestyle='none', marker='o', markersize=6)
        self._plot(axis, result['actual_dates'], result['actual_mm'], name+' · '+self._tr('실측일', 'measured dates'),
                   kinds=[self._tr('실측', 'Measured') if f is not False else self._tr('입력 보간행', 'Imported interpolation') for f in result['actual_flags']],
                   notes=result['actual_notes'], color='#652c00', linestyle='none', marker='D', markersize=3, zorder=6)
        if len(result['dates']) > 1: axis.set_xlim(result['dates'][0], result['dates'][-1])
        axis.set_ylabel(self._tr('누적변위 · 원본 부호 (mm)', 'Cumulative displacement, original sign (mm)')); axis.set_xlabel(self._tr('날짜', 'Date'))
        axis.grid(alpha=.2); axis.legend(fontsize=8); self.figure.autofmt_xdate(); self.chart.draw_idle()

    def _draw_raw(self, records):
        self._reset_chart()
        selected = sorted((r for r in records if not self.actual_only.isChecked() or r.get('actual') is not False), key=lambda r: r['date'])
        axis = self.figure.add_subplot(212 if self.insar else 111)
        if self.insar:
            insar_axis = self.figure.add_subplot(211)
            try:
                self._plot(insar_axis, [_day(d) for d in self.insar['dates']], _insar_mm(self.insar['values'], self.insar['unit']),
                    'InSAR '+str(self.insar['component']), kinds=self._tr('관측값 · 원본 부호', 'Observed; original sign'), color='#239db2', marker='o', markersize=4)
                insar_axis.set_ylabel(str(self.insar['component'])+' (mm)'); insar_axis.grid(alpha=.2)
            except (ValueError, TypeError):
                insar_axis.text(.5, .5, self._tr('InSAR 단위를 확인하세요.', 'Check InSAR displacement units.'), transform=insar_axis.transAxes, ha='center')
        self._plot(axis, [r['date'] for r in selected], [r['ground_mm'] for r in selected], self.gauge.currentText(),
            kinds=[self._tr('실측', 'Measured') if r.get('actual') is True else self._tr('입력 보간행', 'Imported interpolation') if r.get('actual') is False else self._tr('구분 미상', 'Observation flag unknown') for r in selected],
            notes=[r.get('note', r.get('비고', '')) for r in selected], color='#e89638', marker='D', markersize=3)
        if self.insar:
            dates = np.asarray([_day(date) for date in self.insar['dates']])
            if len(dates) > 1:
                for plot_axis in (axis, insar_axis): plot_axis.set_xlim(dates.min(), dates.max())
        axis.set_ylabel(self._tr('실측값 데이터 원본 (mm)', 'Plate input (mm)')); axis.set_xlabel(self._tr('날짜', 'Date')); axis.grid(alpha=.2)
        self.figure.autofmt_xdate(); self.chart.draw_idle()

    def export_comparison(self, path):
        self.update_comparison()
        if self.comparison is None or self.insar is None: raise ValueError('유효한 비교 결과가 필요합니다.')
        path = Path(path).resolve()
        metadata = self.insar.get('metadata', {})
        sources = [self.csv_path] if self.csv_path else []
        sources += [Path(metadata[k]) for k in ('source', 'path') if isinstance(metadata.get(k), str) and metadata[k]]
        if any(path == source.resolve() for source in sources): raise ValueError('원자료 파일을 덮어쓸 수 없습니다.')
        result = self.comparison
        provenance = dict(gauge_id=self.gauge.currentText(), comparison_unit='mm', comparison_positive='series shown with original signs; residual and metrics upward-positive',
            reference_date=result['reference_date'], comparison_start=str(result['dates'][0]), comparison_end=str(result['dates'][-1]),
            insar_component=self.insar['component'], insar_input_unit=self.insar['unit'],
            insar_input_positive=self.insar_sign.currentData(), plate_input_positive=self.plate_sign.currentData(),
            assumption=result['assumption'], los_to_vertical=0, incidence_deg='',
            plate_interpolation='piecewise linear at original InSAR dates; no extrapolation', insar_interpolation='reference baseline only if between observations; no extrapolation',
            plate_source=str(self.csv_path or ''), insar_source=str(metadata.get('source', metadata.get('path', ''))),
            validation_note='Original InSAR component versus plate vertical; no angular conversion. Distinct directions; differences are not same-component accuracy errors.')
        fields = ['date', 'insar_settlement_mm', 'plate_settlement_mm', 'residual_insar_minus_plate_mm', 'is_actual', 'note', *provenance]
        def finite(value): return float(value) if np.isfinite(value) else ''
        with path.open('w', encoding='utf-8-sig', newline='') as stream:
            writer = csv.DictWriter(stream, fieldnames=fields); writer.writeheader()
            for i, date in enumerate(result['dates']):
                writer.writerow(dict(provenance, date=str(date), insar_settlement_mm=finite(result['insar_mm'][i]),
                    plate_settlement_mm=finite(result['ground_mm'][i]), residual_insar_minus_plate_mm=finite(result['residual_mm'][i]),
                    is_actual=1 if result['flags'][i] is True else 0 if result['flags'][i] is False else '', note=result['target_notes'][i]))
        return path

    def closeEvent(self, event):
        if self._hover: self._hover.disconnect()
        super().closeEvent(event)
