"""11.0.0 fixes: final corrected MintPy series selection and sign-aligned plate metrics."""
import tempfile
import unittest
from pathlib import Path

import numpy as np

from satellite_studio_v4.core.result_files import (expected_timeseries_name, final_timeseries,
                                                   missing_timeseries_message, is_primary)
from satellite_studio_v4.platform.result_sync import spatial_inputs, display_file


def _run(folder, cfg, files):
    folder.mkdir(parents=True, exist_ok=True)
    if cfg is not None:
        (folder/'studio.cfg').write_text(cfg, encoding='utf-8')
    for name in files:
        (folder/name).write_bytes(b'')
    return folder


class FinalTimeSeriesTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_default_studio_run(self):
        run = _run(self.root/'a', 'mintpy.troposphericDelay.method = no\nmintpy.deramp = no\n',
                   ['timeseries.h5', 'timeseries_demErr.h5', 'velocity.h5'])
        self.assertEqual(final_timeseries(run).name, 'timeseries_demErr.h5')

    def test_height_correlation_run_uses_corrected_series(self):
        run = _run(self.root/'b', 'mintpy.troposphericDelay.method = height_correlation\nmintpy.deramp = no\n',
                   ['timeseries.h5', 'timeseries_tropHgt.h5', 'timeseries_tropHgt_demErr.h5', 'velocity.h5'])
        self.assertEqual(final_timeseries(run).name, 'timeseries_tropHgt_demErr.h5')
        self.assertTrue(is_primary(run/'timeseries_tropHgt_demErr.h5'))
        self.assertFalse(is_primary(run/'timeseries.h5'))
        self.assertEqual(spatial_inputs(run)['path'].name, 'timeseries_tropHgt_demErr.h5')
        self.assertEqual(display_file([run/'timeseries.h5', run/'timeseries_tropHgt_demErr.h5']).name,
                         'timeseries_tropHgt_demErr.h5')

    def test_full_chain_order(self):
        cfg = ('mintpy.solidEarthTides = yes\nmintpy.ionosphericDelay.method = split_spectrum\n'
               'mintpy.troposphericDelay.method = pyaps\nmintpy.deramp = linear\nmintpy.topographicResidual = yes\n')
        run = _run(self.root/'c', cfg, [])
        self.assertEqual(expected_timeseries_name(run), 'timeseries_SET_ion_ERA5_ramp_demErr.h5')

    def test_missing_corrected_series_is_not_replaced_by_raw(self):
        complete = ('mintpy.solidEarthTides = auto\nmintpy.ionosphericDelay.method = auto\n'
                    'mintpy.troposphericDelay.method = no\nmintpy.deramp = linear\nmintpy.topographicResidual = auto\n')
        run = _run(self.root/'d', complete, ['timeseries.h5', 'timeseries_demErr.h5', 'velocity.h5'])
        self.assertIsNone(final_timeseries(run))
        self.assertIn('timeseries_ramp_demErr.h5', missing_timeseries_message(run))
        self.assertEqual(spatial_inputs(run)['path'].name, 'velocity.h5')

    def test_raw_series_is_never_chosen_when_final_and_velocity_are_missing(self):
        from satellite_studio_v4.core.result_files import is_intermediate_series
        complete = ('mintpy.solidEarthTides = no\nmintpy.ionosphericDelay.method = no\n'
                    'mintpy.troposphericDelay.method = no\nmintpy.deramp = linear\nmintpy.topographicResidual = yes\n')
        run = _run(self.root/'g', complete, ['timeseries.h5', 'timeseries_demErr.h5', 'temporalCoherence.h5'])
        self.assertTrue(is_intermediate_series(run/'timeseries.h5'))
        self.assertTrue(is_intermediate_series(run/'timeseries_demErr.h5'))
        self.assertFalse(is_intermediate_series(run/'temporalCoherence.h5'))
        files = [run/'timeseries.h5', run/'timeseries_demErr.h5', run/'temporalCoherence.h5']
        self.assertEqual(display_file(files).name, 'temporalCoherence.h5')
        self.assertIsNone(display_file(files[:2]))
        self.assertIsNone(spatial_inputs(run)['path'])
        (run/'timeseries_ramp_demErr.h5').write_bytes(b'')
        self.assertEqual(display_file(files + [run/'timeseries_ramp_demErr.h5']).name, 'timeseries_ramp_demErr.h5')
        self.assertFalse(is_intermediate_series(run/'timeseries_ramp_demErr.h5'))

    def test_partial_custom_template_uses_existing_chain(self):
        run = _run(self.root/'f', 'mintpy.networkInversion.minTempCoh = 0.2\n', ['timeseries.h5', 'timeseries_demErr.h5'])
        self.assertEqual(final_timeseries(run).name, 'timeseries_demErr.h5')
        self.assertEqual(missing_timeseries_message(run), '')

    def test_without_template_longest_chain(self):
        run = _run(self.root/'e', None, ['timeseries.h5', 'timeseries_ERA5.h5', 'timeseries_ERA5_demErr.h5',
                                         'timeseriesResidual.h5', 'timeseries_up.h5'])
        self.assertEqual(final_timeseries(run).name, 'timeseries_ERA5_demErr.h5')


class PlateSignTests(unittest.TestCase):
    def test_settlement_positive_plate_is_aligned_for_metrics(self):
        from satellite_studio_v4.app.plate_compare import compare_common_series
        dates = ['2026-01-01', '2026-01-13', '2026-01-25', '2026-02-06']
        # Subsiding ground: InSAR upward-positive (negative values), plate settlement-positive.
        insar_mm = [0., -10., -20., -30.]
        records = [dict(date=d, ground_mm=v, actual=True) for d, v in zip(dates, [0., 10., 20., 30.])]
        result = compare_common_series(dates, insar_mm, records, unit='mm', component='UP',
                                       insar_positive='up', plate_positive='down')
        np.testing.assert_allclose(result['insar_mm'], insar_mm)       # display keeps original signs
        np.testing.assert_allclose(result['ground_mm'], [0, 10, 20, 30])
        np.testing.assert_allclose(result['residual_mm'], [0, 0, 0, 0])
        self.assertAlmostEqual(result['metrics']['rmse_mm'], 0.)
        self.assertAlmostEqual(result['metrics']['correlation'], 1.)
        same = compare_common_series(dates, insar_mm, [dict(r, ground_mm=-r['ground_mm']) for r in records],
                                     unit='mm', component='UP', insar_positive='up', plate_positive='up')
        self.assertAlmostEqual(same['metrics']['rmse_mm'], 0.)


if __name__ == '__main__':
    unittest.main()
