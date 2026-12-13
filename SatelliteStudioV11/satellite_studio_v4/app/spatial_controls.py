"""Wheel scrolling in spatial tools never edits numeric analysis settings."""
from PySide6.QtCore import QObject, QEvent, QPointF, Qt
from shiboken6 import isValid
from PySide6.QtGui import QWheelEvent, QTextLayout, QTextOption, QPalette
from PySide6.QtWidgets import (
    QApplication, QWidget, QStyleOptionComboBox, QStylePainter, QStyle, QTabBar, QAbstractSpinBox, QSlider, QAbstractScrollArea, QComboBox,
)


def set_choice_enabled(combo, row, enabled):
    """Change the standard combo model's flags without wrapping its owned item."""
    model = combo.model()
    index = model.index(row, combo.modelColumn(), combo.rootModelIndex())
    if not index.isValid():
        return
    flags = model.flags(index)
    flag = Qt.ItemFlag.ItemIsEnabled
    updated = flags | flag if enabled else flags & ~flag
    if updated != flags:
        # QStandardItemModel stores item flags immediately below UserRole.
        model.setData(index, updated.value, int(Qt.ItemDataRole.UserRole) - 1)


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


def paint_choice(combo):
    """Wrap a constrained field using the actual style's text rectangle."""
    if combo.isEditable():return False
    option=QStyleOptionComboBox()
    combo.initStyleOption(option)
    bounds=combo.style().subControlRect(QStyle.CC_ComboBox,option,QStyle.SC_ComboBoxEditField,combo)
    width=max(1,bounds.width()-6)
    if not hasattr(combo,'_choice_base_height'):
        combo._choice_base_height=combo.minimumHeight()
    title=option.currentText
    fm=combo.fontMetrics()
    if fm.horizontalAdvance(title)<=width or not option.currentIcon.isNull():
        if combo.minimumHeight()!=combo._choice_base_height:combo.setMinimumHeight(combo._choice_base_height)
        return False
    layout=QTextLayout(title,combo.font())
    text_option=QTextOption()
    text_option.setWrapMode(QTextOption.WrapAtWordBoundaryOrAnywhere)
    layout.setTextOption(text_option)
    layout.beginLayout()
    height=0
    while True:
        line=layout.createLine()
        if not line.isValid():break
        line.setLineWidth(width)
        line.setPosition(QPointF(0,height))
        height+=line.height()
    layout.endLayout()
    required=max(combo._choice_base_height,int(height+combo.height()-bounds.height()+6))
    if combo.minimumHeight()!=required:combo.setMinimumHeight(required)
    painter=QStylePainter(combo)
    option.currentText=''
    painter.drawComplexControl(QStyle.CC_ComboBox,option)
    painter.setPen(option.palette.color(QPalette.ButtonText))
    layout.draw(painter,QPointF(bounds.left()+3,bounds.top()+max(0,(bounds.height()-height)/2)))
    painter.end()
    return True


class SpatialNumericWheelGuard(QObject):
    """Scope the rule to one spatial tab tree, including future editors.

    Observing delivery avoids patching widget classes or missing controls that
    Moran creates when its method changes. Other pages and map wheel events
    retain their normal behavior.
    """
    def __init__(self, root):
        super().__init__(root)
        self.root = root if isinstance(root,QWidget) else None
        QApplication.instance().installEventFilter(self)

    def eventFilter(self, watched, event):
        if (not isinstance(watched, QWidget) or not isinstance(event, QEvent)
                or not isValid(watched) or not isValid(event)):
            return False
        event_type=event.type()
        if event_type==QEvent.Type.Paint and self.root is not None and isinstance(watched,QComboBox):
            if self.root.isAncestorOf(watched):return paint_choice(watched)
        if event_type==QEvent.Type.Show and self.root is not None and isinstance(watched,QComboBox) and self.root.isAncestorOf(watched):
            # Re-evaluate after translations, model updates and popup creation.
            if not getattr(watched,'_choice_popup_hook',False):
                watched.view().viewport().installEventFilter(self)
                watched.view().viewport()._choice_owner=watched
                watched._choice_popup_hook=True
        if event_type==QEvent.Type.Show and isinstance(watched,QWidget):
            owner=getattr(watched,'_choice_owner',None)
            if owner is not None and isValid(owner) and owner.screen() is not None:
                view=owner.view()
                needed=view.sizeHintForColumn(owner.modelColumn())+2*view.frameWidth()+view.verticalScrollBar().sizeHint().width()+12
                view.setMinimumWidth(min(owner.screen().availableGeometry().width()-24,max(owner.width(),needed)))
        if event_type != QEvent.Type.Wheel or not isinstance(event, QWheelEvent):
            return False
        if self.root is not None and watched is not self.root and not self.root.isAncestorOf(watched):
            return False
        control = watched
        while control is not self.root and not isinstance(control, (QAbstractSpinBox, QSlider, QComboBox, QTabBar)):
            control = control.parentWidget()
            if control is None:
                return False
        if not isinstance(control, (QAbstractSpinBox, QSlider, QComboBox, QTabBar)):
            return False

        if isinstance(control, QComboBox) and control.view().isVisible():
            # The open popup owns list scrolling; selection is committed separately.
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
