"""Field-register recognition, source-value preservation and coordinate joins."""
import tempfile
import unittest
from pathlib import Path
import xml.etree.ElementTree as ET
import zipfile

import numpy as np
from satellite_studio_v4.app import settlement_data as sd


class FieldInputTests(unittest.TestCase):
    def test_xlsx_field_layout_merged_headers_and_cached_cumulative(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'field.xlsx'
            rows = [[], [], [], [], ['관리번호 : 3A-5'], [],
                    ['측 정', '측 정', '경과일', '', '측정치(E.L m)', '침 하 량 (cm)'],
                    ['번호', '일 자', '기간', '경과일', '', '기간중', '누 계', '비고'],
                    [1, '2018-12-20', 0, 0, 18., 0, -10., '원본'],
                    [2, '2019-01-13', 24, 24, 17.9, -.1, -14.8, '재설치'],
                    [3, '2019-01-25', 12, 36, 17.8, -.1, -14., '증가 보존']]
            root = ET.fromstring(sd._worksheet(rows))
            merges = ET.SubElement(root, f'{{{sd._S}}}mergeCells')
            ET.SubElement(merges, f'{{{sd._S}}}mergeCell', ref='A5:H5')
            # Formula caches are read as values in the original field format;
            # no formula is executed or used to infer replacement elevations.
            cell = root.find(".//s:c[@r='G10']", {'s': sd._S})
            ET.SubElement(cell, f'{{{sd._S}}}f').text = '-10-4.8'
            with zipfile.ZipFile(path, 'w') as z:
                z.writestr('xl/workbook.xml', f'<workbook xmlns="{sd._S}" xmlns:r="{sd._R}"><sheets><sheet name="3A" sheetId="1" r:id="rId1"/></sheets></workbook>')
                z.writestr('xl/_rels/workbook.xml.rels', f'<Relationships xmlns="{sd._P}"><Relationship Id="rId1" Target="worksheets/sheet1.xml"/></Relationships>')
                z.writestr('xl/worksheets/sheet1.xml', ET.tostring(root))
            data = sd.load_workbook(path)
            plate = data['plates'][0]
            self.assertEqual(plate['id'], '3A-5')
            self.assertEqual(data['input_unit'], 'cm')
            self.assertIsNone(plate['lon'])
            np.testing.assert_allclose([r['value_mm'] for r in plate['records']], [-100, -148, -140])
            self.assertEqual([r['date'] for r in plate['records']], ['2018-12-20', '2019-01-13', '2019-01-25'])
            self.assertEqual(plate['records'][1]['note'], '재설치')
            mapping = Path(temp) / 'mapping.csv'
            mapping.write_text('gauge_id,x_utm52n,y_utm52n\n3A-5,289000,4160000\n', encoding='utf-8')
            mapped = sd.apply_coordinate_mapping(data, mapping)
            self.assertEqual(mapped['coordinate_mapping']['matched'], 1)
            from pyproj import Transformer
            xy = Transformer.from_crs(4326, 32652, always_xy=True).transform(mapped['plates'][0]['lon'], mapped['plates'][0]['lat'])
            np.testing.assert_allclose(xy, [289000, 4160000], atol=1e-6)
            self.assertIsNone(data['plates'][0]['lon'])  # Import is detached.
            self.assertEqual(mapped['plates'][0]['records'], plate['records'])
            mapping.write_text('gauge_id,lon,lat\n3A-5,126.6,37.5\n3A-5,126.6,37.5\n', encoding='utf-8')
            with self.assertRaisesRegex(sd.SettlementInputError, '중복'):
                sd.apply_coordinate_mapping(data, mapping)

    def test_mapping_keeps_unmatched_measurements(self):
        data = dict(plates=[dict(id='A', lon=None, lat=None, records=[dict(date='2026-01-01', value_mm=-12)]),
                            dict(id='B', lon=None, lat=None, records=[])])
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'mapping.csv'
            path.write_text('gauge_id,lon,lat\nA,126.6,37.5\n', encoding='utf-8')
            mapped = sd.apply_coordinate_mapping(data, path)
            self.assertEqual(len(mapped['plates']), 2)
            self.assertEqual(mapped['coordinate_mapping']['unmapped'], ['B'])
            self.assertEqual(mapped['plates'][0]['records'][0]['value_mm'], -12)


if __name__ == '__main__':
    unittest.main()
