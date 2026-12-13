"""A collapsed run of consecutive tool events in the project transcript."""
from PySide6.QtCore import QPointF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QToolButton, QVBoxLayout, QWidget


class ActivityGroup(QWidget):
    resizing = Signal()
    def __init__(self, translate):
        super().__init__()
        self.translate = translate
        self.statuses = {}
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        self.toggle = QToolButton()
        self.toggle.setAutoRaise(True)
        self.toggle.setCheckable(True)
        self.toggle.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.toggle.setCursor(Qt.CursorShape.PointingHandCursor)
        self.toggle.setIconSize(QSize(12, 12))
        self.toggle.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        box.addWidget(self.toggle, 0, Qt.AlignmentFlag.AlignLeft)
        self.panel = QWidget()
        self.details = QVBoxLayout(self.panel)
        self.details.setContentsMargins(14, 2, 0, 3)
        self.details.setSpacing(9)
        box.addWidget(self.panel)
        self.panel.hide()
        self.apply_theme()
        self.toggle.toggled.connect(self.set_expanded)

    def apply_theme(self):
        from satellite_studio_v4.platform.presentation import current_theme
        dark = current_theme() == 'dark'
        self.ink = '#a5a5ad' if dark else '#606169'
        hover = 'rgba(140,140,150,0.12)'
        self.toggle.setStyleSheet(
            f'QToolButton {{ background:transparent; border:1px solid transparent;'
            f' color:{self.ink}; padding:2px 4px 2px 1px; min-height:0; border-radius:4px; }}'
            f'QToolButton:hover {{ background:{hover}; }}'
            f'QToolButton:focus {{ border-color:{self.ink}; }}')
        font = QFont()
        font.setFamilies(['Segoe UI', 'Malgun Gothic', 'sans-serif'])
        font.setPixelSize(13)
        self.toggle.setFont(font)
        self._chevron(self.toggle.isChecked())

    def _chevron(self, expanded):
        image = QPixmap(24, 24)
        image.setDevicePixelRatio(2)
        image.fill(Qt.GlobalColor.transparent)
        painter = QPainter(image)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        pen = QPen(QColor(self.ink), 1.4, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
        painter.setPen(pen)
        if expanded:
            painter.drawPolyline([QPointF(2.5,4.5), QPointF(6,8), QPointF(9.5,4.5)])
        else:
            painter.drawPolyline([QPointF(4.5,2.5), QPointF(8,6), QPointF(4.5,9.5)])
        painter.end()
        self.toggle.setIcon(QIcon(image))

    def set_expanded(self, expanded):
        self.resizing.emit()
        self._chevron(expanded)
        if expanded:
            for body in self.statuses:
                body.materialize_activity()
        self.panel.setVisible(expanded)

    def add(self, body, text):
        self.details.addWidget(body)
        body.activity_group = self
        if self.toggle.isChecked():
            body.materialize_activity()
        self.update_body(body, text)

    def update_body(self, body, text):
        header = text.partition('\n')[0]
        status = header.rpartition('·')[2].strip() if '·' in header else ''
        if self.statuses.get(body) == status:
            return
        self.statuses[body] = status
        self.refresh()

    def remove(self, body):
        self.details.removeWidget(body)
        self.statuses.pop(body, None)
        self.refresh()

    def refresh(self):
        tr = self.translate
        count = len(self.statuses)
        title = tr(f'작업 내역 {count}개', f'{count} action' if count == 1 else f'{count} actions')
        details = []
        for ko, en, protocol in [('진행 중', 'running', 'inProgress'), ('실패', 'failed', 'failed'),
                                 ('거부됨', 'declined', 'declined'), ('중지됨', 'stopped', 'interrupted'),
                                 ('완료', 'done', 'completed')]:
            total = sum(s == ko or s.lower() == en or s == protocol for s in self.statuses.values())
            if total:
                detail = tr(f'{total}개 {ko}', f'{total} {en}')
                details.append(detail)
                if ko in ('진행 중', '실패', '거부됨', '중지됨') and ' · ' not in title:
                    title += ' · ' + detail
        self.toggle.setText(title)
        self.toggle.setToolTip(', '.join(details))
        self.toggle.setAccessibleName(title)
        self.toggle.setAccessibleDescription(self.toggle.toolTip())
