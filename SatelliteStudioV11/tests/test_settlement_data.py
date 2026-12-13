"""V5 input, interpolation and coordinate contracts; no UI or source writes."""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
import xml.etree.ElementTree as ET
import zipfile

import numpy as np
from satellite_studio_v4.app import settlement_data as sd


NS = {'s': sd._S}


class WorkbookTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / 'template.xlsx'
        sd.write_template(self.path)

    def tearDown(self):
        self.temp.cleanup()

    def edit(self, member, mutate):
        with zipfile.ZipFile(self.path) as archive:
            contents = {name: archive.read(name) for name in archive.namelist()}
        root = ET.fromstring(contents[member])
        mutate(root)
        contents[member] = ET.tostring(root)
        with zipfile.ZipFile(self.path, 'w', zipfile.ZIP_DEFLATED) as archive:
            for name, content in contents.items():
                archive.writestr(name, content)

    def test_template_round_trip_and_plain_cells(self):
        data = sd.load_workbook(self.path)
        self.assertEqual(data['crs'], 'EPSG:4326')
        self.assertEqual(len(data['plates']), 5)
        self.assertEqual(data['plates'][0]['records'][1], {'date': '2026-02-01', 'value_mm': 12.5, 'note': '가상 측정'})
        self.assertNotIn('radius', data['plates'][0])
        with zipfile.ZipFile(self.path) as archive:
            book = ET.fromstring(archive.read('xl/workbook.xml'))
            self.assertEqual(len(book.findall('s:sheets/s:sheet', NS)), 7)
            for name in archive.namelist():
                if '/worksheets/' in name:
                    root = ET.fromstring(archive.read(name))
                    self.assertIsNone(root.find('s:mergeCells', NS))
                    self.assertEqual(root.findall('.//s:f', NS), [])
            styles = ET.fromstring(archive.read('xl/styles.xml'))
            self.assertTrue(all(node.get('fillId') == '0' for node in styles.findall('s:cellXfs/s:xf', NS)))

    def test_date_values_are_numeric_in_export(self):
        with zipfile.ZipFile(self.path) as archive:
            root = ET.fromstring(archive.read('xl/worksheets/sheet3.xml'))
            cell = root.find(".//s:c[@r='A2']", NS)
            self.assertNotEqual(cell.get('t'), 'inlineStr')
            self.assertEqual(cell.findtext('s:v', namespaces=NS), '46023')

    def test_coordinate_only_plate(self):
        def mutate(root):
            rows = root.find('s:sheetData', NS)
            for row in list(rows)[1:]:
                rows.remove(row)
        self.edit('xl/worksheets/sheet3.xml', mutate)
        self.assertEqual(sd.load_workbook(self.path)['plates'][0]['records'], [])

    def test_duplicate_id_rejected(self):
        self.edit('xl/worksheets/sheet2.xml', lambda root: setattr(root.find(".//s:c[@r='A3']/s:is/s:t", NS), 'text', 'SP-001'))
        with self.assertRaisesRegex(sd.SettlementInputError, 'ID가 중복'):
            sd.load_workbook(self.path)

    def test_sheet_id_mismatch_rejected(self):
        self.edit('xl/workbook.xml', lambda root: root.findall('s:sheets/s:sheet', NS)[2].set('name', 'wrong'))
        with self.assertRaisesRegex(sd.SettlementInputError, '같은 이름'):
            sd.load_workbook(self.path)

    def test_duplicate_measurement_dates_rejected(self):
        self.edit('xl/worksheets/sheet3.xml', lambda root: setattr(root.find(".//s:c[@r='A3']/s:v", NS), 'text', '46023'))
        with self.assertRaisesRegex(sd.SettlementInputError, '측정일이 중복'):
            sd.load_workbook(self.path)

    def test_measurement_half_empty_rejected(self):
        def mutate(root):
            row = root.find("s:sheetData/s:row[@r='3']", NS)
            row.remove(row.find("s:c[@r='B3']", NS))
        self.edit('xl/worksheets/sheet3.xml', mutate)
        with self.assertRaisesRegex(sd.SettlementInputError, '숫자를 입력'):
            sd.load_workbook(self.path)

    def test_missing_measurement_date_rejected(self):
        def mutate(root):
            row = root.find("s:sheetData/s:row[@r='3']", NS)
            row.remove(row.find("s:c[@r='A3']", NS))
        self.edit('xl/worksheets/sheet3.xml', mutate)
        with self.assertRaisesRegex(sd.SettlementInputError, '날짜가 비어'):
            sd.load_workbook(self.path)

    def test_invalid_coordinate_rejected(self):
        self.edit('xl/worksheets/sheet2.xml', lambda root: setattr(root.find(".//s:c[@r='D2']/s:v", NS), 'text', '950000'))
        with self.assertRaisesRegex(sd.SettlementInputError, 'EPSG:4326'):
            sd.load_workbook(self.path)

    def test_coordinate_pair_optional_but_half_missing_rejected(self):
        def remove(root, refs):
            row = root.find("s:sheetData/s:row[@r='2']", NS)
            for ref in refs:
                cell = row.find(f"s:c[@r='{ref}']", NS)
                if cell is not None: row.remove(cell)
        self.edit('xl/worksheets/sheet2.xml', lambda root: remove(root, ['D2']))
        with self.assertRaisesRegex(sd.SettlementInputError, '둘 다'):
            sd.load_workbook(self.path)
        self.edit('xl/worksheets/sheet2.xml', lambda root: remove(root, ['E2']))
        plate = sd.load_workbook(self.path)['plates'][0]
        self.assertIsNone(plate['lon']); self.assertIsNone(plate['lat'])
        self.assertEqual(len(plate['records']), 6)

    def test_explicit_up_sign_keeps_original_numbers(self):
        def change(root):
            for row in root.findall('s:sheetData/s:row', NS):
                key = row.find('s:c/s:is/s:t', NS)
                if key is not None and key.text == sd.INPUT_SIGN_KEY:
                    row.findall('s:c/s:is/s:t', NS)[1].text = 'up'
        self.edit('xl/worksheets/sheet1.xml', change)
        self.edit('xl/worksheets/sheet3.xml', lambda root: setattr(root.find(".//s:c[@r='B3']/s:v", NS), 'text', '-12.5'))
        data = sd.load_workbook(self.path)
        self.assertEqual(data['input_positive'], 'up')
        self.assertEqual(data['plates'][0]['records'][1]['value_mm'], -12.5)

    def test_old_template_defaults_down_and_invalid_sign_rejected(self):
        def remove(root):
            body = root.find('s:sheetData', NS)
            for row in list(body):
                key = row.find('s:c/s:is/s:t', NS)
                if key is not None and key.text == sd.INPUT_SIGN_KEY:
                    body.remove(row)
        self.edit('xl/worksheets/sheet1.xml', remove)
        self.assertEqual(sd.load_workbook(self.path)['input_positive'], 'down')
        sd.write_template(self.path)
        def invalid(root):
            for row in root.findall('s:sheetData/s:row', NS):
                key = row.find('s:c/s:is/s:t', NS)
                if key is not None and key.text == sd.INPUT_SIGN_KEY:
                    row.findall('s:c/s:is/s:t', NS)[1].text = 'unknown'
        self.edit('xl/worksheets/sheet1.xml', invalid)
        with self.assertRaisesRegex(sd.SettlementInputError, 'up'):
            sd.load_workbook(self.path)

    def test_formula_rejected_even_if_cached(self):
        def mutate(root):
            ET.SubElement(root.find(".//s:c[@r='B3']", NS), f'{{{sd._S}}}f').text = 'SUM(1,2)'
        self.edit('xl/worksheets/sheet3.xml', mutate)
        with self.assertRaisesRegex(sd.SettlementInputError, '수식 대신'):
            sd.load_workbook(self.path)

    def test_true_dates_and_excel_epoch(self):
        self.assertEqual(sd._date(1, 'test'), '1900-01-01')
        self.assertEqual(sd._date(61, 'test'), '1900-03-01')
        self.assertEqual(sd._date(0, 'test', True), '1904-01-01')
        self.assertEqual(sd._date('2026-01-01T00:00:00', 'test'), '2026-01-01')
        self.assertEqual(sd._date('2026-01-01T00:00:00.000Z', 'test'), '2026-01-01')
        self.assertEqual(sd._date('2026-01-01T00:00:00+00:00', 'test'), '2026-01-01')
        for value in [60, 46023.5, '2026-02-29', '2026-01-01T01:00:00Z', '2026-01-01T00:00:00+09:00']:
            with self.assertRaises(sd.SettlementInputError):
                sd._date(value, 'test')


