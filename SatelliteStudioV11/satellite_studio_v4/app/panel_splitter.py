"""Horizontal map/tool and navigation dividers used by the V8 workspace."""
from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtWidgets import QFrame, QScrollArea, QSplitter


class PanelSplitter(QSplitter):
    """Keep the panel at its chosen width as the work area resizes."""
    dragFinished = Signal()

    def __init__(self, main, panel, width, *, panel_first=False, minimum=240, maximum=500):
        super().__init__(Qt.Orientation.Horizontal)
        self.dragging = False
        self.panel = panel
        self.panel_first = panel_first
        self.setChildrenCollapsible(False)
        self.setOpaqueResize(True)
        self.setHandleWidth(6)
        self.setObjectName('v82PanelSplitter')
        self.setStyleSheet(
            'QSplitter#v82PanelSplitter::handle:horizontal {'
            'background:rgba(128,128,128,24); border:0; }'
            'QSplitter#v82PanelSplitter::handle:horizontal:hover { background:#5489a4; }'
        )
        panel.setMinimumWidth(minimum)
        panel.setMaximumWidth(maximum)
        for widget in ((panel, main) if panel_first else (main, panel)):
            self.addWidget(widget)
        self.setStretchFactor(self.indexOf(main), 1)
        self.setStretchFactor(self.indexOf(panel), 0)
        self._width_handle = self.handle(1)
        self._width_handle.installEventFilter(self)
        self.set_panel_width(width)

    def eventFilter(self, obj, event):
        if not isinstance(event, QEvent):
            return False
        if obj is not getattr(self, '_width_handle', None):
            return super().eventFilter(obj, event)
        kind = event.type()
        if kind == QEvent.MouseButtonPress and event.button() == Qt.LeftButton:
            self.dragging = True
        elif self.dragging and (kind in (QEvent.UngrabMouse, QEvent.Hide)
                               or (kind == QEvent.MouseButtonRelease and event.button() == Qt.LeftButton)):
            self.dragging = False
            self.dragFinished.emit()
        return super().eventFilter(obj, event)

    def set_panel_width(self, width):
        available = max(1, self.width() - self.handleWidth() - width)
        self.setSizes([width, available] if self.panel_first else [available, width])


def protect_central_viewport(window):
    """Let Qt resize the dock live and keep a narrow editor scrollable."""
    shell = window.takeCentralWidget()
    viewport = QScrollArea()
    viewport.setObjectName('v82WorkspaceViewport')
    viewport.setFrameShape(QFrame.Shape.NoFrame)
    viewport.setWidgetResizable(True)
    viewport.setWidget(shell)
    window.setCentralWidget(viewport)
    window.setAnimated(False)
