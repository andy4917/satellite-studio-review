"""Own result controls once; legacy rendering must never move their widgets."""
from satellite_studio_v4.core.form_scroll import FormScrollArea
from types import MethodType
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QFormLayout,
    QGroupBox, QLabel, QPushButton, QToolButton, QMenu, QScrollArea, QStackedWidget,
    QSizePolicy, QLineEdit, QComboBox, QFileDialog, QCheckBox)
from shiboken6 import isValid


def form_layout(widget):
    form=QFormLayout(widget);form.setContentsMargins(8,8,8,8)
    form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
    form.setRowWrapPolicy(QFormLayout.WrapLongRows)
    form.setHorizontalSpacing(6);form.setVerticalSpacing(6)
    return form


def scroll_page():
    scroll=FormScrollArea();scroll.setWidgetResizable(True)
    scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    scroll.setFrameShape(QScrollArea.NoFrame)
    content=QWidget();layout=QVBoxLayout(content);layout.setContentsMargins(8,8,8,8)
    layout.setSpacing(8);scroll.setWidget(content)
    return scroll,layout


def hide_layout(item, keep=()):
    widget=item.widget()
    if widget is not None and widget not in keep:widget.hide()
    if item.layout():
        for i in range(item.layout().count()):hide_layout(item.layout().itemAt(i),keep)


