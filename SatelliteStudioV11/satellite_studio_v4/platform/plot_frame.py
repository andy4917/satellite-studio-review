"""Move/resize plot frames inside their canvas without moving Qt plot ownership."""
from PySide6.QtCore import QObject,QEvent,Qt,QRectF,QPointF
from PySide6.QtGui import QPainter,QPen,QColor
from PySide6.QtWidgets import QWidget


class Handles(QWidget):
    def __init__(self,controller):
        super().__init__(controller.canvas);self.controller=controller
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.hide()

    def paintEvent(self,event):
        painter=QPainter(self);painter.setPen(QPen(QColor('#86abd5'),1.5))
        rect=self.controller.bounds();painter.drawRect(rect.adjusted(1,1,-1,-1))
        painter.setBrush(QColor('#315b89'))
        for point in self.controller.handle_points(rect):painter.drawRect(QRectF(point.x()-4,point.y()-4,8,8))


class PlotFrame(QObject):
    def __init__(self,canvas,toolbar,graph=False):
        super().__init__(canvas);self.canvas=canvas;self.toolbar=toolbar;self.graph=graph
        self.rect=None;self.auto_rect=None;self.drag=None;self.active=False;self.graph_axes=();self.graph_base=[]
        self.overlay=Handles(self);self.action=toolbar.addAction('Frame');self.action.setCheckable(True)
        self.action.setToolTip('Move the plot frame by dragging inside it; resize with its edges or corners')
        self.action.toggled.connect(self.activate)
        toolbar.addAction('Fit view',self.reset)
        for name in ('pan','zoom'):
            if name in toolbar._actions:toolbar._actions[name].triggered.connect(lambda *_:self.action.setChecked(False))
        canvas._studio_frame=self;canvas.setMouseTracking(True);canvas.installEventFilter(self)

    @staticmethod
    def handle_points(r):
        return [r.topLeft(),QPointF(r.center().x(),r.top()),r.topRight(),QPointF(r.right(),r.center().y()),
            r.bottomRight(),QPointF(r.center().x(),r.bottom()),r.bottomLeft(),QPointF(r.left(),r.center().y())]

    def bounds(self):
        w,h=self.canvas.width(),self.canvas.height()
        if self.rect:
            x,y,rw,rh=self.rect;return QRectF(x*w,y*h,rw*w,rh*h)
        return QRectF(self.auto_rect) if self.auto_rect is not None else QRectF(0,0,w,h)

    def activate(self,active):
        self.active=active;self.drag=None
        if active and self.toolbar.mode:
            if self.toolbar.mode.name=='PAN':self.toolbar.pan()
            elif self.toolbar.mode.name=='ZOOM':self.toolbar.zoom()
        self.overlay.setGeometry(self.canvas.rect());self.overlay.setVisible(active);self.overlay.raise_();self.overlay.update()
        if active:self.canvas.setFocus()
        if not active:self.canvas.unsetCursor()

    def reset(self):
        self.rect=None;self.drag=None
        self.graph_axes=();self.graph_base=[]
        if self.graph:self.canvas.figure.set_layout_engine('constrained')
        self.canvas.draw_idle();self.overlay.update()

    def hit(self,pos):
        r=self.bounds();tol=9
        if not r.adjusted(-tol,-tol,tol,tol).contains(pos):return ''
        horizontal='l' if abs(pos.x()-r.left())<tol else 'r' if abs(pos.x()-r.right())<tol else ''
        vertical='t' if abs(pos.y()-r.top())<tol else 'b' if abs(pos.y()-r.bottom())<tol else ''
        return horizontal+vertical or 'move'

    def move(self,pos):
        start,original,part=self.drag;dx=pos.x()-start.x();dy=pos.y()-start.y()
        w,h=self.canvas.width(),self.canvas.height();r=QRectF(original)
        min_w,min_h=min(180,w),min(160,h)
        if part=='move':r.moveTo(max(0,min(w-r.width(),original.x()+dx)),max(0,min(h-r.height(),original.y()+dy)))
        else:
            if 'l' in part:r.setLeft(max(0,min(original.right()-min_w,original.left()+dx)))
            if 'r' in part:r.setRight(min(w,max(original.left()+min_w,original.right()+dx)))
            if 't' in part:r.setTop(max(0,min(original.bottom()-min_h,original.top()+dy)))
            if 'b' in part:r.setBottom(min(h,max(original.top()+min_h,original.bottom()+dy)))
        self.rect=(r.x()/w,r.y()/h,r.width()/w,r.height()/h)
        self.canvas.draw_idle();self.overlay.update()

    def graph_layout(self):
        if not self.graph or self.rect is None:return
        axes=tuple(self.canvas.figure.axes)
        if axes!=self.graph_axes:
            self.graph_axes=axes;self.graph_base=[ax.get_position().frozen() for ax in axes]
        self.canvas.figure.set_layout_engine(None)
        x,y,w,h=self.rect
        for ax,base in zip(axes,self.graph_base):
            ax.set_position([x+base.x0*w,1-y-h+base.y0*h,base.width*w,base.height*h])

    def eventFilter(self,watched,event):
        if not isinstance(event, QEvent):
            return False
        kind=event.type()
        if kind==QEvent.Type.Resize:
            self.auto_rect=None;self.overlay.setGeometry(self.canvas.rect());self.overlay.update()
        if not self.active:return False
        if kind==QEvent.Type.KeyPress and event.key()==Qt.Key.Key_Escape:
            self.action.setChecked(False);return True
        if kind==QEvent.Type.MouseButtonPress and event.button()==Qt.MouseButton.LeftButton:
            pos=event.position();part=self.hit(pos)
            if part:self.drag=(QPointF(pos),self.bounds(),part);return True
        if kind==QEvent.Type.MouseMove:
            if self.drag:self.move(event.position());return True
            part=self.hit(event.position())
            cursor=Qt.CursorShape.SizeFDiagCursor if part in ('lt','rb') else Qt.CursorShape.SizeBDiagCursor if part in ('rt','lb') else Qt.CursorShape.SizeHorCursor if part in ('l','r') else Qt.CursorShape.SizeVerCursor if part in ('t','b') else Qt.CursorShape.SizeAllCursor
            self.canvas.setCursor(cursor);return True
        if kind==QEvent.Type.MouseButtonRelease and self.drag:
            self.move(event.position());self.drag=None;return True
        if kind==QEvent.Type.Hide:self.drag=None
        return False
