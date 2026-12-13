"""Win32 VTK must never render into a finalized/detached Results surface."""
import os
from pathlib import Path
import subprocess
import sys

import pytest


@pytest.mark.skipif(os.name!='nt',reason='Windows native VTK integration')
def test_results_surface_shutdown_cancels_pending_native_render():
    root=Path(__file__).resolve().parents[1]
    env=dict(os.environ,PYTHONPATH=str(root),QT_QPA_PLATFORM='windows')
    proc=subprocess.run([sys.executable,__file__],env=env,cwd=root,capture_output=True,timeout=45)
    assert proc.returncode==0,proc.stderr.decode(errors='replace')[-3000:]


if __name__=='__main__':
    from PySide6.QtCore import QEventLoop,QTimer
    from PySide6.QtWidgets import QApplication
    from satellite_studio_v4.core.terrain_view import TerrainView
    from satellite_studio_v4.input.maps import SurfaceView
    app=QApplication([])
    for cls in (TerrainView,SurfaceView):
        view=cls()
        window=view.vtk.GetRenderWindow()
        rendered=[]
        window.AddObserver('StartEvent',lambda *_:rendered.append(1))
        view.resize(540,360)
        view.show()
        view.shutdown()
        rendered.clear()
        view.hide()
        if isinstance(view,SurfaceView):
            view.fit()  # A queued Fit action after closing must not revive the HWND.
        interval=QEventLoop();QTimer.singleShot(80,interval.quit);interval.exec()
        assert not rendered,(cls.__name__,rendered)
        assert not window.GetMapped(),cls.__name__
        view.shutdown()
        view.close()
        view.deleteLater()
        app.processEvents()
