"""Ordered V3 workflow with a compatibility boundary for frozen V2 routes."""
from types import MethodType
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QWidget,QVBoxLayout,QListWidget,QListWidgetItem,QTabWidget

STEPS=(('research','Data Research'),('input','Data Input'),('tools','MintPy Tools'),
       ('multi','Multi-Geometry'),('results','Results Viewer'),('aster','ASTER Terrain'),('spatial','Spatial'),
       ('plates','SKATER / Plates'),('help','Engine & Help'))


def install(workspace,multi,plates,research_hub,aster):
    w=workspace;pages=w.pages;legacy_go=w.navigate_workflow
    # Frozen menu actions and engine callbacks still address these six indices.
    # Keep their navigation object private, with a separate ordered visible list.
    old=w.workflow_nav;nav=QListWidget(old.parentWidget());nav.setObjectName('navigation')
    for key,title in STEPS:
        item=QListWidgetItem(title);item.setData(Qt.ItemDataRole.UserRole,key);nav.addItem(item)
    old.parentWidget().layout().replaceWidget(old,nav);old.hide();w.v3_navigation=nav
    old.currentRowChanged.disconnect()
    legacy_rows={'research':0,'input':1,'tools':2,'results':3,'spatial':4,'help':5}
    old_results=pages.widget(2);pages.removeWidget(old_results)
    from .results_view import UnifiedResults
    results=UnifiedResults(w,multi,old_results)
    pages.insertWidget(2,results);w.v3_results=results
    research_index=pages.indexOf(w.research)
    if research_index>=0:pages.removeWidget(w.research)
    # ResearchHub has reparented the original research panel already.
    if research_index>=0:pages.insertWidget(research_index,research_hub)
    else:pages.addWidget(research_hub)
    pages.addWidget(multi);pages.addWidget(plates);pages.addWidget(aster)
    targets={'research':research_hub,'input':pages.widget(0),'tools':pages.widget(1),
             'aster':aster,'multi':multi,'results':results,'spatial':w.spatial,'plates':plates,'help':pages.widget(3)}
    w.v3_pages=targets;state={'routing':False}
    old_layout=w.research_layout
    def layout(*_):
        old_layout()
        page=pages.currentWidget()
        custom=page in (research_hub,multi,results,plates,aster)
        if not custom:return
        w.section_title.parentWidget().hide()
        whole=pages.parentWidget().layout()
        for i in range(whole.count()):
            row=whole.itemAt(i).layout()
            if row and any(row.itemAt(j).widget() is w.progress for j in range(row.count())):
                for j in range(row.count()):
                    widget=row.itemAt(j).widget()
                    if widget:widget.setVisible(w.job.active or w.preparing)
    w.research_layout=MethodType(lambda self,*args:layout(),w)
    def mark(key):
        blocked=nav.blockSignals(True);nav.setCurrentRow([x[0] for x in STEPS].index(key));nav.blockSignals(blocked)
    def select(key,legacy=False):
        if key not in targets or state['routing']:return
        state['routing']=True
        try:
            row=legacy_rows.get(key,-1)
            blocked=old.blockSignals(True);old.setCurrentRow(row);old.blockSignals(blocked)
            if row>0:legacy_go(row)
            else:
                blocked=w.nav.blockSignals(True);w.nav.setCurrentRow(-1);w.nav.blockSignals(blocked)
            if key=='results':results.activate()
            pages.setCurrentWidget(targets[key]);mark(key)
            w.section_title.setText(dict(STEPS)[key]);w.set_log_visible(key in ('input','tools','help'))
            layout()
        finally:state['routing']=False
    def old_selected(index):
        key=next((key for key,row in legacy_rows.items() if row==index),None)
        if key:select(key,legacy=True)
    def page_changed(*_):
        if state['routing']:return
        key=next((key for key,page in targets.items() if page is pages.currentWidget()),None)
        if key:mark(key)
        layout()
    def base_selected(index):
        if state['routing']:return
        if index==2:results.activate()
        page_changed()
    old.currentRowChanged.connect(old_selected)
    w.navigate_workflow=MethodType(lambda self,index:old_selected(index),w)
    nav.currentRowChanged.connect(lambda index:select(STEPS[index][0]) if 0<=index<len(STEPS) else None)
    pages.currentChanged.connect(page_changed);w.nav.currentRowChanged.connect(base_selected)
    w.v3_go=select
    select('input')
