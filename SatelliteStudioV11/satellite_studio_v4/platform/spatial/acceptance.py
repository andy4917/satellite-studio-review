"""Explicit synthetic release-check fixtures; never loaded in ordinary user workflows."""
import copy, json
from pathlib import Path
from datetime import date, timedelta
import h5py
import numpy as np
from .data import load_layer
from .registry import parameter_schema

def write_h5(path, values, dataset='velocity', unit='m/year', dates=None):
    with h5py.File(path, 'w') as f:
        f.create_dataset(dataset, data=np.asarray(values, float))
        if dates is not None:
            f.create_dataset('date', data=np.array(dates, dtype='S8'))
        f.attrs.update(UNIT=unit, LENGTH=values.shape[-2], WIDTH=values.shape[-1], EPSG='32652', X_FIRST=300000, Y_FIRST=4100000, X_STEP=20, Y_STEP=-20, X_UNIT='meters', Y_UNIT='meters', REF_X=0, REF_Y=0, REF_DATE='20200101')
    return path

def fixture_inputs(root):
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(13)
    r, c = np.indices((8, 8))
    v = 2 + 0.05 * c + 0.1 * r + rng.normal(0, 0.15, (8, 8))
    main = write_h5(root / 'velocity.h5', v)
    secondary = write_h5(root / 'predictor.h5', rng.normal(size=(8, 8)))
    height = write_h5(root / 'height.h5', 2 * c * 20 - 3 * r * 20 + 5, 'height', 'm')
    dates = [(date(2020, 1, 1) + timedelta(days=12 * j)).strftime('%Y%m%d') for j in range(64)]
    t = np.arange(64) * 12 / 365.25
    cube = 0.01 * c[None] + 0.02 * r[None] + t[:, None, None] * (0.001 * c + 0.002 * r)[None] + 0.003 * np.sin(2 * np.pi * t)[:, None, None] * (c + 1)[None] + rng.normal(0, 1e-05, (64, 8, 8))
    ts = write_h5(root / 'timeseries.h5', cube, 'timeseries', 'm', dates)
    event = np.full((8, 8), 2.0)
    event[1, 1] = event[1, 5] = event[5, 1] = event[5, 5] = 0.0
    events = write_h5(root / 'events.h5', event)
    pvalues = write_h5(root / 'p.h5', np.linspace(0.001, 0.3, 64).reshape(8, 8), 'velocity', '1')
    strata = write_h5(root / 'strata.h5', (r // 4).astype(float), 'velocity', '1')
    layer = load_layer(main, 'velocity')
    cov = root / 'measurement.npz'
    meta = dict(role='measurement_error', unit='m/year^2', provenance='Synthetic test fixture only', source_sha256=layer.report['input'][0]['sha256'], reference=layer.report['reference'])
    np.savez(cov, covariance=np.eye(64) * 0.01, pixel_index=np.arange(64), metadata_json=json.dumps(meta))
    return dict(root=root, layer=layer, main=main, secondary=secondary, height=height, ts=ts, events=events, pvalues=pvalues, strata=strata, cov=cov)

def config(method, inputs):
    p = {k: d for k, _, d, _ in parameter_schema(method)}
    p.update(radii='20,40,60,80,100,120', radius=45, cutoff=2.4, scale=0.2, sill=0.1, length_scale=40, noise=0.001, secondary_path=str(inputs['secondary']), secondary_dataset='velocity', secondary_epoch=0, minimum=2, power=2, neighbours=8, targets='observed', clusters=2, bandwidth=20, permutations=0, seed=7, window=3, tolerance=0.1, dem_provenance='Synthetic plane fixture', strata_independent='yes', predictor_role='independent', predictor_description='Independent fixture predictor', covariance_path=str(inputs['cov']), block_null='exchangeable', event_role='centroids', p_role='confirmed', null_source='Synthetic p-values', row=2, column=2, row2=4, column2=4, period_min=36, period_max=300, steps=32, window_days=150, max_gap=13, degree=2, penalty=0.001, minimum_days=0, lags='-12,0,12', lag_tolerance=0, periods='1', time_bins='12,24,48', time_scale=60, prediction_date='20200218', time_radius=13)
    layer = copy.deepcopy(inputs['layer'])
    if method.startswith('N') or method in {f'S{i:03}' for i in range(57, 67)}:
        layer = load_layer(inputs['ts'], 'timeseries', epoch=20)
    if method == 'S058':
        p.update(permutations=19, roi='0,4,0,4', start='20200113', end='20200206')
    if method == 'S069':
        p.update(window=2, permutations=9)
    return (layer, p)