def install(ui,w,window):
    from .results_ui import RegionSelection,compact
    ui.w=w;ui.window=window;ui.r=r=w.v3_results;ui.retained=[];ui.terrain_pages={}
    ui.roi_generation=0;ui._point_requested=False;ui._color_sync=False;ui._last_limits={False:('',''),True:('','')}
    v=w.viewer
    # V3 tab_changed calls this method. It must not reparent V4-owned fields.
    v._v4_original_move_result_controls=v.move_result_controls
    v.move_result_controls=MethodType(lambda current,sidebar:None,v)
    v.controls_in_sidebar=False
    root=r.layout();root.setSpacing(3);bar=root.itemAt(0).layout()
    r.modes.setExpanding(False);r.modes.setTabText(2,'지점 시계열')
    compact(r.sources);r.sources.setMinimumWidth(140);r.sources.setMaximumWidth(175)
    compact(r.component);r.component.setMinimumWidth(110);r.component.setMaximumWidth(150)
    for combo in (r.sources,r.component):combo.setSizePolicy(QSizePolicy.Preferred,QSizePolicy.Fixed)
    # Rebuild the action row with explicit methods, independent of button labels.
    while bar.count():
        item=bar.takeAt(0);hide_layout(item);ui.retained.append(item)
    bar.addWidget(r.modes);bar.addStretch();bar.addWidget(r.sources);bar.addWidget(r.component)
    ui.point_button=QPushButton('지점 시계열 보기');ui.point_button.setObjectName('v4PointSeries')
    ui.point_button.clicked.connect(lambda:open_point_series(ui));bar.addWidget(ui.point_button)
    ui.file_button=QPushButton('파일 · 내보내기');menu=QMenu(ui.file_button)
    ui.file_button.setMenu(menu);bar.addWidget(ui.file_button)
    ui.actions={}
    for key,title,callback in (
        ('open','결과 파일 열기…',lambda:choose_result(ui)),('timeseries','시계열 파일 열기',lambda:open_timeseries(ui)),
        ('combined','ASC + DESC 결합 결과 열기…',w.v3_multi.open_result),
        ('record','처리 기록 · 메타데이터',r.show_record),
        ('png','현재 보기 PNG 저장…',ui.save_png),('csv','지점 시계열 CSV 저장…',ui.save_series),
        ('tiff','현재 격자 GeoTIFF 저장…',ui.save_tiff),
        ('earth','Google Earth용 범위 저장…',lambda:save_earth(ui))):
        ui.actions[key]=menu.addAction(title,callback)
    ui.toggle=QPushButton('도구 열기');ui.toggle.setObjectName('v4ToolsToggle');ui.toggle.setCheckable(True);bar.addWidget(ui.toggle)
    ui.focus=QPushButton('집중 보기');ui.focus.setCheckable(True);bar.addWidget(ui.focus)
    ui.focus.toggled.connect(window.set_focus_view)
    for widget in (r.modes,r.sources,ui.point_button,ui.file_button,ui.toggle,ui.focus):widget.show()

    from .panel_splitter import PanelSplitter
    root.removeWidget(r.stack)
    ui.drawer=QWidget();ui.drawer.setObjectName('v4Inspector')
    ui.splitter=PanelSplitter(r.stack, ui.drawer, 310)
    root.insertWidget(1,ui.splitter,1)
    dl=QVBoxLayout(ui.drawer);dl.setContentsMargins(4,4,4,4);dl.setSpacing(4)
    ui.source_group=QGroupBox('자료 · 색상');sf=form_layout(ui.source_group);dl.addWidget(ui.source_group)
    for caption,widget in (('색상',v.cmap),):
        compact(widget);sf.addRow(caption,widget);widget.show()
    limits=QHBoxLayout()
    for edit,label in ((v.vmin,'최소'),(v.vmax,'최대')):
        edit.setPlaceholderText(label+' · 자동');edit.setMinimumWidth(0);edit.setMaximumWidth(16777215)
        edit.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Fixed);limits.addWidget(edit);edit.show()
    ui.auto_color=QPushButton('자동');ui.auto_color.clicked.connect(lambda:reset_colors(ui));limits.addWidget(ui.auto_color)
    sf.addRow('색상 범위',limits)
    ui.color_error=QLabel();ui.color_error.setWordWrap(True);ui.color_error.setStyleSheet('color:#ffbf80')
    dl.addWidget(ui.color_error);ui.color_error.hide()
    ui.mode_tools=QStackedWidget();ui.mode_tools.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Expanding);dl.addWidget(ui.mode_tools,1)
    ui.map_tools,ml=scroll_page();ui.mode_tools.addWidget(ui.map_tools)
    ui.map_stack=QStackedWidget();ui.map_stack.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Preferred);ml.addWidget(ui.map_stack)
    ui.los_tools=map_controls(ui,v.v2_map,False);ui.multi_tools=map_controls(ui,w.v3_multi.map,True)
    ui.map_stack.addWidget(ui.los_tools);ui.map_stack.addWidget(ui.multi_tools)
    ui.combined_source_group=QGroupBox('결합 결과 · 색상');cf=form_layout(ui.combined_source_group)
    cf.addRow('색상',w.v3_multi.map.cmap);w.v3_multi.map.cmap.show()
    combined_range=QHBoxLayout();combined_range.addWidget(ui.combined_min);combined_range.addWidget(ui.combined_max)
    ui.combined_auto=QPushButton('자동');ui.combined_auto.clicked.connect(lambda:reset_colors(ui));combined_range.addWidget(ui.combined_auto)
    cf.addRow('색상 범위',combined_range);dl.insertWidget(1,ui.combined_source_group);ui.combined_source_group.hide()
    w.v3_multi.map.cmap.currentTextChanged.connect(lambda:apply_colors(ui))
    for name,label,callback in (('png_button','현재 보기 PNG 저장',ui.save_png),
            ('csv_button','선택 지점 CSV 저장',ui.save_series),('tiff_button','현재 격자 GeoTIFF 저장',ui.save_tiff),
            ('spatial_button','현재 결과 → Moran',ui.send_spatial),('skater','현재 시계열 → 구역 팔레트',ui.send_skater)):
        button=QPushButton(label);setattr(ui,name,button);button.clicked.connect(callback);ml.addWidget(button)
    ml.addStretch()
    ui.ts_tools,tl=scroll_page();ui.mode_tools.addWidget(ui.ts_tools)
    tl.addWidget(QLabel('지점 시계열 · 원본 격자'))
    point=QWidget();pf=form_layout(point);pf.addRow('행 (0부터)',r.row);pf.addRow('열 (0부터)',r.col);tl.addWidget(point)
    r.at.setText('입력한 지점 보기');tl.addWidget(r.at);r.at.show();r.row.show();r.col.show()
    tl.addWidget(r.export);r.export.show();r.export.clicked.disconnect();r.export.clicked.connect(ui.save_series)
    ui.curve_png=QPushButton('시계열 그림 저장');ui.curve_png.clicked.connect(ui.save_png);tl.addWidget(ui.curve_png)
    ui.series_help=QLabel('지도에서 지점을 선택하거나 행·열을 입력하세요. 원본 날짜와 값을 표시합니다.')
    ui.series_help.setWordWrap(True);tl.addWidget(ui.series_help);tl.addStretch()
    root.removeWidget(r.notice);dl.addWidget(r.notice);r.notice.setMaximumHeight(110);r.notice.setWordWrap(True)
    r.notice.setStyleSheet('font-size:11px;color:#a6bcd2;');r.notice.show()

    # Leave only the render viewport and timeline in the legacy viewer. Widgets
    # still referenced by legacy code stay alive but hidden in their old rows.
    lay=v.layout()
    while lay.count():
        item=lay.takeAt(0);hide_layout(item,(v.tabs,v.result_file,v.dataset,v.cmap,v.vmin,v.vmax));ui.retained.append(item)
    lay.addWidget(v.tabs,1);v.tabs.show();lay.setContentsMargins(0,0,0,0);lay.setSpacing(0)
    for tabs in (v.tabs,w.v3_multi.tabs):
        tabs.setObjectName('v4RenderTabs')
        tabs.setStyleSheet('QTabWidget#v4RenderTabs::pane { border:0; padding:0; margin:0; }')
    for page in (r.curve,r.fusion,w.v3_multi.map_page,w.v3_multi.terrain_page):
        if page.layout():page.layout().setContentsMargins(0,0,0,0);page.layout().setSpacing(0)
    ui.timeline=QWidget();tr=QHBoxLayout(ui.timeline);tr.setContentsMargins(4,0,4,0)
    tr.addWidget(QLabel('관측 날짜'))
    ui.previous_date=QPushButton('◀');ui.previous_date.setFixedWidth(32);tr.addWidget(ui.previous_date)
    tr.addWidget(v.slider,1);tr.addWidget(v.date)
    ui.next_date=QPushButton('▶');ui.next_date.setFixedWidth(32);tr.addWidget(ui.next_date);tr.addWidget(v.play)
    ui.previous_date.clicked.connect(lambda:v.slider.setValue(max(0,v.slider.value()-1)))
    ui.next_date.clicked.connect(lambda:v.slider.setValue(min(v.slider.maximum(),v.slider.value()+1)))
    lay.addWidget(ui.timeline)
    for widget in (v.slider,v.date,v.play):widget.show()
    v.filename.hide();v.file_controls.hide();v.color_controls.hide();v.gesture_hint.hide();v.status.hide()
    page=v.v2_map.parentWidget()
    for child in page.findChildren(QWidget,options=Qt.FindDirectChildrenOnly):
        if child is not v.v2_map:child.hide()
    ui.context=QLabel('결과 파일을 선택하세요.');ui.context.setStyleSheet('font-size:11px;color:#a6bcd2;padding:0 4px;')
    ui.context.setMinimumWidth(0);ui.context.setMaximumHeight(18);root.insertWidget(1,ui.context)
    ui.quality_notice=QLabel();ui.quality_notice.setWordWrap(True);ui.quality_notice.setTextInteractionFlags(Qt.TextSelectableByMouse)
    ui.quality_notice.setStyleSheet('background:#3b3020;color:#ffe0a3;padding:5px 8px;font-size:11px;')
    root.insertWidget(1,ui.quality_notice);ui.quality_notice.hide()
    ui.selection_status=QLabel('Shift + 드래그 · 영역 통계  |  클릭 · 지점 선택  |  별도 품질 마스크 미적용')
    ui.selection_status.setObjectName('v4SelectionStatus');ui.selection_status.setWordWrap(True);root.addWidget(ui.selection_status)
    ui.selectors=[RegionSelection(v.v2_map.canvas,ui.region),RegionSelection(w.v3_multi.map.canvas,ui.region)]
    for map_ in (v.v2_map,w.v3_multi.map):map_.point.connect(lambda row,col:selected_point(ui,row,col))
    v.terrain.pixelSelected.connect(lambda row,col:selected_point(ui,row,col))
    # Native terrain has an old modal picker; use the unified point flow only.
    try:v.terrain.pixelSelected.disconnect(v.terrain_pixel)
    except (RuntimeError,TypeError):pass
    try:v.terrain.timeSeriesRequested.disconnect()
    except RuntimeError:pass
    v.terrain.timeSeriesRequested.connect(lambda:open_point_series(ui))
    v.dataset.currentIndexChanged.connect(ui.invalidate_series)
    for widget in (v.vmin,v.vmax):
        widget.editingFinished.disconnect();widget.editingFinished.connect(lambda:apply_colors(ui))
    v.cmap.currentTextChanged.disconnect()
    v.cmap.currentTextChanged.connect(lambda:apply_colors(ui))
    original_series=r.draw_series
    def draw_series(current):
        original_series()
        update_point_status(ui)
    r.draw_series=MethodType(draw_series,r)
    v.slider.valueChanged.connect(lambda:update_point_status(ui))
    w.v3_multi.date_choice.currentIndexChanged.connect(lambda:update_point_status(ui))
    old_opened=v.opened
    def opened(current,info,token):
        if token==current.generation:ui.invalidate_series()
        old_opened(info,token)
        if current.info is info and hasattr(w,'v4_result_catalog'):w.v4_result_catalog.select_basic()
        if current.info is info:ui.show_quality_record(info.path);refresh(ui)
        if current.info is info and len(info.shapes.get(current.dataset.currentText(),()))==3:
            QTimer.singleShot(0,lambda:current.slider.setValue(current.slider.maximum()) if isValid(current) and current.info is info else None)
    v.opened=MethodType(opened,v)
    original_mode=r.apply_mode
    def apply_mode(current,*args):
        updates=current.updatesEnabled();current.setUpdatesEnabled(False)
        try:
            original_mode(*args);refresh(ui);current.layout().activate()
        finally:current.setUpdatesEnabled(updates)
    r.modes.currentChanged.disconnect(original_mode)
    r.apply_mode=MethodType(apply_mode,r);r.modes.currentChanged.connect(r.apply_mode)
    ui.toggle.toggled.connect(ui.set_tools_visible);r.sources.currentIndexChanged.connect(ui.refresh_mode)
    r.component.currentIndexChanged.connect(ui.refresh_mode)
    w.v3_multi.result_ready.connect(lambda *_:QTimer.singleShot(0,ui.refresh_mode))
    attach_terrain(ui,v.terrain)
    from .result_products import ResultProducts
    ui.products=ResultProducts(ui)
    from satellite_studio_v4.analysis.presentation import keep_labels
    for widget in (ui.drawer,ui.point_button,ui.file_button,ui.toggle,ui.focus,ui.timeline,ui.selection_status,ui.quality_notice,ui.context):keep_labels(widget)
    ui.set_tools_visible(False)


