"""V11 regression checks for the time base, catalog and shutdown."""
from types import SimpleNamespace
import numpy as np
import pytest
from satellite_studio_v4.analysis.plates import PlateGrid
from satellite_studio_v4.app.plate_insar_comparison import paired_series


def test_ground_ols_uses_the_selected_common_acquisitions():
    dates=('2020-01-01','2020-03-01','2020-04-10')
    grid=PlateGrid(np.array([[[0.]], [[-.020]], [[-.050]]]),np.ones((1,1),bool),
                   (1,0,100,0,-1,36),'EPSG:4326',dates,'m')
    survey=[(dates[0],0),('2020-01-11',100),(dates[1],40),(dates[2],100)]
    data=dict(input_positive='down',plates=[dict(id='A',lon=100.5,lat=35.5,
              records=[dict(date=d,value_mm=mm) for d,mm in survey])])
    cfg=dict(start=dates[0],end=dates[-1],unit='total',quantity='ols',minimum=3,gap=0)
    def slopes(alignment):
        pairs=paired_series(grid,data,60,config=dict(cfg,alignment=alignment))
        return next(iter(pairs['A']['years'].values()))
    assert slopes('actual')[0]==pytest.approx(4.942084942)
    np.testing.assert_allclose(slopes('satellite'),[9.736842105,9.736842105])


def test_catalog_disables_installer_and_connect_buttons():
    from satellite_studio_v4.core.main_window import MainWindow
    from satellite_studio_v4.app.engine_install import install_from_ui
    class Flag:
        def setEnabled(self,state):
            self.enabled=state
    w=SimpleNamespace(job=SimpleNamespace(active=False),preparing=False,checking=False,
                      catalog_loading=True,report=None,validated=None,python=None)
    for name in ('validate_button','start','area_button','clear_area_button','check',
                 'install_button','stop','engine_connect_button','python_path'):
        setattr(w,name,Flag())
    w.refresh_buttons=lambda:MainWindow.refresh_buttons(w)
    w.refresh_buttons()
    assert not w.install_button.enabled and not w.engine_connect_button.enabled
    install_from_ui(w)
    assert not w.preparing and not w.install_button.enabled
    w.catalog_loading=False
    w.refresh_buttons()
    assert w.install_button.enabled and w.engine_connect_button.enabled


def test_save_close_timeout_starts_after_last_pending_write(monkeypatch):
    from satellite_studio_v4.app import shutdown
    from satellite_studio_v4.platform import persistence
    from unittest.mock import Mock
    flow=SimpleNamespace(writer=object(),queue=[])
    w=SimpleNamespace(v4_spatial_workflow=flow,busy=lambda:True)
    req=SimpleNamespace(window=SimpleNamespace(state=Mock()),started=0,workspaces=[w])
    now=[9.1]
    monkeypatch.setattr(shutdown.time,'monotonic',lambda:now[0])
    monkeypatch.setattr(persistence,'pending',lambda:False)
    terminate=Mock()
    monkeypatch.setattr(shutdown,'terminate_owned_process',terminate)
    shutdown.CloseRequest.poll(req)
    flow.writer=None
    now[0]=9.3
    shutdown.CloseRequest.poll(req)
    terminate.assert_not_called()
    now[0]=18.
    shutdown.CloseRequest.poll(req)
    terminate.assert_called_once()
