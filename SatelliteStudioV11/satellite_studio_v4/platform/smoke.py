"""Opt-in packaged UI, project transition and original InSAR integration checks."""
import json
from pathlib import Path
from PySide6.QtCore import QTimer, QSettings, QPoint
from .project import Project
from .inspector import inspect

def start(app, window, output, source):
    root = Path(output).resolve()
    root.mkdir(parents=True, exist_ok=True)
    original = QSettings('SatelliteStudioNext', 'Desktop')
    before = {key: original.value(key) for key in original.allKeys()}
    old_recent = window.state.value('recent', '[]')
    old_parent = window.state.value('project_parent', None)
    old_theme = window.state.value('appearance/theme', None)
    evidence = dict(startup_is_project_hub=window.project is None and window.shell.currentIndex()==0,
                    project_list_available=window.hub.recent is not None,
                    original_images_loaded=window.hub.earth_hero.width() >= 1600 and window.hub.nisar_hero.width() >= 1600,
                    nisar_disabled=not window.hub.nisar_mode.isEnabled())
    def finish_checks():
        original.sync()
        after = {key: original.value(key) for key in original.allKeys()}
        evidence.update(next_settings_unchanged=before == after,
                      only_insar_entry=set(window.hub.mode_buttons)=={'insar'},
                      project_reopens=bool(window.project and Project.open(window.project.path).data['id'] == window.project.data['id']),
                      prototype_settings_isolated=bool(window.insar and window.insar.settings.organizationName() != 'SatelliteStudioNext'))
        (root/'platform-checks.json').write_text(json.dumps(evidence, indent=2), encoding='utf-8')
        window.state.setValue('recent', old_recent)
        if old_parent is None: window.state.remove('project_parent')
        else: window.state.setValue('project_parent', old_parent)
        if old_theme is None: window.state.remove('appearance/theme')
        else: window.state.setValue('appearance/theme', old_theme)
        for project, workspace in window.sessions.values():
            workspace.viewer.terrain.shutdown();workspace.research.shutdown()
    app.aboutToQuit.connect(finish_checks)
    state = {'step': 0}
    timer = QTimer(window)
    def tick():
        step = state['step']
        if step == 0:
            evidence['launcher_has_no_menu_or_status_strip'] = window.menuBar().isHidden() and window.statusBar().isHidden()
            window.grab().save(str(root/'welcome.png'))
            window.resize(1080,740)
        elif step == 1:
            window.grab().save(str(root/'welcome-compact.png'))
            window.resize(1440,940)
            window.hub.location.setText(str(root/'projects'))
            window.hub.name.setText('Coastal Monitoring')
            window.hub.submit()
            assert window.project is not None
            state['first'] = window.insar
            state['first_path'] = str(window.project.path)
            if source:
                window.project.register_dataset(inspect(source))
                window.project.register_result(source)
            window.refresh()
        elif step == 2:
            evidence['editor_menu_and_status_restored'] = window.menuBar().isVisible() and window.statusBar().isVisible()
            window.grab().save(str(root/'insar-input.png'))
            window.create_project('Terrain Review',str(root/'projects'))
        elif step == 3:
            window.load_project(state['first_path'])
            evidence['project_switch_preserves_workspace'] = window.insar is state['first'] and len(window.sessions)==2
            window.show_assets()
        elif step == 4:
            window.grab().save(str(root/'project-assets.png'))
            window.show_spatial()
        elif step == 5:
            window.grab().save(str(root/'moran-workspace.png'))
            evidence['moran_only_catalog'] = window.insar.spatial.method.count() == 10
            from .spatial.acceptance import fixture_inputs,config
            from .spatial.registry import execute
            from .spatial.catalog import BY_ID
            fixtures=fixture_inputs(root/'moran-fixtures')
            for mid in BY_ID:
                layer,params=config(mid,fixtures);checked,result=execute(mid,layer,params)
                assert result['report']['method_id']==mid
            evidence['all_ten_moran_routes']=True
            if source:
                import numpy as np
                from .spatial.data import load_layer,inspect as spatial_inspect
                layer=load_layer(source,'timeseries',epoch=len(spatial_inspect(source)['dates'])-1,keep_zero=True)
                rc=np.argwhere(layer.valid);r,c=rc[len(rc)//2];h,w=layer.valid.shape
                params={'roi':f'{max(0,r-12)},{min(h,r+13)},{max(0,c-12)},{min(w,c+13)}','permutations':19,'seed':7}
                checked,result=execute('S008',layer,params)
                (root/'real-moran.json').write_text(json.dumps(result['report'],indent=2),encoding='utf-8')
                evidence['real_data_moran']=bool(np.isfinite(result['report']['I']))
                window.insar.spatial.layer=checked;window.insar.spatial.result=result;window.insar.spatial.render_result()
                window.insar.spatial.detail.setCurrentIndex(1)
                window.grab().save(str(root/'real-moran.png'))
            window.show_insar(0)
            window.refresh_projects_menu()
            window.projects_menu.popup(window.menuBar().mapToGlobal(QPoint(280,30)))
        elif step == 6:
            window.grab().save(str(root/'project-switcher.png'))
            window.projects_menu.hide()
            window.return_to_main_action.trigger()
        elif step == 7:
            evidence['return_to_main_preserves_sessions'] = (window.shell.currentIndex() == 0
                and len(window.sessions) == 2 and window.menuBar().isHidden() and window.statusBar().isHidden())
            window.grab().save(str(root/'welcome-recent.png'))
            timer.stop()
            assert all(evidence.values()), evidence
            if not source:
                app.exit(0)
                return
            window.load_project(state['first_path'])
            window.theme_picker.setCurrentIndex(1)
            window.insar.viewer.open_file(source)
            from satellite_studio_v4.core.diagnostic import start as legacy_diagnostic
            legacy_diagnostic(app, window.insar, str(root/'insar'))
        state['step'] += 1
    timer.timeout.connect(tick)
    timer.start(850)
    QTimer.singleShot(180000, lambda: app.exit(1))
