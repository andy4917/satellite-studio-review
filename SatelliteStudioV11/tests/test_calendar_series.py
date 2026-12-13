import numpy as np
import pytest
from satellite_studio_v4.analysis.calendar_series import Series, day, windows
from satellite_studio_v4.analysis.slope_model import SlopeSource, slope_epochs, sample_slope
from satellite_studio_v4.app.plate_insar_comparison import paired_series
from satellite_studio_v4.analysis.plates import PlateGrid


def config(unit, quantity, **extra):
    return dict(start='2024-01-01', end='2025-01-01', unit=unit, quantity=quantity, gap=0, minimum=3, **extra)


def test_monthly_change_cumulative_velocity_and_observed_regression():
    dates = ['2023-12-29','2024-03-07','2024-11-09','2025-01-06']
    elapsed = np.array([int((day(d)-day('2024-01-01')).astype(int)) for d in dates])
    series = Series(dates, 2*elapsed+5)
    cfg = config('monthly','change')
    feb = windows(dates,cfg)[1]
    assert series.evaluate(feb,cfg) == pytest.approx(58)
    assert series.evaluate(feb,dict(cfg,quantity='cumulative')) == pytest.approx(120)
    assert series.evaluate(feb,dict(cfg,quantity='rate')) == pytest.approx(730.5)
    assert np.isnan(series.evaluate(feb,dict(cfg,gap=2)))
    total=config('total','ols')
    assert np.isnan(series.evaluate(windows(dates,total)[0],total))
    assert series.evaluate(windows(dates,total)[0],dict(total,minimum=2)) == pytest.approx(730.5)
    for unit,n in [('monthly',12),('quarterly',4),('weekly',52),('annual',1)]:
        assert len(windows(dates,config(unit,'change'))) == n
    assert [a for a,_,_ in windows(['2024-01-01','2024-12-30','2025-01-01'],config('observed','stored'))]==[2024]


def test_shared_alignment_and_unavailable_months():
    dates=['2023-12-25','2024-07-06','2025-01-08']
    field_dates=['2023-12-15','2024-02-25','2024-09-01','2025-01-10']
    elapsed=lambda ds:np.array([(day(d)-day('2024-01-01')).astype(int) for d in ds])
    grid=PlateGrid(-.0005*elapsed(dates)[:,None,None],np.ones((1,1),bool),(1,0,100,0,-1,36),'EPSG:4326',dates,'m')
    data={'plates':[dict(id='測点',lon=100.5,lat=35.5,records=[dict(date=d,value_mm=float(v)) for d,v in zip(field_dates,elapsed(field_dates))])]}
    period=(day('2024-01-01'),day('2025-01-01'))
    for align in ('monthly','actual'):
        result=paired_series(grid,data,60,period,config('monthly','cumulative',alignment=align))['測点']
        assert len(result['years'])==12
        np.testing.assert_allclose(result['years']['2024-02'],[60,60])
    assert not paired_series(grid,data,60,period,config('monthly','change',alignment='annual'))['測点']['years']
    rates=paired_series(grid,data,60,period,config('annual','rate',alignment='annual'))['測点']['years'][2024]
    np.testing.assert_allclose(rates,[10,10])


def test_slope_uses_displacement_and_propagates_missing_cells():
    dates=('20240101','20240702','20250101')
    source=SlopeSource(np.array([[[0.,0.]],[[183.,np.nan]],[[366.,3.]]]),dates,(20,0,300000,0,-20,4150000),'EPSG:32652')
    cfg=config('monthly','cumulative')
    epochs=slope_epochs(dates,cfg)
    result=sample_slope(source,cfg,epochs)
    assert len(epochs)==13
    assert result.up[2,0,0]==pytest.approx(60)
    assert not result.valid_mask[2,0,1]
    assert source.up.shape[0]==3



def test_calendar_inputs_for_spatial_statistics(tmp_path):
    import h5py
    from satellite_studio_v4.platform.spatial.data import load_layer
    from satellite_studio_v4.platform.spatial.registry import execute
    from satellite_studio_v4.platform.spatial.readiness import defaults,check
    ds=['20240101','20240702','20250101']
    plane=np.arange(16,dtype=float).reshape(4,4)
    path=tmp_path/'timeseries.h5'
    with h5py.File(path,'w') as f:
        f.attrs.update(UNIT='m',FILE_TYPE='timeseries',X_FIRST=300000.,Y_FIRST=4150000.,
                       X_STEP=20.,Y_STEP=-20.,X_UNIT='meters',Y_UNIT='meters',EPSG=32652)
        f['date']=np.asarray(ds,dtype='S8')
        f['timeseries']=np.stack([0*plane,183*plane,366*plane])
    layer=load_layer(str(path),'timeseries')
    cfg=config('monthly','cumulative',selected='2024-02')
    for method in ('S008','S057'):
        params=dict(defaults(method,layer),calendar=cfg)
        assert check(method,layer,params)[0]=='AVAILABLE'
        out,stats=execute(method,layer,params)
        if method=='S008':
            np.testing.assert_allclose(out.values,60*plane)
        else:
            assert len(stats['report']['rows'])==12
            assert all(np.isfinite(row['I']) for row in stats['report']['rows'])
