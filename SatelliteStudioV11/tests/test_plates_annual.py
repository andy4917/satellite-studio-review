"""Numerical regression tests for calendar-year LOS post-merge (no GUI)."""
import unittest
from datetime import date
import numpy as np

from satellite_studio_v4.analysis.plates import (PlateGrid, PlateInputError,
    annual_los_features, year_end_feature_indices, merge_regions, skater_regions,
    plan_plates)


def grid(values, dates, mask=None, sectors=None):
    values = np.asarray(values, float)
    if values.ndim == 2:
        values = values[:, None, :]
    return PlateGrid(values, np.ones(values.shape[1:], bool) if mask is None else mask,
        (20., 0., 288600., 0., -20., 4162500.), 'EPSG:32652', tuple(dates), 'm',
        sectors, {'component': 'LOS', 'orbit_direction': 'ASCENDING'})


def constant_annual_grid(rates, offsets=None):
    rates = np.asarray(rates, float)
    offsets = np.zeros_like(rates) if offsets is None else np.asarray(offsets, float)
    return grid([offsets+i*rates for i in range(8)], [f'{year}0101' for year in range(2019, 2027)])


class AnnualLOSTests(unittest.TestCase):
    def test_actual_year_end_selection_sorted_without_mutation(self):
        g=grid([[20.], [1.], [19.], [2.]], ['20200101','2019-01-01','20191223','20190601'])
        before=g.fingerprint()
        np.testing.assert_array_equal(year_end_feature_indices(g,2019,2020),[2,0])
        self.assertEqual(before,g.fingerprint())
        with self.assertRaisesRegex(PlateInputError,'2021'):
            year_end_feature_indices(g,2019,2021)

    def test_calendar_boundaries_interpolation_exact_dates_and_leap_year(self):
        dates=['2018-12-20','2019-01-10','2019-12-20','2020-01-10','2020-12-20','2021-01-10']
        days=np.array([(date.fromisoformat(d)-date(2019,1,1)).days for d in dates])
        g=grid(np.column_stack([days*.001,days*-.002+8]), dates)
        before=g.fingerprint();a=annual_los_features(g,2019,2020)
        np.testing.assert_allclose(a['values'][:,0],[[.365,-.730],[.366,-.732]],atol=1e-12)
        self.assertTrue(all(p['interpolated'] for p in a['metadata']['boundary_samples']))
        self.assertFalse(a['metadata']['extrapolation'])
        self.assertFalse(a['metadata']['los_to_vertical_conversion'])
        np.testing.assert_allclose(a['representative'][0],[.3655,-.731],atol=1e-12)
        self.assertEqual(before,g.fingerprint())
        exact=constant_annual_grid([0.,-.2]);b=annual_los_features(exact)
        self.assertTrue(all(not p['interpolated'] for p in b['metadata']['boundary_samples']))
        np.testing.assert_allclose(b['values'][:,0],np.tile([0.,-.2],(7,1)),atol=1e-12)

    def test_year_end_only_and_invalid_or_duplicate_dates_are_errors(self):
        g=grid(np.zeros((7,1)),[f'{y}1227' for y in range(2019,2026)])
        with self.assertRaisesRegex(PlateInputError,'Extrapolation is disabled'):
            annual_los_features(g)
        with self.assertRaisesRegex(PlateInputError,'actual YYYY-MM-DD'):
            annual_los_features(grid([[0.],[1.]],['feature1','feature2']),2019,2019)
        with self.assertRaisesRegex(PlateInputError,'unique calendar days'):
            annual_los_features(grid([[0.],[1.]],['20190101','2019-01-01']),2019,2019)
        with self.assertRaisesRegex(PlateInputError,'Invalid observation date'):
            annual_los_features(grid([[0.],[1.]],['20190230','20200101']),2019,2019)
        with self.assertRaisesRegex(PlateInputError,'ordered year range'):
            annual_los_features(constant_annual_grid([0]),2025,2019)

    def test_missing_boundary_sample_not_filled_or_silently_dropped(self):
        dates=['20181220','20190110','20191220','20200110']
        g=grid([[0.,0.],[1.,1.],[2.,np.nan],[3.,3.]],dates)
        a=annual_los_features(g,2019,2019)
        np.testing.assert_array_equal(a['support'],[[True,False]])
        self.assertTrue(np.isnan(a['representative'][0,1]))
        with self.assertRaisesRegex(PlateInputError,'1 labelled cells lack finite observations'):
            merge_regions(g,[[1,2]],start_year=2019,end_year=2019)
        # Missing unlabelled cells do not discard otherwise valid existing groups.
        result=merge_regions(g,[[1,0]],start_year=2019,end_year=2019)
        np.testing.assert_array_equal(result['labels'],[[1,0]])

    def test_annual_merge_is_independent_of_cumulative_offsets_and_selection(self):
        g=constant_annual_grid([-.1,-.1],[0.,-4.])
        original=g.values.copy();labels=np.array([[1,2]])
        a=merge_regions(g,labels,feature_indices=[0])
        b=merge_regions(g,labels,feature_indices=[6])
        self.assertEqual(len(a['groups']),1)
        np.testing.assert_array_equal(a['labels'],b['labels'])
        self.assertAlmostEqual(a['groups'][0]['mean_annual_los_m_per_year'],-.1)
        np.testing.assert_array_equal(g.values,original)
        np.testing.assert_array_equal(labels,[[1,2]])

    def test_strict_threshold_and_weighted_recalculation(self):
        at=merge_regions(constant_annual_grid([0.,.025]),[[1,2]])
        self.assertEqual(len(at['groups']),2)
        below=merge_regions(constant_annual_grid([0.,.02499]),[[1,2]])
        self.assertEqual(len(below['groups']),1)
        zero=merge_regions(constant_annual_grid([0.,0.]),[[1,2]],threshold_m=0.)
        self.assertEqual(len(zero['groups']),2)
        # A(three cells)=0, B(one)=.02, C(one)=.04. A+B first => .005;
        # C is now .035 away, so only A+B merges. Unweighted updating is wrong.
        g=constant_annual_grid([0.,0.,0.,.02,.04])
        r=merge_regions(g,[[1,1,1,2,3]])
        self.assertEqual([v['initial_labels'] for v in r['groups']],[[1,2],[3]])
        self.assertAlmostEqual(r['groups'][0]['mean_annual_los_m_per_year'],.005)
        self.assertEqual(r['steps'][0]['cell_counts_before'],[3,1])

    def test_nonadjacent_similar_groups_remain_and_sectors_do_not_merge(self):
        g=constant_annual_grid([0.,.1,.001])
        r=merge_regions(g,[[1,2,3]])
        self.assertEqual(len(r['groups']),3)
        self.assertEqual(len(r['review_required']),1)
        self.assertEqual(r['review_required'][0]['left'],[1])
        other=PlateGrid(g.values,g.valid_mask,g.transform,g.crs,g.dates,g.unit,np.array([[1,2,3]]),g.source)
        self.assertEqual(len(merge_regions(other,[[1,1,1]],threshold_m=1)['groups']),3)

    def test_existing_sse_cut_and_whole_cell_coverage_contract(self):
        g=constant_annual_grid([0.,0.,0.,.1,.1,.1])
        selected=year_end_feature_indices(g)
        r=skater_regions(g,2,selected)
        np.testing.assert_array_equal(r['labels'],[[1,1,1,2,2,2]])
        # Radius 20 covers neighbouring centres but not an adjacent 20 m cell's
        # far corners: two cells require two stations with whole-cell coverage.
        tiny=constant_annual_grid([0.,0.]);labels=np.array([[1,1]])
        centers=plan_plates(tiny,labels,radius_m=20,coverage_mode='center')
        corners=plan_plates(tiny,labels,radius_m=20,coverage_mode='cell')
        self.assertEqual(len(centers['stations']),1)
        self.assertEqual(len(corners['stations']),2)
        self.assertTrue(corners['covered'].all())
        self.assertTrue(corners['groups'][0]['minimum_proven'])


if __name__=='__main__':unittest.main()
