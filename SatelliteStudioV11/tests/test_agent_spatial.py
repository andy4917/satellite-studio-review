"""Exercise the project-bound tools through a real isolated Studio workspace."""
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import traceback
import uuid


def test_native_spatial_tools(tmp_path):
    result = subprocess.run([sys.executable, str(Path(__file__).resolve()), str(tmp_path)],
                            capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=150)
    report = tmp_path / 'native-spatial.json'
    assert report.exists(), result.stderr[-3000:]
    details = json.loads(report.read_text('utf-8'))
    assert result.returncode == 0 and details['status'] == 'passed', details


def exercise(app, window, output):
    import h5py
    import numpy as np
    from PySide6.QtTest import QTest
    from satellite_studio_v4.app.settlement_data import write_template

    report = {}
    try:
        assert app.platformName() == 'offscreen'
        window.create_project('Spatial commands', str(output / 'projects'), 'insar')
        bridge = window.agent_connection.bridge
        project = window.project
        assert project.root.resolve().is_relative_to(output)
        w = window.insar

        def dispatch(command, **args):
            return bridge.dispatch(dict(token=bridge.token, client_id='spatial-qa', id=uuid.uuid4().hex,
                                        command=command, args=args))

        def call(command, **args):
            response = dispatch(command, **args)
            assert response['ok'], response
            return response['result']

        def wait_idle():
            until = time.monotonic() + 55
            while True:
                status = call('spatial_status')
                if status['ready_for_command']:
                    return status
                assert time.monotonic() < until, status
                call('heartbeat')
                QTest.qWait(60)

        call('agent_connect', client_id='spatial-qa', name='Spatial QA', mode='assist')
        wait_idle()
        path = project.root / 'analysis' / 'test_run' / 'timeseries.h5'
        path.parent.mkdir(parents=True, exist_ok=True)
        rows, cols = np.indices((12, 12))
        rates = 0.005 + (rows * 12 + cols) / 2000
        with h5py.File(path, 'w') as raster:
            raster['timeseries'] = np.array([rates * i for i in range(8)])
            raster['date'] = np.array([f'{y}0101' for y in range(2019, 2027)], dtype='S8')
            raster.attrs.update(dict(X_FIRST=288600., Y_FIRST=4162500., X_STEP=20., Y_STEP=-20.,
                                     EPSG='32652', UNIT='m', FILE_TYPE='timeseries'))
        project.register_result(path)
        call('load_spatial_input')
        status = wait_idle()
        assert Path(status['palette_source']['path']) == path, status
        report['loaded_source'] = path.name
        call('navigate',page='palette')
        app.processEvents()
        snap=call('inspect_palette_map')
        import base64
        from PySide6.QtGui import QImage
        img=QImage.fromData(base64.b64decode(snap['image_jpeg']))
        assert not img.isNull() and img.width()==snap['width']
        assert len(snap['pixel_to_epsg3857'])==6 and snap['shape']==[12,12]
        assert snap['grid_fingerprint']==status['palette_grid']['grid_fingerprint']
        from satellite_studio_v4.app.project_mcp import ProjectServer
        server=ProjectServer(project.root/'test-route.json')
        server.call=lambda name,args:dict(ok=True,result=snap)
        answer=server.handle(dict(id=7,method='tools/call',params=dict(name='inspect_palette_map')))
        assert [item['type'] for item in answer['result']['content']]==['text','image']
        report['map_image']=True

        data = project.root / 'settlement.xlsx'
        write_template(data)
        linked = call('link_settlement_workbook', path=data.name)
        assert linked['measured_plates'] == 5 and linked['located_plates'] > 0, linked
        assert len(w.v4_palette.settlement_state['data']['plates']) == 5
        report['workbook'] = linked

        started = call('run_skater', total_groups=24)
        assert started['scope'] == 'source_sectors' and started['input_sectors'] == [1]
        status = wait_idle()
        assert status['grouping_state'] == 'groups' and status['groups'] == 24, status
        assert w.v3_plates.group_table.rowCount() == 24
        assert len(w.v3_plates.map._measured_state['data']['plates']) == 5
        report['groups_from_grid'] = status['groups']

        record_id = call('save_spatial_result', kind='skater')['result_id']
        status = wait_idle()
        assert any(r['id'] == record_id for r in status['saved_results'])
        header, snapshot = w.v4_spatial_workflow.store.load(record_id)
        assert header['kind'] == 'skater' and len(snapshot['grouping']['groups']) == 24
        assert len(snapshot['palette_state']['settlement_state']['data']['plates']) == 5
        report['stored_groups'] = len(snapshot['grouping']['groups'])
        call('load_spatial_input', saved_id=record_id)
        status = wait_idle()
        assert status['groups'] == 24 and status['located_plates'] == 5
        report['restored_groups'] = status['groups']

        model = w.v4_palette.model
        ring = [(r, c) for r in range(1, 11) for c in range(1, 11) if r in (1, 10) or c in (1, 10)]
        fingerprint = call('spatial_status')['palette_grid']['grid_fingerprint']
        args = dict(grid_fingerprint=fingerprint, cells=[list(cell) for cell in ring])
        assert not dispatch('paint_boundary_cells', **dict(args, cells=[[0, 0], [-1, 1]]))['ok']
        assert not model.boundary.any()
        assert not dispatch('paint_boundary_cells', **dict(args, grid_fingerprint='stale'))['ok']
        previous = None
        for first in (1, 7):
            small = [[r, c] for r in range(first, first+4) for c in range(2, 6)
                     if r in (first, first+3) or c in (2, 5)]
            painted = call('paint_boundary_cells', **dict(args, cells=small))
            if previous is None:
                assert painted['closed_regions'] == 1
                north_id = next(iter(model.names))
                assert model.rename(north_id, 'North')
                previous = (model.sectors == north_id).copy()
            else:
                assert painted['closed_regions'] == 2 and model.names[north_id] == 'North'
                assert np.array_equal(previous, model.sectors == north_id)
        # Return to the empty palette for the single-sector grouping exercise.
        assert model.undo() and model.undo() and model.undo()
        assert not model.boundary.any()
        result = call('paint_boundary_cells', **args)
        assert result['closed_regions'] == 1 and result['added_cells'] == len(ring)
        assert call('paint_boundary_cells', **args)['added_cells'] == 0
        region = next(iter(model.names))
        assert model.rename(region, 'Survey area')
        rejected = dispatch('load_spatial_input', saved_id=record_id)
        assert not rejected['ok'] and model.names[region] == 'Survey area', rejected
        started = call('run_skater', total_groups=24)
        assert started['scope'] == 'palette_regions' and started['input_sectors'] == [region]
        status = wait_idle()
        groups = w.v3_plates.grouping['labels']
        assert status['groups'] == 24 and w.v3_plates.names == {region: 'Survey area'}
        assert np.array_equal(groups > 0, model.sectors > 0)
        report['grouped_inside_hand_drawn_region'] = int(np.count_nonzero(groups))
        assert not dispatch('run_skater', total_groups=True)['ok']
        assert w.v3_plates.grouping['labels'] is groups
        for fn in ('palette','moran','rank','cover','plates','slope','skater'):
            assert call('open_design_panel',panel=fn)['opened']==fn
        fmt=call('save_palette_format')['saved_id']
        wait_idle()
        assert model.rename(region,'Unsaved edit')
        wait_idle()
        assert call('load_palette_format',saved_id=fmt)['loading']==fmt
        assert wait_idle()['active_format_id']==fmt
        assert w.v10_studio.region['names'][region]=='Survey area'
        assert model.names[region]=='Unsaved edit'
        assert len(w.v10_studio._settlement()['plates'])==5
        report['format_snapshot']=True
        assert w.preparation.open_button.isEnabled() and w.preparation.saved_id==fmt
        w.v4_go('palette')
        w.preparation.open_button.click()
        assert wait_idle()['active_format_id']==fmt
        assert w.pages.currentWidget() is w.v10_studio
        studio=w.v10_studio
        studio.show_function('cover')
        assert not studio.cv_run.isEnabled() and not studio.cv_open_skater.isHidden()
        studio.cv_open_skater.click()
        assert studio.fn=='skater'
        studio.show_function('comparison')
        assert studio.history.isHidden() and studio.map_tools.isHidden()
        assert studio.settings_pages['comparison'].isAncestorOf(studio.comparison_page.start_date)
        report['tool_flow']=True
        studio=w.v10_studio
        # Use the same explicit run button exposed to a person in each panel.
        for panel,button in [('skater',studio.sk_run),('rank',studio.rk_run),('cover',studio.cv_run)]:
            call('configure_analysis_period',panel=panel,start='2024-01-01',end='2025-01-01',
                 unit='monthly',quantity='cumulative')
            if panel=='skater':
                studio.sk_neighbors.setCurrentIndex(studio.sk_neighbors.findData('queen'))
                studio.sk_objective.setCurrentIndex(studio.sk_objective.findData('last'))
                studio.sk_kmax.setValue(2)
            elif panel=='rank':
                studio.rk_direction.setCurrentIndex(1)
                studio.rk_summary.setCurrentIndex(1)
            else:
                studio.cv_target.setCurrentIndex(1)
                studio.cv_radii.setText('40')
            assert button.isEnabled() and getattr(studio,panel) is None
            button.click()
            wait_idle()
            record=getattr(studio,panel)
            assert record is not None,(panel,studio.status.text())
            assert record['params']['temporal']['unit']=='monthly'
        assert studio.skater['features'].shape[0]==12
        assert studio.skater['params']['adjacency']=='queen' and studio.skater['params']['objective']=='last'
        assert studio.rank['params']['direction']=='ascending' and studio.rank['params']['summary']=='mean'
        assert studio.cover['params']['target']=='median'
        report['explicit_run_buttons']=['skater','rank','cover','moran']
        studio.mo_scope.setCurrentIndex(studio.mo_scope.findData('wide'))
        studio.mo_mode.setCurrentIndex(studio.mo_mode.findData('band'))
        studio.mo_width.setValue(10); studio.mo_step.setValue(20); studio.mo_max.setValue(80)
        params=call('configure_analysis_period',panel='moran',start='2024-01-01',end='2025-01-01',unit='monthly',quantity='cumulative',selected='2024-04')
        assert params['conditions']['selected']=='2024-04'
        assert studio.moran is None and not studio._busy.get('moran')
        assert call('run_design',panel='moran')['started']=='moran'
        deadline=time.monotonic()+30
        while studio._busy.get('moran'):
            QTest.qWait(50)
            assert time.monotonic()<deadline
        wait_idle()
        assert [r['inner_m'] for r in studio.moran['rows']]==[10,30,50,70]
        applied=studio.moran
        assert applied['params']['temporal']['selected']=='2024-04'
        studio.mo_step.setValue(40)
        assert studio.moran is applied and studio._applied_moran()['step']==20
        assert not studio._busy.get('moran')
        studio.mo_run.click()
        wait_idle()
        assert studio.moran['params']['step']==40
        mr=next(x['id'] for x in call('spatial_status')['saved_results'] if x['kind']=='studio_moran')
        assert call('open_design_run',saved_id=mr)['loading']==mr
        while studio._busy.get('record'):QTest.qWait(30)
        report['public_routes']='Moran 20/10; seven panels; stored record reopened; plate save propagated'
        missing = project.root / 'missing-coordinates.csv'
        missing.write_text('gauge_id,date,ground_mm\nSP-X,2026-01-01,3\n', encoding='utf-8')
        linked = call('link_settlement_workbook', path=missing.name)
        assert linked['unmapped_plates'] == 1 and not linked['palette_overlay_applied']
        current = w.v3_plates.map._measured_state['data']['plates']
        assert len(current) == 1 and current[0]['id'] == 'SP-X' and current[0]['records']
        report['preserved_unlocated_measurement'] = current[0]['id']
        from satellite_studio_v4.input.language import native
        for code,label in [('ja','編集を保存'),('en','Save edit'),('ko','편집 저장')]:
            window.language.set_language(code)
            assert native(w.preparation.save_button,'text')==label,(code,native(w.preparation.save_button,'text'))
            assert window.language.start_selector.currentData()==code
        report['language_switch']=True
        report['status'] = 'passed'
    except Exception:
        report.update(status='failed', error=traceback.format_exc())
    finally:
        (output / 'native-spatial.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
        app.exit(0 if report['status'] == 'passed' else 1)


if __name__ == '__main__':
    root = Path(__file__).resolve().parents[1]
    sys.path[:0] = [str(root / 'vendor'), str(root)]
    os.environ['QT_QPA_PLATFORM'] = 'offscreen'
    from satellite_studio_v4.app import chat_smoke
    import launcher
    chat_smoke.start = exercise
    sys.argv = ['launcher.py', '--chat-ui-smoke', str(Path(sys.argv[1]).resolve())]
    raise SystemExit(launcher.main())
