from types import SimpleNamespace

from PySide6.QtCore import QPoint
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QComboBox, QMenu, QWidget

from satellite_studio_v4.app.selector_popups import install
from satellite_studio_v4.app.selector_qa import check_combo


def test_later_selected_row_opens_below_control_and_only_language_submenu_moves():
    app = QApplication.instance() or QApplication([])
    previous = app.styleSheet()
    host = QWidget()
    help_menu = QMenu(host)
    help_menu.addAction('Help')
    language = help_menu.addMenu('Language')
    language.addAction('Korean')
    language.addAction('English')
    try:
        install(SimpleNamespace(language=SimpleNamespace(menu=language)))
        area = app.primaryScreen().availableGeometry()
        host.setGeometry(area.left() + 45, area.top() + 50, 230, 90)
        combo = QComboBox(host)
        combo.setGeometry(10, 10, 200, 28)
        combo.addItems(['choice A', 'choice B', 'choice C'])
        combo.setCurrentIndex(2)
        # This coverage exercises real window placement: hidden native windows
        # have no exposed menu and cannot supply screen-space popup geometry.
        host.setVisible(True)
        assert QTest.qWaitForWindowExposed(host, 2000)
        app.processEvents()
        check_combo(app, combo)
        assert combo.currentIndex() == 2
        combo.hidePopup()
        help_menu.popup(area.topLeft() + QPoint(10, 30))
        assert QTest.qWaitForWindowExposed(help_menu, 2000)
        row = help_menu.actionGeometry(language.menuAction())
        language.popup(help_menu.mapToGlobal(row.topRight()))
        assert QTest.qWaitForWindowExposed(language, 2000)
        assert language.pos() == help_menu.mapToGlobal(row.bottomLeft() + QPoint(0, 1))
    finally:
        language.hide()
        help_menu.hide()
        host.close()
        app.setStyleSheet(previous)
