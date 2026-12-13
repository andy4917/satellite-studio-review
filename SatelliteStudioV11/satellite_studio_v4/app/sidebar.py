"""Shared Sentinel-1/NISAR navigation: plain rows and a collapsible sidebar."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel,QListWidget,QListWidgetItem,QToolButton


def install_sidebar(workspace, window, sidebar, old_navigation, steps, brand):
    """Replace presentation only; callers keep ownership of page routing."""
    layout=sidebar.layout()
    navigation=QListWidget(sidebar)
    navigation.setObjectName('v4Navigation');navigation.setProperty('localeKeep',True)
    navigation.setSpacing(2)
    navigation.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    from .theme import apply_list_style
    apply_list_style(navigation,True)
    for key,title in steps:
        item=QListWidgetItem(title);item.setData(Qt.UserRole,key);navigation.addItem(item)
    layout.replaceWidget(old_navigation,navigation)
    old_navigation.hide();navigation.show()
    layout.setContentsMargins(12,10,12,14);layout.setSpacing(8)
    title=sidebar.findChild(QLabel,'brand')
    if title is None:
        title=QLabel(sidebar);title.setObjectName('brand');layout.insertWidget(0,title)
    title.setProperty('localeKeep',True);title.setText(brand)
    title.setStyleSheet('font-size:20px;font-weight:600;padding:10px 4px 6px;')
    title.show()
    captions=sidebar.findChildren(QLabel,'sidebarCaption')
    caption=next((label for label in captions if 0<=layout.indexOf(label)<layout.indexOf(navigation)),None)
    for label in captions:label.hide()
    if caption is None:
        caption=QLabel(sidebar);caption.setObjectName('sidebarCaption')
        layout.insertWidget(layout.indexOf(title)+1,caption)
    caption.setProperty('localeKeep',True);caption.setText('WORKSPACE');caption.show()
    content=[layout.itemAt(i).widget() for i in range(layout.count())
             if layout.itemAt(i).widget() and not layout.itemAt(i).widget().isHidden()]
    toggle=QToolButton(sidebar);toggle.setObjectName('v4SidebarToggle')
    toggle.setFixedSize(26,26);toggle.setCheckable(True);toggle.setProperty('localeKeep',True)
    toggle.setStyleSheet('QToolButton#v4SidebarToggle { padding:0; min-height:0; }')
    toggle.setChecked(window.state.value('v4/sidebar_collapsed',False,type=bool))
    layout.insertWidget(0,toggle,0,Qt.AlignRight|Qt.AlignTop)

    from .panel_splitter import PanelSplitter
    body = workspace.pages.parentWidget() if hasattr(workspace, 'pages') else None
    split = None
    if body is not None:
        shell = sidebar.parentWidget().layout()
        shell.removeWidget(sidebar)
        shell.removeWidget(body)
        split = PanelSplitter(body, sidebar, 210, panel_first=True, minimum=156, maximum=360)
        shell.addWidget(split)
        workspace.v4_sidebar_split = split
    expanded_width = max(156, min(360, window.state.value('v82/sidebar_width', 210, type=int)))
    previous = None

    def remember_width(*_):
        nonlocal expanded_width
        if not toggle.isChecked() and sidebar.isVisible():
            expanded_width = sidebar.width()
            if split is not None and split.dragging:
                return
            window.state.setValue('v82/sidebar_width', expanded_width)
    if split is not None:
        split.splitterMoved.connect(remember_width)
        split.dragFinished.connect(lambda: window.state.setValue('v82/sidebar_width', expanded_width))

    def update_sidebar():
        nonlocal previous
        collapsed=toggle.isChecked()
        if previous == collapsed:
            return
        previous = collapsed
        if split is None or collapsed:
            sidebar.setFixedWidth(42 if collapsed else expanded_width)
        else:
            sidebar.setMinimumWidth(156)
            sidebar.setMaximumWidth(360)

        if split is not None:
            split.handle(1).setEnabled(not collapsed)
        layout.setContentsMargins(8 if collapsed else 12,10,8 if collapsed else 12,14)
        for widget in content:widget.setVisible(not collapsed)
        if split is not None:
            split.set_panel_width(42 if collapsed else expanded_width)
        toggle.setArrowType(Qt.RightArrow if collapsed else Qt.LeftArrow)
        text='목차 펼치기' if collapsed else '목차 접기'
        toggle.setToolTip(text);toggle.setAccessibleName(text)

    def changed(*_):
        window.state.setValue('v4/sidebar_collapsed',toggle.isChecked());update_sidebar()
    toggle.toggled.connect(changed)
    workspace.v4_sidebar=sidebar;workspace.v4_navigation=navigation
    workspace.v4_sidebar_toggle=toggle;workspace.v4_update_sidebar=update_sidebar
    update_sidebar()
    return navigation,update_sidebar
