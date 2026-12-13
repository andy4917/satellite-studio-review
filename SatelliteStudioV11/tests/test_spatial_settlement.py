import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import unittest
import numpy as np
from PySide6.QtWidgets import QApplication
from satellite_studio_v4.analysis.plates import PlateGrid
from satellite_studio_v4.app.settlement_plot import prepare_series
from satellite_studio_v4.app.region_palette import RegionPalette
from satellite_studio_v4.app.spatial_results import SpatialResultView


def fixture(component='U'):
    values=np.zeros((4,3,3));values[1,:,:]=-.01;values[2,:,:]=-.02;values[3,:,:]=-.03
    values[2,1,1]=np.nan
    grid=PlateGrid(values,np.ones((3,3),bool),(.001,0,127.0,0,-.001,37.0),'EPSG:4326',
        ('20260101','20260113','20260125','20260206'),'m',source={'component':component})
    plate=dict(id='SP-001',name='Measured',site='Site',lon=127.0015,lat=36.9985,installed='2025-12-01',note='note',
        records=[dict(date='2025-12-20',value_mm=0,note='outside'),dict(date='2026-01-19',value_mm=30,note='actual'),dict(date='2026-02-18',value_mm=60,note='outside')])
    state=dict(data=dict(schema_version=1,plates=[plate]),radii={'SP-001':100.0},visible=dict(plates=True,radii=True),
        settings=dict(insar_positive='up',plate_positive='down',convert_los=False,reference_date=None))
    return grid,plate,state


class SeriesTests(unittest.TestCase):
    def test_calendar_baseline_brackets_and_gaps(self):
        grid,plate,state=fixture()
        result=prepare_series(grid,1,1,None,[plate],state['settings'])
        self.assertTrue(result['comparable'])
        self.assertEqual(result['reference'],'2026-01-01')
        np.testing.assert_allclose(result['ground'][0]['common'],[0,12,24,36])
        self.assertTrue(np.isnan(result['values'][0][2]))
        self.assertEqual(list(map(str,result['ground'][0]['actual_dates'])),['2026-01-19'])
        self.assertEqual(result['ground'][0]['notes'],['actual'])
        self.assertIn(np.datetime64('2026-01-19'),result['ground'][0]['line_dates'])

    def test_los_is_never_silently_vertical(self):
        grid,plate,state=fixture('LOS')
        result=prepare_series(grid,1,1,None,[plate],state['settings'])
        self.assertFalse(result['separate']);self.assertEqual(result['unit'],'mm')
        self.assertAlmostEqual(result['values'][0][1],-10)
        state['settings'].update(convert_los=True,incidence_deg=60)
        result=prepare_series(grid,1,1,None,[plate],state['settings'])
        self.assertTrue(result['comparable']);self.assertAlmostEqual(result['values'][0][1],-10)
        self.assertFalse(result['los_assumption'])

    def test_reference_between_dates_is_interpolated_not_extrapolated(self):
        grid,plate,state=fixture('LOS')
        state['settings']['reference_date']='2026-01-07'
        result=prepare_series(grid,1,1,None,[plate],state['settings'])
        self.assertTrue(result['comparable']);self.assertEqual(result['reference'],'2026-01-07')
        np.testing.assert_allclose(result['values'][0], [5,-5,np.nan,-25], equal_nan=True)
        p=result['ground'][0]
        self.assertEqual(p['line_values'][list(map(str,p['line_dates'])).index('2026-01-07')],0)
        state['settings']['reference_date']='2025-01-01'
        self.assertTrue(prepare_series(grid,1,1,None,[plate],state['settings'])['separate'])

    def test_no_extrapolation_and_coordinate_only(self):
        grid,plate,state=fixture()
        plate['records']=plate['records'][1:]
        result=prepare_series(grid,1,1,None,[plate],state['settings'])
        self.assertTrue(np.isnan(result['ground'][0]['common'][0]))
        other=dict(plate,id='SP-002',records=[])
        result=prepare_series(grid,1,1,None,[plate,other],state['settings'])
        self.assertTrue(result['comparable']);self.assertEqual(result['empty_ids'],['SP-002'])

    def test_legacy_imported_interpolation_flags(self):
        grid,plate,state=fixture()
        plate['records'][1]['actual']=False
        result=prepare_series(grid,1,1,None,[plate],state['settings'])
        self.assertEqual(len(result['ground'][0]['actual_dates']),0)
        state['settings']['actual_only']=False
        result=prepare_series(grid,1,1,None,[plate],state['settings'])
        self.assertEqual(result['ground'][0]['actual_flags'],[False])


class WidgetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])

    def test_independent_overlay_state_restore_and_result(self):
        grid,plate,state=fixture()
        palette=RegionPalette();palette.osm.setChecked(False);palette.set_grid(grid)
        boundary=palette.model.boundary.copy();sectors=palette.model.sectors.copy()
        palette.set_settlement_state(state)
        self.assertTrue(palette.analysis_save_button.isEnabled())
        self.assertTrue(palette.results_apply_button.isEnabled())
        self.assertFalse(palette.apply_button.isEnabled())
        self.assertEqual(len(palette.canvas._layer_items['measured_plates']),3)
        from pyproj import Transformer,Geod
        circle=palette.canvas._layer_items['measured_plates'][0].path()
        point=circle.elementAt(0)
        lon,lat=Transformer.from_crs(3857,4326,always_xy=True).transform(point.x,-point.y)
        distance=Geod(ellps='WGS84').inv(plate['lon'],plate['lat'],lon,lat)[2]
        self.assertAlmostEqual(distance,100.0,places=3)
        palette.radius_toggle.setChecked(False)
        self.assertEqual(len(palette.canvas._layer_items['measured_plates']),2)
        palette.measured_toggle.setChecked(False)
        self.assertEqual(len(palette.canvas._layer_items['measured_plates']),0)
        palette.insar_toggle.setChecked(False)
        self.assertFalse(palette.canvas.item.isVisible())
        np.testing.assert_array_equal(boundary,palette.model.boundary);np.testing.assert_array_equal(sectors,palette.model.sectors)
        snapshot=palette.export_state();palette.restore_state(snapshot)
        self.assertFalse(palette.canvas.item.isVisible())
        result=SpatialResultView()
        payload=dict(grid=grid,sectors=np.ones(grid.shape,int),names={1:'Zone 1'},settlement_state=state,palette_state=snapshot)
        header=dict(kind='regions',id='test',title='Regions',created='2026-10-16T00:00:00')
        result.show_record(header,payload);result.point(1,1)
        self.assertFalse(any(s['name']=='SP-001' for s in result._series_hover.series))
        self.assertTrue(result.plate_choice.isHidden())
        result.resize(1200,800);result.show();self.app.processEvents();result.series.draw()
        from matplotlib.backend_bases import MouseEvent
        actual=result._series_hover.series[-1]
        px,py=actual['line'].axes.transData.transform((actual['x'][0],actual['y'][0]))
        result._series_hover._motion(MouseEvent('motion_notify_event',result.series,px,py))
        annotation=result._series_hover.annotations[actual['line'].axes]
        self.assertTrue(annotation.get_visible());self.assertTrue(annotation.get_text())
        saved=result.export_view_snapshot();self.assertEqual(saved['view_state']['cell'],[1,1])
        result.show_record(header,saved);self.assertEqual(result._selected_cell,(1,1))
        result.show_record(dict(header,kind='comparison'),dict(settlement_state=state,comparison=None,insar=None))
        self.assertEqual(result.layer.currentData(),'SP-001')
        self.assertEqual(len(result._comparison_hover.series),1)
        result.close();palette.close()

    def test_plate_only_saved_result_keeps_negative_originals(self):
        grid,plate,state=fixture()
        state['settings']['plate_positive']='up'
        plate['records'][1]['value_mm']=-30.
        plate['records'][2]['value_mm']=-60.
        result=SpatialResultView()
        header=dict(kind='comparison',id='raw',title='Plate comparison',created='2026-10-29T00:00:00')
        try:
            result.show_record(header,dict(settlement_state=state,comparison=None,insar=None))
            np.testing.assert_allclose(result.figure.axes[0].lines[0].get_ydata(), [0,-30,-60])
        finally:
            result.close()

    def test_empty_regions_defer_raster_fit_until_visible(self):
        grid,plate,state=fixture()
        result=SpatialResultView();result.resize(1200,800)
        header=dict(kind='regions',id='empty',title='Regions',created='2026-10-16T00:00:00')
        payload=dict(grid=grid,sectors=np.zeros(grid.shape,int),settlement_state=state,palette_state={'display':{'osm':False}})
        result.show_record(header,payload);result.show()
        self.app.processEvents();self.app.processEvents()
        canvas=result.canvas
        visible=canvas.mapToScene(canvas.viewport().rect()).boundingRect()
        self.assertTrue(visible.intersects(canvas.item.sceneBoundingRect()))
        self.assertGreater(canvas.mapFromScene(canvas.item.sceneBoundingRect()).boundingRect().width(),50)
        result.close()


if __name__=='__main__':unittest.main()
