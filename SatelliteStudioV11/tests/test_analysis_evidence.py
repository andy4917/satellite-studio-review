import itertools

import numpy as np
import pytest

from satellite_studio_v4.analysis import landfill_design as design
from satellite_studio_v4.analysis.plates import PlateGrid
from satellite_studio_v4.app.analysis_captions import render


@pytest.mark.parametrize('adjacency',['rook','queen'])
def test_sse_matches_independent_group_residual_sum(adjacency):
    rng=np.random.default_rng(2026)
    values=rng.normal(size=(6,4,5))
    blocks=np.ones((4,5),int)
    blocks[2:]=2
    for features in (values,values[-1:]):
        sweep=design.skater_sweep(features,blocks,k_max=4,adjacency_mode=adjacency)
        for k,groups in sweep['labels'].items():
            expected=0.
            for label in np.unique(groups):
                points=features[:,groups==label]
                expected+=sum(float(((epoch-epoch.mean())**2).sum()) for epoch in points)
            assert sweep['T'][k-1]==pytest.approx(expected,rel=1e-10)


def test_cover_optimum_matches_enumeration():
    shape=(3,3)
    labels=np.ones(shape,int)
    grid=PlateGrid(np.zeros((1,*shape)),np.ones(shape,bool),(20.,0.,300000.,0.,-20.,4150000.),'EPSG:32652',['2020-01-01'],'m')
    sites=[(20*c,20*r) for r,c in np.ndindex(shape)]
    radius=35.
    covered=[]
    for x,y in sites:
        covered.append({i for i,(u,v) in enumerate(sites)
                        if all(np.hypot(u+dx-x,v+dy-y)<=radius
                               for dx,dy in itertools.product((-10,10),repeat=2))})
    minimum=next(count for count in range(len(sites)) if any(
        len(covered[0].union(*(covered[c] for c in chosen)))==len(sites)
        for chosen in itertools.combinations(range(1,len(sites)),count)))
    actual=design.coverage_layout(grid,labels,{1:dict(cell=0)},radius)
    assert actual['minimum_proven']
    assert len(actual['supplementary'])==minimum


@pytest.mark.parametrize('language,unit',[('en','cm/100 days'),('ja','cm/100日')])
def test_analysis_caption_preserves_data(language,unit):
    text=render('전체 평균 대비 편향 12.345% · 지점별 Pearson r 중앙값 0.456 (42개소) · 단위 cm/100일',language)
    for token in ('12.345','0.456','42',unit):
        assert token in text
    assert '현장-03B' in render('실측값 데이터 현장-03B',language)

