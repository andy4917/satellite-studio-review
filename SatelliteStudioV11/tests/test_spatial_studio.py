"""Spatial analysis studio: helpers and an offscreen SKATER → Moran → rank → coverage run."""
import os
import tempfile
import time
from datetime import date, timedelta
from types import SimpleNamespace as NS

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import numpy as np
import pytest

from satellite_studio_v4.analysis.plates import PlateGrid


def synthetic_grid(h=18, w=24, sectors=None):
    d0 = date(2019, 1, 1)
    dates = [(d0 + timedelta(days=30 * i)).isoformat() for i in range(50)]
    t = np.array([(date.fromisoformat(d) - d0).days / 365.25 for d in dates])
    yy, xx = np.mgrid[0:h, 0:w]
    rate = -0.02 - 0.05 * np.exp(-((xx - 6) ** 2 + (yy - 9) ** 2) / 20)
    values = rate[None] * t[:, None, None]
    return PlateGrid(values, np.ones((h, w), bool), (20., 0., 300000., 0., -20., 4160000.), 'EPSG:32652',
                     dates, 'm', sectors, {'path': 'synthetic.h5'})


def test_year_range_requires_bracketing_observations():
    from satellite_studio_v4.app.spatial_studio import year_range
    grid = synthetic_grid()  # 2019-01-01 … 2023-01-xx
    assert year_range(grid) == (2019, 2022)


def test_metric_grid_picks_utm_for_geographic_grid():
    from satellite_studio_v4.app.spatial_studio import metric_grid
    g = synthetic_grid()
    geo = PlateGrid(g.values, g.valid_mask, (0.0002, 0., 126.8, 0., -0.0002, 37.6), 'EPSG:4326', g.dates, 'm', None, {})
    assert metric_grid(geo).metric_crs() == 'EPSG:32652'
    assert metric_grid(g) is g


def test_plate_rates_sign_and_block():
    from satellite_studio_v4.app.spatial_studio import plate_rates
    data = dict(input_positive='down', plates=[
        dict(id='1A-01', lon=126.8, lat=37.5, records=[dict(date='2020-01-01', value_mm=0), dict(date='2021-01-01', value_mm=36.525)]),
        dict(id='2B-02', lon=126.8, lat=37.5, records=[dict(date='2020-01-01', value_mm=0)])])
    out = plate_rates(data)
    assert len(out) == 1 and out[0]['block'] == 'all'
    assert out[0]['rate'] == pytest.approx(36.525 / (366 / 365.25), rel=1e-6)


def test_studio_runs_every_function_and_reopens_saved_run():
    from PySide6.QtWidgets import QApplication, QMainWindow
    from satellite_studio_v4.app.spatial_store import SpatialStore
    from satellite_studio_v4.app import spatial_studio as st
    app = QApplication.instance() or QApplication([])

    class Flow:
        def __init__(self):
            self.store = SpatialStore(tempfile.mkdtemp())

        def enqueue(self, kind, title, payload):
            return self.store.save(kind, title, payload)['id']

        def restore_editors(self, payload):
            pass

    w = NS(v4_spatial_workflow=Flow(), v4_plate_compare=NS(settlement_state={'data': {'plates': []}}))
    win = QMainWindow(); studio = st.SpatialStudio(w, win); win.setCentralWidget(studio); win.resize(1200, 800)
    for m in studio.maps:
        m.set_basemap(False)
    win.show()

    def wait(key):
        until = time.time() + 120
        while studio._busy.get(key) and time.time() < until:
            app.processEvents(); time.sleep(.01)
        for _ in range(20):
            app.processEvents()
        assert not studio._busy.get(key), key

    assert studio.fn == 'skater' and studio.centre.currentIndex() == 0  # SKATER first, load page
    grid = synthetic_grid()
    studio.accept_grid(grid)
    sectors = np.zeros(grid.shape, int); sectors[1:17, 1:11] = 1; sectors[1:17, 13:23] = 2
    studio.accept_regions(dict(grid=grid, sectors=sectors, names={1: '1A', 2: '1B'}))
    assert studio.band.badge.text() == '미리보기'
    studio.sk_kmax.setValue(4); studio.run_skater(); wait('skater')
    assert studio.skater is not None and studio.band.badge.text() == '계산 결과'
    studio.show_function('moran')
    assert studio.mo_scope.currentData() == 'inside'
    studio.mo_max.setValue(120); studio.run_moran(); wait('moran')
    assert studio.moran['rows'][0]['radius_m'] == 20.
    studio.show_function('rank'); studio.run_rank(); wait('rank')
    assert np.nanmax(studio.rank['P']) <= 100
    studio.show_function('cover'); studio.cv_radii.setText('40, 60'); studio.run_cover(); wait('cover')
    assert [l['radius_m'] for l in studio.cover['layouts']] == [40., 60.]
    for lay in studio.cover['layouts']:
        assert lay['covered_count'] == lay['cells']
    kinds = sorted(r['kind'] for r in w.v4_spatial_workflow.store.records())
    assert kinds == ['studio_cover', 'studio_moran', 'studio_rank', 'studio_skater']
    # Reopen the saved SKATER run: its own grid/regions, labelled as a saved run.
    studio.show_function('skater')
    header, payload = w.v4_spatial_workflow.store.load(studio.history.item(0).data(256))
    studio.restore_run(header, payload)
    assert studio.band.badge.text() == '저장된 실행' and studio.skater['sweep']['k_max'] == 4
    # Compatibility surface used by navigation aliases.
    studio.set_index(2); assert studio.currentIndex() == 2
    studio.set_index(0); assert studio.currentIndex() == 0
    win.close()