def map_controls(ui,map_,combined):
    from .results_ui import compact
    panel=QGroupBox('지도 표시');form=form_layout(panel)
    buttons=QHBoxLayout();buttons.addWidget(map_.fit_button);buttons.addWidget(map_.save_button);form.addRow(buttons)
    zoom=QHBoxLayout()
    for title,factor in (('− 축소',.8),('+ 확대',1.25)):
        button=QPushButton(title);button.clicked.connect(lambda checked=False,c=map_.canvas,f=factor:(c.scale(f,f),c.schedule()));zoom.addWidget(button)
    form.addRow(zoom)
    provider=map_.provider_controls;compact(provider.combo);provider.key_button.setFixedWidth(58);form.addRow('배경',provider)
    form.addRow(map_.basemap);form.addRow(map_.grid);map_.opacity.setMaximumWidth(16777215);form.addRow('불투명도',map_.opacity)
    if combined:
        compact(map_.cmap)
        ui.combined_min=QLineEdit();ui.combined_max=QLineEdit();limits=QHBoxLayout()
        for edit,label in ((ui.combined_min,'최소'),(ui.combined_max,'최대')):
            edit.setPlaceholderText(label+' · 자동');edit.setMinimumWidth(0);edit.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Fixed)
            edit.editingFinished.connect(lambda:apply_colors(ui));limits.addWidget(edit)
        ui.retained.append(limits)
    else:
        toggle=QCheckBox('MintPy 기준 격자 표시');toggle.setObjectName('mintpyReferenceVisible')
        details=QLabel();details.setObjectName('mintpyReferenceLocation');details.setWordWrap(True)
        details.setTextInteractionFlags(Qt.TextSelectableByMouse)
        form.addRow(toggle);form.addRow(details)
        def update_reference(reference):
            toggle.setEnabled(reference is not None)
            if reference is None:
                details.setText('REF_Y / REF_X: —');return
            row,column,geo=reference
            details.setText(f'REF_Y / REF_X (0-based): {row} / {column}'+
                            (f'\nWGS84 (lat, lon): {geo[1]:.6f}, {geo[0]:.6f}' if geo else ''))
        toggle.toggled.connect(map_.canvas.set_reference_visible)
        toggle.setChecked(True)
        map_.canvas.reference_changed.connect(update_reference)
        update_reference(map_.canvas.reference_pixel)
        for i in range(map_.cmap.count()):
            value=map_.cmap.itemText(i)
            if ui.w.viewer.cmap.findText(value)<0:ui.w.viewer.cmap.addItem(value)
        map_.cmap.hide()
    # Remove the old rows only after every reused widget has its permanent parent.
    layout=map_.layout();keep={map_.canvas,map_.attribution,map_.scale_label,map_.map_status}
    for i in reversed(range(layout.count())):
        item=layout.itemAt(i)
        if item.widget() in keep:continue
        item=layout.takeAt(i);hide_layout(item);ui.retained.append(item)
    form.addRow(map_.coordinates);map_.coordinates.show();map_.coordinates.setWordWrap(True)
    map_.caption.hide();map_.layout().setSpacing(2)
    original_show=map_.show_data
    def show_data(current,*args,**kwargs):
        try:original_show(*args,**kwargs)
        except ValueError:
            if current.canvas.color_limits==(None,None):raise
            current.canvas.color_limits=(None,None)
            for edit in ((ui.combined_min,ui.combined_max) if combined else (ui.w.viewer.vmin,ui.w.viewer.vmax)):edit.clear()
            ui._last_limits[combined]=('','')
            terrain=ui.w.v3_multi.terrain if combined else ui.w.viewer.terrain
            if terrain is not None:
                terrain.current_style=(current.cmap.currentText(),None,None)
                if terrain.payload is not None:terrain.colors()
            ui.color_error.setText('새 관측값에 적용할 수 없는 색상 범위여서 자동 범위로 전환했습니다.');ui.color_error.show()
            original_show(*args,**kwargs)
        if current.canvas.color_limits!=(None,None):current.scale_label.setText(current.scale_label.text().replace('색상 2–98 백분위','사용자 색상 범위'))
    map_.show_data=MethodType(show_data,map_)
    for label in (map_.attribution,map_.scale_label,map_.map_status):
        label.setMinimumWidth(0);label.setWordWrap(True);label.setStyleSheet('font-size:11px;padding:0;');label.setMaximumHeight(32)
    map_.attribution.setMaximumHeight(16777215)
    layout.removeWidget(map_.scale_label);layout.removeWidget(map_.attribution)
    footer=QHBoxLayout();footer.addWidget(map_.scale_label,1);footer.addWidget(map_.attribution,1);layout.addLayout(footer)
    for widget in panel.findChildren(QWidget):
        if widget.parentWidget() is panel:compact(widget);widget.show()
    return panel


