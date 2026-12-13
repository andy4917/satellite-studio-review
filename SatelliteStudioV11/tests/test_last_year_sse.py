import unittest
import numpy as np
from satellite_studio_v4.analysis.plates import PlateGrid, PlateInputError, skater_regions, merge_regions, last_year_los_features
from satellite_studio_v4.app.plate_edit import group_regions


def grid(values, dates=('20230101','20240101','20250101','20260101')):
    a=np.asarray(values,float)[:,None,:]
    return PlateGrid(a,np.ones(a.shape[1:],bool),(20,0,0,0,-20,100),'EPSG:32652',dates,'m')


class LastYearTests(unittest.TestCase):
    def test_sse_cut_uses_last_year_not_large_cumulative_offsets(self):
        g=grid([[0,20,20,20],[0,20,20,20],[0,20,20,20],[0,20,20.1,20.1]])
        r=group_regions(g,2,start_year=2023,end_year=2025)
        np.testing.assert_array_equal(r['labels'],[[1,1,2,2]])
        self.assertAlmostEqual(r['metadata']['sse_total_m2'],0.)
        cut=r['metadata']['sectors'][0]['cuts'][0]
        self.assertEqual(cut['edge'],[1,2])
        self.assertAlmostEqual(cut['sse_reduction_m2'],.01)

    def test_earlier_years_cannot_cancel_last_year_merge_difference(self):
        g=grid([[0,0],[0,-.2],[0,-.1],[0,0]])
        r=merge_regions(g,[[1,2]],start_year=2023,end_year=2025)
        self.assertEqual(len(r['groups']),2)
        self.assertEqual(r['metadata']['years'],[2025])
        self.assertAlmostEqual(r['groups'][1]['mean_annual_los_m_per_year'],.1)
        earlier=merge_regions(g,[[1,2]],start_year=2023,end_year=2023)
        self.assertAlmostEqual(earlier['groups'][1]['mean_annual_los_m_per_year'],-.2)

    def test_selected_mst_dates_do_not_change_last_year_statistic(self):
        g=grid([[0,10],[0,12],[0,14],[0,14.01]])
        a=group_regions(g,1,feature_indices=[0],start_year=2023,end_year=2025)
        b=group_regions(g,1,feature_indices=[2],start_year=2023,end_year=2025)
        self.assertAlmostEqual(a['metadata']['sse_total_m2'],.00005)
        self.assertEqual(a['metadata']['sse_total_m2'],b['metadata']['sse_total_m2'])
        self.assertEqual(a['groups'][0]['annual_years'],[2025])
        np.testing.assert_array_equal(a['groups'][0]['mean_timeseries_m'],g.values.mean(axis=(1,2)))

    def test_missing_final_boundary_fails_even_without_merge(self):
        g=grid([[0,0],[0,1],[0,2]],('20230101','20240101','20250101'))
        with self.assertRaisesRegex(PlateInputError,'Extrapolation is disabled'):
            group_regions(g,1,feature_indices=[0],start_year=2023,end_year=2025)

    def test_missing_earlier_annual_boundary_is_irrelevant(self):
        g=grid([[0,0],[0,.01]],('20250101','20260101'))
        a=last_year_los_features(g,2019,2025)
        np.testing.assert_allclose(a['values'],[[[0,.01]]])

    def test_nan_final_value_is_not_zero_filled(self):
        g=grid([[0,0],[0,0],[0,0],[.01,np.nan]])
        r=skater_regions(g,1,[0],start_year=2023,end_year=2025)
        np.testing.assert_array_equal(r['labels'],[[1,0]])
        with self.assertRaises(PlateInputError):
            group_regions(g,1,feature_indices=[0],initial_labels=[[1,1]],start_year=2023,end_year=2025)


if __name__=='__main__':unittest.main()
