"""GPU terrain for derived E/U. Geometry preparation is off the Qt UI thread."""
from __future__ import annotations

import threading
import time
import numpy as np
from PySide6.QtCore import QObject, QRunnable, QThreadPool, QTimer, Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QComboBox, QDoubleSpinBox, QPushButton, QCheckBox
from satellite_studio_v4.input.maps import SurfaceView
from .multigeometry import terrain_coordinates


def supported_cells(triangles, valid):
    """Represent every valid sample without drawing across missing samples."""
    valid = np.asarray(valid, bool).ravel()
    supported = triangles[valid[triangles].all(axis=1)]
    represented = np.zeros(valid.size, bool)
    represented[supported.ravel()] = True
    isolated = np.flatnonzero(valid & ~represented).astype(np.int64, copy=False)
    return supported, isolated


def prepare_terrain(result, dem, cancelled):
    """Precompute physical coordinates once; never read HDF5 during animation."""
    from pyproj import CRS, Transformer
    dem = np.asarray(dem, float)
    if dem.shape != result.grid.shape:
        raise ValueError('Terrain DEM must be aligned to the E/U result grid.')
    x, y = result.grid.centers()
    lon, lat = Transformer.from_crs(result.grid.crs, 4326, always_xy=True).transform(x, y)
    local = CRS.from_proj4(f'+proj=aeqd +lat_0={float(np.mean(lat))} +lon_0={float(np.mean(lon))} +datum=WGS84 +units=m')
    base_x, base_y = Transformer.from_crs(4326, local, always_xy=True).transform(lon, lat)
    base = np.stack((base_x, base_y, np.where(np.isfinite(dem), dem, 0)), axis=-1).reshape(-1, 3)
    offsets = np.zeros((len(result.dates), base.shape[0], 3), dtype=np.float32)
    valid = result.valid.reshape(len(result.dates), -1) & np.isfinite(dem).ravel()
    for index in range(len(result.dates)):
        if cancelled.is_set():
            return None
        xx, yy, zz, _ = terrain_coordinates(result, dem, index)
        offsets[index, :, 0] = np.nan_to_num(xx.ravel()-base[:, 0])
        offsets[index, :, 1] = np.nan_to_num(yy.ravel()-base[:, 1])
        offsets[index, :, 2] = np.nan_to_num(result.up[index].ravel())
    h, w = result.grid.shape
    ids = np.arange(h*w, dtype=np.int64).reshape(h, w)
    triangles = np.concatenate((np.stack((ids[:-1, :-1], ids[1:, :-1], ids[:-1, 1:]), axis=-1).reshape(-1, 3),
                                np.stack((ids[1:, :-1], ids[1:, 1:], ids[:-1, 1:]), axis=-1).reshape(-1, 3)))
    # Do not drop valid pixels to accelerate display. Only triangles supported
    # by all three vertices are rendered; other valid samples remain points.
    # Holes are never filled.
    values = result.up[np.isfinite(result.up)]
    limit = float(np.max(np.abs(values))) if values.size else 0
    return dict(base=base, offsets=offsets, east=np.nan_to_num(result.east.reshape(len(result.dates),-1)).astype(np.float32), valid=valid, triangles=triangles,
                limit=limit if limit > 0 else np.finfo(np.float32).eps, local_crs=local.to_string())


class _Signals(QObject):
    ready = Signal(object)
    failed = Signal(object)


class _Prepare(QRunnable):
    def __init__(self, token, result, dem, cancelled):
        super().__init__()
        self.signals = _Signals(); self.token = token
        self.result = result; self.dem = dem; self.cancelled = cancelled

    def run(self):
        try:
            payload = prepare_terrain(self.result, self.dem, self.cancelled)
            self.signals.ready.emit((self.token, payload))
        except Exception as exc:
            self.signals.failed.emit((self.token, str(exc)))


