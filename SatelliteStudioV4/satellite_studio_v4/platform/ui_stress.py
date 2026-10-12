"""Opt-in repeated navigation/expansion checks with isolated UI settings."""
import json,traceback,shutil
from pathlib import Path
from PySide6.QtCore import QTimer,QSettings
from .spatial.acceptance import fixture_inputs

def start(app,output):
    from .window import PlatformWindow
    from .insar_adapter import InSARWorkspace
    from .data_research import DataResearch
    from . import persistence
    root=Path(output).resolve();root.mkdir(parents=True,exist_ok=True);inputs=fixture_inputs(root/'synthetic')
    shutil.copyfile(inputs['height'],root/'synthetic'/'geometryGeo.h5')
    InSARWorkspace.auto_connect=lambda self:None;DataResearch.ensure_profile=lambda self:None
    window=PlatformWindow(project_parent=str(root/'projects'),state=QSettings(str(root/'ui.ini'),QSettings.Format.IniFormat));window.show();window.resize(1440,940);app._stress_window=window
    evidence={};steps=[];captured={}
    def create(name):window.hub.name.setText(name);window.hub.submit()
    def check(key,value):
        evidence[key]=bool(value)
        if not value:window.grab().save(str(root/('failure-'+key+'.png')))
    def expand():window.insar.viewer.expand_view()
    def restore():
        viewer=window.insar.viewer
        if getattr(viewer,'large_dialog',None):viewer.large_dialog.reject()
        elif getattr(viewer,'_expansion',None):viewer._expansion.restore()
        else:raise AssertionError('No expanded view to restore')
    def verify(index):
        viewer=window.insar.viewer;tabs=viewer.tabs
        check(f'cycle_{index}_tabs_visible',tabs.isVisible() and tabs.width()>500 and tabs.height()>250)
        check(f'cycle_{index}_layout_owner',tabs.parentWidget() is viewer and viewer.layout().indexOf(tabs)>=0)
        check(f'cycle_{index}_controls',viewer.controls_in_sidebar==(tabs.currentIndex()==2))
        check(f'cycle_{index}_single_tab_widget',sum(viewer.layout().itemAt(i).widget() is tabs for i in range(viewer.layout().count()))==1)
        if tabs.currentIndex()==2:
            check(f'cycle_{index}_terrain_visible',viewer.terrain.isVisible())
            check(f'cycle_{index}_terrain_loaded',viewer.terrain.payload is not None)
            # Native VTK pixels are not included by QWidget.grab(). Capture the
            # render buffer itself after restoring the expanded view.
            viewer.terrain.save_png(str(root/f'restored-terrain-{index}.png'))
        else:check(f'cycle_{index}_source_controls_visible',viewer.dataset.isVisible() and viewer.result_file.isVisible())
        if index in (0,3,7):window.grab().save(str(root/f'restored-{index}.png'))
    def camera_record():
        v=window.insar.viewer;camera=v.terrain.renderer.GetActiveCamera();camera.SetPosition(100,120,160);camera.SetFocalPoint(1,2,3);captured['camera']=(camera.GetPosition(),camera.GetFocalPoint(),camera.GetViewUp());v.terrain.set_mode('move')
    def camera_check():
        v=window.insar.viewer;camera=v.terrain.renderer.GetActiveCamera();check('camera_retained',captured['camera']==(camera.GetPosition(),camera.GetFocalPoint(),camera.GetViewUp()));check('selected_move_retained',v.terrain.mode=='move' and v.terrain.mode_actions['move'].isChecked())
    steps += [lambda:create('UI Cycle A'),lambda:window.show_insar(2),lambda:window.insar.viewer.open_file(str(inputs['main']))]
    def float_open(spatial,index):
        owner=window.insar.spatial if spatial else window.insar.viewer
        window.insar.workflow_nav.setCurrentRow(4 if spatial else 3)
        tabs=owner.detail if spatial else owner.tabs;tabs.setCurrentIndex(index)
        controller=owner.floating_plots[index]
        canvas=(owner.canvas if index==0 else owner.graph_canvas) if spatial else (owner.map_canvas if index==0 else owner.ts_canvas)
        if not canvas.figure.axes:canvas.figure.add_subplot().plot([0,1,2],[1,3,2])
        ax=canvas.figure.axes[0];ax.set_xlim(.2,1.8);ax.set_ylim(.5,3.5)
        captured['floating']=(owner,tabs,controller,canvas,ax.get_xlim(),ax.get_ylim(),index,spatial)
        controller.open()
    def float_resize(width,height):
        controller=captured['floating'][2];controller.dialog.resize(width,height)
    def float_check(label):
        owner,tabs,c,canvas,xlim,ylim,index,spatial=captured['floating']
        prefix=('spatial' if spatial else 'results')+f'_float_{index}_{label}'
        check(prefix+'_canvas_live',canvas.isVisible() and canvas.window() is c.dialog)
        check(prefix+'_limits_retained',canvas.figure.axes[0].get_xlim()==xlim and canvas.figure.axes[0].get_ylim()==ylim)
        check(prefix+'_inside_window',canvas.width()<=c.dialog.width() and canvas.height()<=c.dialog.height())
        if label=='large':c.dialog.grab().save(str(root/(prefix+'.png')))
    def float_dock_check():
        import gc;gc.collect()
        from shiboken6 import isValid
        owner,tabs,c,canvas,xlim,ylim,index,spatial=captured['floating']
        prefix=('spatial' if spatial else 'results')+f'_dock_{index}'
        check(prefix+'_restored',c.dialog is None and tabs.widget(index) is c.page and tabs.count()==(5 if spatial else 4))
        check(prefix+'_canvas_owner',canvas.window() is window)
        check(prefix+'_toolbar_actions_live',all(isValid(action) for action in c.toolbar._actions.values()))
        check(prefix+'_limits_retained',canvas.figure.axes[0].get_xlim()==xlim and canvas.figure.axes[0].get_ylim()==ylim)
    def frame_gesture():
        from PySide6.QtCore import Qt,QPoint
        from PySide6.QtTest import QTest
        owner,tabs,c,canvas,xlim,ylim,index,spatial=captured['floating']
        frame=canvas._studio_frame;frame.action.setChecked(True);canvas.draw()
        before=frame.bounds();start=(before.bottomRight()-QPoint(3,3)).toPoint();end=start-QPoint(100,100)
        QTest.mousePress(canvas,Qt.MouseButton.LeftButton,pos=start);QTest.mouseMove(canvas,end);QTest.mouseRelease(canvas,Qt.MouseButton.LeftButton,pos=end)
        canvas.draw();before=frame.bounds();start=before.center().toPoint();end=start+QPoint(30,20)
        QTest.mousePress(canvas,Qt.MouseButton.LeftButton,pos=start);QTest.mouseMove(canvas,end);QTest.mouseRelease(canvas,Qt.MouseButton.LeftButton,pos=end)
        canvas.draw();prefix=('spatial' if spatial else 'results')+f'_frame_{index}'
        check(prefix+'_moves',frame.rect is not None and frame.bounds().x()>before.x()+10)
        check(prefix+'_coordinates_unchanged',canvas.figure.axes[0].get_xlim()==xlim and canvas.figure.axes[0].get_ylim()==ylim)
        frame.reset();frame.action.setChecked(False);canvas.draw();check(prefix+'_resets',frame.rect is None)
    for spatial in (False,True):
        for index in (0,1):
            steps += [lambda s=spatial,i=index:float_open(s,i),lambda:float_resize(640,480),lambda:float_check('small'),
                lambda:float_resize(1300,900),lambda:float_check('large'),frame_gesture,lambda:window.theme_picker.setCurrentIndex(1),
                lambda:captured['floating'][2].dialog.close(),float_dock_check,
                lambda s=spatial,i=index:float_open(s,i),lambda:window.insar.workflow_nav.setCurrentRow(1),float_dock_check]
    steps += [lambda:float_open(False,0),expand,lambda:check('float_then_expand_docked',window.insar.viewer.floating_plots[0].dialog is None),restore]
    for cycle in range(8):
        steps += [lambda c=cycle:window.insar.viewer.tabs.setCurrentIndex(c%4),expand,
            lambda c=cycle:window.insar.viewer.tabs.setCurrentIndex((c+2)%4),lambda c=cycle:window.theme_picker.setCurrentIndex(c%2),restore,lambda c=cycle:verify(c),
            lambda:window.insar.workflow_nav.setCurrentRow(4),lambda:window.insar.workflow_nav.setCurrentRow(1),lambda:window.insar.workflow_nav.setCurrentRow(2),lambda:window.insar.workflow_nav.setCurrentRow(0),lambda:window.show_insar(2)]
    steps += [lambda:window.insar.viewer.tabs.setCurrentIndex(2),camera_record,expand,restore,camera_check]
    def project_a():captured['project_a']=str(window.project.path);captured['viewer_a']=window.insar.viewer
    steps += [project_a,window.show_launcher,lambda:create('UI Cycle B'),lambda:window.show_insar(2),expand,restore,
        lambda:window.load_project(captured['project_a']),lambda:check('project_viewer_retained',window.insar.viewer is captured['viewer_a']),lambda:window.show_insar(2),
        window.toggle_fullscreen,window.toggle_fullscreen,lambda:check('fullscreen_restored',not window.isFullScreen()),expand,window.show_assets,
        lambda:check('expanded_navigation_restored',not getattr(window,'_studio_expansion',None)),lambda:window.show_insar(2),expand,window.show_launcher,
        lambda:check('expanded_launcher_restored',not getattr(window,'_studio_expansion',None)),
        lambda:check('launcher_images_visible',window.hub.isVisible() and window.hub.earth_hero.width()>=1600),lambda:window.show_insar(2)]
    def finish():
        persistence.flush();(root/'ui-stress-checks.json').write_text(json.dumps(evidence,indent=2),encoding='utf-8');window.close();app.exit(0 if all(evidence.values()) else 1)
    def tick():
        try:
            from satellite_studio_v4.core.jobs import _active_workers
            viewer=getattr(window.insar,'viewer',None)
            if _active_workers or (viewer and (viewer.terrain.busy or viewer.terrain.animating)):return
            if steps:
                steps.pop(0)()
            else:timer.stop();finish()
        except Exception:
            timer.stop();(root/'error.txt').write_text(traceback.format_exc(),encoding='utf-8');app.exit(1)
    timer=QTimer(window);timer.timeout.connect(tick);timer.start(250);QTimer.singleShot(120000,lambda:app.exit(2))
