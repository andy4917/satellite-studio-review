"""Chats dock on either side, stack above/below each other, and the survivor fills the space."""
import os
from types import SimpleNamespace

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtWidgets import QApplication, QDockWidget, QLabel, QMainWindow

from satellite_studio_v4.app.agent_connection import enable_free_docking
from satellite_studio_v4.app.chat_titlebar import ChatTitleBar


class Chat(QDockWidget):
    def __init__(self, owner, name):
        super().__init__(name, owner)
        self.is_studio_chat = True
        self.connection = SimpleNamespace(window=owner)
        self.setObjectName(name)
        self.setWidget(QLabel(name))
        self.setTitleBarWidget(ChatTitleBar(self))


def settle(app):
    for _ in range(10):
        app.processEvents()


@pytest.fixture
def owner():
    app = QApplication.instance() or QApplication([])
    win = QMainWindow()
    win.setCentralWidget(QLabel('map'))
    win.resize(1200, 800)
    enable_free_docking(win)
    win.show()
    settle(app)
    yield app, win
    win.close()
    win.deleteLater()
    settle(app)


def test_edges_dock_left_and_right(owner):
    app, win = owner
    a = Chat(win, 'codex')
    a.setFloating(True)
    a.show()
    area = win.centralWidget().geometry()
    _, right = a.titleBarWidget().drop_target(win.mapToGlobal(QPoint(area.right() - 10, area.center().y())))
    _, left = a.titleBarWidget().drop_target(win.mapToGlobal(QPoint(area.left() + 10, area.center().y())))
    _, middle = a.titleBarWidget().drop_target(win.mapToGlobal(area.center()))
    assert right[:2] == ('side', Qt.RightDockWidgetArea) and left[:2] == ('side', Qt.LeftDockWidgetArea)
    assert middle is None
    a.titleBarWidget().commit(left)
    settle(app)
    assert not a.isFloating() and win.dockWidgetArea(a) == Qt.LeftDockWidgetArea


def test_stack_above_and_below_then_survivor_fills(owner):
    app, win = owner
    a, b = Chat(win, 'codex'), Chat(win, 'claude')
    win.addDockWidget(Qt.RightDockWidgetArea, a)
    a.show()
    b.setFloating(True)
    b.show()
    settle(app)
    rect = a.geometry()
    _, action = b.titleBarWidget().drop_target(win.mapToGlobal(QPoint(rect.center().x(), rect.top() + 20)))
    assert action == ('above', a)
    b.titleBarWidget().commit(action)
    settle(app)
    assert win.dockWidgetArea(b) == Qt.RightDockWidgetArea and b.geometry().bottom() < a.geometry().top()
    assert abs(a.height() - b.height()) < 40
    full = a.height() + b.height()
    b.close()
    settle(app)
    assert a.height() >= full - 20               # the remaining chat takes the whole column
    b.show()
    b.setFloating(True)
    settle(app)
    rect = a.geometry()
    _, action = b.titleBarWidget().drop_target(win.mapToGlobal(QPoint(rect.center().x(), rect.bottom() - 20)))
    assert action == ('below', a)
    b.titleBarWidget().commit(action)
    settle(app)
    assert b.geometry().top() > a.geometry().bottom() - 1


def test_edge_with_docked_chat_joins_below(owner):
    app, win = owner
    a, b = Chat(win, 'codex'), Chat(win, 'claude')
    win.addDockWidget(Qt.RightDockWidgetArea, a)
    a.show()
    b.setFloating(True)
    b.show()
    settle(app)
    area = win.centralWidget().geometry()
    _, action = b.titleBarWidget().drop_target(win.mapToGlobal(QPoint(area.right() - 10, area.center().y())))
    assert action == ('below', a)
