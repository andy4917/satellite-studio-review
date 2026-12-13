"""Resizable windows for Qt raster plots; never move GPU or web surfaces."""
from PySide6.QtCore import QObject, QEvent, QTimer, QSignalBlocker, Qt
from PySide6.QtWidgets import QDialog, QWidget, QVBoxLayout, QPushButton
from shiboken6 import isValid


class FloatingPlot(QObject):
    def __init__(self, owner, tabs, page, title, toolbar):
        super().__init__(owner)
        self.owner, self.tabs, self.page, self.title = owner, tabs, page, title
        # Keep the Python toolbar wrapper alive across Qt parent changes.
        # Its action wrappers must survive dialog deletion and later redraws.
        self.toolbar = toolbar
        self.dialog = None
        self.window_cache = None
        self.placeholder = None
        self.geometry = None
        self.action = toolbar.addAction('Float view', self.toggle)
        self.action.setToolTip('Open a resizable plot window; close it to return here')
        owner.installEventFilter(self)

    def toggle(self):
        if self.dialog:
            self.dialog.close()
        else:
            self.open()

    def open(self):
        if self.dialog or not self.owner.isVisible():
            return
        self.root = self.owner.window()
        expansion = getattr(self.root, '_studio_expansion', None)
        if expansion:
            expansion.restore()
        index = self.tabs.indexOf(self.page)
        if index < 0:
            return
        # Preserve every tab index and suppress transient selection changes.
        selected = self.tabs.currentIndex()
        self.placeholder = QWidget()
        box = QVBoxLayout(self.placeholder)
        box.addStretch()
        back = QPushButton('Return view to workspace')
        back.clicked.connect(self.restore)
        box.addWidget(back, alignment=Qt.AlignmentFlag.AlignCenter)
        box.addStretch()
        with QSignalBlocker(self.tabs):
            self.tabs.removeTab(index)
            self.tabs.insertTab(index, self.placeholder, self.title)
            self.tabs.setCurrentIndex(selected)
        dialog = self.window_cache
        if dialog is None:
            dialog = QDialog(self.root, Qt.WindowType.Window)
            self.window_cache = dialog
            self.owner.destroyed.connect(dialog.deleteLater)
            dialog.setWindowTitle(self.title + ' · Satellite Studio')
            dialog.setMinimumSize(480, 360)
            dialog.setSizeGripEnabled(True)
            layout = QVBoxLayout(dialog)
            layout.setContentsMargins(4, 4, 4, 4)
            from .presentation import register_surface
            register_surface(dialog)
            dialog.resize(1100, 780)
            dialog.finished.connect(self.restore)
        self.dialog = dialog
        dialog.layout().addWidget(self.page)
        if self.geometry:
            dialog.restoreGeometry(self.geometry)
        self.root.installEventFilter(self)
        self.action.setText('Dock view')
        dialog.show()
        self.page.show()
        dialog.raise_()

    def restore(self, *_):
        dialog = self.dialog
        if dialog is None:
            return
        self.dialog = None
        self.geometry = dialog.saveGeometry()
        index = self.tabs.indexOf(self.placeholder)
        selected = self.tabs.currentIndex()
        dialog.layout().removeWidget(self.page)
        with QSignalBlocker(self.tabs):
            self.tabs.removeTab(index)
            self.tabs.insertTab(index, self.page, self.title)
            self.tabs.setCurrentIndex(selected)
        if selected == index:
            self.page.show()
        self.placeholder.deleteLater()
        self.placeholder = None
        self.action.setText('Float view')
        self.root.removeEventFilter(self)
        dialog.hide()
        # Qt can retain toolbar action ownership in its previous native window.
        # Reuse this hidden window for the owner's lifetime instead of deleting
        # it underneath the restored matplotlib toolbar.
        self.page.updateGeometry()
        self.page.update()

    def eventFilter(self, watched, event):
        if not isinstance(event, QEvent):
            return False
        if self.dialog:
            if watched is self.root and event.type() == QEvent.Type.Close:
                self.restore()
            elif watched is self.owner and event.type() == QEvent.Type.Hide:
                QTimer.singleShot(0, self.restore_if_hidden)
        return False

    def restore_if_hidden(self):
        if self.dialog and isValid(self.owner) and not self.root.isMinimized() and not self.owner.isVisible():
            self.restore()


def wheel_zoom(event):
    """Cursor-centred navigation in existing coordinates, without resampling."""
    ax = event.inaxes
    if ax is None or getattr(ax, '_colorbar', None) is not None or event.xdata is None or event.ydata is None:
        return
    toolbar = event.canvas.toolbar
    if toolbar and toolbar.mode:
        return
    if toolbar and toolbar._nav_stack() is None:
        toolbar.push_current()
    scale = 1.2 ** (-event.step)
    x, y = event.xdata, event.ydata
    ax.set_xlim(*(x + (v - x) * scale for v in ax.get_xlim()))
    ax.set_ylim(*(y + (v - y) * scale for v in ax.get_ylim()))
    if toolbar:
        toolbar.push_current()
    event.canvas.draw_idle()
