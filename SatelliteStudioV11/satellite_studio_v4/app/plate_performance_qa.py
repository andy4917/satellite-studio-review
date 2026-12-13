"""Isolated full-window plate-selection benchmark and numerical regression QA.

Timing is reported, not used as a flaky pass/fail threshold. Original source
workbooks/results are read-only; synthetic projects live only under QA output.
"""
from pathlib import Path
import cProfile
import hashlib
import json
import pstats
import sys
import time
import traceback
import numpy as np
from PySide6.QtCore import QEventLoop, QTimer


def start(app, window, out):
    out=Path(out);out.mkdir(parents=True,exist_ok=True)
    checks=[];errors=[];timings={};profile=cProfile.Profile()
    old_hook=sys.excepthook
    sys.excepthook=lambda *args:errors.append(''.join(traceback.format_exception(*args)))
    window.error=errors.append

    def pump(ms=1):
        loop=QEventLoop();QTimer.singleShot(ms,loop.quit);loop.exec()
        if errors:raise AssertionError(errors)

    def wait(predicate):
        until=time.monotonic()+60
        while not predicate():
            pump(10)
            if time.monotonic()>until:raise TimeoutError(str(checks))
        pump()

    def record(label):
        checks.append(label)
        (out/'progress.json').write_text(json.dumps(checks,indent=2),encoding='utf-8')

    def bench(name,actions):
        values=[]
        for action in actions:
            profile.enable();start_time=time.perf_counter()
            action();pump()
            values.append(1000*(time.perf_counter()-start_time));profile.disable()
        timings[name]={'samples_ms':values,'median_ms':float(np.median(values)),
                       'p95_ms':float(np.percentile(values,95)),'maximum_ms':max(values)}

    try:
        from satellite_studio_v4.platform.project import Project
        from satellite_studio_v4.analysis.plates import PlateGrid
        from .settlement_data import plate_cell
        from .settlement_plot import prepare_series
        from .plate_compare import compare_common_series
        project=Project.create(out/'project','Plate selection performance','insar')
        window.bind(project);window.resize(1700,1100);window.language.set_language('ko')
        w=window.insar;p=w.v4_plate_compare;view=w.v4_result_catalog.spatial
        wait(lambda:not w.v4_spatial_workflow.busy())
        for canvas in (w.v3_plates.map,w.v4_palette.canvas,view.canvas):canvas.set_basemap(False)
        bundle=Path(sys._MEIPASS) if getattr(sys,'frozen',False) else Path(__file__).resolve().parents[2]
        from .synthetic_survey import write_survey_fixture
        workbook=write_survey_fixture(out/'synthetic.xlsx')
        digest=hashlib.sha256(workbook.read_bytes()).hexdigest()
        assert p.load_xlsx(workbook),p.status.text()
        assert p.registry.rowCount()==120 and p.gauge.count()==120
        state=p.export_settlement_state();plates=state['data']['plates']
        assert sum(len(item['records']) for item in plates)==5760
        w.v4_go('plate_compare');pump(50)
        p.gauge.setCurrentIndex(1);pump()
        sequence=[2,3,4,5,6,7,2,3]
        bench('plate_input_raw',[(lambda i=i:p.gauge.setCurrentIndex(i)) for i in sequence])
        chosen=plates[p.gauge.currentIndex()]
        records=sorted([r for r in chosen['records'] if r.get('actual') is not False],key=lambda r:r['date'])
        np.testing.assert_allclose(p.figure.axes[0].lines[0].get_ydata(),[r['value_mm'] for r in records])
        assert p.measurements.rowCount()==len(p._selected_records())
        window.grab().save(str(out/'01-plate-input.png'))
        record('120_plates_5760_records_raw_selection_matches_source')

        # Create a synthetic raster and acquisition calendar. Use an
        # explicit synthetic deformation field to make numerical checks exact.
        rows,cols,epochs=180,150,216
        located=[item for item in plates if item['lon'] is not None and item['lat'] is not None]
        lon=np.array([item['lon'] for item in located]);lat=np.array([item['lat'] for item in located])
        x0,x1=lon.min()-.001,lon.max()+.001;y0,y1=lat.min()-.001,lat.max()+.001
        transform=((x1-x0)/cols,0,x0,0,-(y1-y0)/rows,y1)
        dates=tuple(str(d).replace('-','') for d in np.datetime64('2019-01-01')+np.arange(epochs)*np.timedelta64(12,'D'))
        yy,xx=np.mgrid[:rows,:cols]
        values=-np.arange(epochs)[:,None,None]*(.001+.001*np.exp(-((yy-90)**2+(xx-74)**2)/3000))
        grid=PlateGrid(values,np.ones((rows,cols),bool),transform,'EPSG:4326',dates,'m',source={'component':'LOS'})
        before_hash=hashlib.sha256(grid.values.tobytes()).hexdigest()
        p.set_insar(dates,grid.values[:,90,74],unit='m',component='LOS')
        p.gauge.setCurrentIndex(1);pump()
        bench('plate_input_insar',[(lambda i=i:p.gauge.setCurrentIndex(i)) for i in sequence])
        expected=compare_common_series(dates,grid.values[:,90,74],p._selected_records(),unit='m',component='LOS',
            include_interpolated=not p.actual_only.isChecked(),reference_date=p._reference_date())
        assert p.comparison is not None,p.status.text()
        for key in ('insar_mm','ground_mm','actual_mm','plate_curve_mm'):
            np.testing.assert_allclose(p.comparison[key],expected[key],equal_nan=True)
        record('selected_plate_insar_comparison_values_unchanged')

        header={'id':'performance-regions','kind':'regions','created':'2026-10-31T00:00:00','title':'Performance fixture'}
        payload={'grid':grid,'sectors':grid.sector_ids,'names':{1:'region'},'boundary':np.zeros(grid.shape,bool),
                 'settlement_state':state,'palette_state':{'display':{'osm':False}}}
        view.show_record(header,payload);w.v4_go('spatial_results');pump(50)
        cells=[plate_cell(item,grid) for item in located[:8]]
        assert all(cell is not None for cell in cells)
        view.point(*cells[0]);pump()
        bench('spatial_result_point',[(lambda cell=cell:view.point(*cell)) for cell in cells[1:]+cells[:3]])
        row,col=cells[2];view.point(row,col);pump()
        candidates=[item for item in plates if plate_cell(item,grid)==(row,col)]
        selected=view.plate_choice.currentData()
        candidates=[item for item in candidates if selected is None or item['id']==selected]
        mean=np.mean(grid.values,axis=(1,2))
        expected=prepare_series(grid,row,col,mean,candidates,state.get('settings',{}))
        lines=view.series_figure.axes[0].lines
        np.testing.assert_allclose(lines[0].get_ydata(),expected['values'][0],equal_nan=True)
        np.testing.assert_allclose(lines[1].get_ydata(),expected['values'][1],equal_nan=True)
        if view.plate_choice.count()>1:
            bench('spatial_result_plate_choice',[
                lambda:view.plate_choice.setCurrentIndex(1),lambda:view.plate_choice.setCurrentIndex(0),
                lambda:view.plate_choice.setCurrentIndex(1),lambda:view.plate_choice.setCurrentIndex(0)])
        window.grab().save(str(out/'02-spatial-result.png'))
        record('181x149x210_spatial_selection_cell_and_region_means_unchanged')
        assert hashlib.sha256(grid.values.tobytes()).hexdigest()==before_hash
        assert hashlib.sha256(workbook.read_bytes()).hexdigest()==digest
        assert not errors
        record('source_workbook_and_grid_unchanged')
        report={'status':'passed','checks':checks,'timings':timings,'errors':errors,
                'fixture':{'plates':120,'records':5760,'shape':[epochs,rows,cols]}}
    except Exception:
        profile.disable();report={'status':'failed','checks':checks,'timings':timings,
                                  'error':traceback.format_exc(),'errors':errors}
        app.setProperty('qaFailure',True)
    finally:
        sys.excepthook=old_hook
        profile.dump_stats(str(out/'profile.pstats'))
        with (out/'profile.txt').open('w',encoding='utf-8') as stream:
            pstats.Stats(profile,stream=stream).strip_dirs().sort_stats('cumulative').print_stats(35)
        (out/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
        print(report,flush=True)
        QTimer.singleShot(50,app.quit)