def test_other_site_spatial_blocks_follow_coordinates_and_selected_area():
    from satellite_studio_v4.analysis.plates import PlateGrid
    from satellite_studio_v4.app.spatial_studio import plate_rates,metric_grid
    grid=PlateGrid(np.ones((2,2,3)),np.ones((2,3),bool),(.01,0,151,0,-.01,-33),
                   'EPSG:4326',['20230401','20240401'],'m')
    assert metric_grid(grid).metric_crs()=='EPSG:32756'
    sectors=np.array([[6,8,0],[6,8,0]])
    records=[dict(date='2023-04-01',value_mm=0),dict(date='2023-05-01',value_mm=200,actual=False),
             dict(date='2024-04-01',value_mm=-12)]
    data=dict(input_positive='up',plates=[dict(id=key,lon=x,lat=-33.005,records=records)
              for key,x in [('Q',151.005),('Q-27',151.015),('独立点',151.025)]])
    pts=plate_rates(data,grid=grid,sectors=sectors)
    assert [(p['id'],p['block']) for p in pts]==[('Q',6),('Q-27',8)]
    assert [p['id'] for p in plate_rates(data,grid=grid,sectors=sectors,blocks=[8])]==['Q-27']
    assert len(plate_rates(data))==3 and pts[0]['rate']==pytest.approx(12*365.25/366)


def test_skater_split_objective_and_calendar_rank_presets():
    from PySide6.QtWidgets import QApplication
    from satellite_studio_v4.app.period_settings import PeriodSettings
    from satellite_studio_v4.analysis.calendar_series import windows
    from satellite_studio_v4.analysis.landfill_design import skater_sweep
    import numpy as np
    app=QApplication.instance() or QApplication([])
    dates=('2023-03-07','2024-01-01','2024-02-01','2024-03-01','2025-01-01','2025-04-13')
    for key in ('skater','rank'):
        control=PeriodSettings(key)
        control.bind(dates)
        assert control.year.currentData()=='all' and control.unit.currentData()=='annual'
        for year,unit in [('all','annual'),('all','monthly'),(2024,'monthly')]:
            control.year.setCurrentIndex(control.year.findData(year))
            if year=='all':control.unit.setCurrentIndex(control.unit.findData(unit))
            assert control.unit.isEnabled()==(year=='all')
            for quantity in ('change','cumulative'):
                control.quantity.setCurrentIndex(control.quantity.findData(quantity))
                cfg=control.config()
                intervals=windows(dates,cfg)
                assert bool(intervals)
                if year==2024:
                    assert len(intervals)==12 and str(intervals[-1][2])=='2025-01-01'
                    assert cfg['start']=='2024-01-01'
                control.restore(cfg)
                assert control.config()==cfg
        control.close()
    # A flat connection metric yields a fixed tree. Different cut vectors
    # must change both the split point and the value reported as T(1).
    tree=np.zeros((1,1,4));sectors=np.ones((1,4),int)
    for cut,expected in [([0,0,0,4],[1,1,1,2]),([0,4,4,4],[1,2,2,2])]:
        sweep=skater_sweep(tree,sectors,2,cut_features=np.array(cut).reshape(1,1,4))
        assert sweep['labels'][2][0].tolist()==[1000+i for i in expected]
        assert sweep['T']==[12.,0.]
