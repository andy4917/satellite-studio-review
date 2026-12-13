"""Landfill network-design calculations (paper procedure) against brute force."""
import itertools
import math
import unittest

import numpy as np

from satellite_studio_v4.analysis.plates import PlateGrid
from satellite_studio_v4.analysis import landfill_design as ld


def brute_moran(values, domain, cell, radius, inner, shape):
    h, w = values.shape
    pts = [(r, c) for r in range(h) for c in range(w) if domain[r, c]]
    nb = {}
    for p in pts:
        lst = []
        for q in pts:
            if p == q:
                continue
            dr, dc = (q[0] - p[0]) * cell, (q[1] - p[1]) * cell
            d = math.hypot(dr, dc) if shape == 'circle' else max(abs(dr), abs(dc))
            if inner + 1e-9 < d <= radius + 1e-9:
                lst.append(q)
        nb[p] = lst
    part = [p for p in pts if nb[p]]
    x = np.array([values[p] for p in part]); mean = x.mean(); z = {p: values[p] - mean for p in part}
    num = sum(z[p] * np.mean([z[q] for q in nb[p]]) for p in part)
    den = sum(z[p] ** 2 for p in part)
    return num / den, len(part)


def make_grid(values, valid=None, sectors=None, dates=None):
    values = np.asarray(values, float)
    if values.ndim == 2:
        values = values[None]
    t = values.shape[0]
    dates = dates or [f'{2019 + i}-06-01' for i in range(t)]
    valid = np.ones(values.shape[1:], bool) if valid is None else valid
    return PlateGrid(values, valid, (20., 0., 300000., 0., -20., 4160000.), 'EPSG:32652', dates, 'm', sectors, {})


class DistanceMoranTests(unittest.TestCase):
    def setUp(self):
        rng = np.random.default_rng(3)
        yy, xx = np.mgrid[0:14, 0:16]
        self.values = np.sin(xx / 3.) + np.cos(yy / 4.) + rng.normal(0, .3, xx.shape)
        self.domain = np.ones(xx.shape, bool); self.domain[:3, :5] = False; self.domain[9, 9] = False
        self.domain[13, 15] = True

    def test_matches_brute_force_all_definitions(self):
        for shape, mode in itertools.product(('circle', 'square'), ('cumulative', 'band')):
            res = ld.distance_moran(self.values, self.domain, (20., 20.), shape=shape, mode=mode, step=20., maximum=100.)
            for row in res['rows']:
                inner = row['radius_m'] - 20. if mode == 'band' else 0.
                I, n = brute_moran(self.values, self.domain, 20., row['radius_m'], inner, shape)
                self.assertEqual(row['n'], n, (shape, mode, row['radius_m']))
                self.assertAlmostEqual(row['I'], I, places=10)

    def test_crossing_and_scatter_slope(self):
        res = ld.distance_moran(self.values, self.domain, (20., 20.), shape='circle', mode='cumulative', step=20., maximum=200.)
        first = next(r['radius_m'] for r in res['rows'] if r['I'] < .5)
        self.assertEqual(res['crossing_m'], first)
        at = ld.moran_at(self.values, self.domain, (20., 20.), 60., shape='circle', mode='cumulative')
        slope = float(at['z'] @ at['lag'] / (at['z'] @ at['z']))
        self.assertAlmostEqual(slope, at['I'], places=10)

    def test_band_excludes_reference_without_neighbours(self):
        domain = np.zeros((5, 5), bool); domain[0, 0] = domain[0, 1] = domain[4, 4] = domain[0, 2] = True
        vals = np.arange(25, dtype=float).reshape(5, 5)
        res = ld.distance_moran(vals, domain, (20., 20.), shape='circle', mode='band', step=20., maximum=20.)
        self.assertEqual(res['rows'][0]['n'], 3)
        self.assertEqual(res['rows'][0]['excluded'], 1)

    def test_neighbour_cells_paper_figure_counts(self):
        dom = np.ones((41, 41), bool); ref = 20 * 41 + 20
        used, out = ld.neighbour_cells(dom, (20., 20.), ref, 120., shape='square', mode='cumulative')
        self.assertEqual(int(used.sum()), 13 * 13 - 1)
        used, _ = ld.neighbour_cells(dom, (20., 20.), ref, 120., shape='square', mode='band')
        self.assertEqual(int(used.sum()), 13 * 13 - 11 * 11)
        dom[:, :20] = False
        used, out = ld.neighbour_cells(dom, (20., 20.), ref, 100., shape='circle', mode='band')
        self.assertTrue(out.any() and not (used & ~dom).any() and not (out & dom).any())


