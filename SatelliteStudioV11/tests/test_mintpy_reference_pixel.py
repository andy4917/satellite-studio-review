import os
from types import SimpleNamespace

import numpy as np
import pytest
from affine import Affine
from satellite_studio_v4.app.reference_pixel import reference_pixel


def test_mobara_projected_pixel_center_overrides_invalid_latlon_attrs():
    info = SimpleNamespace(attrs=dict(REF_X='532', REF_Y='35', REF_LON='441630', REF_LAT='3934710'),
                           transform=Affine(20, 0, 430980, 0, -20, 3935420),
                           crs='EPSG:32654', shapes={'timeseries': (213, 893, 778)})
    row, column, coordinates = reference_pixel(info, 'timeseries')
    assert (row, column) == (35, 532)
    assert coordinates == pytest.approx((140.355971, 35.554332), abs=1e-6)


@pytest.mark.parametrize('attrs, expected', [
    ({'REF_Y': 0, 'REF_X': 0}, (0, 0, None)),
    ({'REF_Y': 0, 'REF_X': 2, 'REF_LAT': 35, 'REF_LON': 140}, (0, 2, (140, 35))),
    ({'REF_Y': 0, 'REF_X': 2, 'REF_LAT': 3934710, 'REF_LON': 441630}, (0, 2, None)),
    ({'REF_Y': 2, 'REF_X': 1}, None),
    ({'REF_Y': 0, 'REF_X': 1.5}, None),
    ({'REF_Y': -1, 'REF_X': 1}, None),
    ({}, None),
])
def test_unspecified_or_invalid_reference_and_radar_grid(attrs, expected):
    info = SimpleNamespace(attrs=attrs, shapes={'velocity': (2, 3)}, crs=None, transform=None)
    assert reference_pixel(info, 'velocity') == expected


def test_reference_overlay_independent_of_point_selection_and_removed_on_file_switch():
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
    from PySide6.QtWidgets import QApplication
    from satellite_studio_v4.app.map_canvas import ProviderGeoRasterCanvas
    app = QApplication.instance() or QApplication([])
    canvas = ProviderGeoRasterCanvas()
    canvas.set_basemap(False)
    values = np.arange(100).reshape(10,10)
    payload = dict(values=values,stride=1,row_offset=0,col_offset=0)
    reference = (1, 2, None)
    canvas.resize(360, 300)
    canvas.show()
    canvas.set_data(dict(payload,reference_pixel=reference))
    canvas.mark(8,7)
    app.processEvents()
    prior = canvas.viewport().grab().toImage()
    canvas.set_reference_visible(True)
    assert canvas.viewport().grab().toImage() != prior
    assert canvas.selected_cell == (8,7)
    assert canvas.reference_pixel == reference
    canvas.set_data(payload)
    assert canvas.reference_pixel is None
    canvas.clear_data()
    canvas.close()