class TerrainView(SurfaceView):
    """V2 camera controls with separate terrain/motion scale and smooth dates."""
    date_changed = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._generation = 0; self._cancelled = threading.Event(); self._tasks = {}
        self._prepared = None; self._result = None; self._closed = False; self._requested = 0
        self._current = None; self._current_valid = None; self._last_topology = None
        self._transition = None; self.component='up'; self._current_east=None
        self.animation = QTimer(self); self.animation.setInterval(16); self.animation.timeout.connect(self._tick)
        self.advance = QTimer(self); self.advance.setSingleShot(True); self.advance.timeout.connect(self._advance)
        self.gain.valueChanged.disconnect(self.scale_z)
        self.gain.valueChanged.connect(self._refresh)
        for label in self.findChildren(QLabel):
            if label.text() == '수직 배율':
                label.setText('Terrain scale')
        self.gain.setToolTip('Display-only DEM height scale. Scientific E/U values are unchanged.')
        row = QHBoxLayout()
        self.date = QComboBox(); self.date.setMinimumContentsLength(10); self.date.currentIndexChanged.connect(self.set_date)
        row.addWidget(QLabel('Date')); row.addWidget(self.date)
        self.play = QPushButton('Play'); self.play.setCheckable(True); self.play.toggled.connect(self._play)
        row.addWidget(self.play)
        row.addWidget(QLabel('Motion scale'))
        self.motion = QDoubleSpinBox(); self.motion.setRange(.001, 1e6); self.motion.setDecimals(3); self.motion.setValue(1)
        self.motion.setToolTip('Display-only scale on E and U; 1 = physical displacement. No LOS conversion.')
        self.motion.valueChanged.connect(self._refresh); row.addWidget(self.motion)
        self.grid_edges = QCheckBox('Grid'); self.grid_edges.toggled.connect(self._edges); row.addWidget(self.grid_edges)
        row.addStretch(); self.layout().addLayout(row)
        self.assumption = QLabel('N=0 · DEM + relative E/U · select a result with an aligned DEM')
        self.assumption.setWordWrap(True); self.layout().addWidget(self.assumption)
        self.caption.setText('Rotate · Shift-drag: move · wheel: zoom')

    def set_result(self, result, dem):
        if self._closed:
            return
        self._generation += 1; self._cancelled.set(); self._cancelled = threading.Event()
        self.animation.stop(); self.advance.stop(); self.play.setChecked(False)
        self._prepared = None; self._result = result; self._requested = 0; self._transition = None
        if self.actor:
            self.actor.SetVisibility(False)
        self.date.blockSignals(True); self.date.clear(); self.date.addItems(result.dates); self.date.blockSignals(False)
        self.assumption.setText('Preparing physical terrain coordinates in the background…')
        worker = _Prepare(self._generation, result, dem, self._cancelled)
        self._tasks[self._generation] = worker
        worker.signals.ready.connect(self._install)
        worker.signals.failed.connect(self._failed)
        QThreadPool.globalInstance().start(worker)

    def _failed(self, packet):
        token, message = packet; self._tasks.pop(token, None)
        if token == self._generation and not self._closed:
            self.assumption.setText('Terrain unavailable: '+message)

    def _install(self, packet):
        token, payload = packet; self._tasks.pop(token, None)
        if token != self._generation or self._closed or payload is None:
            return
        from vtkmodules.vtkCommonCore import vtkPoints, vtkLookupTable
        from vtkmodules.vtkCommonDataModel import vtkPolyData
        from vtkmodules.vtkRenderingCore import vtkActor, vtkPolyDataMapper
        from vtkmodules.vtkRenderingAnnotation import vtkScalarBarActor
        from vtkmodules.util.numpy_support import numpy_to_vtk
        from matplotlib import colormaps
        self._prepared = payload
        self.points = vtkPoints(); self.points.SetData(numpy_to_vtk(payload['base'].copy(), deep=True))
        self.mesh = vtkPolyData(); self.mesh.SetPoints(self.points)
        self.scalars = numpy_to_vtk(np.zeros(len(payload['base']), np.float32), deep=True)
        self.scalars.SetName('Up displacement (m)'); self.mesh.GetPointData().SetScalars(self.scalars)
        lut = vtkLookupTable(); lut.SetNumberOfTableValues(256); lut.SetRange(-payload['limit'], payload['limit']); lut.Build()
        for i, color in enumerate(colormaps['RdBu_r'](np.linspace(0, 1, 256))):
            lut.SetTableValue(i, *color)
        mapper = vtkPolyDataMapper(); mapper.SetInputData(self.mesh); mapper.SetLookupTable(lut)
        mapper.SetScalarRange(-payload['limit'], payload['limit'])
        if self.actor:
            self.renderer.RemoveActor(self.actor)
        self.actor = vtkActor(); self.actor.SetMapper(mapper)
        self.actor.GetProperty().SetAmbient(.55); self.actor.GetProperty().SetDiffuse(.45)
        self.actor.GetProperty().SetEdgeColor(.15, .2, .25)
        self.actor.GetProperty().SetPointSize(4)
        self.actor.GetProperty().SetEdgeVisibility(self.grid_edges.isChecked())
        self.renderer.AddActor(self.actor)
        if self.scale_bar:
            self.renderer.RemoveViewProp(self.scale_bar)
        self.scale_bar = vtkScalarBarActor(); self.scale_bar.SetLookupTable(lut)
        self.scale_bar.SetTitle('Up (m)'); self.scale_bar.SetWidth(.08); self.scale_bar.SetHeight(.60); self.scale_bar.SetPosition(.9, .2)
        self.renderer.AddViewProp(self.scale_bar)
        self._current = payload['offsets'][self._requested].copy();self._current_east=payload['east'][self._requested].copy()
        self._current_valid = payload['valid'][self._requested].copy(); self._last_topology = None
        self._render()
        camera = self.renderer.GetActiveCamera(); camera.SetPosition(0, -1, 1); camera.SetFocalPoint(0, 0, 0); camera.SetViewUp(0, 0, 1)
        self.fit(); self.set_component(self.component);self._label(False)

    def set_date(self, index):
        if self._closed or self._result is None or not 0 <= index < len(self._result.dates):
            return
        self._requested = int(index)
        self.date.blockSignals(True); self.date.setCurrentIndex(index); self.date.blockSignals(False)
        if self._prepared is None:
            return
        destination = self._prepared['offsets'][index]
        destination_valid = self._prepared['valid'][index]
        if self._current is None:
            self._current = destination.copy();self._current_east=self._prepared['east'][index].copy(); self._current_valid = destination_valid.copy(); self._render()
        else:
            self._transition = dict(start=self._current.copy(), start_valid=self._current_valid.copy(),
                                    target=destination, valid=destination_valid, start_east=self._current_east.copy(),target_east=self._prepared['east'][index],began=time.perf_counter())
            self.animation.start(); self._label(True)
        self.date_changed.emit(index)

    def _tick(self):
        if self._closed or self._transition is None:
            self.animation.stop(); return
        t = self._transition
        progress = min(1., (time.perf_counter()-t['began'])/.4)
        fraction = progress*progress*(3-2*progress)
        self._current = (1-fraction)*t['start']+fraction*t['target']
        self._current_east=(1-fraction)*t['start_east']+fraction*t['target_east']
        self._current_valid = t['start_valid'] & t['valid'] if progress < 1 else t['valid'].copy()
        self._render()
        if progress >= 1:
            self._transition = None; self.animation.stop(); self._label(False)
            if self.play.isChecked():
                self.advance.start(350)

    def _label(self, interpolated):
        if self._result is None:
            return
        text = self._result.dates[self._requested]
        text += ' · display transition between result frames (not a new observation)' if interpolated else ' · analysis date'
        text += f' · E/U motion ×{self.motion.value():g} · DEM height ×{self.gain.value():g}'
        text += ' · N=0 · DEM + relative E/U; DEM epoch may differ'
        self.assumption.setText(text)

    def _refresh(self, *_):
        if self._prepared is not None and not self._closed:
            self._render(); self._label(self._transition is not None)

    def _render(self):
        if self._prepared is None or self._current is None or self._closed:
            return
        from vtkmodules.vtkCommonDataModel import vtkCellArray
        from vtkmodules.util.numpy_support import vtk_to_numpy, numpy_to_vtkIdTypeArray
        p = self._prepared
        xyz = p['base'].copy(); xyz[:, 2] *= self.gain.value()
        xyz += self._current*self.motion.value()
        vtk_to_numpy(self.points.GetData())[:] = xyz
        self.points.GetData().Modified(); self.points.Modified()
        vtk_to_numpy(self.scalars)[:] = self._current[:, 2] if self.component=='up' else self._current_east; self.scalars.Modified()
        if self._last_topology is None or not np.array_equal(self._current_valid, self._last_topology):
            triangles, isolated = supported_cells(p['triangles'], self._current_valid)
            cells = vtkCellArray()
            cells.SetData(numpy_to_vtkIdTypeArray(np.arange(0, triangles.size+1, 3, dtype=np.int64), deep=True),
                          numpy_to_vtkIdTypeArray(np.ascontiguousarray(triangles.ravel()), deep=True))
            vertices = vtkCellArray()
            vertices.SetData(numpy_to_vtkIdTypeArray(np.arange(isolated.size+1, dtype=np.int64), deep=True),
                             numpy_to_vtkIdTypeArray(np.ascontiguousarray(isolated), deep=True))
            self.mesh.SetPolys(cells); self.mesh.SetVerts(vertices)
            self._last_topology = self._current_valid.copy()
        self.mesh.Modified(); self.renderer.ResetCameraClippingRange()
        if self.isVisible():
            self.vtk.GetRenderWindow().Render()

    def set_component(self,component):
        if component not in ('up','east'):raise ValueError('Unknown terrain colour component')
        self.component=component
        if self._prepared is None or self.actor is None:return
        values=getattr(self._result,component);finite=values[np.isfinite(values)]
        limit=max(float(np.max(np.abs(finite))) if finite.size else 0,np.finfo(np.float32).eps)
        mapper=self.actor.GetMapper();mapper.SetScalarRange(-limit,limit)
        mapper.GetLookupTable().SetRange(-limit,limit)
        self.scale_bar.SetTitle('Up (m)' if component=='up' else 'East (m)')
        self._render()

    def _edges(self, checked):
        if self.actor:
            self.actor.GetProperty().SetEdgeVisibility(checked)
            if self.isVisible():
                self.vtk.GetRenderWindow().Render()

    def _play(self, checked):
        self.play.setText('Pause' if checked else 'Play')
        if checked and self._prepared is not None:
            self._advance()
        elif not checked:
            self.advance.stop()

    def _advance(self):
        if self.play.isChecked() and self._result is not None:
            self.set_date((self._requested+1) % len(self._result.dates))

    def pick(self):
        from vtkmodules.vtkRenderingCore import vtkPointPicker
        if self._prepared is None:
            return
        picker = vtkPointPicker(); picker.SetTolerance(.01); picker.Pick(*self.iren.GetEventPosition(), 0, self.renderer)
        i = picker.GetPointId()
        if i >= 0 and picker.GetActor() == self.actor and self._current_valid[i]:
            row, col = divmod(i, self._result.grid.shape[1]); self.point.emit(row, col)

    def shutdown(self):
        if self._closed:
            return
        self._closed = True; self._generation += 1; self._cancelled.set()
        self.animation.stop(); self.advance.stop()
        # QVTK connects parent.destroyed directly to child.close. During Python
        # interpreter/fixture teardown this can run after child wrapper attrs
        # are cleared, causing QVTK.__getattr__ recursion. Close while both
        # wrappers are alive and remove that now-redundant late callback.
        try:
            self.destroyed.disconnect(self.vtk.close)
        except (RuntimeError, TypeError):
            pass
        self.style.RemoveAllObservers()
        for timer in self.vtk.findChildren(QTimer):
            timer.stop()
        self.vtk.close()

    def capture_render(self, destination, verify_actor=False):
        """Capture the native GPU frame (QWidget.grab cannot capture this child).

        Optional actor-on/off pixel comparison proves the terrain mesh, rather
        than only its background/legend, contributes to the exported frame.
        """
        from vtkmodules.vtkRenderingCore import vtkWindowToImageFilter
        from vtkmodules.vtkIOImage import vtkPNGWriter
        from vtkmodules.util.numpy_support import vtk_to_numpy
        if self._closed or self._prepared is None or not self.actor:
            raise ValueError('Terrain must be prepared before rendering a capture.')
        rw = self.vtk.GetRenderWindow()
        def frame(path=None):
            rw.Render()
            image = vtkWindowToImageFilter(); image.SetInput(rw)
            image.SetInputBufferTypeToRGB(); image.ReadFrontBufferOff(); image.Update()
            output = image.GetOutput()
            pixels = vtk_to_numpy(output.GetPointData().GetScalars()).reshape(output.GetDimensions()[1], output.GetDimensions()[0], 3).copy()
            if path:
                writer = vtkPNGWriter(); writer.SetFileName(str(path)); writer.SetInputConnection(image.GetOutputPort()); writer.Write()
            return pixels
        original = frame(destination)
        report = dict(image_shape=list(original.shape), triangles=self.mesh.GetNumberOfPolys(),
                      isolated_samples=self.mesh.GetNumberOfVerts(),
                      actor_visible=bool(self.actor.GetVisibility()), unique_colours=int(np.unique(original.reshape(-1, 3), axis=0).shape[0]))
        if verify_actor:
            visible = self.actor.GetVisibility()
            try:
                self.actor.SetVisibility(False); background = frame()
            finally:
                self.actor.SetVisibility(visible); rw.Render()
            changed = np.any(np.abs(original.astype(int)-background.astype(int)) > 3, axis=2)
            report['actor_changed_pixels'] = int(changed.sum())
            report['actor_rendered'] = bool(changed.any())
        return report
