"""Separate MintPy output browsing from spatial editors and derived results."""
from types import MethodType
from PySide6.QtCore import Qt,QTimer
from PySide6.QtWidgets import QWidget,QVBoxLayout,QListWidget,QListWidgetItem,QTabWidget,QLabel,QPushButton,QToolButton,QStyle

STEPS=(('research','자료검색'),('input','데이터 인풋'),('results','MintPy 결과 보기'),
       ('spatial','공간분석'),('spatial_results','공간분석 결과'),('cloud','최근 작업물'),('help','엔진 및 도움말'))


def install(w,window):
    if hasattr(w,'v4_navigation'):return
    from .input_view import UnifiedInput
    from .cloud_view import CloudView
    from .library import default_project_root
    old_targets=w.v3_pages.copy();pages=w.pages
    for signal in (w.workflow_nav.currentRowChanged,w.v3_navigation.currentRowChanged,w.nav.currentRowChanged,pages.currentChanged):
        try:signal.disconnect()
        except RuntimeError:pass
    sidebar=w.v3_navigation.parentWidget();w.v4_sidebar=sidebar
    nav=QListWidget(sidebar);nav.setObjectName('v4Navigation');nav.setProperty('localeKeep',True)
    nav.setSpacing(4);nav.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    from .theme import apply_list_style
    apply_list_style(nav,True)
    for index,(key,title) in enumerate(STEPS):
        item=QListWidgetItem(title);item.setData(Qt.UserRole,key);nav.addItem(item)
    sidebar.layout().replaceWidget(w.v3_navigation,nav);w.v3_navigation.hide();nav.show();w.v4_navigation=nav
    sidebar.setFixedWidth(150);sidebar.layout().setContentsMargins(8,8,8,8)
    for label in sidebar.findChildren(QLabel):
        label.setProperty('localeKeep',True)
        if label.objectName()=='brand':label.setText('SATELLITE\nSTUDIO 4');label.setStyleSheet('font-size:15px;font-weight:700;letter-spacing:1px;')
        elif label.objectName()=='sidebarCaption':label.hide()
    sidebar_content=[sidebar.layout().itemAt(i).widget() for i in range(sidebar.layout().count())
                     if sidebar.layout().itemAt(i).widget() and not sidebar.layout().itemAt(i).widget().isHidden()]
    toggle=QToolButton();toggle.setObjectName('v4SidebarToggle');toggle.setFixedSize(26,26)
    toggle.setStyleSheet('QToolButton#v4SidebarToggle { padding:0; min-height:0; }')
    toggle.setProperty('localeKeep',True);toggle.setCheckable(True)
    toggle.setChecked(window.state.value('v4/sidebar_collapsed',False,type=bool))
    sidebar.layout().insertWidget(0,toggle,0,Qt.AlignRight|Qt.AlignTop);w.v4_sidebar_toggle=toggle
    def update_sidebar():
        collapsed=toggle.isChecked();sidebar.setFixedWidth(42 if collapsed else 150)
        for widget in sidebar_content:widget.setVisible(not collapsed)
        toggle.setArrowType(Qt.RightArrow if collapsed else Qt.LeftArrow)
        text='목차 펼치기' if collapsed else '목차 접기'
        toggle.setToolTip(text);toggle.setAccessibleName(text)
    def toggle_sidebar(*_):
        window.state.setValue('v4/sidebar_collapsed',toggle.isChecked());update_sidebar()
    toggle.toggled.connect(toggle_sidebar);update_sidebar()
    inputs=QTabWidget();inputs.setObjectName('v4InputTabs');w.v4_inputs=inputs
    unified=UnifiedInput(w);w.v4_input=unified
    inputs.addTab(unified,'InSAR 입력')
    inputs.addTab(w.v3_aster,'ASTER / 지형')
    inputs.addTab(w.v3_multi,'ASC + DESC 결합')
    inputs.addTab(old_targets['tools'],'MintPy 도구')
    spatial=QTabWidget();w.v4_spatial=spatial
    from .spatial_ui import install as install_spatial_ui
    install_spatial_ui(w.spatial)
    from .region_palette import RegionPalette
    from .skater_panel import SkaterPanel
    old_plates=w.v3_plates;old_plates.hide();w.v4_legacy_plates=old_plates
    w.v4_palette=RegionPalette();w.v3_plates=SkaterPanel()
    spatial.addTab(w.v4_palette,'구역 팔레트');spatial.addTab(w.v3_plates,'SKATER · 침하판 배치')
    spatial.addTab(w.spatial,'Moran · 공간통계')
    from .plate_compare import PlateComparePanel
    w.v4_plate_compare=PlateComparePanel();spatial.addTab(w.v4_plate_compare,'침하판 · 시계열 비교')
    from .spatial_controls import install as install_spatial_controls
    install_spatial_controls(spatial)
    cloud=CloudView(default_project_root());window._configure_cloud_view(cloud)
    w.v4_cloud=cloud;cloud.open_result.connect(window.open_cloud_result)
    w.v4_spatial_results=QWidget();QVBoxLayout(w.v4_spatial_results).setContentsMargins(0,0,0,0)
    targets=dict(research=old_targets['research'],input=inputs,cloud=cloud,results=w.v3_results,
        spatial=spatial,spatial_results=w.v4_spatial_results,help=old_targets['help'])
    for widget in targets.values():
        if pages.indexOf(widget)<0:pages.addWidget(widget)
    w.v4_pages=targets;current={'key':'input','routing':False}
    aliases={'aster':('input',1),'multi':('input',2),'tools':('input',3),
             'palette':('spatial',0),'plates':('spatial',1),'moran':('spatial',2),'plate_compare':('spatial',3)}
    legacy_rows={'research':0,'input':1,'tools':2,'results':3,'spatial':4,'help':5}
    def layout(*_):
        key=current['key'];update_sidebar()
        w.section_title.parentWidget().hide()
        active=w.job.active or w.preparing
        whole=pages.parentWidget().layout()
        for i in range(whole.count()):
            row=whole.itemAt(i).layout()
            if row and any(row.itemAt(j).widget() is w.progress for j in range(row.count())):
                for j in range(row.count()):
                    widget=row.itemAt(j).widget()
                    if widget:widget.setVisible(active or key in ('input','help'))
        w.log.setMaximumHeight(135)
        if key not in ('input','help'):w.set_log_visible(False)
    def go(key,legacy=False):
        if current['routing']:return
        child=None
        if key in aliases:key,child=aliases[key]
        if key not in targets:return
        current['routing']=True
        try:
            current['key']=key
            for old,row in ((w.workflow_nav,legacy_rows.get(key,-1)),(w.nav,{'input':0,'results':2,'help':3}.get(key,-1))):
                previous=old.blockSignals(True);old.setCurrentRow(row);old.blockSignals(previous)
            if child is not None:(inputs if key=='input' else spatial).setCurrentIndex(child)
            elif key=='input':inputs.setCurrentIndex(0)
            elif key=='spatial':spatial.setCurrentIndex(0)
            if key=='results':
                w.v3_results.activate()
            if key=='spatial_results' and hasattr(w,'v4_result_catalog'):w.v4_result_catalog.refresh()
            if key=='cloud':cloud.refresh()
            pages.setCurrentWidget(targets[key])
            blocked=nav.blockSignals(True);nav.setCurrentRow([k for k,t in STEPS].index(key));nav.blockSignals(blocked)
            w.section_title.setText(dict(STEPS)[key]);w.set_log_visible(False);layout()
            if hasattr(w,'v4_result_ui'):w.v4_result_ui.refresh_mode()
        finally:current['routing']=False
    def from_workflow(index):
        if 0<=index<6:go(('research','input','tools','results','spatial','help')[index])
    def from_nav(index):
        if 0<=index<4:go(('input','tools','results','help')[index])
    w.workflow_nav.currentRowChanged.connect(from_workflow);w.nav.currentRowChanged.connect(from_nav)
    w.navigate_workflow=MethodType(lambda self,index:from_workflow(index),w)
    w.research_layout=MethodType(lambda self,*_:layout(),w)
    w.v3_go=go;w.v4_go=go
    nav.currentRowChanged.connect(lambda index:go(STEPS[index][0]) if 0<=index<len(STEPS) else None)
    # Some frozen callbacks directly select a widget rather than a navigation row.
    def page_changed(index):
        if current['routing']:return
        selected=pages.currentWidget()
        key=next((k for k,v in targets.items() if v is selected),None)
        if key:go(key)
        elif selected is old_targets['input']:go('input')
    pages.currentChanged.connect(page_changed)
    w.run_recorded.connect(cloud.refresh)
    from .results_ui import ResultsUI
    w.v4_result_ui=ResultsUI(w,window)
    from .spatial_workflow import SpatialWorkflow
    w.v4_spatial_workflow=SpatialWorkflow(w,window,old_plates)
    old_busy=w.busy
    w.busy=MethodType(lambda current:old_busy() or w.v3_plates.worker is not None or w.v4_spatial_workflow.busy(),w)
    old_shutdown=w.shutdown
    def shutdown(current):
        flow=w.v4_spatial_workflow;flow.flush()
        if flow.busy():raise RuntimeError('Wait for spatial saving / loading before closing the project.')
        flow.poll.stop();flow.draft_timer.stop();old_shutdown()
    w.shutdown=MethodType(shutdown,w)
    for widget in (inputs,spatial,unified):
        from satellite_studio_v4.analysis.presentation import keep_labels
        keep_labels(widget)
    go('input')
