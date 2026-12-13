"""Regression and independent numerical checks for the v11 spatial studio."""
import os
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import h5py
import numpy as np
import pytest

from satellite_studio_v4.analysis import landfill_design as ld
from satellite_studio_v4.analysis.plates import PlateGrid, PlateInputError


def sample_grid():
    dates = ["2021-01-01", "2021-07-01", "2022-01-01", "2023-01-01"]
    rates = np.array([[.01, .01, .02, .02, .09, .09, .09]])
    series = rates * np.array([0., .5, 1., 2.])[:, None, None]
    return PlateGrid(series, np.ones(rates.shape, bool), (20., 0., 300000., 0., -20., 4150000.),
                     "EPSG:32652", dates, "m")


def test_unavailable_k_and_changing_only_one_block():
    x = np.array([[[0., 10., 20., 40.]]])
    sweep = ld.skater_sweep(x, np.array([[1, 1, 2, 2]]), 4)
    assert sweep["k_max"] == 2
    assert ld.selected_sse(sweep, 1) == 250
    assert ld.selected_sse(sweep, 1, {2: 2}) == 50
    split = ld.skater_sweep(np.array([[[1., np.nan, 3.]]]), np.ones((1, 3)), 3)
    assert split["k_min"] == split["k_max"] == 2
    assert list(split["labels"]) == [2] and split["T"] == [None, 0]
    with pytest.raises(PlateInputError):
        ld.compose_labels(split, 1)


def test_missing_representative_blocks_entire_cover():
    with pytest.raises(PlateInputError):
        ld.representatives([[1, 1, 2, 2]], [[0., 1., np.nan, np.nan]])
    grid = sample_grid()
    labels = np.full(grid.shape, 1001)
    with pytest.raises(PlateInputError):
        ld.coverage_layout(grid, labels, {}, 60)


def test_undefined_constant_and_inclusive_permutation_ties():
    xy = np.column_stack([np.arange(4), np.zeros(4)])
    row = ld.plate_moran(xy, np.ones(4), np.ones(4), [1.])["rows"][0]
    assert row["I"] is None and row["p"] is None
    row = ld.plate_moran(xy, [1, 2, 3, 4], np.ones(4), [1.])["rows"][0]
    assert row["I"] == pytest.approx(.4)
    assert row["inference"] == "Monte Carlo +1" and row["draws"] == 999
    # Independent integer formulation: W scaled by 2, centered values by 2.
    w2 = np.array([[0, 2, 0, 0], [1, 0, 1, 0], [0, 1, 0, 1], [0, 0, 2, 0]])
    centered = np.array([-3, -1, 1, 3])
    rng = np.random.default_rng(0)
    simulated = np.stack([rng.permutation(centered) for _ in range(999)])
    upper = ((simulated @ w2) * simulated).sum(1) >= centered @ w2 @ centered
    assert row["p"] == (1 + upper.sum()) / 1000


def test_hidden_spatial_statistics(tmp_path):
    from satellite_studio_v4.platform.spatial import registry
    from satellite_studio_v4.platform.spatial.data import load_layer
    path = str(tmp_path / "layer.h5")
    with h5py.File(path, "w") as f:
        f.attrs.update(EPSG=32652, X_FIRST=300000, Y_FIRST=4150000, X_STEP=1, Y_STEP=-1,
                       X_UNIT="m", Y_UNIT="m", UNIT="m")
        f["velocity"] = np.array([[1., 2., 3., 4.]])
    layer = load_layer(path, "velocity")
    _, res = registry.execute("S047", layer, dict(normalization="row", secondary_path=path, permutations=999, seed=0))
    assert res["report"]["p_upper"] == pytest.approx(.296)
    _, res = registry.execute("S056", layer, dict(normalization="row", clusters=3))
    assert res["report"]["eigen_residual_norm"] < 1.e-12
    for key, values in res["arrays"].items():
        if key.startswith("map_eigenvector"):
            assert abs(values.mean()) < 1.e-12 and values.std() > 0
    _, res = registry.execute("S072", layer, dict(radii="1", angle=90, tolerance_angle=20))
    assert all("error" in row and row["angle"] == 90 for row in res["report"]["rows"][-2:])
    _, res = registry.execute("S072", layer, dict(radii="1", angle=0, tolerance_angle=20))
    assert all(row["weights"]["edges"] == 6 for row in res["report"]["rows"][-2:])


