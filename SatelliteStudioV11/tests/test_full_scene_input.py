"""Full-scene HyP3 input contract; no network or installed MintPy required."""
from pathlib import Path
import hashlib
import numpy as np
import pytest
import rasterio
from rasterio.transform import from_origin
from satellite_studio_v4.core.input_check.identify import pair_parts
from satellite_studio_v4.core.workflow import scan, stage
from satellite_studio_v4.platform.baseline_guard import metadata_errors
from satellite_studio_v4.platform.phase_guard import all_phase_windows_empty

SCENE='S1AA_20190704T135158_20190716T135159_VVP012_INT80_G_ueF_0177'
SECOND='S1AA_20190716T135159_20190728T135200_VVP012_INT80_G_ueF_23E2'
BURST='S1_270859_IW2_20180701_20180713_VV_INT20_27C3'


def write_pair(folder, stem=SCENE, variant='', geometry=True, components=False):
    folder.mkdir(parents=True)
    is_burst=stem==BURST
    d1,d2=('20180701','20180713') if is_burst else (('20190716','20190728') if stem==SECOND else ('20190704','20190716'))
    granules=[f'S1_270859_IW2_{d}T010000_VV_TEST-BURST' if is_burst else f'S1A_IW_SLC__1SDV_{d}T135158_{d}T135225_027968_032877_1C4D' for d in (d1,d2)]
    fields={'Reference Granule':granules[0],'Secondary Granule':granules[1],'Reference Pass Direction':'DESCENDING','Secondary Pass Direction':'DESCENDING','Reference Orbit Number':'27968','Secondary Orbit Number':'28143','UTC time':'49920','Azimuth looks':'4','Range looks':'20','Earth radius at nadir':'6371062','Spacecraft height':'700108','Slant range near':'799633','Heading':'193.0935','Baseline':'30.4366','Unwrapping type':'mcf'}
    (folder/(stem+'.txt')).write_text('\n'.join(k+': '+v for k,v in fields.items()),'utf8')
    roles=['unw_phase','corr']+(['dem','lv_theta','lv_phi'] if geometry else [])+(['conncomp'] if components else [])
    for role in roles:
        path=folder/(stem+'_'+role+variant+'.tif')
        with rasterio.open(path,'w',driver='GTiff',width=12,height=10,count=1,dtype='float32',crs='EPSG:32611',transform=from_origin(500000,4000000,80,80)) as ds:
            ds.write(np.full((1,10,12),.9 if role=='corr' else 1,dtype='float32'))
    return folder/(stem+'_unw_phase'+variant+'.tif')


@pytest.mark.parametrize('variant',['','_clip','_clipped'])
def test_full_scene_staging_preserves_phase_and_omits_nonexistent_components(tmp_path,variant):
    source=tmp_path/'source';unw=write_pair(source/SCENE,variant=variant)
    before=hashlib.sha256(unw.read_bytes()).hexdigest()
    report=scan(source)
    assert report['status']=='READY' and report['dates']==['20190704','20190716']
    assert report['groups'][0]['evidence']['processor']=='GAMMA'
    assert not report['messages']
    assert not metadata_errors(report)
    output=stage(report,str(tmp_path/'output'),None,2,'mintpy.networkInversion.minTempCoh = 0.2')
    cfg=Path(output['config']).read_text('utf8')
    assert 'mintpy.load.connCompFile = no' in cfg
    assert 'mintpy.networkInversion.minTempCoh = 0.2' in cfg
    copied=next((Path(output['cwd'])/'inputs_source').rglob('*_unw_phase.tif'))
    assert hashlib.sha256(copied.read_bytes()).hexdigest()==before
    assert hashlib.sha256(unw.read_bytes()).hexdigest()==before


def test_geometry_can_be_in_later_pair(tmp_path):
    write_pair(tmp_path/'source'/SCENE,geometry=False)
    write_pair(tmp_path/'source'/SECOND,SECOND)
    report=scan(tmp_path/'source')
    assert report['count']==2 and len(report['geometry'])==3
    assert all(SECOND in path for path in report['geometry'].values())
    assert not any(m['code']=='MISSING_FILE' for m in report['messages'])
    output=stage(report,str(tmp_path/'output'),None,2,'')
    assert 'pair_0001' in next(line for line in Path(output['config']).read_text('utf8').splitlines() if 'demFile' in line)


def test_burst_components_kept(tmp_path):
    write_pair(tmp_path/'source'/BURST,BURST,components=True)
    report=scan(tmp_path/'source')
    assert report['component_count']==1
    output=stage(report,str(tmp_path/'output'),None,2,'')
    assert '*/*_conncomp.tif' in Path(output['config']).read_text('utf8')


def test_raw_slc_not_runnable(tmp_path):
    safe=tmp_path/'S1A_IW_SLC_TEST.SAFE';safe.mkdir()
    (safe/'manifest.safe').write_text('<root><productType>SLC</productType></root>')
    report=scan(tmp_path)
    assert report['status']!='READY'
    assert not report['analysis_support'].startswith('ENABLED')
    with pytest.raises(ValueError,match='READY'):
        stage(report,str(tmp_path/'output'),None,2,'')


def test_clipped_phase_empty_guard():
    path=str(Path(SCENE+'_unw_phase_clip.tif').resolve())
    report={'aoi':{'width':3},'rasters':[{'path':path}],'messages':[{'code':'EMPTY_AREA_DATA','file':path}]}
    assert all_phase_windows_empty(report)
    assert pair_parts(path)==(SCENE,'_clip')


@pytest.mark.parametrize('setting',[
    'mintpy.unwrapError.method = bridging',
    'mintpy.unwrapError.method = phase_closure',
    'mintpy.unwrapError.method = bridging+phase_closure',
    'mintpy.networkInversion.maskDataset = connectComponent',
])
def test_missing_labels_do_not_silently_disable_requested_processing(tmp_path,setting):
    write_pair(tmp_path/'source'/SCENE)
    report=scan(tmp_path/'source')
    with pytest.raises(ValueError,match='conncomp'):
        stage(report,str(tmp_path/'output'),None,2,setting)
    assert not (tmp_path/'output').exists()


def test_missing_dem_fails_before_staging(tmp_path):
    write_pair(tmp_path/'source'/SCENE,geometry=False)
    report=scan(tmp_path/'source')
    with pytest.raises(ValueError,match='DEM'):
        stage(report,str(tmp_path/'output'),None,2,'')
