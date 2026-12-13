"""V5 end-to-end smoke test for bundled field data and synthetic saved inputs."""
from pathlib import Path
import json, sys, traceback, time, hashlib
import numpy as np
from PySide6.QtCore import QEventLoop,QTimer

def start(app,window,out):
 out=Path(out);checks=[];errors=[];bundled_workbook=None
 old_hook=sys.excepthook
 sys.excepthook=lambda *a:errors.append(''.join(traceback.format_exception(*a)))
 window.error=errors.append
 def pump(ms=10):
  loop=QEventLoop();QTimer.singleShot(ms,loop.quit);loop.exec()
  if errors:raise AssertionError(errors)
 def wait(fn,seconds=60):
  until=time.monotonic()+seconds
  while not fn():
   pump(20)
   if time.monotonic()>until:raise TimeoutError(str(checks))
  pump()
 def check(name):
  checks.append(name);print(name,flush=True)
  (out/'progress.json').write_text(json.dumps(checks,ensure_ascii=False,indent=2),encoding='utf-8')
 try:
  from satellite_studio_v4.platform.project import Project
  from satellite_studio_v4.analysis.plates import PlateGrid
  from satellite_studio_v4.app.settlement_data import write_template,plate_cell
  from satellite_studio_v4.app.minimal_storage import SessionStore
  from satellite_studio_v4.app.spatial_canvas import stroke_segment
  from satellite_studio_v4.app.settlement_plot import prepare_series
  project=Project.create(out/'project','V5 실측값 데이터 검증','insar');window.bind(project);window.resize(1560,1020)
  w=window.insar;flow=w.v4_spatial_workflow;cat=w.v4_result_catalog;p=w.v4_plate_compare;palette=w.v4_palette
  wait(lambda:not flow.busy());cat.set_manager_visible(False)
  for canvas in (w.v3_plates.map,palette.canvas,cat.spatial.canvas):canvas.set_basemap(False)
  bundle=Path(sys._MEIPASS) if getattr(sys,'frozen',False) else Path(__file__).resolve().parents[2]
  from .synthetic_survey import write_survey_fixture
  actual=write_survey_fixture(out/'synthetic.xlsx')
  assert actual.is_file(),f'Required synthetic workbook is missing: {actual}'
  assert p.load_xlsx(actual),p.status.text()
  actual_state=p.export_settlement_state();data=actual_state['data'];plates=data['plates']
  located=[plate for plate in plates if plate['lon'] is not None and plate['lat'] is not None]
  missing=[plate for plate in plates if plate['lon'] is None and plate['lat'] is None]
  record_count=sum(len(plate['records']) for plate in plates)
  assert len(plates)==120 and record_count==5760,(len(plates),record_count)
  assert len(located)==115 and len(missing)==5,(len(located),len(missing))
  assert sorted(plate['id'] for plate in missing)==[f'TEST-{i:03}' for i in range(115,120)]
  assert data['input_positive']=='up' and p.plate_sign.currentData()=='up'
  assert data['input_unit']=='mm' and data['source_format']=='v5_template'
  assert p.registry.rowCount()==120 and p.gauge.count()==120
  assert p.measurements.rowCount()==len(plates[0]['records'])
  w.v4_go('plate_compare');pump(100)
  assert p.figure.axes and any(np.min(line.get_ydata())<0 for line in p.figure.axes[0].lines if len(line.get_ydata()))
  window.grab().save(str(out/'05-actual-plate-input.png'))
  for plate in missing:
   p.gauge.setCurrentIndex(p.gauge.findText(plate['id']));pump()
   assert p.gauge.currentText()==plate['id'] and p.measurements.rowCount()==len(plate['records'])
  window.grab().save(str(out/'06-actual-unmapped-plate.png'))
  bundled_workbook=dict(path=str(actual),sha256=hashlib.sha256(actual.read_bytes()).hexdigest(),
                        plates=len(plates),measurements=record_count,coordinates=len(located),
                        missing_coordinates=[plate['id'] for plate in missing],input_positive=data['input_positive'])
  check('synthetic_xlsx_120_plates_5760_records_115_coordinates_5_unmapped_original_up_sign')
  fixture=out/'plate-example.xlsx';write_template(fixture)
  assert p.load_xlsx(fixture),p.status.text()
  assert p.registry.rowCount()==5 and p.measurements.rowCount()==6
  assert p.gauge.count()==5 and p.analysis_save_button.isEnabled()
  p.gauge.setCurrentIndex(1);pump();assert p.measurements.rowCount()==6
  p.gauge.setCurrentIndex(0);w.v4_go('plate_compare');pump(100)
  assert p.figure.axes and len(p.figure.axes[0].lines)>0
  window.grab().save(str(out/'01-plate-input.png'))
  before={h['id'] for h in flow.store.records()};p.analysis_save_button.click()
  wait(lambda:not flow.busy() and not cat.pending_reads)
  added={h['id'] for h in flow.store.records()}-before;assert len(added)==1
  input_id=added.pop();header,state=flow.store.load(input_id)
  assert header['kind']=='comparison' and state['settlement_state']['data']['plates']
  assert cat._loaded,cat.status.text()
  check('xlsx_5_plates_tables_raw_chart_and_input_only_save')
  dates=('20260101','20260113','20260125','20260206','20260218','20260302')
  values=-np.arange(6)[:,None,None]*.005*np.ones((6,10,12));values[2,8,8]=np.nan
  grid=PlateGrid(values,np.ones((10,12),bool),(.001,0,126.998,0,-.001,37.005),'EPSG:4326',dates,'m',source={'component':'UP'})
  flow.accept_grid(grid);palette.osm.setChecked(False)
  skater_before=w.v3_plates.grid
  p.apply_button.click();pump()
  assert w.v3_plates.grid is skater_before
  assert not palette.model.names and not palette.apply_button.isEnabled()
  assert palette.results_apply_button.isEnabled()
  assert len(palette.settlement_state['data']['plates'])==5
  palette.measured_radius.setValue(75);palette._apply_measured_radius();pump()
  assert p.export_settlement_state()['radii']['SP-001']==75
  p.apply_button.click();pump()
  assert palette.settlement_state['radii']['SP-001']==75
  before={h['id'] for h in flow.store.records()};palette.results_apply_button.click()
  wait(lambda:not flow.busy() and not cat.pending_reads)
  region_id=({h['id'] for h in flow.store.records()}-before).pop()
  header,saved=flow.store.load(region_id)
  assert header['kind']=='regions' and not saved['sectors'].any()
  assert len(saved['settlement_state']['data']['plates'])==5
  view=cat.spatial;assert cat._loaded,cat.status.text()
  plate=saved['settlement_state']['data']['plates'][0];cell=plate_cell(plate,grid);assert cell is not None
  view.point(*cell);pump();assert view.series.isVisible()
  assert len(view.series_figure.axes[0].lines)>=3
  viewport=view.canvas.mapToScene(view.canvas.viewport().rect()).boundingRect()
  assert viewport.intersects(view.canvas.item.sceneBoundingRect()),'Source raster outside result viewport'
  window.grab().save(str(out/'02-cell-plate-result.png'))
  check('measured_plates_apply_without_regions_and_never_change_skater')
  w.v4_go('palette')
  corners=[(1,1),(1,10),(8,10),(8,1),(1,1)];cells=[]
  for a,b in zip(corners,corners[1:]):cells.extend(stroke_segment(a,b))
  palette.canvas.paint_stroke(cells,False,1);pump()
  assert len(palette.model.names)==1
  sector_before=palette.model.sectors.copy();boundary_before=palette.model.boundary.copy()
  for control in (palette.osm,palette.grid_toggle,palette.insar_toggle,palette.measured_toggle,palette.radius_toggle):
   control.setChecked(False);pump();control.setChecked(True);pump()
  palette.osm.setChecked(False)
  np.testing.assert_array_equal(sector_before,palette.model.sectors)
  np.testing.assert_array_equal(boundary_before,palette.model.boundary)
  window.grab().save(str(out/'03-palette.png'))
  palette.results_apply_button.click();wait(lambda:not flow.busy() and not cat.pending_reads)
  view.point(*cell);pump();assert len(view.series_figure.axes[0].lines)>=4
  assert any('평균' in line.get_label() for line in view.series_figure.axes[0].lines),'Region mean missing'
  window.grab().save(str(out/'04-region-cell-plate.png'))
  plotted=prepare_series(grid,*cell,np.mean(grid.values[:,sector_before==1],axis=1),[plate],saved['settlement_state']['settings'])
  assert plotted['comparable'] and plotted['unit']=='mm'
  assert [str(d) for d in plotted['dates']]==['2026-01-01','2026-01-13','2026-01-25','2026-02-06','2026-02-18','2026-03-02']
  assert len(plotted['ground'][0]['common'])==len(dates)
  check('region_mean_cell_plate_actual_dates_and_independent_visibility')
  # Saving view creates a fresh durable record, then resumes inputs without the XLSX.
  snapshot=view.export_view_snapshot();new_id=flow.save_result_view(snapshot)
  wait(lambda:not flow.busy() and not cat.pending_reads)
  fresh=SessionStore(project.root,project);rh,rp=fresh.load(new_id)
  fixture.unlink();flow.restore_result(rh,rp);pump()
  assert p.gauge.count()==5 and p.measurements.rowCount()==6
  assert palette.settlement_state['data']['plates'][0]['records'][1]['value_mm']==12.5
  np.testing.assert_array_equal(palette.model.sectors,sector_before)
  check('view_state_saved_and_restored_after_excel_deleted')
  for language in ('en','ko'):
   window.language.set_language(language);pump()
  check('language_switch_preserves_data')
  report=dict(status='passed',checks=checks,errors=errors,bundled_workbook=bundled_workbook)
 except Exception:
  report=dict(status='failed',checks=checks,error=traceback.format_exc(),errors=errors,bundled_workbook=bundled_workbook)
  app.setProperty('qaFailure',True)
 finally:
  sys.excepthook=old_hook
  (out/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
  print(report,flush=True)
  QTimer.singleShot(50,app.quit)