@pytest.fixture
def studio(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QApplication, QMainWindow
    from satellite_studio_v4.app.spatial_store import SpatialStore
    from satellite_studio_v4.app.spatial_studio import SpatialStudio
    from satellite_studio_v4.core import jobs
    app = QApplication.instance() or QApplication([])
    win = QMainWindow()
    pending = []

    def finish():
        work, ok, bad = pending.pop(0)
        try:
            result = work()
        except Exception as exc:
            bad(str(exc))
        else:
            ok(result)

    store = SpatialStore(tmp_path)
    flow = SimpleNamespace(store=store, enqueue=lambda k, t, p: store.save(k, t, p)["id"])
    st = SpatialStudio(SimpleNamespace(v4_spatial_workflow=flow), win)
    for m in st.maps:
        m.set_basemap(False)
    grid = sample_grid()
    st.accept_regions(dict(grid=grid, sectors=np.ones(grid.shape, int)))
    monkeypatch.setattr(jobs, "background", lambda work, ok, bad: pending.append((work, ok, bad)))
    st.run_skater()
    finish()
    assert st.skater is not None, st.status.text()
    yield st, store, pending, finish
    win.close()
    app.processEvents()


def test_skater_restore_and_plate_source(studio):
    st, store, pending, finish = studio
    old = st._labels_for(st.skater)[0]
    st.restore_run(*store.load(store.records()[0]["id"]))
    assert st.sk_k.isEnabled()
    np.testing.assert_equal(st._labels_for(st.skater)[0], old)
    assert st.cv_radii.text() == "80, 100, 140"
    st.show_function("moran")
    st.mo_shape.setCurrentIndex(st.mo_shape.findData("square"))
    st.mo_source.setCurrentIndex(st.mo_source.findData("plates"))
    assert st._moran_params()["shape"] == "circle"


def test_latest_radius_wins_and_running_cover_keeps_its_provenance(studio):
    st, store, pending, finish = studio
    def save(title, value):
        return store.save("studio_moran", title, dict(grid=st.grid, region=st._region_snapshot(),
                                                      crossing_m=value))["id"]
    a, b, missing = save("A", 40), save("B", 60), save("Missing", None)
    st.show_function("cover")
    choose = lambda rid: st.cv_rsource.setCurrentIndex(st.cv_rsource.findData(rid))
    choose(a)
    choose(b)
    assert not st.cv_run.isEnabled() and st.cv_radii.text() == ""
    finish()
    assert not st.cv_run.isEnabled() and st.cv_radii.text() == ""
    finish()
    assert st.cv_run.isEnabled() and st.cv_radii.text() == "60"
    st.run_cover()
    choose(a)
    finish()
    saved = next(r for r in store.records() if r["kind"] == "studio_cover")
    params = store.load(saved["id"])[1]["params"]
    assert params["radii"] == [60] and params["radius_source_id"] == b and params["radius_source_title"] == "B"
    finish()
    assert st.cv_radii.text() == "40"
    choose(missing)
    finish()
    assert st.cv_rsource.currentData() == "manual"
    assert st.cv_radii.isEnabled() and not st.cv_radii.text() and not st.cv_run.isEnabled()
    st.run_cover()
    assert not pending
    assert len([r for r in store.records() if r["kind"] == "studio_cover"]) == 1
    st.cv_radii.setText("30")
    assert st.cv_run.isEnabled()
    choose(a)
    choose("manual")
    finish()
    assert st.cv_radii.isEnabled() and not st.cv_radii.text()


def test_different_region_and_changed_grid_reject_stale_radius(studio):
    st, store, pending, finish = studio
    mismatch = dict(st._region_snapshot(), sectors=np.zeros(st.grid.shape, int))
    bad = store.save("studio_moran", "M", dict(grid=st.grid, region=mismatch, crossing_m=40))["id"]
    old = store.save("studio_moran", "A", dict(grid=st.grid, region=st._region_snapshot(), crossing_m=60))["id"]
    st.show_function("cover")
    st.cv_rsource.setCurrentIndex(st.cv_rsource.findData(bad))
    finish()
    assert not st.cv_run.isEnabled() and st.cv_rsource.currentData() == "manual"
    st.cv_rsource.setCurrentIndex(st.cv_rsource.findData(old))
    st.accept_grid(sample_grid())
    finish()
    assert not st.cv_run.isEnabled() and st.cv_rsource.currentData() == "manual"
    assert not st.cv_radii.text()
    assert not any(record["kind"] == "studio_cover" for record in store.records())

