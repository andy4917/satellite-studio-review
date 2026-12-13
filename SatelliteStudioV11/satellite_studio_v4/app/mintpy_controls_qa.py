"""Isolated end-to-end verification of MintPy controls and display masks."""
from pathlib import Path
import hashlib
import json
import sys
import time
import traceback

import h5py
import numpy as np
from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtWidgets import QComboBox, QDoubleSpinBox, QScrollArea


def start(app, window, out):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    checks, errors = [], []
    counts = {}
    old_hook = sys.excepthook
    sys.excepthook = lambda *args: errors.append(''.join(traceback.format_exception(*args)))
    window.error = errors.append

    def pump(ms=20):
        loop = QEventLoop()
        QTimer.singleShot(ms, loop.quit)
        loop.exec()
        if errors:
            raise AssertionError(errors)

    def wait(predicate, timeout=60):
        until = time.monotonic() + timeout
        while not predicate():
            pump()
            if time.monotonic() > until:
                raise TimeoutError(str(checks))
        pump()

    def check(label):
        checks.append(label)
        (out/'progress.json').write_text(json.dumps(checks, ensure_ascii=False, indent=2), encoding='utf-8')

    def config_dict(editor):
        return dict((key.strip(), value.strip()) for key, value in
                    (line.split('=', 1) for line in editor.toPlainText().splitlines() if '=' in line))

    try:
        from satellite_studio_v4.platform.project import Project
        from satellite_studio_v4.analysis.mintpy_settings import PARAMETERS, default_config
        from satellite_studio_v4.core import raster

        project = Project.create(out/'project', 'MintPy 설정·마스크 검증', 'insar')
        window.bind(project)
        window.resize(1700, 1100)
        window.language.set_language('ko')
        w = window.insar
        wait(lambda: not w.v4_spatial_workflow.busy())
        w.error = errors.append
        w.viewer.v2_map.basemap.setChecked(False)
        for canvas in (w.v3_plates.map, w.v4_palette.canvas, w.v4_result_catalog.spatial.canvas):
            canvas.set_basemap(False)
        editor = w.extra_cfg
        initial=config_dict(editor)
        assert initial['mintpy.network.minCoherence']=='0', initial
        assert initial['mintpy.networkInversion.maskThreshold']=='0', initial
        assert initial['mintpy.networkInversion.minTempCoh']=='0.2', initial
        editor.set_config(default_config())
        assert not hasattr(w, 'filter_coherence') and not hasattr(w, 'coherence')
        assert editor.preview.isReadOnly()
        assert len(editor.controls) == len(PARAMETERS)
        for control in editor.controls.values():
            assert isinstance(control, (QComboBox, QDoubleSpinBox))
            if isinstance(control, QComboBox):
                assert not control.isEditable()
        before = config_dict(editor)
        editor.controls['mintpy.networkInversion.minTempCoh'].setValue(.25)
        after = config_dict(editor)
        assert [key for key in before if before[key] != after[key]] == ['mintpy.networkInversion.minTempCoh']
        editor.controls['mintpy.networkInversion.minTempCoh'].setValue(.2)
        editor.controls['mintpy.network.minCoherence'].setValue(.45)
        after = config_dict(editor)
        assert after['mintpy.network.coherenceBased'] == 'no'
        assert after['mintpy.networkInversion.maskDataset'] == 'no'
        assert after['mintpy.network.minCoherence'] == '0.45'
        assert after['mintpy.networkInversion.minTempCoh'] == '0.2'
        editor.controls['mintpy.network.minCoherence'].setValue(0)
        (out/'serialized_mintpy.cfg').write_text(editor.toPlainText(), encoding='utf-8')
        w.capture()
        assert project.data['insar_settings']['extra_config'] == editor.toPlainText()
        check('fixed_parameter_names_and_scoped_numeric_values_without_obsolete_checkbox')
        w.v4_go('input')
        pump(70)
        assert editor.isVisible() and w.check.isVisible()
        assert w.check.mapToGlobal(w.check.rect().topRight()).x() < editor.mapToGlobal(editor.rect().topLeft()).x()
        pump(100)
        for scroll in w.v4_input.findChildren(QScrollArea):
            if scroll.isAncestorOf(editor) and scroll.widget() is not editor:
                scroll.ensureWidgetVisible(editor)
        pump(100)
        assert editor.isVisible()
        window.grab().save(str(out/'01-mintpy-settings.png'))
        editor.grab().save(str(out/'01-mintpy-settings-detail.png'))

        run = project.root/'analysis'/'ASC'/'synthetic_run'
        run.mkdir(parents=True)
        rows, cols = 12, 16
        yy, xx = np.mgrid[:rows, :cols]
        dates = np.array(['20200101', '20210101', '20220101', '20230101'], dtype='S8')
        values = -np.arange(4, dtype=float)[:, None, None] * (.01 + .1*np.exp(-((yy-6)**2+(xx-8)**2)/16))
        values[:, 4, 6] = 0  # A genuinely zero displacement must survive.
        attrs = dict(X_FIRST=126.995, Y_FIRST=37.010, X_STEP=.001, Y_STEP=-.001,
                     EPSG='4326', LENGTH=rows, WIDTH=cols, ORBIT_DIRECTION='ASCENDING',
                     REF_DATE='20200101', UNIT='m')
        source = run/'timeseries_demErr.h5'
        with h5py.File(source, 'w') as f:
            f.attrs.update(attrs)
            f.attrs['FILE_TYPE'] = 'timeseries'
            f.create_dataset('timeseries', data=values)
            f.create_dataset('date', data=dates)
        temporal = yy >= 3
        spatial = np.where(xx < 4, .1, .8)
        inverted = np.where(xx == 0, 0, 8)
        for name, ds, data in [('maskTempCoh.h5','mask',temporal),
                               ('avgSpatialCoh.h5','coherence',spatial),
                               ('numInvIfgram.h5','mask',inverted)]:
            with h5py.File(run/name, 'w') as f:
                f.attrs.update(attrs)
                f.attrs.update(FILE_TYPE=ds, UNIT='1')
                f.create_dataset(ds, data=data)
        (run/'studio.cfg').write_text('mintpy.networkInversion.minTempCoh = 0.2\n', encoding='utf-8')
        originals = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in run.iterdir() if p.is_file()}
        w.v3_results.key = 'current'
        w.v3_results.refresh_sources()
        products = w.v4_result_ui.products
        viewer = w.viewer
        w.v4_go('results')

        def ready(mode):
            return (viewer.info is not None and Path(viewer.info.path) == source
                    and viewer.info.mask_mode == mode and viewer.data is not None
                    and not getattr(viewer, 'v2_pending', 0))

        products.open_path(source)
        wait(lambda: ready(''))
        viewer.slider.setValue(3)
        wait(lambda: ready('') and np.allclose(viewer.data, values[3], equal_nan=True))
        assert np.isfinite(viewer.data).sum() == rows*cols
        products.refresh(force=True)
        choices = [products.choice.itemData(i) for i in range(products.choice.count())]
        assert {'temporal','spatial','combined'} <= {x['mode'] for x in choices if isinstance(x,dict) and x['path'] == str(source)}
        counts['original'] = int(np.isfinite(viewer.data).sum())
        check('original_and_three_explicit_mask_choices_available')

        def select_mode(mode, expected):
            match = next(i for i in range(products.choice.count())
                         if isinstance(products.choice.itemData(i),dict)
                         and products.choice.itemData(i) == {'path':str(source),'mode':mode})
            products.choice.setCurrentIndex(match)
            wait(lambda: ready(mode))
            viewer.slider.setValue(3)
            wait(lambda: ready(mode) and np.array_equal(np.isfinite(viewer.data), expected))
            np.testing.assert_array_equal(viewer.info.view_mask, expected)
            np.testing.assert_array_equal(np.isfinite(viewer.v2_map.payload['values']), expected)
            counts[mode] = int(expected.sum())
            value, series = raster.pixel(viewer.info, 'timeseries', 1, 6, 3)
            if not expected[1,6]:
                assert np.isnan(value) and np.isnan(series).all()
            value, series = raster.pixel(viewer.info, 'timeseries', 4, 6, 3)
            assert value == 0 and np.equal(series, 0).all()

        select_mode('temporal', temporal & (inverted>0))
        pump(100)
        window.grab().save(str(out/'02-temporal-mask.png'))
        check('temporal_mask_135_cells_map_and_point_series_agree_zero_displacement_retained')
        assert products.spatial_threshold.value() == 0.0
        products.spatial_threshold.setValue(.3)
        select_mode('spatial', (spatial>=.3) & (inverted>0))
        select_mode('combined', temporal & (spatial>=.3) & (inverted>0))
        check('spatial_and_combined_masks_have_independent_explicit_semantics')
        pump(100)
        window.grab().save(str(out/'03-combined-mask.png'))
        workflow = w.v4_spatial_workflow
        workflow.load_current()
        wait(lambda: not workflow.loading)
        grid = w.v4_palette.grid
        assert grid is not None, workflow.status.text()
        np.testing.assert_array_equal(grid.valid_mask, temporal & (spatial>=.3) & (inverted>0))
        np.testing.assert_array_equal(np.isfinite(grid.values), np.broadcast_to(grid.valid_mask, values.shape))
        assert grid.source['quality_mask'] == viewer.info.mask_label
        check('masked_current_result_transfer_keeps_108_cells_and_mask_provenance')
        w.spatial.connect_view(viewer.info, 'timeseries', 3)
        assert not w.spatial.mask_auto and not w.spatial.threshold.text()
        w.spatial.check_data()
        wait(lambda: not w.spatial.running)
        assert w.spatial.layer is not None, w.spatial.status.text()
        np.testing.assert_array_equal(w.spatial.layer.valid, grid.valid_mask)
        check('moran_current_result_transfer_preserves_identical_108_cell_mask')
        assert originals == {p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in run.iterdir() if p.is_file()}
        check('all_source_results_and_companion_masks_unchanged')
        report = dict(status='passed', checks=checks, counts=counts, errors=errors)
    except Exception:
        report = dict(status='failed', checks=checks, counts=counts, errors=errors, error=traceback.format_exc())
        app.setProperty('qaFailure', True)
        window.grab().save(str(out/'failed.png'))
    finally:
        sys.excepthook = old_hook
        (out/'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
        print(json.dumps(report, ensure_ascii=False), flush=True)
        QTimer.singleShot(50, app.quit)