def attach_terrain(ui,terrain):
    if id(terrain) in ui.terrain_pages:return
    original_describe=terrain.describe
    def describe(current):
        if getattr(current,'axes',None):current.axes.SetZTitle(f'Z (m) x{current.vertical.value():g}')
        return original_describe()
    terrain.describe=MethodType(describe,terrain)
    sidebar=terrain.sidebar;terrain.layout().removeWidget(sidebar)
    terrain.layout().setContentsMargins(0,0,0,0);terrain.layout().setSpacing(0)
    sidebar.setMinimumWidth(0);sidebar.setMaximumWidth(16777215)
    sidebar.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Expanding)
    terrain.source_options.parentWidget().hide()
    terrain.note.setMaximumHeight(16777215)
    for form in sidebar.findChildren(QFormLayout):form.setRowWrapPolicy(QFormLayout.WrapLongRows)
    ui.mode_tools.addWidget(sidebar);ui.terrain_pages[id(terrain)]=sidebar
    def removed(*_):
        ui.terrain_pages.pop(id(terrain),None)
        if isValid(sidebar):
            if isValid(ui.mode_tools):ui.mode_tools.removeWidget(sidebar)
            sidebar.deleteLater()
    terrain.destroyed.connect(removed)
    if terrain is not ui.w.viewer.terrain:
        original_source=terrain.set_source
        def set_source(current,info,dataset,index,*args,**kwargs):
            low,high=(float(value) if value.strip() else None for value in ui._last_limits[True])
            return original_source(info,dataset,index,ui.w.v3_multi.map.cmap.currentText(),low,high)
        terrain.set_source=MethodType(set_source,terrain)
        terrain.point.connect(lambda row,col:selected_point(ui,row,col))
        try:terrain.timeSeriesRequested.disconnect()
        except RuntimeError:pass
        terrain.timeSeriesRequested.connect(lambda:open_point_series(ui))
        if ui.r.key in ('up','east'):apply_colors(ui)