class SkaterRankCoverageTests(unittest.TestCase):
    def test_skater_splits_two_histories_and_sse_decreases(self):
        h, w = 6, 10
        sectors = np.zeros((h, w), int); sectors[:, :5] = 1; sectors[:, 5:] = 2
        feats = np.zeros((3, h, w))
        feats[:, :, 2:5] = np.array([1., 2., 3.])[:, None, None]
        feats[:, :3, 5:] = np.array([0., 5., 9.])[:, None, None]
        sweep = ld.skater_sweep(feats, sectors, k_max=3)
        lab2 = sweep['labels'][2]
        self.assertEqual(len(np.unique(lab2[:, :2])), 1); self.assertNotEqual(lab2[0, 0], lab2[0, 3])
        self.assertEqual(set(np.unique(lab2[:, :5]) // 1000), {1})
        self.assertAlmostEqual(sweep['T'][1], 0.)
        self.assertTrue(all(a >= b - 1e-12 for a, b in zip(sweep['T'], sweep['T'][1:])))
        mixed = ld.compose_labels(sweep, 1, {2: 2})
        self.assertEqual(len(np.unique(mixed[:, :5])), 1); self.assertEqual(len(np.unique(mixed[:, 5:])), 2)

    def test_ranks_direction_ties_and_median(self):
        sectors = np.array([[1, 1, 1, 1]])
        annual = np.array([[[4., 2., 2., 1.]], [[1., 2., 3., 4.]], [[4., 3., 2., 1.]]])
        P, S = ld.block_ranks(annual, sectors)
        np.testing.assert_allclose(P[0, 0], [25., 62.5, 62.5, 100.])
        np.testing.assert_allclose(S[0], np.median(P[:, 0, :], axis=0))
        lab = np.array([[1, 1, 2, 2]])
        diff = ld.pair_rank_differences(S, lab, sectors)[1]
        self.assertEqual(diff['interior']['pairs'], 2); self.assertEqual(diff['boundary']['pairs'], 1)

    def test_representative_closest_to_mean_with_tie_rule(self):
        lab = np.array([[1, 1, 1, 2]]); a = np.array([[1., 3., 5., 9.]])
        reps = ld.representatives(lab, a)
        self.assertEqual(reps[1]['cell'], 1); self.assertEqual(reps[2]['cell'], 3)
        reps = ld.representatives(np.array([[1, 1]]), np.array([[1., 3.]]))
        self.assertEqual(reps[1]['cell'], 0)

    def test_coverage_fixed_representatives_and_minimum(self):
        h, w = 8, 8
        sectors = np.ones((h, w), int)
        grid = make_grid(np.zeros((2, h, w)), sectors=sectors, dates=['2019-01-01', '2020-01-01'])
        labels = np.full((h, w), 1001)
        reps = {1001: dict(cell=0)}
        out = ld.coverage_layout(grid, labels, reps, 45.)
        self.assertEqual(out['covered_count'], h * w)
        self.assertIn(0, out['representatives'])
        self.assertTrue(out['minimum_proven'])
        # 45 m covers a 3x3 block around a centre (corners at 10√... ≤ 45): verify the
        # four-corner rule on the representative directly.
        self.assertTrue(out['initially_covered'][1, 1]); self.assertFalse(out['initially_covered'][2, 2])
        self.assertGreaterEqual(len(out['supplementary']), 1)

    def test_velocity_and_annual(self):
        dates = ['2019-01-01', '2019-07-02', '2020-01-01', '2020-07-01', '2021-01-01', '2021-07-02', '2022-01-01']
        from datetime import date
        days = np.array([(date.fromisoformat(d) - date(2019, 1, 1)).days for d in dates]) / 365.25
        vals = (-0.1 * days)[:, None, None] * np.ones((1, 2, 2))
        grid = make_grid(vals, dates=dates, sectors=np.ones((2, 2), int))
        v, _ = ld.los_velocity(grid)
        np.testing.assert_allclose(v, -0.1, atol=1e-9)
        annual, meta = ld.annual_displacement(grid, 2019, 2021)
        self.assertTrue(np.all(annual > 0))  # away-positive: subsidence-like negative LOS becomes positive

    def test_plate_moran_within_block_only(self):
        xy = np.array([[0, 0], [30, 0], [60, 0], [0, 1000], [30, 1000]], float)
        vals = np.array([1., 2., 3., 10., 11.]); blocks = np.array(['1A', '1A', '1A', '2B', '2B'])
        res = ld.plate_moran(xy, vals, blocks, [40.], permutations=0)
        row = res['rows'][0]
        self.assertEqual(row['n'], 5); self.assertEqual(row['pairs'], 3)
        res = ld.plate_moran(xy, vals, blocks, [40.], permutations=99, restricted=True, seed=1)
        self.assertTrue(0 < res['rows'][0]['p'] <= 1)


if __name__ == '__main__':
    unittest.main()


def test_radius_increment_independent_of_band_width():
    values = np.random.default_rng(83).normal(size=(19,21))
    valid = np.ones(values.shape, bool)
    for width in (10., 45.):
        result = ld.distance_moran(values, valid, (20.,20.), step=20., width=width, maximum=80., mode='band')
        assert [r['radius_m'] for r in result['rows']] == [20,40,60,80]
        for row in result['rows']:
            r = row['radius_m']
            assert row['inner_m'] == max(0,r-width)
            live = ld.moran_at(values, valid, (20.,20.), r, step=20., width=width, mode='band')
            assert np.isclose(live['I'],row['I'])
            used,_ = ld.neighbour_cells(valid,(20.,20.),9*21+10,r,step=20.,width=width,mode='band')
            y,x = np.indices(valid.shape)
            d = np.hypot((x-10)*20,(y-9)*20)
            np.testing.assert_array_equal(used,(d>max(0,r-width))&(d<=r))
