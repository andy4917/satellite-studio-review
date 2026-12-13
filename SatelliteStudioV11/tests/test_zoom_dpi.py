"""A zoomed raster must reach every quadrant of the Qt window's backing store."""
import os
from pathlib import Path
import subprocess
import sys

import pytest


@pytest.mark.parametrize("scale", ["1", "1.5", "2"])
def test_zoomed_overlay_covers_the_presented_viewport(scale):
    source = Path(__file__).resolve().parents[1]
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_SCALE_FACTOR=scale,
               QT_SCALE_FACTOR_ROUNDING_POLICY="PassThrough",
               PYTHONPATH=os.pathsep.join((str(source), os.environ.get("PYTHONPATH", ""))))
    result = subprocess.run([sys.executable, str(Path(__file__).resolve())], cwd=source,
                            env=env, capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stdout + result.stderr


def check_backing_store():
    import numpy as np
    from affine import Affine
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtGui import QImage
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    from satellite_studio_v4.app.map_canvas import ProviderGeoRasterCanvas

    app = QApplication([])
    view = ProviderGeoRasterCanvas()
    view.set_basemap(False)
    view.setBackgroundBrush(Qt.GlobalColor.white)
    view.resize(910, 630)
    view.show()
    rows, cols = np.indices((893, 778))
    rgba = np.empty((*rows.shape, 4), np.uint8)
    rgba[:] = (205, 18, 94, 255)
    rgba[::2, ::2] = (55, 209, 107, 255)
    view.set_data(dict(values=rows.astype(float), rendered_rgba=rgba, color_range=(0., 100.),
                       transform=Affine(20, 0, 430980, 0, -20, 3935420), crs="EPSG:32654",
                       stride=1, row_offset=0, col_offset=0))
    app.processEvents()
    view.fit()
    view.scale(16, 16)
    for row, col in ((405, 401), (635, 601)):
        view.centerOn(view.source_point(row, col))
        view.viewport().update()
        QTest.qWait(80)
        image = view.backingStore().paintDevice()
        assert isinstance(image, QImage)
        ratio = image.devicePixelRatioF()
        assert ratio == float(os.environ["QT_SCALE_FACTOR"])
        assert view.item.cached_extent is not None
        for fx in (.15, .35, .55, .75, .85):
            for fy in (.15, .35, .55, .75, .85):
                pos = QPoint(int(view.viewport().width()*fx), int(view.viewport().height()*fy))
                source_row, source_col = view.source_cell(view.mapToScene(pos))
                assert 0 <= source_row < rows.shape[0] and 0 <= source_col < rows.shape[1]
                point = view.viewport().mapTo(view, pos)
                actual = image.pixelColor(int(point.x()*ratio), int(point.y()*ratio)).getRgb()
                assert actual in ((205, 18, 94, 255), (55, 209, 107, 255)), (ratio, row, col, fx, fy, actual)
    view.clear_data()
    view.close()


if __name__ == "__main__":
    check_backing_store()