class SeriesTests(unittest.TestCase):
    def test_piecewise_interpolation_preserves_originals_and_boundaries(self):
        records = [dict(date='2026-01-20', value_mm=30., note='last'),
                   dict(date='2026-01-01', value_mm=0., note='first'),
                   dict(date='2026-01-10', value_mm=9., note='middle')]
        targets = ['20251231', '20260101', '20260105', '20260110', '20260115', '20260120', '20260121']
        values = sd.sample_plate(records, targets)
        np.testing.assert_allclose(values, [np.nan, 0, 4, 9, 19.5, 30, np.nan], equal_nan=True)
        self.assertEqual(records[0]['date'], '2026-01-20')

    def test_one_observation_exact_only_and_empty(self):
        targets = ['2026-01-01', '2026-01-02', '2026-01-03']
        np.testing.assert_allclose(sd.sample_plate([dict(date=targets[1], value_mm=2)], targets), [np.nan, 2, np.nan], equal_nan=True)
        self.assertTrue(np.isnan(sd.sample_plate([], targets)).all())

    def test_duplicate_not_silently_averaged(self):
        records = [dict(date='2026-01-01', value_mm=0), dict(date='2026-01-01', value_mm=2)]
        with self.assertRaises(sd.SettlementInputError):
            sd.sample_plate(records, ['2026-01-01'])

    def test_outside_originals_bracket_insar_display_period(self):
        records = [dict(date='2025-12-20', value_mm=0), dict(date='2026-01-20', value_mm=31)]
        np.testing.assert_allclose(sd.sample_plate(records, ['2026-01-01', '2026-01-13']), [12, 24])


