"""Execute under the MintPy environment containing GDAL. No data download needed."""
from importlib.util import find_spec
from pathlib import Path
import tempfile
import unittest

import h5py
import numpy as np


@unittest.skipUnless(find_spec('osgeo') and find_spec('mintpy'), 'Requires MintPy and GDAL')
class NisarLoader(unittest.TestCase):
    def test_azimuth_round_trip_against_mintpy_enu_projection(self):
        from docs import prep_nisar as pn
        from mintpy.utils import utils0
        for expected in (90.,102.,-102.,-78.,78.):
            ex,ny,_ = [utils0.enu2los(*v,inc_angle=35.,az_angle=expected) for v in np.eye(3)]
            r = {k: np.array([0.,1.]) for k in ('xcoord_radar_grid','ycoord_radar_grid','height_radar_grid')}
            for k,v in (('slant_range',800000.),('incidence_angle',35.),('los_x',ex),('los_y',ny)):
                r[k] = np.full((2,2,2),v)
            m = np.array([[.5]])
            _,inc,az = pn.interpolate_geometry(m,m,m,r,np.ones_like(m,bool))
            self.assertAlmostEqual(float(inc[0,0]),35.,places=4)
            self.assertAlmostEqual(float(az[0,0]),expected,places=4)

    def test_gunw_without_optional_ionosphere(self):
        from docs import prep_nisar as pn
        with tempfile.TemporaryDirectory() as temp:
            source = Path(temp)/'gunw.h5'
            ds = pn._datasets_for_pol('HH','frequencyA')
            with h5py.File(source,'w') as f:
                for k in ('xcoord','ycoord'):
                    f[ds[k]] = np.array([0.,1.])
                for k in ('unw','cor','connComp'):
                    f[ds[k]] = np.ones((2,2))
            options = dict(polarization='HH',frequency='frequencyA')
            self.assertFalse(pn._missing_required_paths([source],'ifgram','HH','frequencyA'))
            self.assertTrue(pn._missing_required_paths([source],'ion','HH','frequencyA'))
            result = pn.read_subset(source,None,**options)
            self.assertIsNone(result['ion_data'])
            np.testing.assert_equal(result['unw_data'],np.ones((2,2)))
            with h5py.File(source,'a') as f:
                f[ds['ion']] = np.full((2,2),.5)
            result = pn.read_subset(source,None,read_ion=True,**options)
            np.testing.assert_equal(result['ion_data'],np.full((2,2),.5))


if __name__ == '__main__':
    unittest.main()