def refresh(ui):
    if not isValid(ui):return
    r=ui.r;mode=r.modes.currentIndex();combined=r.key in ('up','east')
    ui.source_group.setVisible(not combined);ui.combined_source_group.setVisible(combined)
    from pathlib import Path
    path=getattr(ui.w.v3_multi,'paths',{}).get(r.key,'') if combined else str(ui.w.viewer.info.path) if ui.w.viewer.info else ''
    title=('수직 U' if r.key=='up' else '동서 E') if combined else 'MintPy'
    ui.context.setText(f'{title} · {Path(path).name} · '+ui.mask_description() if path else '결과 파일을 선택하세요.');ui.context.setToolTip(path)
    if hasattr(ui,'products'):ui.products.refresh()
    info=ui.w.viewer.info;dataset=ui.w.viewer.dataset.currentText()
    ui.timeline.setVisible(not combined and mode in (0,1) and not getattr(getattr(ui,'products',None),'companion',None)
        and info is not None and len(info.shapes.get(dataset,()))==3)
    if mode==0:
        ui.mode_tools.setCurrentWidget(ui.map_tools);ui.map_stack.setCurrentWidget(ui.multi_tools if combined else ui.los_tools)
    elif mode==2:ui.mode_tools.setCurrentWidget(ui.ts_tools)
    else:
        terrain=ui.w.v3_multi.terrain if combined else ui.w.viewer.terrain
        if terrain is None:QTimer.singleShot(100,ui._late_terrain);return
        attach_terrain(ui,terrain);ui.mode_tools.setCurrentWidget(ui.terrain_pages[id(terrain)])
    ui.drawer.setVisible(ui.toggle.isChecked())
    if not ui._point_requested:
        if mode==1:ui.selection_status.setText('드래그 회전 · Shift + 드래그 이동 · 휠 확대')
        elif mode==0 and getattr(ui,'_last_display_mode',None)==1:
            ui.selection_status.setText('Shift + 드래그 · 영역 통계  |  클릭 · 지점 선택  |  '+ui.mask_description())
    ui._last_display_mode=mode;ui.selection_status.show()
    ui.w.viewer.file_controls.hide();ui.w.viewer.color_controls.hide();ui.w.viewer.status.hide();ui.w.viewer.gesture_hint.hide()
    if combined:ui.quality_notice.clear();ui.quality_notice.hide()
    r.modes.setTabText(2,'지점 시계열')


