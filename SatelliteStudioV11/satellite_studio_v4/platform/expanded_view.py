"""Expand in the existing native window: never reparent OpenGL/web/plot surfaces."""
from PySide6.QtCore import QObject,QEvent,QTimer,Qt
from PySide6.QtGui import QShortcut,QKeySequence
from PySide6.QtWidgets import QWidget,QPushButton,QMainWindow,QStackedWidget
from shiboken6 import isValid


class ExpandedView(QObject):
    def __init__(self,target):
        super().__init__(target);self.target=target;self.root=target.window();self.active=False;self.hidden=[];self.button=None;self.shortcut=None

    def expand(self):
        if self.active:self.restore();return
        if not self.target.isVisible():return
        previous=getattr(self.root,'_studio_expansion',None)
        if previous and previous is not self:previous.restore()
        self.root._studio_expansion=self;self.active=True;self.state=self.root.windowState();self.geometry=self.root.saveGeometry();self.hidden=[]
        # Only hide visible siblings along the existing ownership chain. The
        # plot canvas, toolbar actions and GPU native-window identity stay put.
        child=self.target
        while child is not self.root:
            parent=child.parentWidget()
            if parent is None:break
            for sibling in parent.findChildren(QWidget,options=Qt.FindChildOption.FindDirectChildrenOnly):
                if sibling is not child and sibling.isVisible():self.hidden.append(sibling);sibling.hide()
            child=parent
        self.button=QPushButton('Return to workspace · Esc',self.target);self.button.clicked.connect(self.restore);self.target.layout().insertWidget(0,self.button);self.button.show()
        self.shortcut=QShortcut(QKeySequence('Escape'),self.target);self.shortcut.setContext(Qt.ShortcutContext.WindowShortcut);self.shortcut.activated.connect(self.restore)
        self.target.installEventFilter(self);self.root.installEventFilter(self)
        if not self.root.isFullScreen():self.root.showFullScreen()
        self.target.updateGeometry();self.target.update()

    def restore(self):
        if not self.active:return
        self.active=False;self.target.removeEventFilter(self);self.root.removeEventFilter(self)
        if self.button and isValid(self.button):self.target.layout().removeWidget(self.button);self.button.hide();self.button.deleteLater()
        if self.shortcut and isValid(self.shortcut):self.shortcut.setEnabled(False);self.shortcut.deleteLater()
        self.button=None;self.shortcut=None
        for widget in self.hidden:
            if not isValid(widget):continue
            parent=widget.parentWidget()
            # Navigation may have changed while expanded. Never expose an
            # inactive stacked page as an overlapping free child.
            if isinstance(parent,QStackedWidget) and parent.currentWidget() is not widget:continue
            widget.show()
        self.hidden=[]
        if isValid(self.root):
            self.root.setWindowState(self.state);self.root.restoreGeometry(self.geometry);self.root._studio_expansion=None
            if hasattr(self.root,'update_actions'):self.root.update_actions()
            self.root.updateGeometry();self.root.update()
        if isValid(self.target):self.target.updateGeometry();self.target.update()

    def eventFilter(self,watched,event):
        if not isinstance(event, QEvent):
            return False
        if self.active and watched is self.target and event.type()==QEvent.Type.Hide:
            QTimer.singleShot(0,self.restore_if_navigated)
        elif self.active and watched is self.root and event.type()==QEvent.Type.Close:self.restore()
        return False

    def restore_if_navigated(self):
        if self.active and isValid(self.root) and not self.root.isMinimized() and not self.target.isVisible():self.restore()


def toggle_expanded(target):
    if not getattr(target,'_expansion',None):target._expansion=ExpandedView(target)
    target._expansion.expand()
