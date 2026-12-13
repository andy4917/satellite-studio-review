"""Vertically scrolling settings. Keep the same controls and signal connections as rows reflow."""
from PySide6.QtCore import QEvent, QSize, Qt, QTimer
from PySide6.QtGui import QTextLayout, QTextOption
from PySide6.QtWidgets import (QAbstractScrollArea, QBoxLayout, QCheckBox, QComboBox, QFormLayout,
                               QGroupBox, QHBoxLayout, QLabel, QListWidget, QScrollArea, QSizePolicy, QStyle,
                               QStyleOptionButton, QStylePainter, QTabWidget, QWidget)


class FormCheckBox(QCheckBox):
    """Wrap a long translated caption without changing its value or mnemonic."""

    def __init__(self, *args):
        super().__init__(*args)
        policy = self.sizePolicy()
        policy.setHorizontalPolicy(QSizePolicy.Preferred)
        policy.setVerticalPolicy(QSizePolicy.Preferred)
        policy.setHeightForWidth(True)
        self.setSizePolicy(policy)

    def minimumSizeHint(self):
        return QSize(min(95, super().minimumSizeHint().width()), super().minimumSizeHint().height())

    def wrapped(self, width):
        option = QStyleOptionButton()
        self.initStyleOption(option)
        chrome = super().sizeHint().width() - self.fontMetrics().horizontalAdvance(option.text)
        usable = max(1, width - max(25, chrome) - 3)
        if self.fontMetrics().horizontalAdvance(option.text) <= usable:
            return option, 1
        layout = QTextLayout(option.text, self.font())
        wrap = QTextOption()
        wrap.setWrapMode(QTextOption.WrapAtWordBoundaryOrAnywhere)
        layout.setTextOption(wrap)
        lines = []
        layout.beginLayout()
        while (line := layout.createLine()).isValid():
            line.setLineWidth(usable)
            # QTextLayout offsets are UTF-16 offsets, also for non-BMP captions.
            lines.append((line.textStart(), line.textLength()))
        layout.endLayout()
        source = option.text.encode('utf-16-le')
        option.text = '\n'.join(source[2*i:2*(i+n)].decode('utf-16-le').rstrip() for i,n in lines)
        return option, max(1, len(lines))

    def heightForWidth(self, width):
        _, lines = self.wrapped(width)
        return super().sizeHint().height() + (lines-1) * self.fontMetrics().lineSpacing()

    def fit_caption(self):
        height = self.heightForWidth(self.width())
        if self.minimumHeight() != height:
            self.setMinimumHeight(height)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if event.oldSize().width() != event.size().width():
            self.fit_caption()

    def paintEvent(self, event):
        option, _ = self.wrapped(self.width())
        painter = QStylePainter(self)
        painter.drawControl(QStyle.CE_CheckBox, option)


class FormScrollArea(QScrollArea):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self._reflow_timer = QTimer(self)
        self._reflow_timer.setSingleShot(True)
        self._reflow_timer.timeout.connect(self.reflow)

    def setWidget(self, widget):
        previous = self.widget()
        if previous is not None:
            previous.removeEventFilter(self)
        super().setWidget(widget)
        widget.installEventFilter(self)
        self.schedule_reflow()

    def schedule_reflow(self):
        if self.isVisible() and not self._reflow_timer.isActive():
            self._reflow_timer.start(0)

    def eventFilter(self, obj, event):
        if not isinstance(event, QEvent):
            return False
        if obj is self.widget() and event.type() == QEvent.LayoutRequest:
            self.schedule_reflow()
        return super().eventFilter(obj, event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.schedule_reflow()

    def showEvent(self, event):
        super().showEvent(event)
        self.schedule_reflow()

    def reflow(self):
        content = self.widget()
        if content is None or content.layout() is None:
            return
        self.fit_layout(content.layout(), self.viewport().width())

    @classmethod
    def fit_layout(cls, layout, width):
        margins = layout.contentsMargins()
        available = max(1, width - margins.left() - margins.right())
        items = [layout.itemAt(i) for i in range(layout.count())]
        if isinstance(layout, QFormLayout):
            policy=QFormLayout.WrapAllRows if available<260 else QFormLayout.WrapLongRows
            if not layout.property('ownsRowWrap') and layout.rowWrapPolicy()!=policy:
                layout.setRowWrapPolicy(policy)
        for item in items:
            field = item.widget()
            if isinstance(field, QLabel) and field.text():
                if not field.wordWrap():field.setWordWrap(True)
                policy = field.sizePolicy()
                if field.minimumSizeHint().width() > available and policy.horizontalPolicy() != QSizePolicy.Ignored:
                    policy.setHorizontalPolicy(QSizePolicy.Ignored)
                    field.setSizePolicy(policy)
            elif isinstance(field, QTabWidget):
                if not field.usesScrollButtons():field.setUsesScrollButtons(True)
                if field.elideMode() != Qt.ElideRight:field.setElideMode(Qt.ElideRight)
                policy = field.sizePolicy()
                if policy.horizontalPolicy() != QSizePolicy.Ignored:
                    policy.setHorizontalPolicy(QSizePolicy.Ignored)
                    field.setSizePolicy(policy)
            elif isinstance(field, FormCheckBox):
                field.fit_caption()
            elif isinstance(field, QComboBox):
                if field.sizeAdjustPolicy() != QComboBox.AdjustToMinimumContentsLengthWithIcon:
                    field.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
                    field.setMinimumContentsLength(max(7, field.minimumContentsLength()))
            elif isinstance(field, QListWidget):
                if not field.wordWrap():field.setWordWrap(True)
                if field.horizontalScrollBarPolicy() != Qt.ScrollBarAlwaysOff:
                    field.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            elif isinstance(field, QAbstractScrollArea):
                # A table, map or nested form owns its own viewport.
                continue
            child = item.layout()
            if field is not None and field.layout() is not None and not isinstance(field,(QComboBox,QTabWidget)):
                child = field.layout()
            if child:
                cls.fit_layout(child, available)
        if isinstance(layout, QHBoxLayout):
            visible = [item for item in items if not item.isEmpty()]
            needed = sum(max(item.minimumSize().width(),min(available, item.sizeHint().width())) if isinstance(item.widget(), QLabel)
                         else max(item.minimumSize().width(),min(available, item.widget().fontMetrics().horizontalAdvance(item.widget().currentText())+42))
                         if isinstance(item.widget(), QComboBox) else item.minimumSize().width() for item in visible)
            needed += max(0, len(visible)-1) * max(0, layout.spacing())
            direction = QBoxLayout.TopToBottom if needed > available else QBoxLayout.LeftToRight
            if layout.direction() != direction:
                layout.setDirection(direction)
