"""Close the real shell during an actual cancellable QThread operation."""
from pathlib import Path
import json,time,traceback,sys
from PySide6.QtCore import QTimer


def start(app,window,out):
    out=Path(out);out.mkdir(parents=True,exist_ok=True)
    from satellite_studio_v4.platform.project import Project
    from satellite_studio_v4.analysis.plates import Cancelled
    try:
        project=Project.create(out/'Project','Close during work QA','insar');window.bind(project)
        w=window.insar
        def launch():
            import numpy as np
            from satellite_studio_v4.analysis.plates import PlateGrid
            rng=np.random.default_rng(403)
            grid=PlateGrid(rng.normal(size=(3,55,65)),np.ones((55,65),bool),
                (20,0,520000,0,-20,3800000),'EPSG:32653',('20200101','20200201','20200301'),'m')
            if '--save-close' in sys.argv:
                flow=w.v4_spatial_workflow
                original_save=flow.store.save
                calls=[]
                def delayed_save(*args):
                    calls.append(args[1])
                    if len(calls)==1:time.sleep(9)
                    return original_save(*args)
                flow.store.save=delayed_save
                payload=dict(grid=grid,sectors=grid.sector_ids,boundary=np.zeros(grid.shape,bool),names={1:'Saved area'})
                started=time.monotonic()
                first=flow.enqueue('regions','Close save 1',payload)
                second=flow.enqueue('regions','Close save 2',payload)
                assert flow.writer is not None and len(flow.queue)==1
                def saved_on_close():
                    try:
                        from satellite_studio_v4.app.spatial_store import SpatialStore
                        store=SpatialStore(project.root)
                        headers=store.records()
                        assert {h['id'] for h in headers}=={first,second}
                        for identifier in (first,second):
                            _,loaded=store.load(identifier)
                            assert loaded['grid'].fingerprint()==grid.fingerprint()
                            assert np.array_equal(loaded['boundary'],payload['boundary'])
                        elapsed=time.monotonic()-started
                        assert elapsed>=9 and flow.writer is None and not flow.queue
                        assert calls==['Close save 1','Close save 2'] and not window.isVisible()
                        report=dict(status='passed',seconds=elapsed,saved_records=len(headers),
                            checks=['Two explicit saves remain queued while application closes',
                                    'A save exceeding the eight-second exit timeout completes',
                                    'Both snapshots reopen from disk after the save queue drains'])
                    except Exception:
                        report=dict(status='failed',error=traceback.format_exc())
                    (out/'report.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
                    app.setProperty('qaFailure',report['status']!='passed')
                app.aboutToQuit.connect(saved_on_close)
                window.close()
                return
            w.v3_plates.set_grid_object(grid)
            w.v3_plates._start('groups',dict(grid=grid,default_k=20))
            assert w.v3_plates.worker is not None and window.can_switch()
            other=Project.create(out/'Other','Switch during work QA','insar')
            window.bind(other)
            assert window.project is other and w.v3_plates.worker is not None
            window.close_project()
            assert window.insar is None and window.can_switch()
            started=time.monotonic()
            def observed():
                passed=w.v3_plates.worker is None and not window.isVisible()
                report=dict(status='passed' if passed else 'failed',seconds=time.monotonic()-started,
                    checks=['Project switching succeeds while another project computes',
                            'Project close returns to launcher immediately',
                            'Application close cancels a real SKATER worker and exits without a blocking dialog'])
                (out/'report.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
                app.setProperty('qaFailure',not passed)
            app.aboutToQuit.connect(observed)
            window.close()
        QTimer.singleShot(600,launch)
    except Exception:
        (out/'report.json').write_text(json.dumps(dict(status='failed',error=traceback.format_exc())),encoding='utf-8')
        app.setProperty('qaFailure',True);app.quit()
