"""Camera-only terrain navigation. Source coordinates and mesh arrays never change."""
import math
import numpy as np
from PySide6.QtCore import Qt,QTimer
from vtkmodules.qt.QVTKRenderWindowInteractor import QVTKRenderWindowInteractor


VIEWS = {
    'Isometric': ((.75, -1., .7), (0, 0, 1)),
    'Top (+Z)': ((0, 0, 1), (0, 1, 0)),
    'Bottom (-Z)': ((0, 0, -1), (0, 1, 0)),
    'Front (-Y)': ((0, -1, 0), (0, 0, 1)),
    'Back (+Y)': ((0, 1, 0), (0, 0, 1)),
    'Right (+X)': ((1, 0, 0), (0, 0, 1)),
    'Left (-X)': ((-1, 0, 0), (0, 0, 1)),
}


class CameraNavigation:
    def __init__(self, renderer):
        self.renderer = renderer
        self.zoom = 100.

    @property
    def camera(self):
        return self.renderer.GetActiveCamera()

    def orbit(self, dx, dy):
        camera = self.camera
        center = np.array(camera.GetFocalPoint())
        offset = np.array(camera.GetPosition()) - center
        distance = np.linalg.norm(offset)
        if distance <= 0:
            return
        yaw = math.atan2(offset[1], offset[0]) - math.radians(dx * .35)
        pitch = math.asin(np.clip(offset[2] / distance, -1, 1)) + math.radians(dy * .35)
        # Avoid a camera pole singularity; this is not a data constraint.
        pitch = np.clip(pitch, math.radians(-89.5), math.radians(89.5))
        direction = np.array([math.cos(pitch)*math.cos(yaw), math.cos(pitch)*math.sin(yaw), math.sin(pitch)])
        camera.SetPosition(*(center + distance * direction))
        camera.SetViewUp(0, 0, 1)
        camera.OrthogonalizeViewUp()
        self.renderer.ResetCameraClippingRange()

    def pan(self, old_xy, new_xy):
        camera = self.camera
        self.renderer.SetWorldPoint(*camera.GetFocalPoint(), 1)
        self.renderer.WorldToDisplay()
        depth = self.renderer.GetDisplayPoint()[2]
        points = []
        for x, y in (old_xy, new_xy):
            self.renderer.SetDisplayPoint(x, y, depth)
            self.renderer.DisplayToWorld()
            point = np.array(self.renderer.GetWorldPoint())
            if abs(point[3]) < 1e-12:
                return
            points.append(point[:3] / point[3])
        delta = points[0] - points[1]
        camera.SetPosition(*(np.array(camera.GetPosition()) + delta))
        camera.SetFocalPoint(*(np.array(camera.GetFocalPoint()) + delta))
        self.renderer.ResetCameraClippingRange()

    def set_zoom(self, percent):
        percent = float(np.clip(percent, 5, 2000))
        factor = percent / self.zoom
        if self.camera.GetParallelProjection():
            self.camera.SetParallelScale(self.camera.GetParallelScale() / factor)
        else:
            self.camera.Dolly(factor)
        self.zoom = percent
        self.renderer.ResetCameraClippingRange()

    def projection(self, parallel):
        camera = self.camera
        if bool(camera.GetParallelProjection()) == bool(parallel):
            return
        tangent = math.tan(math.radians(camera.GetViewAngle()/2))
        if parallel:
            camera.SetParallelScale(camera.GetDistance() * tangent)
        else:
            center = np.array(camera.GetFocalPoint())
            direction = -np.array(camera.GetDirectionOfProjection())
            camera.SetPosition(*(center + direction * camera.GetParallelScale() / tangent))
        camera.SetParallelProjection(parallel)
        self.renderer.ResetCameraClippingRange()

    def fit(self, bounds):
        self.renderer.ResetCamera(bounds)
        self.renderer.ResetCameraClippingRange()
        self.zoom = 100.

    def preset(self, name, bounds):
        direction, up = VIEWS[name]
        center = np.array([(bounds[i]+bounds[i+1])/2 for i in (0, 2, 4)])
        distance = max(bounds[1]-bounds[0], bounds[3]-bounds[2], bounds[5]-bounds[4], 1.) * 2
        self.camera.SetFocalPoint(*center)
        self.camera.SetPosition(*(center+np.array(direction)*distance))
        self.camera.SetViewUp(*up)
        self.fit(bounds)