class CellTests(unittest.TestCase):
    def test_decimal_pixel_edges_are_stable_and_half_open(self):
        grid = SimpleNamespace(shape=(3, 3), transform=(.001, 0, 126.998, 0, -.001, 37.003), crs='EPSG:4326',
                               valid_mask=np.ones((3, 3), dtype=bool))
        self.assertEqual(sd.plate_cell(dict(lon=127.0, lat=37.001), grid), (2, 2))
        self.assertEqual(sd.plate_cell(dict(lon=126.998, lat=37.003), grid), (0, 0))
        self.assertIsNone(sd.plate_cell(dict(lon=127.001, lat=37.001), grid))
        self.assertIsNone(sd.plate_cell(dict(lon=127.0, lat=37.0), grid))
        # A real position just before an edge must stay in its original cell.
        self.assertEqual(sd.plate_cell(dict(lon=127.0 - 1e-10, lat=37.001 + 1e-10), grid), (1, 1))

    def test_original_grid_cell_independent_of_sector_selection(self):
        grid = SimpleNamespace(shape=(2, 2), transform=(1, 0, 126, 0, -1, 38), crs='EPSG:4326',
                               valid_mask=np.array([[True, False], [True, True]]), sector_ids=np.zeros((2, 2)))
        self.assertEqual(sd.plate_cell(dict(lon=126.5, lat=37.5), grid), (0, 0))
        self.assertIsNone(sd.plate_cell(dict(lon=127.5, lat=37.5), grid))
        self.assertIsNone(sd.plate_cell(dict(lon=128, lat=37.5), grid))
        self.assertIsNone(sd.plate_cell(dict(lon=126.5, lat=36), grid))
        self.assertEqual(sd.plate_cell(dict(lon=127, lat=37), grid), (1, 1))
        self.assertIsNone(sd.plate_cell(dict(lon=None, lat=None), grid))

    def test_reprojects_lon_lat_to_projected_grid(self):
        from pyproj import Transformer
        x, y = Transformer.from_crs('EPSG:4326', 'EPSG:32652', always_xy=True).transform(129, 37)
        grid = SimpleNamespace(shape=(2, 2), transform=(10, 0, x - 5, 0, -10, y + 5), crs='EPSG:32652',
                               valid_mask=np.ones((2, 2), dtype=bool))
        self.assertEqual(sd.plate_cell(dict(lon=129, lat=37), grid), (0, 0))


if __name__ == '__main__':
    unittest.main()
