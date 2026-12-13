from pathlib import Path
import tempfile
import unittest
import h5py
import numpy as np
import rasterio
from satellite_studio_v4.core import raster, terrain
from satellite_studio_v4.core.view_masks import attach, available, export_mask_snapshot


class ViewMasksTest(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)
        self.attrs=dict(X_FIRST=200000.,Y_FIRST=4100000.,X_STEP=20.,Y_STEP=-20.,EPSG=32652,UNIT='m',FILE_TYPE='timeseries',NO_DATA_VALUE=0.)
        self.write('timeseries_demErr.h5','timeseries',np.arange(18,dtype=float).reshape(2,3,3),dates=True)
        self.write('velocity.h5','velocity',np.zeros((3,3)),filetype='velocity')
        self.write('maskTempCoh.h5','mask',[[1,0,1],[1,1,1],[1,1,1]])
        self.write('avgSpatialCoh.h5','coherence',[[.4,.6,.1],[.5,.6,.8],[.4,.7,.9]])
        self.write('numInvIfgram.h5','mask',[[5,5,5],[0,5,5],[5,5,5]])
        (self.root/'studio.cfg').write_text('mintpy.networkInversion.minTempCoh = 0.2\n')
        self.info=raster.inspect(str(self.root/'timeseries_demErr.h5'))

    def tearDown(self):self.tmp.cleanup()

    def write(self,name,ds,values,dates=False,filetype='mask'):
        with h5py.File(self.root/name,'w') as f:
            f.create_dataset(ds,data=np.asarray(values));f.attrs.update(self.attrs)
            f.attrs['FILE_TYPE']='timeseries' if dates else filetype
            if dates:f.create_dataset('date',data=np.asarray(['20200101','20200113'],dtype='S8'))

    def test_explicit_temporal_and_real_zero(self):
        original=raster.preview(self.info,'timeseries')
        view=attach(self.info,'temporal')
        actual=raster.preview(view,'timeseries')
        self.assertEqual(np.isfinite(original).sum(),9)
        self.assertEqual(np.isfinite(actual).sum(),7)
        self.assertEqual(actual[0,0],0.)
        self.assertTrue(np.isnan(actual[0,1]));self.assertTrue(np.isnan(actual[1,0]))
        self.assertIsNone(self.info.view_mask)
        self.assertIn('설정 0.2',view.mask_label)
        value,series=raster.pixel(view,'timeseries',0,1,1)
        self.assertTrue(np.isnan(value));self.assertTrue(np.isnan(series).all())

    def test_spatial_is_explicit_additional_filter(self):
        view=attach(self.info,'spatial',.3)
        self.assertTrue(view.view_mask[0,1]) # temporal failure does not silently apply
        self.assertFalse(view.view_mask[0,2])
        combined=attach(self.info,'combined',.3)
        self.assertFalse(combined.view_mask[0,1])
        self.assertEqual(combined.view_mask.sum(),6)
        self.assertEqual([m for m,_ in available(self.info.path)],['temporal','spatial','combined'])
        self.assertEqual(available(self.root/'temporalCoherence.h5'),[])

    def test_shape_or_georeferencing_mismatch_rejected(self):
        with h5py.File(self.root/'maskTempCoh.h5','r+') as f:f.attrs['X_FIRST']=200020.
        with self.assertRaisesRegex(ValueError,'격자'):attach(self.info,'temporal')

    def test_source_not_modified_and_export_and_sampling_agree(self):
        source=Path(self.info.path).read_bytes()
        view=attach(self.info,'combined',.3)
        self.assertTrue(np.isnan(terrain.read_samples(view,'timeseries',0,1)[0,1]))
        np.testing.assert_equal(raster.preview(view,'timeseries',limit=2),raster.preview(view,'timeseries')[::2,::2])
        target=self.root/'view.tif';raster.export_tiff(view,'timeseries',0,str(target))
        with rasterio.open(target) as f:
            np.testing.assert_equal(f.read(1),raster.preview(view,'timeseries'))
            self.assertIn('QUALITY_MASK',f.tags())
        self.assertEqual(source,Path(self.info.path).read_bytes())

    def test_velocity_linked_series_retains_same_mask(self):
        view=attach(raster.inspect(str(self.root/'velocity.h5')),'temporal')
        value,series,info,ds=raster.linked_pixel(view,'velocity',0,1)
        self.assertTrue(np.isnan(value));self.assertTrue(np.isnan(series).all())
        self.assertEqual(info.mask_label,view.mask_label)

    def test_transfer_snapshot_preserves_exact_combined_mask(self):
        view=attach(self.info,'combined',.3)
        snapshot=export_mask_snapshot(view,self.root/'cache')
        with h5py.File(snapshot) as f:
            np.testing.assert_equal(f['mask'][:],view.view_mask)
            self.assertEqual(f.attrs['QUALITY_MASK'],view.mask_label)
        other=raster.inspect(str(snapshot))
        self.assertEqual(other.transform,view.transform)
        self.assertEqual(other.crs,view.crs)
        self.assertIsNone(export_mask_snapshot(self.info,self.root/'cache'))


if __name__=='__main__':unittest.main()
