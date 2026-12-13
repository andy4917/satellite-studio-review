"""Use below-field selectors in both Studio themes."""
from PySide6.QtCore import QEvent, QObject, QPoint
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication, QMenu


class LanguageMenuAnchor(QObject):
    """The workspace language control is a submenu in Help, not a combo box."""

    def eventFilter(self, menu, event):
        if not isinstance(event, QEvent):
            return False
        if event.type() == QEvent.Type.Show:
            parent = menu.parentWidget()
            if isinstance(parent, QMenu) and parent.isVisible():
                row = parent.actionGeometry(menu.menuAction())
                top = parent.mapToGlobal(row.topLeft())
                screen = QGuiApplication.screenAt(parent.mapToGlobal(row.center())) or parent.screen()
                work = screen.availableGeometry()
                x = min(top.x(), work.right() + 1 - menu.width())
                y = top.y() + row.height()
                if y + menu.height() > work.bottom() + 1:
                    y = top.y() - menu.height()
                menu.move(QPoint(max(work.left(), x), max(work.top(), y)))
        return False


def install(window):
    app = QApplication.instance()
    # Fusion otherwise opens its menu-style popup centered on the current item.
    # Qt's list-style popup handles scrolling, keyboard selection, DPI and screen edges.
    rule = 'QComboBox { combobox-popup: 0; }'
    if rule not in app.styleSheet():
        app.setStyleSheet(app.styleSheet() + '\n' + rule)
    menu = window.language.menu
    menu.installEventFilter(LanguageMenuAnchor(menu))
