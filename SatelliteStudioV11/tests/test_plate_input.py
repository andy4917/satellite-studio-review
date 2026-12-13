"""V5 input, comparison alignment and hover regression tests (offscreen Qt)."""
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import tempfile
import unittest
from pathlib import Path
import numpy as np
from PySide6.QtWidgets import QApplication
from matplotlib import rcParams, dates as mdates
from matplotlib.backend_bases import MouseEvent
from satellite_studio_v4.app.plate_compare import PlateComparePanel, compare_common_series, compare_series
from satellite_studio_v4.app.settlement_data import write_template


class PlateInputTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        rcParams['font.family'] = 'Malgun Gothic'

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name)
        self.panel = PlateComparePanel()

    def tearDown(self):
        self.panel.close(); self.panel.deleteLater()
        self.app.processEvents(); self.temp.cleanup()

    def test_input_without_insar_roundtrip_and_detached_apply(self):
        source = self.path/'input.xlsx'; write_template(source)
        p = self.panel
        self.assertTrue(p.load_xlsx(source))
        self.assertEqual(p.registry.rowCount(), 5)
        self.assertEqual(p.measurements.rowCount(), 6)
        self.assertTrue(p.analysis_save_button.isEnabled())
        self.assertIsNone(p.comparison)
        self.assertFalse(p.plate_sign.isEnabled())
        p.gauge.setCurrentIndex(2)
        self.assertEqual(p.registry.currentRow(), 2)
        p.radius.setValue(71.5); p.set_radius()
        emitted = []; p.apply_to_palette_requested.connect(emitted.append); p.apply_button.click()
        self.assertEqual(emitted[0]['radii']['SP-003'], 71.5)
        p.radius.setValue(25); p.set_radius()
        self.assertEqual(emitted[0]['radii']['SP-003'], 71.5)
        snapshot = p.export_state()
        map_state = p.export_settlement_state()
        map_state['radii']['SP-003'] = 100.
        map_state['visible']['plates'] = False
        self.assertTrue(p.sync_overlay_state(map_state))
        self.assertEqual(p.radius.value(), 100.)
        self.assertFalse(p.export_settlement_state()['visible']['plates'])
        self.assertEqual(p.gauge.currentText(), 'SP-003')
        unrelated = dict(map_state, data=dict(plates=[]))
        self.assertFalse(p.sync_overlay_state(unrelated))
        source.unlink()
        restored = PlateComparePanel()
        try:
            self.assertTrue(restored.restore_state(snapshot))
            self.assertIsNone(restored.insar)
            self.assertEqual(restored.gauge.currentText(), 'SP-003')
            self.assertEqual(restored.measurements.rowCount(), 6)
            self.assertTrue(restored.restore_state({'settlement_state': snapshot['settlement_state']}))
        finally: restored.close()

    def test_piecewise_plate_at_insar_dates_and_missing_values(self):
        records = [dict(date='2026-01-01', ground_mm=0, actual=True, note='start'),
                   dict(date='2026-01-13', ground_mm=12, actual=True, note='measured'),
                   dict(date='2026-01-25', ground_mm=36, actual=True, note='end')]
        dates = ['2026-01-05', '2026-01-13', '2026-01-17', '2026-01-29']
        result = compare_common_series(dates, [4, 12, np.nan, 40], records, unit='mm', component='UP', insar_positive='down')
        np.testing.assert_allclose(result['ground_mm'], [0, 8, 16, np.nan], equal_nan=True)
        np.testing.assert_allclose(result['insar_mm'], [0, 8, np.nan, 36], equal_nan=True)
        self.assertEqual(result['reference_date'], '2026-01-05')
        self.assertEqual(result['actual_notes'], ['measured', 'end'])
        self.assertEqual(result['insar_interpolated_count'], 0)
        self.assertEqual(result['flags'], [False, True, False, False])
        los = compare_common_series(dates, [4, 12, 20, 40], records, unit='mm', component='LOS')
        np.testing.assert_allclose(los['insar_mm'], [0, 8, 16, 36])
        self.assertIn('서로 다른 관측 방향', los['direction_note'])

    def test_raw_los_reference_between_observations_and_legacy_settings(self):
        records = [dict(date='2018-12-20', ground_mm=-100., actual=True),
                   dict(date='2019-01-13', ground_mm=-148., actual=True),
                   dict(date='2019-01-25', ground_mm=-140., actual=True)]
        dates = ['2018-12-20', '2019-01-13', '2019-01-25']
        result = compare_common_series(dates, [-.01, -.034, -.02], records, component='LOS',
            convert_los=True, incidence_deg=60, reference_date='2019-01-01')
        np.testing.assert_allclose(result['insar_mm'], [12, -12, 2])
        np.testing.assert_allclose(result['ground_mm'], [24, -24, -16])
        self.assertTrue(result['reference_interpolated'])
        i = list(map(str, result['insar_curve_dates'])).index('2019-01-01')
        self.assertEqual(result['insar_curve_mm'][i], 0.)
        j = list(map(str, result['plate_curve_dates'])).index('2019-01-01')
        self.assertEqual(result['plate_curve_mm'][j], 0.)
        self.assertGreater(result['insar_mm'][-1], result['insar_mm'][-2])
        for invalid in ['2018-01-01', '2020-01-01']:
            with self.assertRaisesRegex(ValueError, '외삽'):
                compare_common_series(dates, [-.01, -.034, -.02], records, reference_date=invalid)
        legacy = compare_series(dates, [-.01, -.034, -.02], records, convert_los=True,
            incidence_deg=60, reference_date='2019-01-01')
        np.testing.assert_allclose(legacy['insar_mm'], result['insar_mm'])
        source = self.path/'raw.csv'
        source.write_text('gauge_id,date,ground_mm,is_actual\nA,2018-12-20,-100,1\nA,2019-01-13,-148,1\nA,2019-01-25,-140,1\n', encoding='utf-8')
        p=self.panel;self.assertTrue(p.load_csv(source))
        p.set_insar(dates,[-.01,-.034,-.02],component='LOS')
        p.reference.setCurrentIndex(p.reference.findData('2019-01-13'))
        p.reference.setEditText('2019-01-01');p.update_comparison()
        self.assertEqual(p.comparison['reference_date'],'2019-01-01')

    def test_csv_compatibility_and_hover_reports_notes(self):
        csv = self.path/'old.csv'
        csv.write_text('gauge_id,date,ground_mm,is_actual,note\nA,20260101,0,1,start\nA,20260113,12,1,measured\n', encoding='utf-8')
        p = self.panel; self.assertTrue(p.load_csv(csv))
        self.assertFalse(p.apply_button.isEnabled())  # Legacy file has no location.
        p.resize(1280, 900); p.show(); self.app.processEvents()
        p.chart.draw()
        axis = p.figure.axes[0]
        xy = axis.transData.transform((mdates.date2num(np.datetime64('2026-01-13')), 12))
        event = MouseEvent('motion_notify_event', p.chart, *xy)
        p._hover._motion(event)
        annotation = p._hover.annotations[axis]
        self.assertTrue(annotation.get_visible())
        self.assertIn('measured', annotation.get_text())
        self.assertIn('2026-01-13', annotation.get_text())
        p.set_insar(['2026-01-01', '2026-01-13'], [0, -.012], unit='m', component='UP')
        self.assertIsNotNone(p.comparison)
        export = p.export_comparison(self.path/'comparison.csv')
        self.assertIn('piecewise linear', export.read_text(encoding='utf-8-sig'))
        self.assertEqual(p.comparison['insar_interpolated_count'], 0)

    def test_csv_flags_survive_palette_only_restore(self):
        source = self.path/'flags.csv'
        source.write_text('gauge_id,date,ground_mm,is_actual,lon,lat\nA,20260101,0,1,126.6,37.5\nA,20260113,12,0,126.6,37.5\nA,20260125,24,,126.6,37.5\n', encoding='utf-8')
        p = self.panel; self.assertTrue(p.load_csv(source))
        snapshot = p.export_settlement_state()
        snapshot['settings']['reference_date'] = '2026-01-13'
        restored = PlateComparePanel()
        try:
            restored.restore_state({'settlement_state': snapshot})
            self.assertEqual([r['actual'] for r in restored.records], [True, False, None])
            self.assertTrue(restored.actual_only.isChecked())
            self.assertEqual(restored.csv_path, source)
            self.assertEqual(restored.export_settlement_state()['settings']['reference_date'], '2026-01-13')
        finally: restored.close()

    def test_hover_shows_overlapping_group_and_cell(self):
        p = self.panel
        p._reset_chart(); axis = p.figure.add_subplot(111)
        dates = np.asarray(['2026-01-01', '2026-01-13'], dtype='datetime64[D]')
        p._plot(axis, dates, [0., 12.], 'Region 1 mean', kinds='Observed', notes=['start', 'region note'])
        p._plot(axis, dates, [0., 12.], 'Cell (2, 3)', kinds='Observed')
        # Duplicate registration for the same series/kind must not duplicate a row.
        p._plot(axis, dates, [0., 12.], 'Cell (2, 3)', kinds='Observed', notes=['start', 'cell note'])
        p.resize(1280, 900); p.show(); self.app.processEvents(); p.chart.draw()
        for day, value in [('2026-01-13', 12.), ('2026-01-09', 8.)]:
            xy = axis.transData.transform((mdates.date2num(np.datetime64(day)), value))
            p._hover._motion(MouseEvent('motion_notify_event', p.chart, *xy))
            annotation = p._hover.annotations[axis]
            self.assertTrue(annotation.get_visible())
            text = annotation.get_text()
            self.assertIn('Region 1 mean: 12.0000 mm', text)
            self.assertIn('Cell (2, 3): 12.0000 mm', text)
            self.assertIn('region note', text)
            self.assertIn('cell note', text)
            self.assertEqual(text.count('Cell (2, 3):'), 1)


if __name__ == '__main__': unittest.main()
