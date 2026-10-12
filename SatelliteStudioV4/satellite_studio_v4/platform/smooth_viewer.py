"""Presentation-only optimizations; scientific payload functions remain original."""
from contextlib import contextmanager
import time
import numpy as np
from PySide6.QtCore import QTimer
from satellite_studio_v4.core import terrain_view as original_terrain
from satellite_studio_v4.core.viewer import Viewer as OriginalViewer
from satellite_studio_v4.core.terrain_motion import compatible

class SmoothTerrainView(original_terrain.TerrainView):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.last_install_ms = 0
        self.reused_scene_count = 0

    def install(self,payload,mesh,coarse,grid_mesh=None,baseline_mesh=None):
        start=time.perf_counter()
        before=self.displayed_payload()
        ready=self.initialized
        # Legacy colors/appearance/describe each render. Batch into one frame.
        self.initialized=False
        try:
            if compatible(before,payload) and grid_mesh is not None:
                previous_range=self.mapper.GetScalarRange()
                self.transition_timer.stop();self.transition=None;self.transition_before=None
                self.payload=payload;self.mesh=mesh;self.coarse=coarse
                self.mapper.SetInputData(mesh)
                self.grid_actor.GetMapper().SetInputData(grid_mesh);self.target_grid=grid_mesh
                if baseline_mesh is not None:self.baseline_actor.GetMapper().SetInputData(baseline_mesh)
                self.contour.SetInputData(mesh)
                z=payload['xyz'][...,2];z=z[np.isfinite(z)]
                if z.size:self.contour.GenerateValues(15,float(z.min()),float(z.max()))
                if self.smooth.isChecked():
                    self.transition_start_range=previous_range
                    self.start_transition(before)
                self.colors();self.appearance()
                self.reused_scene_count+=1
            else:
                super().install(payload,mesh,coarse,grid_mesh,baseline_mesh)
        finally:
            self.initialized=ready
        self.last_install_ms=(time.perf_counter()-start)*1000
        if ready:
            # Begin time interpolation after the new buffers are installed.
            if self.animating:self.transition_clock.start()
            self.window.Render()

class SmoothViewer(OriginalViewer):
    def expand_view(self):
        for plot in self.floating_plots:plot.restore()
        from .expanded_view import toggle_expanded
        toggle_expanded(self)

    def __init__(self,*args,**kwargs):
        factory=original_terrain.TerrainView
        original_terrain.TerrainView=SmoothTerrainView
        try:super().__init__(*args,**kwargs)
        finally:original_terrain.TerrainView=factory
        from .presentation import present_viewer
        present_viewer(self)
        from .floating_plot import FloatingPlot
        self.floating_plots=[FloatingPlot(self,self.tabs,self.tabs.widget(i),self.tabs.tabText(i),canvas.toolbar)
            for i,canvas in enumerate((self.map_canvas,self.ts_canvas))]
        from .plot_frame import PlotFrame
        self.map_frame=PlotFrame(self.map_canvas,self.map_canvas.toolbar)
        self.series_frame=PlotFrame(self.ts_canvas,self.ts_canvas.toolbar,graph=True)
        self.date_dispatch=QTimer(self);self.date_dispatch.setSingleShot(True)
        self.date_dispatch.setInterval(30);self.date_dispatch.timeout.connect(self.dispatch_date)

    def load_preview(self,*args):
        if not self.info:return
        if self.tabs.currentIndex()==2 and self.data is not None and hasattr(self,'date_dispatch'):
            self.generation+=1
            index=self.slider.value()
            self.date.setText(self.info.dates[index] if len(self.info.dates)==self.slider.maximum()+1 else str(index))
            # Coalesce fast slider movements; skip a redundant 2D read before 3D reads.
            self.date_dispatch.start()
            return
        super().load_preview(*args)

    def layout_map(self,*args):
        if self.info is None or not hasattr(self,'colorbar'):return
        from .presentation import center_raster
        center_raster(self.map_canvas,self.ax,self.colorbar)

    def dispatch_date(self):
        if not self.info or self.tabs.currentIndex()!=2:return
        try:
            lo=float(self.vmin.text()) if self.vmin.text() else None
            hi=float(self.vmax.text()) if self.vmax.text() else None
            if lo is not None and hi is not None and lo>hi:raise ValueError('Minimum exceeds maximum')
            self.terrain.set_source(self.info,self.dataset.currentText(),self.slider.value(),self.cmap.currentText(),lo,hi)
            self.status.setText('3D terrain · interpolating display between observed dates')
        except ValueError as exc:self.status.setText(str(exc))

    def tab_changed(self,*args):
        super().tab_changed(*args)
        if self.info and self.tabs.currentIndex()!=2:self.load_preview()

@contextmanager
def viewer_factory():
    from satellite_studio_v4.core import main_window
    factory=main_window.Viewer
    main_window.Viewer=SmoothViewer
    try:yield
    finally:main_window.Viewer=factory