def open_point_series(ui):
    r=ui.r;combined=r.key in ('up','east');point=r.point if combined else ui.w.viewer.v2_point
    ui.toggle.setChecked(True)
    if point is not None:
        if not combined:r.los_pick(*point)
        ui._point_requested=False;r.setCurrentIndex(2);return
    if r.modes.currentIndex()==2:return
    ui._point_requested=True
    if r.modes.currentIndex()==1:
        terrain=ui.w.v3_multi.terrain if combined else ui.w.viewer.terrain
        if terrain:terrain.set_mode('pick')
    ui.selection_status.setText('시계열 지점 선택 · 지도/3D 지형에서 데이터 격자를 클릭하세요.')
    ui.selection_status.show()


def selected_point(ui,row,col):
    if not ui._point_requested:return
    combined=ui.r.key in ('up','east')
    if combined:
        result=ui.w.v3_multi.result
        if result is None:return
        shape=result.grid.shape
    else:
        info=ui.w.viewer.info
        if info is None:return
        shape=info.shapes[ui.w.viewer.dataset.currentText()][-2:]
    if not (0<=row<shape[0] and 0<=col<shape[1]):return
    ui._point_requested=False;ui.r.setCurrentIndex(2);ui.toggle.setChecked(True)


def update_point_status(ui):
    r=ui.r;v=ui.w.viewer
    if r.series is None:return
    _,dates,values,row,col,component=r.series
    if not len(values):return
    import numpy as np
    combined=r.key in ('up','east')
    epoch=ui.w.v3_multi.date_choice.currentIndex() if combined else v.slider.value()
    if not combined and v.info and len(v.info.shapes.get(v.dataset.currentText(),()))!=3:epoch=len(values)-1
    index=min(len(values)-1,max(0,epoch));unit='m' if combined else r.los_series[5]
    value=f'{values[index]:.6g} {unit}' if np.isfinite(values[index]) else '결측'
    ui.selection_status.setText(f'선택 지점 · 행 {row}, 열 {col} · 시계열 {dates[index]} · {value} · '+ui.mask_description())


