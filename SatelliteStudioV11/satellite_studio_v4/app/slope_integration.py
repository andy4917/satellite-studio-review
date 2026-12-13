"""Mount one independent slope workspace in either satellite module."""
from types import MethodType


def install(w,window,spatial):
    if hasattr(w,'v6_slope'):return w.v6_slope
    from .slope_panel import SlopePanel
    panel=SlopePanel(w,window);w.v6_slope=panel
    spatial.addTab(panel,'기울기 분석')
    original_busy=w.busy
    w.busy=MethodType(lambda self:original_busy() or panel.busy(),w)
    original_capture=w.capture
    def capture(self,*args,**kwargs):
        panel.capture()
        return original_capture(*args,**kwargs)
    w.capture=MethodType(capture,w)
    original_shutdown=w.shutdown
    def shutdown(self):
        panel.capture();w.project.save();panel.shutdown()
        original_shutdown()
    w.shutdown=MethodType(shutdown,w)
    return panel
