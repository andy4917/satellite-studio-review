"""ASF AOI validation must not silently broaden interior exclusion areas."""
import unittest
from unittest.mock import patch

from shapely import wkt
from shapely.errors import GEOSException
from satellite_studio_v4.platform import asf_provider as asf


class SearchAreaTests(unittest.TestCase):
    def test_point_bbox_and_simple_polygon_preserve_geometry(self):
        cases = [
            ('127.0,37.0', 'POINT (127.0 37.0)'),
            ('126.99,36.99,127.01,37.01',
             'POLYGON ((126.99 36.99,127.01 36.99,127.01 37.01,126.99 37.01,126.99 36.99))'),
            ('POLYGON ((126 37,127 37,127 38,126 37))',
             'POLYGON ((126 37,127 37,127 38,126 37))'),
        ]
        for supplied, expected in cases:
            with self.subTest(area=supplied):
                self.assertTrue(wkt.loads(asf.area_wkt(supplied)).equals(wkt.loads(expected)))

    def test_multipolygon_preserves_separate_parts(self):
        supplied = ('MULTIPOLYGON (((126 37,127 37,127 38,126 38,126 37)), '
                    '((129 37,130 37,130 38,129 38,129 37)))')
        normalized = wkt.loads(asf.area_wkt(supplied))
        self.assertEqual(normalized.geom_type, 'MultiPolygon')
        self.assertEqual(len(normalized.geoms), 2)
        self.assertTrue(normalized.equals(wkt.loads(supplied)))

    def test_polygon_hole_rejected_before_catalog_request(self):
        supplied = ('POLYGON ((90 10,150 10,150 60,90 60,90 10), '
                    '(91 11,91 59,149 59,149 11,91 11))')
        filters = dict(product='SLC', area=supplied, start='2025-01-25',
                       end='2025-01-25', limit=5, flightDirection='ASCENDING',
                       relativeOrbit='127', polarization='')
        with patch.object(asf, 'request_json') as request:
            with self.assertRaisesRegex(ValueError, 'ASF does not support polygon holes'):
                asf.search(filters)
        request.assert_not_called()

    def test_hole_in_any_multipolygon_part_is_rejected(self):
        supplied = ('MULTIPOLYGON (((100 10,101 10,101 11,100 11,100 10)), '
                    '((120 30,130 30,130 40,120 40,120 30), '
                    '(122 32,122 38,128 38,128 32,122 32)))')
        with self.assertRaisesRegex(ValueError, 'polygon holes'):
            asf.area_wkt(supplied)

    def test_invalid_wkt_and_invalid_bounds_remain_rejected(self):
        for supplied in (
            'POLYGON ((126 37,127 37,127 38))',
            'POLYGON ((0 0,1 1,1 0,0 1,0 0))',
            '127,38,126,37',
            '181,37',
            'not a polygon',
        ):
            with self.subTest(area=supplied):
                with self.assertRaises((ValueError, GEOSException)):
                    asf.area_wkt(supplied)

    def test_search_forwards_normalized_area_and_catalog_filters(self):
        filters = dict(product='BURST', area='126.99,36.99,127.01,37.01',
                       start='2025-01-01', end='2025-01-31', limit=500,
                       flightDirection='DESCENDING', relativeOrbit='54', polarization='VV')
        with patch.object(asf, 'request_json', return_value=[]) as request:
            result = asf.search(filters)
        endpoint, params = request.call_args.args
        self.assertEqual(endpoint, 'param')
        self.assertEqual(params, dict(dataset='SLC-BURST', processingLevel='BURST',
            intersectsWith=asf.area_wkt(filters['area']),
            start='2025-01-01T00:00:00Z', end='2025-01-31T23:59:59Z',
            maxResults=500, output='geojson', flightDirection='DESCENDING',
            relativeOrbit='54', polarization='VV'))
        self.assertFalse(result['limited'])


if __name__ == '__main__':
    unittest.main()