def reset_colors(ui):
    fields=(ui.combined_min,ui.combined_max) if ui.r.key in ('up','east') else (ui.w.viewer.vmin,ui.w.viewer.vmax)
    for edit in fields:edit.clear()
    apply_colors(ui)


def apply_colors(ui):
    if ui._color_sync:return
    ui._color_sync=True
    try:
        combined=ui.r.key in ('up','east');v=ui.w.viewer
        fields=(ui.combined_min,ui.combined_max) if combined else (v.vmin,v.vmax)
        low,high=(float(edit.text()) if edit.text().strip() else None for edit in fields)
        import math
        if any(x is not None and not math.isfinite(x) for x in (low,high)):raise ValueError('유한한 숫자를 입력하세요.')
        if low is not None and high is not None and low>=high:raise ValueError('최소값은 최대값보다 작아야 합니다.')
        map_=ui.w.v3_multi.map if combined else v.v2_map
        cmap=map_.cmap.currentText() if combined else v.cmap.currentText()
        if map_.cmap.findText(cmap)<0:map_.cmap.addItem(cmap)
        blocked=map_.cmap.blockSignals(True);map_.cmap.setCurrentText(cmap);map_.cmap.blockSignals(blocked)
        if hasattr(map_.canvas,'set_color_limits'):map_.canvas.set_color_limits(low,high)
        map_.recolor()
        if low is not None or high is not None:map_.scale_label.setText(map_.scale_label.text().replace('색상 2–98 백분위','사용자 색상 범위'))
        terrain=ui.w.v3_multi.terrain if combined else v.terrain
        if terrain is not None:
            terrain.current_style=(cmap,low,high)
            if terrain.payload is not None:terrain.colors()
        ui._last_limits[combined]=tuple(edit.text() for edit in fields)
        ui.color_error.clear();ui.color_error.hide()
    except ValueError as exc:
        for edit,value in zip(fields,ui._last_limits[combined]):edit.setText(value)
        ui.color_error.setText(str(exc)+' 이전 범위를 유지합니다.');ui.color_error.show()
    finally:ui._color_sync=False


def save_earth(ui):
    from .earth_link import footprint_from_raster,write_earth_file
    combined=ui.r.key in ('up','east')
    if combined:
        result=ui.w.v3_multi.result
        if result is None:return
        from affine import Affine
        transform=Affine(*result.grid.transform);crs=result.grid.crs;h,w=result.grid.shape
    else:
        info=ui.w.viewer.info
        if info is None:return
        transform=info.transform;crs=info.crs;h,w=info.shapes[ui.w.viewer.dataset.currentText()][-2:]
    try:points=footprint_from_raster(transform,crs,w,h)
    except ValueError as exc:ui.window.error(str(exc));return
    path,_=QFileDialog.getSaveFileName(ui.w,'Google Earth에서 열 범위 저장','result-footprint.kml','KML (*.kml);;KMZ (*.kmz)')
    if path:
        try:write_earth_file(path,points,name=ui.w.project.data['name'],description='분석 결과 래스터 범위. 배경사진과 SAR 관측일은 다를 수 있습니다.');ui.selection_status.setText('Google Earth용 범위 저장 완료 · '+path)
        except (ValueError,OSError) as exc:ui.window.error(str(exc))


def choose_result(ui):
    path,_=QFileDialog.getOpenFileName(ui.w,'결과 파일 열기','','Raster (*.h5 *.he5 *.hdf5 *.tif *.tiff);;All Files (*)')
    if path:ui.window.open_cloud_result(str(ui.w.project.path),path)


def open_timeseries(ui):
    if ui.r.key in ('up','east'):open_point_series(ui)
    else:ui.w.viewer.open_timeseries()
