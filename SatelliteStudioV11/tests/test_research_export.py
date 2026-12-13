from concurrent.futures import CancelledError
from pathlib import Path
import zipfile

import numpy as np
import pytest
import rasterio
from rasterio.transform import from_origin
from shapely.geometry import box

from satellite_studio_v4.platform.research_export import export_aoi_products

STEM='S1_270859_IW2_20180701_20180713_VV_INT20_27C3'
NEXT='S1_270859_IW2_20180713_20180725_VV_INT20_27C4'
ROI=box(126.21,37.21,126.79,37.79).wkt


def product(base,stem=STEM,*,origin=126,direction='ASCENDING',empty=False):
    src=base/stem;src.mkdir(parents=True)
    _,burst,swath,a,b,pol,*_=stem.split('_')
    text={'Reference Granule':f'S1_{burst}_{swath}_{a}T010000_{pol}_TEST-BURST',
          'Secondary Granule':f'S1_{burst}_{swath}_{b}T010000_{pol}_TEST-BURST',
          'Reference Pass Direction':direction,'Secondary Pass Direction':direction,'UTC time':'3600',
          'Azimuth looks':'1','Range looks':'5','Earth radius at nadir':'6370000','Spacecraft height':'693000',
          'Slant range near':'800000','Heading':'-10','Baseline':'5','Unwrapping type':'snaphu'}
    (src/(stem+'.txt')).write_text('\n'.join(k+': '+v for k,v in text.items()),encoding='utf8')
    (src/(stem+'_unw_phase.tif.rsc')).write_text('WIDTH 123456')
    for i,role in enumerate(('unw_phase','corr','dem','lv_theta','lv_phi','water_mask')):
        pixels=np.arange(100,dtype='float32').reshape(10,10)+100*i
        if empty and role=='unw_phase':pixels.fill(-9999)
        dest=src/f'{stem}_{role}.tif'
        with rasterio.Env(GDAL_TIFF_INTERNAL_MASK=True),rasterio.open(
                 dest,'w',driver='GTiff',width=10,height=10,count=1,dtype='float32',
                 crs='EPSG:4326',transform=from_origin(origin,38,.1,.1),nodata=-9999) as ds:
            ds.write(pixels,1)
            if role=='water_mask':
                mask=np.full((10,10),255,dtype='uint8');mask[4,4]=0;ds.write_mask(mask)
    return src


def archive(src,out,bad_member=None):
    with zipfile.ZipFile(out,'w',zipfile.ZIP_DEFLATED) as z:
        for p in src.iterdir():z.write(p,src.name+'/'+p.name)
        if bad_member:z.writestr(bad_member,'bad')
    return out


def test_archive_and_directory_exact_native_values_and_partial_coverage(tmp_path):
    first=product(tmp_path/'raw')
    (first/(STEM+'_wrapped_phase_rdr.tif')).write_bytes(b'radar domain')
    z=archive(first,tmp_path/'pair.zip')
    second=product(tmp_path/'raw',NEXT,origin=126.1)
    result=export_aoi_products([z,second],tmp_path/'export',box(125.9,37.2,126.8,37.8).wkt)
    assert result['input_status']=='READY' and result['clipped'] and result['pairs']==2
    root=Path(result['folder']);assert not list(root.rglob('*.rsc'))
    assert not list(root.rglob('*_rdr.tif')) and len(result['omitted_radar_layers'][STEM])==1
    for src,c0 in [(first,1),(second,0)]:
        f=src/(src.name+'_water_mask.tif')
        with rasterio.open(f) as original,rasterio.open(root/src.name/f.name) as cropped:
            assert cropped.shape==(6,7)
            np.testing.assert_array_equal(cropped.read(),original.read()[:,2:8,c0:c0+7])
            np.testing.assert_array_equal(cropped.read_masks(),original.read_masks()[:,2:8,c0:c0+7])
            assert cropped.nodata==original.nodata and cropped.crs==original.crs
        assert (root/src.name/(src.name+'.txt')).read_bytes()==(src/(src.name+'.txt')).read_bytes()


@pytest.mark.parametrize('area',['POINT (126.5 37.5)',box(120,44,121,45).wkt])
def test_invalid_area_publishes_nothing(tmp_path,area):
    src=product(tmp_path/'raw')
    with pytest.raises(ValueError):export_aoi_products([src],tmp_path/'result',area)
    assert not (tmp_path/'result').exists()


@pytest.mark.parametrize('options',[{'origin':126.05},{'direction':'DESCENDING'}])
def test_mixed_lattice_or_orbit_rejected(tmp_path,options):
    inputs=[product(tmp_path/'raw'),product(tmp_path/'raw',NEXT,**options)]
    with pytest.raises(ValueError):export_aoi_products(inputs,tmp_path/'result',ROI)
    assert not (tmp_path/'result').exists()


def test_cancellation_existing_destination_and_empty_phase(tmp_path):
    src=product(tmp_path/'raw');target=tmp_path/'result';cancelled=False
    def progress(done,total,name):
        nonlocal cancelled
        if name.endswith('.tif') and done>=2:cancelled=True
    with pytest.raises(CancelledError):
        export_aoi_products([src],target,ROI,cancelled=lambda:cancelled,progress=progress)
    assert not target.exists() and not list(tmp_path.glob('.hyp3-export-*'))
    with pytest.raises(ValueError,match='위상'):
        export_aoi_products([product(tmp_path/'empty',empty=True)],target,ROI)
    target.mkdir();(target/'keep').write_bytes(b'keep')
    with pytest.raises(FileExistsError):export_aoi_products([src],target,ROI)
    assert (target/'keep').read_bytes()==b'keep'


@pytest.mark.parametrize('unsafe',['../escape.tif','C:/unsafe.tif','safe/ADS:stream','safe/CON.txt'])
def test_unsafe_archive_entry_rejected(tmp_path,unsafe):
    src=product(tmp_path/'raw')
    z=archive(src,tmp_path/'pair.zip',unsafe)
    with pytest.raises(ValueError,match='ZIP'):export_aoi_products([z],tmp_path/'result',ROI)
    assert not (tmp_path/'result').exists()


def test_missing_dem_and_disconnected_acquisitions_can_be_supplemented(tmp_path):
    first=product(tmp_path/'raw')
    second=product(tmp_path/'raw',NEXT.replace('20180713_20180725','20180801_20180813'))
    for src in (first,second):(src/(src.name+'_dem.tif')).unlink()
    report=export_aoi_products([first,second],tmp_path/'result',ROI)
    assert report['input_status']=='BLOCKED'
    assert any('DEM' in text for text in report['input_warnings'])
    assert any('연결망' in text for text in report['input_warnings'])
    assert len(list(Path(report['folder']).rglob('*_unw_phase.tif')))==2


def test_duplicate_dates_with_different_product_ids_are_blocked(tmp_path):
    first=product(tmp_path/'raw')
    second=product(tmp_path/'raw',STEM.replace('27C3','00AB'))
    with pytest.raises(ValueError,match='데이터 인풋 검증 실패'):
        export_aoi_products([first,second],tmp_path/'result',ROI)
    assert not (tmp_path/'result').exists()
