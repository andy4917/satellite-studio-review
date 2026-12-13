"""Pixel scrolling and optional table navigation without rebuilding its data."""
from PySide6.QtCore import QObject,QEvent,Qt,QPointF
from PySide6.QtWidgets import QAbstractItemView


class TableNavigation(QObject):
    def __init__(self,table):
        super().__init__(table);self.table=table;self.drag=None
        table.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        table.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        table.horizontalHeader().setResizeContentsPrecision(200)
        table.viewport().installEventFilter(self)
        table.setToolTip('휠: 스크롤 · Shift+휠: 좌우 · Ctrl+휠: 글자 크기 · 가운데 버튼 드래그: 이동')

    def eventFilter(self,obj,event):
        if not isinstance(event, QEvent):
            return False
        kind=event.type();table=self.table
        if kind==QEvent.Type.Wheel:
            amount=event.angleDelta().y() or event.angleDelta().x()
            if event.modifiers()&Qt.ControlModifier and amount:
                font=table.font();size=font.pointSizeF()
                size=max(7.,min(22.,(size if size>0 else 10.)+(1 if amount>0 else -1)))
                font.setPointSizeF(size);table.setFont(font)
                table.verticalHeader().setDefaultSectionSize(max(22,int(table.fontMetrics().height()*1.5)))
                event.accept();return True
            if event.modifiers()&Qt.ShiftModifier and amount:
                bar=table.horizontalScrollBar();bar.setValue(bar.value()-int(amount/120*max(24,bar.singleStep()*3)))
                event.accept();return True
        if kind==QEvent.Type.MouseButtonPress and event.button()==Qt.MiddleButton:
            self.drag=(QPointF(event.position()),table.horizontalScrollBar().value(),table.verticalScrollBar().value())
            obj.setCursor(Qt.ClosedHandCursor);return True
        if kind==QEvent.Type.MouseMove and self.drag:
            start,x,y=self.drag;delta=event.position()-start
            table.horizontalScrollBar().setValue(x-round(delta.x()));table.verticalScrollBar().setValue(y-round(delta.y()))
            return True
        if kind==QEvent.Type.MouseButtonRelease and self.drag:
            self.drag=None;obj.unsetCursor();return True
        if kind in (QEvent.Type.Hide,QEvent.Type.FocusOut):self.drag=None;obj.unsetCursor()
        return False
