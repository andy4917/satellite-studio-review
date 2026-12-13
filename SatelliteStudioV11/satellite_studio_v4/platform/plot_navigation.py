"""Direct plot navigation without changing observations or rebuilding artists.

Left/middle drag pans and the wheel zooms about the cursor. Explicit toolbar
pan/rectangle-zoom and frame editing retain ownership of their gestures.
"""
from __future__ import annotations
import math
import time
import numpy as np
from PySide6.QtCore import QObject, QEvent, QTimer, Qt
from PySide6.QtWidgets import QToolTip


class PlotNavigation(QObject):
    def __init__(self, canvas, toolbar=None, interval_ms=16):
        super().__init__(canvas)
        self.canvas=canvas;self.toolbar=toolbar or getattr(canvas,'toolbar',None)
        self.interval_ms=interval_ms;self.last_draw=0.
        self.drag=None;self.layout_engine=None;self.layout_suspended=False
        self.frame=QTimer(self);self.frame.setSingleShot(True);self.frame.setInterval(interval_ms)
        self.frame.timeout.connect(self._draw)
        self.settle=QTimer(self);self.settle.setSingleShot(True);self.settle.setInterval(140)
        self.settle.timeout.connect(self.finish)
        self.connections=[canvas.mpl_connect(name,callback) for name,callback in (
            ('button_press_event',self.press),('motion_notify_event',self.motion),
            ('button_release_event',self.release),('scroll_event',self.wheel),
            ('figure_leave_event',self.leave))]
        canvas.installEventFilter(self)
        canvas._studio_navigation=self
        canvas.setToolTip('드래그 이동 · 휠 확대/축소 · 툴바 Home으로 초기 범위 복원')

    def blocked(self):
        return bool(getattr(getattr(self.canvas,'_studio_frame',None),'active',False))

    @staticmethod
    def navigable(ax):
        return ax is not None and getattr(ax,'_colorbar',None) is None and ax.name!='3d' and ax.get_navigate()

    def suspend_layout(self):
        if self.layout_suspended:return
        self.layout_engine=self.canvas.figure.get_layout_engine()
        if self.layout_engine is not None:
            self.canvas.figure.set_layout_engine(None)
        self.layout_suspended=True

    def remember(self):
        if self.toolbar and self.toolbar._nav_stack() is None:self.toolbar.push_current()

    def request_draw(self):
        # Keep only the latest limits during a burst of mouse events.
        # Account for the preceding paint time instead of adding a fresh
        # 16 ms delay after an already expensive scientific scatter render.
        if not self.frame.isActive():
            delay=max(0,self.interval_ms-int((time.monotonic()-self.last_draw)*1000))
            self.frame.start(delay)

    def _draw(self):
        if self.canvas.isVisible():
            self.last_draw=time.monotonic();self.canvas.draw_idle()

    def press(self,event):
        if self.blocked() or not self.navigable(event.inaxes) or event.button not in (1,2):return
        if self.toolbar and self.toolbar.mode:return
        self.settle.stop();self.remember();self.suspend_layout()
        ax=event.inaxes;ax.start_pan(event.x,event.y,1)
        self.drag=(ax,event.x,event.y,False)
        self.canvas.setCursor(Qt.CursorShape.ClosedHandCursor);QToolTip.hideText()

    def motion(self,event):
        if self.drag is None or event.x is None or event.y is None:return
        ax,x,y,moved=self.drag
        if ax not in self.canvas.figure.axes:self.finish();return
        if not moved and math.hypot(event.x-x,event.y-y)<2:return
        ax.drag_pan(1,None,event.x,event.y)
        self.drag=(ax,x,y,True);self.request_draw()

    def release(self,event):
        if self.drag is None:return
        self.motion(event);self.finish()

    def leave(self,event):
        if self.drag is not None:self.finish()

    @staticmethod
    def zoom_limits(axis,limits,anchor,scale):
        transform=axis.get_transform()
        values=np.asarray(transform.transform(np.asarray([*limits,anchor],float)),float)
        changed=values[2]+(values[:2]-values[2])*scale
        result=np.asarray(transform.inverted().transform(changed),float)
        if not np.isfinite(result).all() or result[0]==result[1]:return None
        return result

    def wheel(self,event):
        ax=event.inaxes
        if self.blocked() or self.drag or not self.navigable(ax) or event.xdata is None or event.ydata is None:return
        if not event.step:return
        scale=1.2**(-max(-10.,min(10.,float(event.step))))
        xlim=self.zoom_limits(ax.xaxis,ax.get_xlim(),event.xdata,scale)
        ylim=self.zoom_limits(ax.yaxis,ax.get_ylim(),event.ydata,scale)
        if xlim is None or ylim is None:return
        self.remember();self.suspend_layout();ax.set_xlim(xlim);ax.set_ylim(ylim)
        self.request_draw();self.settle.start();QToolTip.hideText()

    def finish(self):
        self.settle.stop();self.frame.stop()
        changed=self.drag is None or self.drag[3]
        if self.drag:
            self.drag[0].end_pan();self.drag=None
        self.canvas.unsetCursor()
        if self.layout_suspended:
            if self.layout_engine is not None:self.canvas.figure.set_layout_engine(self.layout_engine)
            self.layout_engine=None;self.layout_suspended=False
            if changed and self.toolbar:self.toolbar.push_current()
            self._draw()

    def eventFilter(self,obj,event):
        if not isinstance(event, QEvent):
            return False
        if event.type() in (QEvent.Type.Hide,QEvent.Type.FocusOut,QEvent.Type.Resize):self.finish()
        return False


def install(canvas,toolbar=None):
    existing=getattr(canvas,'_studio_navigation',None)
    return existing or PlotNavigation(canvas,toolbar)