class TerrainInteractor(QVTKRenderWindowInteractor):
    """Visible left-drag modes plus Blender-style middle-button navigation."""
    def __init__(self, owner):
        super().__init__(owner)
        self.owner = owner
        self.drag = None
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.wheel_timer=QTimer(self);self.wheel_timer.setSingleShot(True)
        self.wheel_timer.timeout.connect(lambda:self.owner.interacting(False) if self.drag is None else None)

    def pixel_position(self, point):
        w, h = self.GetRenderWindow().GetSize()
        return (point.x()*w/max(self.width(),1), (self.height()-point.y()-1)*h/max(self.height(),1))

    def mousePressEvent(self, event):
        self.setFocus()
        if self.wheel_timer.isActive():
            self.wheel_timer.stop();self.owner.interacting(False)
        if self.owner.payload is None:
            event.accept(); return
        modifiers = event.modifiers()
        if event.button() == Qt.MouseButton.MiddleButton:
            mode = 'move' if modifiers & Qt.KeyboardModifier.ShiftModifier else 'scale' if modifiers & Qt.KeyboardModifier.ControlModifier else 'rotate'
        elif event.button() == Qt.MouseButton.RightButton:
            mode = 'move'
        elif event.button() == Qt.MouseButton.LeftButton:
            mode = 'pick' if modifiers & Qt.KeyboardModifier.ControlModifier else self.owner.mode
        else:
            event.ignore(); return
        self.drag = mode
        self.origin = self.previous = event.position()
        self.travel = 0.
        if mode != 'pick':
            self.owner.interacting(True)
        event.accept()

    def mouseMoveEvent(self, event):
        if self.drag is None:
            event.accept(); return
        pos = event.position()
        delta = pos-self.previous
        self.travel += abs(delta.x()) + abs(delta.y())
        camera = self.owner.navigation
        if self.drag == 'rotate':
            camera.orbit(delta.x(), delta.y())
        elif self.drag == 'move':
            camera.pan(self.pixel_position(self.previous), self.pixel_position(pos))
        elif self.drag == 'scale':
            camera.set_zoom(camera.zoom * math.exp(np.clip(-delta.y()*.01,-2,2)))
        self.previous = pos
        if self.drag != 'pick':
            self.owner.navigation_changed()
        event.accept()

    def mouseReleaseEvent(self, event):
        mode = self.drag
        self.drag = None
        if mode == 'pick' and self.travel <= 5 and (event.position()-self.origin).manhattanLength()<=5:
            self.owner.pick_pixel(*self.pixel_position(event.position()))
        if mode:
            self.owner.interacting(False)
        event.accept()

    def wheelEvent(self, event):
        self.setFocus()
        if self.owner.payload is not None:
            self.owner.interacting(True)
            delta=event.angleDelta().y() or event.pixelDelta().y()
            self.owner.navigation.set_zoom(self.owner.navigation.zoom * 1.15**np.clip(delta/120,-10,10))
            self.owner.navigation_changed()
            self.wheel_timer.start(150)
        event.accept()

    def cancel_drag(self):
        if self.drag or self.wheel_timer.isActive():
            self.wheel_timer.stop()
            self.drag = None
            self.owner.interacting(False)

    def focusOutEvent(self, event):
        self.cancel_drag()
        super().focusOutEvent(event)

    def keyPressEvent(self, event):
        key = event.key()
        if key in (Qt.Key.Key_R, Qt.Key.Key_G, Qt.Key.Key_S):
            self.owner.set_mode({Qt.Key.Key_R:'rotate',Qt.Key.Key_G:'move',Qt.Key.Key_S:'scale'}[key])
        elif key in (Qt.Key.Key_Home, Qt.Key.Key_F):
            self.owner.fit_view()
        elif key == Qt.Key.Key_7:
            self.owner.preset_view('Top (+Z)')
        elif key == Qt.Key.Key_1:
            self.owner.preset_view('Front (-Y)')
        elif key == Qt.Key.Key_3:
            self.owner.preset_view('Right (+X)')
        elif key == Qt.Key.Key_5:
            self.owner.ortho.toggle()
        elif key in (Qt.Key.Key_Plus, Qt.Key.Key_Equal, Qt.Key.Key_Minus):
            self.owner.zoom_by(.8 if key == Qt.Key.Key_Minus else 1.25)
        elif key == Qt.Key.Key_Escape:
            self.cancel_drag()
        else:
            # Keep VTK's global q/e quit and representation hotkeys disabled.
            event.ignore(); return
        event.accept()

    def keyReleaseEvent(self, event):
        event.accept()
