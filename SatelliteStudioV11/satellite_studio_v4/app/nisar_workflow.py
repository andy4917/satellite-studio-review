"""NISAR product processing inside the same V6 workspace as Sentinel-1."""
from types import MethodType, SimpleNamespace
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QWidget,QVBoxLayout,QTabWidget


def install(w,window):
    if hasattr(w,'v4_navigation'):return
    from .workflow import STEPS as SENTINEL_STEPS
    steps=SENTINEL_STEPS[:4]+(('soil_results','토양수분 결과 보기'),)+SENTINEL_STEPS[4:]
    from .sidebar import install_sidebar
    old={key:w.pages.widget(i) for i,key in enumerate(('research','input','tools','results','spatial','help'))}
    legacy=w.workflow_nav
    legacy.currentRowChanged.disconnect()
    sidebar=legacy.parentWidget()
    nav,update_sidebar=install_sidebar(w,window,sidebar,legacy,steps,'NISAR')
    inputs=QTabWidget();inputs.setObjectName('v4InputTabs');w.v4_inputs=inputs
    from .nisar_input import NisarInput
    w.v4_input=NisarInput(w);w.v4_legacy_input=old['input'];old['input'].hide()
    inputs.addTab(w.v4_input,'NISAR 입력');inputs.addTab(old['tools'],'분석 도구')
    # Retain the actual GUNW/SME2 inspectors and engine controls. Product
    # differences belong in input settings, not a different navigation shell.
    spatial=QTabWidget();w.v4_spatial=spatial
    from .spatial_ui import install as install_spatial_ui
    from .region_palette import RegionPalette
    from .skater_panel import SkaterPanel
    from .plate_compare import PlateComparePanel
    from .spatial_controls import install as install_spatial_controls
    install_spatial_ui(w.spatial)
    w.v4_palette=RegionPalette();w.v3_plates=SkaterPanel();w.v4_plate_compare=PlateComparePanel()
    for widget,title in ((w.v4_palette,'구역 팔레트'),(w.v3_plates,'SKATER · 실측값 데이터 배치'),
                         (w.spatial,'Moran · 공간통계'),(w.v4_plate_compare,'실측값 데이터 입력')):
        spatial.addTab(widget,title)
    from .palette_preparation import PalettePreparation,add_format_selector
    # Retain legacy tab indexes for saved navigation; editing belongs to the palette page.
    spatial.removeTab(3);spatial.insertTab(3,QWidget(),'');spatial.setTabVisible(3,False)
    spatial.removeTab(0);spatial.insertTab(0,QWidget(),'');spatial.setTabVisible(0,False)
    w.preparation=PalettePreparation(w)
    from .spatial_studio import SpatialStudio,connect
    studio=SpatialStudio(w,window);w.v10_studio=studio
    spatial.removeTab(0);spatial.insertTab(0,studio,'공간분석');spatial.setTabVisible(0,True)
    analysis_page=QWidget();analysis_layout=QVBoxLayout(analysis_page)
    add_format_selector(w,analysis_layout);analysis_layout.addWidget(spatial)
    install_spatial_controls(spatial)
    from .cloud_view import CloudView
    from .library import default_project_root
    cloud=CloudView(default_project_root());window._configure_cloud_view(cloud)
    cloud.open_result.connect(window.open_cloud_result, Qt.ConnectionType.QueuedConnection);w.v4_cloud=cloud
    w.v4_spatial_results=QWidget();QVBoxLayout(w.v4_spatial_results).setContentsMargins(0,0,0,0)
    targets=dict(research=old['research'],input=inputs,results=old['results'],spatial=analysis_page,palette=w.preparation,
                 spatial_results=w.v4_spatial_results,cloud=cloud,help=old['help'])
    w.v4_pages=targets;state={'key':'input','routing':False}
    aliases={'tools':('input',1),'plates':('spatial',1),
             'moran':('spatial',2),'plate_compare':('palette',1),'slope':('spatial',4)}
    def layout():
        update_sidebar();w.topbar.hide()
        w.bottom_bar.setVisible(state['key'] in ('input','help') or w.job.active)
        w.log.setMaximumHeight(135)
        if state['key'] not in ('input','help'):w.set_log_visible(False)
    def go(key,legacy=False):
        requested=key
        if state['routing']:return
        child=None
        if key in aliases:key,child=aliases[key]
        if key not in targets:return
        state['routing']=True
        try:
            state['key']=key
            if key=='palette':w.preparation.select(child or 0)
            elif child is not None:(inputs if key=='input' else spatial).setCurrentIndex(child)
            elif key=='input':inputs.setCurrentIndex(0)
            elif key=='spatial':spatial.setCurrentIndex(0);studio.enter()
            if requested=='comparison':studio.show_function('comparison')
            elif requested=='slope':studio.show_function('slope')
            if key=='spatial':w.refresh_format_choices()
            if key in ('results','soil_results') and hasattr(w,'v6_show_result_kind'):
                w.v6_show_result_kind('soil' if key=='soil_results' else 'displacement')
                w.v3_results.activate()
            if key=='spatial_results' and hasattr(w,'v4_result_catalog'):w.v4_result_catalog.refresh()
            if key=='cloud':cloud.refresh()
            w.pages.setCurrentWidget(targets[key])
            block=nav.blockSignals(True);nav.setCurrentRow([k for k,t in steps].index(key));nav.blockSignals(block)
            old_row={'research':0,'input':2 if child==1 else 1,'results':3,'soil_results':3,'spatial':4,'help':5}.get(key,-1)
            block=w.workflow_nav.blockSignals(True);w.workflow_nav.setCurrentRow(old_row);w.workflow_nav.blockSignals(block)
            w.set_log_visible(False);layout()
            if hasattr(w,'v4_result_ui'):w.v4_result_ui.refresh_mode()
        finally:state['routing']=False
    def from_legacy(index):
        if 0<=index<6:
            key=('research','input','tools','results','moran','help')[index]
            if key=='results' and getattr(w,'_v6_opening_kind','')=='soil':key='soil_results'
            go(key)
    legacy.currentRowChanged.connect(from_legacy)
    w.navigate_workflow=MethodType(lambda self,index:from_legacy(index),w)
    w.v4_go=w.v3_go=go
    nav.currentRowChanged.connect(lambda i:go(steps[i][0]) if 0<=i<len(steps) else None)
    from .nisar_results import install_results
    targets['results']=install_results(w,window)
    targets['soil_results']=targets['results']
    for page in targets.values():
        if w.pages.indexOf(page)<0:w.pages.addWidget(page)
    def page_changed(index):
        if state['routing']:return
        if w.pages.currentWidget() is targets.get(state['key']):return
        key=next((key for key,page in targets.items() if page is w.pages.currentWidget()),None)
        if key:go(key)
    w.pages.currentChanged.connect(page_changed)
    from .spatial_workflow import SpatialWorkflow
    legacy_plates=SimpleNamespace();w.v4_legacy_plates=legacy_plates
    w.v4_spatial_workflow=SpatialWorkflow(w,window,legacy_plates)
    connect(studio,w)
    original_busy=w.busy
    w.busy=MethodType(lambda self:original_busy() or w.v3_plates.worker is not None or w.v4_spatial_workflow.busy() or any(studio._busy.values()),w)
    original_shutdown=w.shutdown
    def shutdown(self):
        flow=w.v4_spatial_workflow;flow.flush()
        if flow.busy():raise RuntimeError('공간분석 저장이 끝난 뒤 닫아 주세요.')
        flow.poll.stop();flow.draft_timer.stop();original_shutdown()
    w.shutdown=MethodType(shutdown,w)
    from .slope_integration import install as install_slope
    install_slope(w,window,studio)
    w.plate_comparison=studio.comparison_page
    aliases['comparison']=('spatial',0);aliases['slope']=('spatial',0)
    def selector_visibility(index):
        row=analysis_layout.itemAt(0).layout()
        for i in range(row.count()):row.itemAt(i).widget().setVisible(index!=0)
    spatial.currentChanged.connect(selector_visibility);selector_visibility(spatial.currentIndex())
    original_refresh=w.refresh_buttons
    def refresh(self,*args):original_refresh(*args);layout()
    w.refresh_buttons=MethodType(refresh,w)
    w.run_recorded.connect(cloud.refresh)
    from satellite_studio_v4.analysis.presentation import keep_labels
    for widget in (inputs,spatial):keep_labels(widget)
    go('input')
