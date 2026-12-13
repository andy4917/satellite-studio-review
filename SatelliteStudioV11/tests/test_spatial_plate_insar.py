"""Signs, common periods, angle masking and group membership of the V10 comparison."""
from types import SimpleNamespace
import numpy as np
import pytest

from satellite_studio_v4.analysis.plates import PlateGrid
from satellite_studio_v4.app import plate_insar_comparison as comparison


def example():
    days=np.array(['2019-01-01','2020-01-01','2021-01-01'],dtype='datetime64[D]')
    elapsed=(days-days[0]).astype(int)
    grid=PlateGrid(-elapsed[:,None,None]*.0005*np.ones((1,2,2)),np.ones((2,2),bool),
                   (1,0,100,0,-1,36),'EPSG:4326',tuple(map(str,days)),'m')
    records=[dict(date=str(day),value_mm=100+value) for day,value in zip(days,elapsed)]
    data=dict(input_positive='down',plates=[dict(id='A',lon=100.5,lat=35.5,records=records),
              dict(id='B',lon=101.5,lat=34.5,records=records),dict(id='outside',lon=102,lat=35,records=records)])
    return grid,data


def test_colocated_rates_leap_years_and_no_extrapolation():
    grid,data=example()
    result=comparison.paired_series(grid,data,60)
    assert set(result)=={'A','B'}
    assert set(result['B']['years'])=={2019,2020}
    for rates in result['B']['years'].values():
        np.testing.assert_allclose(rates,[10,10])
    assert (result['B']['row'],result['B']['col'])==(1,1)
    np.testing.assert_allclose(result['A']['vertical'],result['A']['ground'])
    result=comparison.paired_series(grid,data,60,(np.datetime64('2019-06-01'),np.datetime64('2021-01-01')))
    assert set(result['A']['years'])=={2020}
    assert result['A']['start']==np.datetime64('2019-06-01')
    grid.source={'component':'east'}
    with pytest.raises(ValueError,match='LOS'):
        comparison.paired_series(grid,data,60)


def test_comparison_widget_and_group_overlay(monkeypatch):
    from PySide6.QtWidgets import QApplication,QMainWindow
    from satellite_studio_v4.app.spatial_studio import SpatialStudio
    app=QApplication.instance() or QApplication([])
    grid,data=example()
    w=SimpleNamespace(v4_palette=SimpleNamespace(settlement_state={'data':data}))
    window=QMainWindow()
    studio=SpatialStudio(w,window)
    window.setCentralWidget(studio)
    window.show()
    try:
        studio.grid=grid
        monkeypatch.setattr(comparison,'mean_angle',lambda grid:(60,'격자 평균'))
        studio.show_function('comparison')
        app.processEvents()
        panel=studio.comparison_page
        panel.calculate.click()
        assert [len(axis.lines) for axis in panel.figures[0].axes]==[1,2]
        assert panel.year_table.rowCount()==2 and panel.series_table.rowCount()==3
        from PySide6.QtCore import QDate
        panel.start_date.setDate(QDate(2020,1,1))
        assert not panel.export.isEnabled()
        panel.calculate.click()
        assert panel.year_table.rowCount()==1 and panel.series_table.rowCount()==2
        assert panel.year_table.item(0,0).text()=='2020'
        assert list(panel.figures[1].axes[0].lines[0].get_xdata())==[2020]
        assert panel.series_table.item(0,0).text()=='2020-01-01'
        panel.end_date.setDate(QDate(2020,1,1))
        panel.calculate.click()
        assert panel.year_table.rowCount()==panel.series_table.rowCount()==0
        assert not panel.figures[0].axes[0].lines and not panel.export.isEnabled()
        panel.end_date.setDate(QDate(2021,1,1))
        panel.calculate.click()
        assert panel.angle.value()==60 and not panel.angle.isEnabled()
        assert panel.year_table.item(0,5).text()=='0.000'
        studio.skater={'features':grid.values,'params':{'feature_dates':grid.dates},'sweep':{'T':[1]}}
        labels=np.array([[1001,1001],[1002,1002]])
        for group,pid in ((1001,'A'),(1002,'B')):
            studio.selected_group=group
            studio._skater_figure(labels)
            lines=[line for line in studio.figure.axes[-1].lines if line.get_label().startswith('실측 ')]
            assert len(studio.figure.axes)==2 and [line.get_label() for line in lines]==[f'실측 {pid} (상향 +)']
            plate=next(p for p in data['plates'] if p['id']==pid)
            np.testing.assert_allclose(lines[0].get_ydata(),[-r['value_mm'] for r in plate['records']])
        w.v4_palette.settlement_state={'data':{}}
        studio._skater_figure(labels)
        assert len(studio.figure.axes)==2
    finally:
        window.close()
