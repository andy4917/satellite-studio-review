"""Wheel scrolling in spatial tools never edits numeric analysis settings."""
from PySide6.QtCore import QObject, QEvent, QPointF
from PySide6.QtGui import QWheelEvent
from PySide6.QtWidgets import (
    QApplication, QWidget, QAbstractSpinBox, QSlider, QAbstractScrollArea,
)


def replace_choices(combo, entries, selected=None):
    """Update labels in place; close a popup before replacing its native items.

    Qt's popup can retain a transient QModelIndex during a model reset. Clearing
    that model during language/result updates caused QStandardItem::data crashes.
    Stable IDs also preserve the user's selection when only labels change.
    """
    entries=list(entries)
    if selected is None:selected=combo.currentData()
    blocked=combo.blockSignals(True)
    try:
        same=combo.count()==len(entries) and all(combo.itemData(i)==key for i,(_,key) in enumerate(entries))
        if same:
            for i,(text,_) in enumerate(entries):
                if combo.itemText(i)!=text:combo.setItemText(i,text)
        else:
            combo.hidePopup()
            combo.clear()
            for text,key in entries:combo.addItem(text,key)
        index=combo.findData(selected)
        combo.setCurrentIndex(max(0,index) if entries else -1)
    finally:combo.blockSignals(blocked)


class SpatialNumericWheelGuard(QObject):
    """Scope the rule to one spatial tab tree, including future editors.

    Observing delivery avoids patching widget classes or missing controls that
    Moran creates when its method changes. Other pages and map wheel events
    retain their normal behavior.
    """
    def __init__(self, root):
        super().__init__(root)
        self.root = root
        QApplication.instance().installEventFilter(self)

    def eventFilter(self, watched, event):
        if event.type() != QEvent.Type.Wheel or not isinstance(watched, QWidget):
            return False
        if watched is not self.root and not self.root.isAncestorOf(watched):
            return False
        control = watched
        while control is not self.root and not isinstance(control, (QAbstractSpinBox, QSlider)):
            control = control.parentWidget()
            if control is None:
                return False
        if not isinstance(control, (QAbstractSpinBox, QSlider)):
            return False

        # A wheel over an editor still scrolls its containing settings/table.
        # QScrollBar is intentionally not among the guarded numeric controls.
        ancestor = control.parentWidget()
        while ancestor is not None:
            if isinstance(ancestor, QAbstractScrollArea):
                delta = event.pixelDelta() if not event.pixelDelta().isNull() else event.angleDelta()
                bar = ancestor.verticalScrollBar() if delta.y() else ancestor.horizontalScrollBar()
                amount = delta.y() if delta.y() else delta.x()
                can_scroll = (amount > 0 and bar.value() > bar.minimum()) or (amount < 0 and bar.value() < bar.maximum())
                if can_scroll:
                    viewport = ancestor.viewport()
                    forwarded = QWheelEvent(
                        QPointF(viewport.mapFromGlobal(event.globalPosition().toPoint())),
                        event.globalPosition(), event.pixelDelta(), event.angleDelta(),
                        event.buttons(), event.modifiers(), event.phase(), event.inverted(),
                        event.source(), event.pointingDevice(),
                    )
                    QApplication.sendEvent(viewport, forwarded)
                    break
            if ancestor is self.root:
                break
            ancestor = ancestor.parentWidget()
        event.accept()
        return True


def install(root):
    guard = getattr(root, '_v4_numeric_wheel_guard', None)
    if guard is None:
        guard = SpatialNumericWheelGuard(root)
        root._v4_numeric_wheel_guard = guard
    return guard
