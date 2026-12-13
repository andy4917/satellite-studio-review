"""Follow a project edit through both palette tabs and the live comparison screen."""
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import traceback

import pytest


@pytest.mark.parametrize('module',['insar','nisar'])
def test_palette_handoff(tmp_path,module):
    proc=subprocess.run([sys.executable,__file__,str(tmp_path),module],capture_output=True,timeout=180)
    report=tmp_path/'handoff.json'
    assert report.is_file(),proc.stderr[-1200:]
    result=json.loads(report.read_text(encoding='utf8'))
    assert proc.returncode==0 and result['ok'],result


def exercise(app,window,output):
    import numpy as np
    from PySide6.QtCore import QPoint,QPointF,Qt
    from PySide6.QtGui import QWheelEvent
    from PySide6.QtWidgets import QComboBox,QApplication,QStyleOptionComboBox,QStyle
    from PySide6.QtTest import QTest
    from pyproj import Transformer
    from satellite_studio_v4.analysis.plates import PlateGrid
    from satellite_studio_v4.app.settlement_data import write_template
    report={'ok':False,'module':module}
    try:
        window.create_project('Palette handoff',str(output/'projects'),module)
        w=window.insar
        flow=w.v4_spatial_workflow
        def idle():
            limit=time.monotonic()+50
            while flow.busy() or flow.catalog.pending_reads:
                QTest.qWait(30)
                assert time.monotonic()<limit,flow.status.text()
        idle()
        source=w.project.root/'points.xlsx'
        write_template(source)
        def observations():
            w.v4_go('plate_compare')
            assert w.v4_plate_compare.load_file(source)
        def check_points():
            data=w.v10_studio._settlement()
            assert w.v10_studio.region_sets.currentData()=='palette_current'
            assert w.v10_studio.chk_plates.isChecked()
            assert len(data['plates'])==5 and len(data['plates'][0]['records'])==6
        def save(button):
            button.click()
            idle()
            assert getattr(w,'active_format_id',None)=='palette_current',w.preparation.feedback.text()
            assert not [h for h in flow.store.records() if h['kind']=='regions']
        coords=Transformer.from_crs(4326,32652,always_xy=True)
        x,y=coords.transform(127.0,37.0)
        rows,cols=np.indices((30,30))
        values=np.array([-(i+1)*(1+rows+cols)/10000 for i in range(6)])
        grid=PlateGrid(values,np.ones((30,30),bool),(20,0,x-50,0,-20,y+300),'EPSG:32652',
                       [f'2026{m:02d}01' for m in range(1,7)],'m')
        if module=='insar':
            observations()
            save(w.preparation.measurements_save)
            check_points()
        w.v4_go('palette')
        w.v4_palette.set_grid(grid)
        ring=[[r,c] for r in range(1,27) for c in range(1,27) if r in (1,26) or c in (1,26)]
        bridge=window.agent_connection.bridge
        def command(name,args):
            from uuid import uuid4
            ans=bridge.dispatch(dict(id=uuid4().hex,client_id='handoff',token=bridge.token,command=name,args=args))
            assert ans['ok'],ans
            return ans['result']
        command('agent_connect',dict(client_id='handoff',name='QA',mode='assist'))
        key=command('spatial_status',{})['palette_grid']['grid_fingerprint']
        assert command('paint_boundary_cells',dict(grid_fingerprint=key,cells=ring))['closed_regions']==1
        if module=='nisar':
            save(w.v4_palette.save_boundary)
            assert not w.v10_studio._settlement().get('plates')
            observations()
        save(w.preparation.measurements_save if module=='nisar' else w.v4_palette.save_boundary)
        check_points()
        s=w.v10_studio
        assert len(s.region['names'])==1
        window.resize(1150,760)
        w.v4_go('spatial')
        s.show_function('comparison')
        app.processEvents()
        cmp=s.comparison_page
        assert cmp.plate.count()==5 and cmp.calculate.isEnabled()
        cmp.angle.setValue(38)
        cmp.calculate.click()
        assert len(cmp.results)==5 and cmp.series_table.rowCount()>0,cmp.info.text()
        report['compared_points']=len(cmp.results)
        report['table_rows']=cmp.series_table.rowCount()
        before=cmp.plate.currentIndex()
        def wheel(control):
            local=control.rect().center()
            event=QWheelEvent(QPointF(local),QPointF(control.mapToGlobal(local)),QPoint(),QPoint(0,-120),
                             Qt.NoButton,Qt.NoModifier,Qt.ScrollUpdate,False)
            QApplication.sendEvent(control,event)
        wheel(cmp.plate)
        assert cmp.plate.currentIndex()==before
        before=w.preparation.tabs.currentIndex()
        wheel(w.preparation.tabs.tabBar())
        assert w.preparation.tabs.currentIndex()==before
        checked=set()
        for lang in ('ko','en','ja'):
            window.language.set_language(lang)
            for fn in ('skater','moran','rank','cover','slope','comparison'):
                s.show_function(fn)
                s.panel.setFixedWidth(290)
                app.processEvents()
                s.panel.reflow()
                app.processEvents()
                choice=s.function_choice
                old_choice=choice.currentIndex()
                choice.showPopup()
                app.processEvents()
                view=choice.view()
                widest=max(view.fontMetrics().horizontalAdvance(choice.itemText(i)) for i in range(choice.count()))
                assert view.viewport().width()>=widest,(lang,fn,view.viewport().width(),widest)
                choice.hidePopup()
                assert choice.currentIndex()==old_choice
                for combo in s.findChildren(QComboBox):
                    if not combo.isVisible() or not combo.currentText() or combo.isEditable():continue
                    combo.grab()
                    op=QStyleOptionComboBox()
                    combo.initStyleOption(op)
                    area=combo.style().subControlRect(QStyle.CC_ComboBox,op,QStyle.SC_ComboBoxEditField,combo)
                    if combo.fontMetrics().horizontalAdvance(op.currentText)>area.width()-6 and op.currentIcon.isNull():
                        assert combo.height()>combo.fontMetrics().height()*1.8,(lang,fn,op.currentText,combo.size(),area.size(),combo.minimumHeight(),hasattr(combo,'_choice_base_height'))
                    checked.add((lang,fn))
        assert len(checked)==18,checked
        report['layout_cases']=len(checked)
        assert command('save_palette_format',dict(apply_current=True))['saved_id']=='palette_current'
        idle()
        check_points()
        # Saving from the boundary tab after editing both inputs is also sufficient.
        observations()
        w.v4_go('palette')
        assert command('paint_boundary_cells',dict(grid_fingerprint=key,cells=[[28,28]]))['added_cells']==1
        save(w.v4_palette.save_boundary)
        check_points()
        assert w.v4_palette.model.boundary[28,28]
        project_path=w.project.root/'project.json'
        window.close_project()
        limit=time.monotonic()+30
        while window._v4_closing_workspaces:
            QTest.qWait(50)
            assert time.monotonic()<limit,window._v4_closing_workspaces
        window.load_project(str(project_path))
        w=window.insar
        flow=w.v4_spatial_workflow
        QTest.qWait(100)
        idle()
        check_points()
        assert w.v4_palette.model.boundary[28,28]
        assert len(w.v4_palette.model.names)==1 and w.active_format_id=='palette_current'
        assert w.v10_studio.comparison_page.plate.count()==5
        bridge=window.agent_connection.bridge
        command('agent_connect',dict(client_id='handoff',name='QA',mode='assist'))
        # The boundary tab is map-first, and selecting named geometry never imports surveys.
        prep=w.preparation
        w.v4_go('palette')
        QTest.qWait(50)
        palette=w.v4_palette
        assert palette.drawer.isHidden() and palette.toggle.isVisible()
        wide=palette.canvas.width()
        palette.toggle.click()
        QTest.qWait(50)
        assert palette.drawer.isVisible() and palette.canvas.width()<wide
        assert palette.drawer.isAncestorOf(flow.current) and palette.drawer.isAncestorOf(prep.edit_name)
        assert palette.toggle not in palette.drawer.findChildren(type(palette.toggle))
        prep.edit_name.setText('전체 기간')
        palette.save_boundary.click()
        idle()
        first=w.active_format_id
        assert first.startswith('edit_') and flow.store.header(first)['title']=='전체 기간'
        from satellite_studio_v4.input.language import native
        geometry=flow.store.load(first)[1]
        assert 'settlement_state' not in geometry and 'settlement_state' not in geometry['palette_state']
        first_mask=geometry['boundary'].copy()
        key=command('spatial_status',{})['palette_grid']['grid_fingerprint']
        command('paint_boundary_cells',dict(grid_fingerprint=key,cells=[[27,28]]))
        prep.edit_name.setText('South field')
        palette.save_boundary.click()
        idle()
        second=w.active_format_id
        assert second!=first
        # Legacy region formats may contain an obsolete survey. Preserve the current project input.
        other={'data':{'plates':[]}}
        legacy=flow.store.save('regions','Legacy empty survey',dict(geometry,settlement_state=other))
        w.v4_go('spatial')
        s=w.v10_studio
        s.show_function('skater')
        for lang in ('en','ja','ko'):
            window.language.set_language(lang)
            app.processEvents()
            assert native(s.region_sets,'itemText',s.region_sets.findData(first))=='전체 기간'
        for name,rid in [('South field',second),('전체 기간',first),('Legacy',legacy['id']),('전체 기간',first)]:
            s.refresh_region_sets()
            idx=s.region_sets.findData(rid)
            assert idx>=0
            if name!='Legacy':assert s.region_sets.itemText(idx)==name
            s.region_sets.setCurrentIndex(idx)
            s.region_open.click()
            idle()
            assert w.active_format_id==rid
            assert len(s._settlement()['plates'])==5 and s.comparison_page.plate.count()==5
            assert bool(np.array_equal(w.v3_plates.boundary,first_mask)) == (rid!=second)
        s.splitter.setSizes([530,310])
        app.processEvents()
        assert s.analysis_page.orientation()==Qt.Horizontal
        assert s.maps_box.mapTo(s.analysis_page,QPoint()).x()<s.fig_box.mapTo(s.analysis_page,QPoint()).x()
        # A survey-only save keeps the selected North geometry, even though the editor contains South.
        w.v4_go('plate_compare')
        assert w.preparation.measurements_save.isVisible() and not prep.edit_name.isVisible()
        prep.measurements_save.click()
        idle()
        assert w.active_format_id==first and np.array_equal(w.v3_plates.boundary,first_mask)
        w.v4_go('palette')
        prep.open_button.click()
        assert w.active_format_id==first
        window.close_project()
        limit=time.monotonic()+30
        while window._v4_closing_workspaces:
            QTest.qWait(40)
            assert time.monotonic()<limit
        window.load_project(str(project_path))
        w=window.insar
        flow=w.v4_spatial_workflow
        QTest.qWait(150)
        idle()
        assert w.active_format_id==first and w.v10_studio.comparison_page.plate.count()==5
        assert w.preparation.edit_name.text()=='South field'
        assert np.array_equal(w.v3_plates.boundary,first_mask) and w.v4_palette.model.boundary[27,28]
        report['named_independent']=True
        report['ok']=True
    except Exception:
        report['error']=traceback.format_exc()
    finally:
        (output/'handoff.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
        app.exit(0 if report['ok'] else 1)


if __name__=='__main__':
    root=Path(__file__).resolve().parents[1]
    sys.path[:0]=[str(root/'vendor'),str(root)]
    os.environ['QT_QPA_PLATFORM']='offscreen'
    from satellite_studio_v4.app import chat_smoke
    import launcher
    module=sys.argv[2]
    chat_smoke.start=exercise
    sys.argv=['launcher.py','--chat-ui-smoke',str(Path(sys.argv[1]).resolve())]
    raise SystemExit(launcher.main())

