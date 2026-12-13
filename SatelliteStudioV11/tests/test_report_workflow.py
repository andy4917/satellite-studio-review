import os
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
from datetime import date
import tempfile
from pathlib import Path
import json
import unittest
import numpy as np
from satellite_studio_v4.analysis.plates import PlateGrid,year_end_feature_indices
from satellite_studio_v4.app.plate_edit import group_regions


def grid_fixture():
    dates=sorted([date(y,1,1) for y in range(2019,2027)]+[date(y,12,31) for y in range(2019,2026)])
    rates=np.array([[0.,.025,0.,.024]])
    fractions=np.array([d.year-2019+(d-date(d.year,1,1)).days/(date(d.year+1,1,1)-date(d.year,1,1)).days for d in dates])
    values=fractions[:,None,None]*rates
    return PlateGrid(values,np.ones((1,4),bool),(20,0,289000,0,-20,4161000),'EPSG:32652',
        tuple(d.isoformat() for d in dates),'m',np.array([[1,1,2,2]]),{'component':'LOS','orbit_direction':'ASCENDING'})


class WorkflowTests(unittest.TestCase):
    def test_strict_threshold_and_weighted_annual_representative(self):
        grid=grid_fixture(); before=grid.values.copy()
        result=group_regions(grid,2,initial_labels=np.array([[1,2,3,4]]),threshold_m=.025)
        self.assertEqual(len(result['before_groups']),4)
        self.assertEqual(len(result['groups']),3)
        first=result['labels'][0,:2];second=result['labels'][0,2:]
        self.assertNotEqual(first[0],first[1])
        self.assertEqual(second[0],second[1])
        group=next(g for g in result['groups'] if g['sector']==2)
        self.assertAlmostEqual(group['mean_annual_los_m_per_year'],.012)
        np.testing.assert_allclose(group['annual_los_m'],[.012])
        np.testing.assert_array_equal(grid.values,before)
        self.assertFalse(result['metadata']['vertical_conversion'])

    def test_sse_is_sum_over_groups_and_sectors(self):
        grid=grid_fixture()
        result=group_regions(grid,1)
        selected=year_end_feature_indices(grid)
        expected=0.
        for sector in (1,2):
            values=(grid.values[-1]-grid.values[-3])[None,grid.sector_ids==sector]
            expected+=float(np.square(values-values.mean(axis=1,keepdims=True)).sum())
        self.assertAlmostEqual(result['metadata']['sse_total_m2'],expected)
        self.assertEqual(len(result['before_groups']),2)
        self.assertAlmostEqual(sum(result['metadata']['sse_by_sector_m2'].values()),expected)

    def test_panel_uses_report_defaults_and_roundtrips_units(self):
        from PySide6.QtWidgets import QApplication
        from satellite_studio_v4.app.skater_panel import SkaterPanel
        app=QApplication.instance() or QApplication([])
        panel=SkaterPanel(); panel.osm.setChecked(False)
        panel.set_grid_object(grid_fixture())
        self.assertEqual(panel._indices(),year_end_feature_indices(panel.grid).tolist())
        self.assertEqual(panel.k.value(),3)
        self.assertEqual(panel.threshold.value(),2.5)
        self.assertEqual(panel.radius.value(),120)
        self.assertTrue(panel.merge.isChecked())
        captured=[];panel._start=lambda kind,args:captured.append((kind,args))
        panel.run_grouping()
        self.assertEqual(captured[0][1]['threshold_m'],.025)
        self.assertEqual(captured[0][1]['start_year'],2019)
        panel.threshold.setValue(1.25)
        state=panel.export_state()
        panel.restore_state(state)
        self.assertEqual(panel.threshold.value(),1.25)
        self.assertEqual(panel._indices(),state['settings']['selected_dates'])
        panel.grouping=group_regions(panel.grid,1,threshold_m=.025)
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'report.json'
            panel.export_report(path)
            data=json.loads(path.read_text(encoding='utf8'))
            self.assertEqual(data['grouping']['metadata']['threshold_unit'],'m/year')
            self.assertIn('mean_annual_los_m_per_year',path.with_suffix('.annual-groups.csv').read_text(encoding='utf-8-sig'))
        panel.close();app.processEvents()


if __name__=='__main__':unittest.main()
