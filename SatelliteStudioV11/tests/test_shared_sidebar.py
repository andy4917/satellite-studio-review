import os
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
from types import SimpleNamespace
import pytest
from PySide6.QtCore import Qt,QSettings
from PySide6.QtWidgets import QApplication,QWidget,QVBoxLayout,QLabel,QListWidget,QPushButton
from satellite_studio_v4.app.sidebar import install_sidebar
from satellite_studio_v4.app.workflow import STEPS


@pytest.fixture(scope='module')
def app():
    return QApplication.instance() or QApplication([])


def build(state,brand):
    # This fixture isolates a child panel. A native Windows title bar otherwise
    # enforces its own minimum width even while the tested panel is collapsed.
    side=QWidget();side.setWindowFlag(Qt.FramelessWindowHint);layout=QVBoxLayout(side)
    label=QLabel('OLD');label.setObjectName('brand');layout.addWidget(label)
    caption=QLabel('OLD CAPTION');caption.setObjectName('sidebarCaption');layout.addWidget(caption)
    old=QListWidget();layout.addWidget(old,1)
    extra=QLabel('MintPy');extra.setObjectName('sidebarCaption');layout.addWidget(extra)
    help_button=QPushButton('도움말');layout.addWidget(help_button)
    workspace=SimpleNamespace()
    nav,update=install_sidebar(workspace,SimpleNamespace(state=state),side,old,STEPS,brand)
    side.resize(210,700);side.show()
    return side,workspace,nav,old,caption,extra,help_button


@pytest.mark.parametrize('brand',['Sentinel-1','NISAR'])
def test_same_menu_keys_and_collapse_preserve_selection(app,tmp_path,brand):
    state=QSettings(str(tmp_path/'ui.ini'),QSettings.IniFormat)
    side,w,nav,old,caption,extra,help_button=build(state,brand)
    app.processEvents()
    assert side.findChild(QLabel,'brand').text()==brand
    assert caption.text()=='WORKSPACE' and caption.isVisible()
    assert old.isHidden() and extra.isHidden()
    assert [nav.item(i).data(Qt.UserRole) for i in range(nav.count())]==[key for key,_ in STEPS]
    nav.setCurrentRow([key for key,_ in STEPS].index('spatial'))
    for _ in range(3):
        w.v4_sidebar_toggle.click();app.processEvents()
        assert side.width()==42 and nav.isHidden() and help_button.isHidden()
        assert w.v4_sidebar_toggle.isVisible()
        assert state.value('v4/sidebar_collapsed',False,type=bool)
        w.v4_sidebar_toggle.click();app.processEvents()
        assert side.width()==210 and nav.isVisible() and help_button.isVisible()
        assert nav.currentItem().data(Qt.UserRole)=='spatial'
        assert extra.isHidden() and old.isHidden()
    side.close()


def test_persisted_collapsed_state_and_theme_restyling(app,tmp_path):
    state=QSettings(str(tmp_path/'ui.ini'),QSettings.IniFormat)
    state.setValue('v4/sidebar_collapsed',True)
    side,w,nav,*_=build(state,'NISAR');app.processEvents()
    assert side.width()==42 and nav.isHidden()
    from satellite_studio_v4.app.theme import apply_list_style
    apply_list_style(nav,True)
    assert 'border-left:3px solid' in nav.styleSheet()
    assert 'border-radius:0' in nav.styleSheet()
    w.v4_sidebar_toggle.click();app.processEvents()
    assert side.width()==210 and nav.isVisible()
    side.close()


def test_dragged_width_survives_navigation_and_collapse(app,tmp_path):
    from PySide6.QtCore import QPoint
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QHBoxLayout,QStackedWidget
    shell=QWidget()
    row=QHBoxLayout(shell)
    sidebar=QWidget()
    column=QVBoxLayout(sidebar)
    old=QListWidget()
    column.addWidget(old)
    body=QWidget()
    pages=QStackedWidget(body)
    row.addWidget(sidebar)
    row.addWidget(body)
    workspace=SimpleNamespace(pages=pages)
    state=QSettings(str(tmp_path/'split.ini'),QSettings.IniFormat)
    nav,update=install_sidebar(workspace,SimpleNamespace(state=state),sidebar,old,STEPS,'Sentinel-1')
    shell.resize(1250,740)
    shell.show()
    app.processEvents()
    split=workspace.v4_sidebar_split
    handle=split.handle(1)
    center=handle.rect().center()
    start=sidebar.width()
    QTest.mousePress(handle,Qt.LeftButton,pos=center)
    QTest.mouseMove(handle,center+QPoint(72,0))
    app.processEvents()
    assert sidebar.width()>start+30
    global_end=handle.mapToGlobal(center)+QPoint(18,0)
    QTest.mouseMove(handle,handle.mapFromGlobal(global_end))
    app.processEvents()
    assert sidebar.width()>start+75
    QTest.mouseRelease(handle,Qt.LeftButton,pos=handle.mapFromGlobal(global_end))
    target=sidebar.width()
    assert target>start+30
    nav.setCurrentRow(2)
    update()
    assert sidebar.width()==target
    workspace.v4_sidebar_toggle.click()
    app.processEvents()
    assert sidebar.width()==42 and handle.x()==42
    workspace.v4_sidebar_toggle.click()
    app.processEvents()
    assert sidebar.width()==target and nav.currentRow()==2
    assert state.value('v82/sidebar_width',0,type=int)==target
    shell.close()
