"""Move a floating chat window freely and commit a dock layout on release.

Drop zones: the left or right edge of the workspace docks the chat on that side; the top
or bottom half of a chat already docked stacks this one above or below it. Qt's dock
layout gives the freed space to the remaining chat when one is closed or detached.
"""
from PySide6.QtCore import QEvent, QPoint, QRect, Qt
from PySide6.QtWidgets import QApplication, QDockWidget, QRubberBand, QWidget


class ChatTitleBar(QWidget):
    def __init__(self, dock):
        super().__init__(dock)
        self.dock = dock
        self.owner = dock.connection.window
        self.press = None
        self.dragging = False
        self.offset = QPoint()
        self.preview = QRubberBand(QRubberBand.Shape.Rectangle, self.owner)
        self.preview.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        dock.destroyed.connect(self.preview.deleteLater)

    def mousePressEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton:
            return super().mousePressEvent(event)
        self.press = event.globalPosition().toPoint()
        self.offset = self.press - self.dock.frameGeometry().topLeft() if self.dock.isFloating() else event.position().toPoint()
        self.dragging = False
        event.accept()

    def docked_chats(self):
        return [d for d in self.owner.findChildren(QDockWidget)
                if d is not self.dock and getattr(d, 'is_studio_chat', False)
                and d.isVisible() and not d.isFloating()]

    def drop_target(self, global_pos):
        """(preview rectangle in the main window, action) for the pointer, or (QRect(), None)."""
        local = self.owner.mapFromGlobal(global_pos)
        for other in self.docked_chats():
            rect = other.geometry()
            if rect.contains(local):
                upper = local.y() < rect.center().y()
                half = QRect(rect.left(), rect.top(), rect.width(), rect.height() // 2)
                if not upper:
                    half.moveTop(rect.top() + rect.height() // 2)
                return half, ('above' if upper else 'below', other)
        area = self.owner.centralWidget().geometry()
        if not area.contains(local):
            return QRect(), None
        zone = min(160, area.width() // 4)
        width = min(max(240, self.dock.width()), max(240, area.width() // 2))
        if local.x() >= area.right() - zone:
            side, rect = Qt.DockWidgetArea.RightDockWidgetArea, QRect(area.right() - width + 1, area.top(), width, area.height())
        elif local.x() <= area.left() + zone:
            side, rect = Qt.DockWidgetArea.LeftDockWidgetArea, QRect(area.left(), area.top(), width, area.height())
        else:
            return QRect(), None
        same_side = [d for d in self.docked_chats() if self.owner.dockWidgetArea(d) == side]
        if same_side:
            # A chat already docked there: join it below, sharing the height.
            last = max(same_side, key=lambda d: d.geometry().bottom())
            rect = last.geometry()
            return QRect(rect.left(), rect.top() + rect.height() // 2, rect.width(), rect.height() - rect.height() // 2), ('below', last)
        return rect, ('side', side, width)

    def drop_rect(self, global_pos):
        return self.drop_target(global_pos)[0]

    def mouseMoveEvent(self, event):
        if self.press is None:
            return super().mouseMoveEvent(event)
        pos = event.globalPosition().toPoint()
        if not self.dragging:
            if (pos - self.press).manhattanLength() < QApplication.startDragDistance():
                return
            self.dragging = True
            if not self.dock.isFloating():
                self.dock.setFloating(True)
                self.offset.setX(min(self.offset.x(), self.dock.width() - 1))
            self.grabMouse()
        self.dock.move(pos - self.offset)
        target = self.drop_rect(pos)
        if target.isValid():
            if self.preview.geometry() != target:
                self.preview.setGeometry(target)
            if not self.preview.isVisible():
                self.preview.show()
        else:
            self.preview.hide()
        event.accept()

    def mouseReleaseEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton or self.press is None:
            return super().mouseReleaseEvent(event)
        target, action = self.drop_target(event.globalPosition().toPoint()) if self.dragging else (QRect(), None)
        self.reset()
        if action:
            self.commit(action)
        event.accept()

    def commit(self, action):
        owner, dock = self.owner, self.dock
        if action[0] == 'side':
            _, side, width = action
            owner.addDockWidget(side, dock)
            dock.setFloating(False)
            owner.resizeDocks([dock], [width], Qt.Orientation.Horizontal)
            return
        where, other = action
        side = owner.dockWidgetArea(other)
        owner.addDockWidget(side, dock, Qt.Orientation.Vertical)
        dock.setFloating(False)
        # splitDockWidget(first, second) puts second after (below) first.
        if where == 'above':
            owner.splitDockWidget(dock, other, Qt.Orientation.Vertical)
        else:
            owner.splitDockWidget(other, dock, Qt.Orientation.Vertical)
        total = other.height() + dock.height()
        owner.resizeDocks([dock, other], [total // 2, total - total // 2], Qt.Orientation.Vertical)

    def reset(self):
        self.press = None
        self.dragging = False
        self.preview.hide()
        if self.mouseGrabber() is self:
            self.releaseMouse()

    def event(self, event):
        if (event.type() == QEvent.Type.UngrabMouse and getattr(self, 'dragging', False)
                and self.mouseGrabber() is not self):
            self.reset()
        return super().event(event)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.reset()
            self.dock.setFloating(not self.dock.isFloating())
            event.accept()
        else:
            super().mouseDoubleClickEvent(event)
