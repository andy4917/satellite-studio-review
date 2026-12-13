"""Plate selection updates only changing cells without stale workbook state."""
import os
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
import unittest
from pathlib import Path
import numpy as np
from PySide6.QtWidgets import QApplication
from satellite_studio_v4.app.plate_compare import PlateComparePanel


class PlateSelectionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])

    def setUp(self):
        self.panel=PlateComparePanel()
        from tempfile import TemporaryDirectory
        from satellite_studio_v4.app.synthetic_survey import write_survey_fixture
        directory=TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        workbook=write_survey_fixture(Path(directory.name)/'fixture.xlsx')
        assert self.panel.load_xlsx(workbook)

    def tearDown(self):
        self.panel.close();self.panel.deleteLater();self.app.processEvents()

    def test_gauge_selection_preserves_registry_items_and_values(self):
        p=self.panel
        original=p.registry.item(0,0)
        before=[[p.registry.item(r,c).text() for c in range(8)] for r in range(120)]
        for index in (5,24,119,0):
            p.gauge.setCurrentIndex(index)
            self.assertIs(p.registry.item(0,0),original)
            self.assertEqual(p.registry.currentRow(),index)
            self.assertEqual(p.registry.item(index,0).text(),p.gauge.currentText())
            records=sorted(p._selected_records(),key=lambda r:r['date'])
            self.assertEqual(p.measurements.rowCount(),len(records))
            self.assertEqual([p.measurements.item(r,1).text() for r in range(len(records))],
                             [str(r['ground_mm']) for r in records])
            line=p.figure.axes[-1].lines[0]
            np.testing.assert_equal(line.get_ydata(),[r['ground_mm'] for r in records])
        self.assertEqual([[p.registry.item(r,c).text() for c in range(8)] for r in range(120)],before)

    def test_replacing_same_ids_counts_and_mapping_radius_updates(self):
        p=self.panel
        state=p.export_state()
        state['settlement_state']['data']['plates'][0].update(name='changed name',lon=126.5,lat=37.4)
        state['settlement_state']['radii'][p.gauge.currentText()]=77.5
        state['records'][0]['ground_mm']=123.25
        state['records'][0]['note']='changed measurement'
        p.restore_state(state)
        self.assertEqual(p.registry.item(0,1).text(),'changed name')
        self.assertEqual(p.registry.item(0,3).text(),'126.500000')
        self.assertEqual(p.registry.item(0,4).text(),'37.400000')
        self.assertEqual(p.registry.item(0,7).text(),'77.5')
        self.assertEqual(p.measurements.item(0,1).text(),'123.25')
        self.assertEqual(p.measurements.item(0,2).text(),'changed measurement')
        p.radius.setValue(31.5);p.set_radius()
        self.assertEqual(p.registry.item(0,7).text(),'31.5')
        p.settlement_state['data']['plates'][0]['lon']=None;p._refresh_tables()
        self.assertEqual(p.registry.item(0,3).text(),'')

    def test_sparse_empty_and_repeated_refresh(self):
        p=self.panel
        target=p.gauge.itemText(1)
        p.records=[r for r in p.records if r['gauge_id']!=target]
        p.gauge.setCurrentIndex(1)
        self.assertEqual(p.measurements.rowCount(),0)
        self.assertFalse(p.figure.axes[0].lines)
        p._refresh_tables();self.assertEqual(p.measurements.rowCount(),0)
        p.gauge.setCurrentIndex(0)
        p.registry.selectRow(2)
        self.assertEqual(p.gauge.currentIndex(),2)
        self.assertEqual(p.registry.currentRow(),2)
