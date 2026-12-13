"""Native V3 regionalization/plate panel; compute off the GUI thread."""
from satellite_studio_v4.core.form_scroll import FormScrollArea
from pathlib import Path
import threading

import numpy as np
from PySide6.QtCore import Qt, Signal, QThread, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QFormLayout, QLabel,
    QLineEdit, QPushButton, QComboBox, QListWidget, QAbstractItemView, QCheckBox,
    QFileDialog, QSplitter, QPlainTextEdit, QProgressBar, QDoubleSpinBox, QSpinBox)
from matplotlib.figure import Figure
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg, NavigationToolbar2QT
from matplotlib.patches import Polygon

from .plates import (PlateGrid, PlateInputError, skater_regions, merge_regions,
    year_end_feature_indices, plan_plates, load_grid, export_plan)


class _Worker(QThread):
    succeeded = Signal(object)
    failed = Signal(str)
    update = Signal(int, int, str)

    def __init__(self, work, parent=None):
        super().__init__(parent); self.work = work; self.cancel_event = threading.Event()

    def run(self):
        try:
            self.succeeded.emit(self.work(self.cancel_event, lambda *args: self.update.emit(*args)))
        except Exception as exc:
            self.failed.emit(str(exc))


class PlatesPanel(QWidget):
    """Feed current E/U/LOS data via set_grid; never changes the source grid.

    result_ready emits the grouping and optional coverage report, including full
    parameter provenance. Any file export is an explicit user action.
    """
    result_ready = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.grid = None; self.initial_labels = None; self.grouping = None; self.plan = None
        self.worker = None; self.fixed = set(); self.artists = []; self._press = None
        layout = QVBoxLayout(self); layout.setContentsMargins(8, 8, 8, 8)
        top = QHBoxLayout(); top.addWidget(QLabel("SKATER / settlement plate planning"), 1)
        self.open_button = QPushButton("Open current grid (.npz)"); self.open_button.clicked.connect(self.open_grid); top.addWidget(self.open_button)
        self.reference_button = QPushButton("Historical reference"); self.reference_button.clicked.connect(self.open_reference); top.addWidget(self.reference_button)
        layout.addLayout(top)
        self.input_status = QLabel("Send a dated displacement grid or open a grid package. This panel preserves LOS displacement without converting it to vertical motion.")
        self.input_status.setWordWrap(True); layout.addWidget(self.input_status)
        splitter = QSplitter(); layout.addWidget(splitter, 1)
        scroll = FormScrollArea(); scroll.setWidgetResizable(True); scroll.setMinimumWidth(260); scroll.setMaximumWidth(380)
        controls = QWidget(); form = QFormLayout(controls); form.setContentsMargins(8, 8, 8, 8); form.setSpacing(8)
        self.start_year = QSpinBox(); self.start_year.setRange(1, 9998); self.start_year.setValue(2019)
        self.end_year = QSpinBox(); self.end_year.setRange(1, 9998); self.end_year.setValue(2025)
        period = QHBoxLayout(); period.addWidget(self.start_year); period.addWidget(QLabel("–")); period.addWidget(self.end_year)
        form.addRow("Calendar-year period", period)
        self.custom_features = QCheckBox("Choose custom initial observations"); form.addRow(self.custom_features)
        self.features = QListWidget(); self.features.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection); self.features.setMaximumHeight(150)
        form.addRow("Observed dates/features", self.features)
        self.start_year.valueChanged.connect(self._select_yearends); self.end_year.valueChanged.connect(self._select_yearends)
        self.custom_features.toggled.connect(self._feature_mode)
        hint = QLabel("Initial groups use the last actual observation of each calendar year. Custom selection changes MST features only. SSE and merging use the last year from the full dated source series.")
        hint.setWordWrap(True); form.addRow(hint)
        self.k = QLineEdit("3"); self.k.setPlaceholderText("Groups per sector"); form.addRow("Initial group count", self.k)
        self.reuse = QCheckBox("Use supplied initial labels"); self.reuse.setEnabled(False); form.addRow(self.reuse)
        self.merge = QCheckBox("Apply adjacent annual LOS post-merge"); self.merge.setChecked(True); form.addRow(self.merge)
        self.threshold = QLineEdit("0.025"); self.threshold.setPlaceholderText("Mean annual difference, m/year")
        self.merge.toggled.connect(self.threshold.setEnabled); form.addRow("Merge difference (m/year)", self.threshold)
        method = QLabel("Rook adjacency · Euclidean MST · greedy SSE cuts. SSE cuts and post-merge use the last calendar-year LOS change; MST distances use the selected cumulative observations. January 1 boundaries use bracketed linear interpolation; no extrapolation or LOS-to-vertical conversion. Merge only below the threshold.")
        method.setWordWrap(True); form.addRow(method)
        self.group_button = QPushButton("1  Calculate groups"); self.group_button.clicked.connect(self.run_grouping); form.addRow(self.group_button)
        self.radius = QLineEdit("120"); self.radius.setPlaceholderText("Radius in metres"); form.addRow("Representative radius", self.radius)
        self.distance_crs = QLineEdit(); self.distance_crs.setPlaceholderText("Native if metric; else EPSG:…"); form.addRow("Metric analysis CRS", self.distance_crs)
        self.mode = QComboBox(); self.mode.addItem("All four cell corners", "cell"); self.mode.addItem("Cell centre only", "center"); form.addRow("Coverage", self.mode)
        self.time_limit = QDoubleSpinBox(); self.time_limit.setRange(.1, 3600); self.time_limit.setValue(5); self.time_limit.setSuffix(" s / group"); form.addRow("Solver time limit", self.time_limit)
        self.edit_mode = QComboBox(); self.edit_mode.addItems(["Inspect / navigate", "Add fixed plate", "Remove fixed plate"]); form.addRow("Map click", self.edit_mode)
        self.clear_fixed = QPushButton("Clear fixed plates"); self.clear_fixed.clicked.connect(self.clear_stations); form.addRow(self.clear_fixed)
        self.plan_button = QPushButton("2  Calculate coverage"); self.plan_button.clicked.connect(self.run_plan); form.addRow(self.plan_button)
        note = QLabel("Same-group valid cell centres only. An analysis CRS projects coordinates, preserving original values/indices. Four-corner coverage tests the projected corner polygon; curved geographic-cell edges are not certified. Radius is a chosen geometric assumption.")
        note.setWordWrap(True); form.addRow(note)
        scroll.setWidget(controls); splitter.addWidget(scroll)
        viewer = QWidget(); vl = QVBoxLayout(viewer); vl.setContentsMargins(0, 0, 0, 0)
        self.figure = Figure(facecolor="#122136"); self.canvas = FigureCanvasQTAgg(self.figure)
        self.toolbar = NavigationToolbar2QT(self.canvas, self); vl.addWidget(self.toolbar); vl.addWidget(self.canvas, 1)
        self.figure.add_subplot(111).set_facecolor("#122136"); splitter.addWidget(viewer); splitter.setStretchFactor(1, 1)
        self.canvas.mpl_connect("button_press_event", self._map_press); self.canvas.mpl_connect("button_release_event", self._map_release)
        self.report = QPlainTextEdit(); self.report.setReadOnly(True); self.report.setMaximumHeight(125); layout.addWidget(self.report)
        bottom = QHBoxLayout(); self.progress = QProgressBar(); self.progress.setRange(0, 1); self.progress.setValue(0); bottom.addWidget(self.progress, 1)
        self.stop = QPushButton("Stop"); self.stop.clicked.connect(self.cancel); self.stop.setEnabled(False); bottom.addWidget(self.stop)
        self.save = QPushButton("Save report / coordinates"); self.save.clicked.connect(self.save_result); self.save.setEnabled(False); bottom.addWidget(self.save); layout.addLayout(bottom)
        self._busy(False)

    def set_grid(self, values, valid_mask, transform, crs, dates, unit="m", sector_ids=None, initial_labels=None, source=None):
        if self.worker is not None:
            raise PlateInputError("Wait for the current plate task to finish before replacing its grid.")
        candidate = PlateGrid(values, valid_mask, tuple(transform)[:6], crs, tuple(dates), unit, sector_ids, source or {})
        if initial_labels is not None:
            from .plates import _validate_labels
            initial_labels = _validate_labels(candidate, initial_labels)
        self.grid = candidate; self.initial_labels = initial_labels
        self.grouping = None; self.plan = None; self.fixed.clear(); self.features.clear(); self.features.addItems(list(candidate.dates))
        if self.custom_features.isChecked():
            self.features.selectAll()
        else:
            self._select_yearends()
        self.reuse.setEnabled(initial_labels is not None); self.reuse.setChecked(initial_labels is not None)
        self.input_status.setText(f"{candidate.source.get('component', 'Displacement')} · {len(candidate.dates)} observations · {candidate.shape[1]} × {candidate.shape[0]} cells · {candidate.crs} · source-mask cells {candidate.valid_mask.sum():,}. "
                                  + ("Supplied sectors retained." if sector_ids is not None else "Source-mask area is one sector; no old image boundaries are inferred."))
        self.report.setPlainText("Report defaults: last actual year-end LOS features, k=3, adjacent mean annual difference <0.025 m/year, and R=120 m with all four corners covered. Set the calendar years before calculation.")
        self._busy(False); self.draw()

    def open_grid(self):
        path, _ = QFileDialog.getOpenFileName(self, "Open current grid package", "", "Plate grid (*.npz)")
        if not path:
            return
        try:
            grid, labels = load_grid(path)
            self.set_grid(grid.values, grid.valid_mask, grid.transform, grid.crs, grid.dates, grid.unit, grid.sector_ids, labels, grid.source)
        except Exception as exc:
            self.report.setPlainText(str(exc))

    def open_reference(self):
        path = Path(__file__).resolve().parents[2]/"references/SatelliteStudio_SKATER_Plates_VariableRadius.html"
        if path.exists():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))
            self.report.setPlainText("Opened the historical 2019–2025 LOS demonstration: 24 image-derived sectors / 3,706 cells. It is separate from your current data and is not a new SKATER run.")
        else:
            self.report.setPlainText("Historical HTML was not included at this path.")

    def _indices(self):
        if not self.custom_features.isChecked():
            return year_end_feature_indices(self.grid, self.start_year.value(), self.end_year.value())
        indices = sorted(self.features.row(item) for item in self.features.selectedItems())
        if not indices:
            raise PlateInputError("Select at least one observed date/feature.")
        return indices

    def _feature_mode(self, custom):
        self.features.setEnabled(custom and self.worker is None)
        if not custom:
            self._select_yearends()

    def _select_yearends(self, *_):
        if self.grid is None or self.custom_features.isChecked():
            return
        self.features.clearSelection()
        try:
            selected = year_end_feature_indices(self.grid, self.start_year.value(), self.end_year.value())
        except PlateInputError:
            return  # Calculation reports the precise date/period problem.
        for index in selected:
            self.features.item(int(index)).setSelected(True)

    def run_grouping(self):
        try:
            if self.grid is None or self.worker is not None:
                return
            selected = self._indices(); initial = self.initial_labels if self.reuse.isChecked() else None
            k = None if initial is not None else int(self.k.text())
            threshold = float(self.threshold.text()) if self.merge.isChecked() else None
            start_year, end_year = self.start_year.value(), self.end_year.value()
            grid = self.grid
            def work(cancel, progress):
                if initial is None:
                    grouping = skater_regions(grid, k, selected, start_year=start_year, end_year=end_year, cancel=cancel, progress=progress)
                else:
                    from .plates import _validate_labels
                    grouping = {"labels": _validate_labels(grid, initial, grid.support(selected)), "metadata": {
                        "algorithm": "supplied initial labels preserved", "feature_dates": [grid.dates[i] for i in selected],
                        "source_fingerprint": grid.fingerprint()}}
                if threshold is not None:
                    merged = merge_regions(grid, grouping["labels"], threshold_m=threshold, feature_indices=selected,
                                           start_year=start_year, end_year=end_year, cancel=cancel)
                    grouping = {"labels": merged["labels"], "initial": grouping, "post_merge": merged}
                return ("groups", grouping)
            self._start(work)
        except Exception as exc:
            self.report.setPlainText(f"Review grouping settings: {exc}")

    def run_plan(self):
        try:
            if self.grouping is None or self.worker is not None:
                return
            radius = float(self.radius.text()); mode = self.mode.currentData(); limit = self.time_limit.value()
            from dataclasses import replace
            grid = replace(self.grid, distance_crs=self.distance_crs.text().strip() or None)
            labels = self.grouping["labels"].copy(); fixed = tuple(sorted(self.fixed))
            self._start(lambda cancel, progress: ("plan", plan_plates(grid, labels, radius_m=radius,
                         coverage_mode=mode, fixed_ids=fixed, time_limit_s=limit, cancel=cancel, progress=progress)))
        except Exception as exc:
            self.report.setPlainText(f"Review coverage settings: {exc}")

    def _start(self, work):
        self.worker = _Worker(work, self); self.worker.succeeded.connect(self._done); self.worker.failed.connect(self._error)
        self.worker.update.connect(self._progress); self.worker.finished.connect(self._finished)
        self._busy(True); self.progress.setRange(0, 0); self.report.setPlainText("Computing on the supplied data…"); self.worker.start()

    def _progress(self, value, total, text):
        self.progress.setRange(0, total); self.progress.setValue(value); self.progress.setFormat(text+" · %p%")

    def _done(self, payload):
        kind, value = payload
        if kind == "groups":
            self.grouping = value; self.plan = None; self.fixed.clear()
            labels = value["labels"]
            text = f"Groups: {len(np.unique(labels[labels > 0]))} · included cells {(labels > 0).sum():,} · excluded cells {(labels == 0).sum():,}\n"
            meta = value.get("initial", value).get("metadata", {})
            text += meta.get("algorithm", "")
            if "incomplete_feature_cells" in meta:
                text += f"\nMissing selected observations: {meta['incomplete_feature_cells']:,}; original values/mask unchanged."
            if value.get("post_merge", {}).get("review_required"):
                text += "\nReview: similar means remain in nonadjacent groups; they were not joined."
            self.report.setPlainText(text)
        else:
            self.plan = value
            proven = sum(g["minimum_proven"] for g in value["groups"])
            self.report.setPlainText(f"Plates {len(value['stations'])} · covered cells {value['covered'].sum():,} · finite-candidate minimum proved for {proven}/{len(value['groups'])} groups.\n"
                + "\n".join(f"Sector {g['sector']} / group {g['group']}: {g['plate_count']} plates, bounds {g['lower_bound']}–{g['upper_bound']}, {g['status']}" for g in value["groups"]))
        self.draw(); self.result_ready.emit({"grouping": self.grouping, "plan": self.plan})

    def _error(self, message):
        self.report.setPlainText(message)

    def _finished(self):
        worker = self.worker; self.worker = None
        if worker is not None:
            worker.deleteLater()
        self._busy(False); self.progress.setRange(0, 1); self.progress.setValue(1); self.progress.setFormat("Finished")

    def _busy(self, busy):
        for control in (self.open_button, self.features, self.start_year, self.end_year, self.custom_features, self.k, self.reuse, self.merge, self.threshold,
                        self.radius, self.distance_crs, self.mode, self.time_limit, self.edit_mode, self.clear_fixed):
            control.setEnabled(not busy)
        self.reuse.setEnabled(not busy and self.initial_labels is not None)
        self.threshold.setEnabled(not busy and self.merge.isChecked())
        self.features.setEnabled(not busy and self.custom_features.isChecked())
        self.group_button.setEnabled(not busy and self.grid is not None)
        self.plan_button.setEnabled(not busy and self.grouping is not None)
        self.save.setEnabled(not busy and self.grouping is not None); self.stop.setEnabled(busy)

    def cancel(self):
        if self.worker:
            self.worker.cancel_event.set(); self.report.setPlainText("Stopping after the current solver call (bounded by your per-group time limit)…")

    def clear_stations(self):
        self.fixed.clear(); self.plan = None; self.draw()

    def _map_press(self, event):
        self._press = (event.x, event.y) if event.button == 1 else None

    def _map_release(self, event):
        press = self._press; self._press = None
        if press is None or self.grid is None or self.grouping is None or self.worker is not None or event.inaxes is None or self.toolbar.mode:
            return
        if np.hypot(event.x-press[0], event.y-press[1]) > 5:
            return
        from affine import Affine
        col, row = ~Affine(*self.grid.transform)*(event.xdata, event.ydata)
        row, col = int(np.floor(row)), int(np.floor(col))
        if not (0 <= row < self.grid.shape[0] and 0 <= col < self.grid.shape[1]) or self.grouping["labels"][row, col] <= 0:
            return
        index = row*self.grid.shape[1]+col; mode = self.edit_mode.currentIndex()
        if mode == 1:
            self.fixed.add(index); self.plan = None
        elif mode == 2:
            self.fixed.discard(index); self.plan = None
        self.report.setPlainText(f"Grid #{index} · group {self.grouping['labels'][row, col]} · fixed plates {len(self.fixed)}. Recalculate coverage after editing sites.")
        self.draw()

    def draw(self):
        self.figure.clear(); ax = self.figure.add_subplot(111); ax.set_facecolor("#122136")
        ax.tick_params(colors="#becbd9"); ax.xaxis.label.set_color("#becbd9"); ax.yaxis.label.set_color("#becbd9")
        if self.grid is None:
            self.canvas.draw_idle(); return
        a, b, c, d, e, f = self.grid.transform
        h, w = self.grid.shape; rows, cols = np.meshgrid(np.arange(h+1), np.arange(w+1), indexing="ij")
        x = a*cols+b*rows+c; y = d*cols+e*rows+f
        values = self.grouping["labels"] if self.grouping is not None else self.grid.valid_mask.astype(int)
        values = np.ma.masked_where(values <= 0, values)
        ax.pcolormesh(x, y, values, cmap="tab20", shading="flat", rasterized=True)
        stations = self.plan["stations"] if self.plan else [{"grid_index": index} for index in sorted(self.fixed)]
        radius = self.plan["metadata"]["radius_m"] if self.plan else None
        for station in stations:
            sx, sy = self.grid.centres([station["grid_index"]], projected=False)[0]
            ax.plot(sx, sy, "o", ms=5, color="#ffffff", markeredgecolor="#111111")
            if radius:
                from pyproj import Transformer
                angle = np.linspace(0, 2*np.pi, 65)
                mx, my = station['easting_m'], station['northing_m']
                tx = Transformer.from_crs(self.plan['metadata']['crs'], self.grid.crs, always_xy=True)
                cx, cy = tx.transform(mx+radius*np.cos(angle), my+radius*np.sin(angle))
                ax.plot(cx, cy, color="#ffffff", linewidth=.65, alpha=.65)
        from pyproj import CRS
        geographic = CRS.from_user_input(self.grid.crs).is_geographic
        ax.set_aspect("equal"); ax.set_xlabel("Longitude (degrees)" if geographic else "Source X"); ax.set_ylabel("Latitude (degrees)" if geographic else "Source Y")
        ax.set_title("Current-data groups / candidate plate locations", color="#e3edf7")
        self.figure.tight_layout(); self.canvas.draw_idle()

    def save_result(self):
        path, _ = QFileDialog.getSaveFileName(self, "Save plate analysis", "plate-analysis.json", "JSON report (*.json)")
        if not path:
            return
        try:
            export_plan(path, {"grouping": self.grouping, "plan": self.plan, "fixed_grid_indices": sorted(self.fixed),
                               "source": self.grid.source, "source_fingerprint": self.grid.fingerprint(),
                               "crs": self.grid.crs, "transform": self.grid.transform})
            if self.plan:
                import csv
                csv_path = Path(path).with_suffix(".stations.csv")
                with csv_path.open("w", newline="", encoding="utf-8-sig") as stream:
                    writer = csv.DictWriter(stream, fieldnames=["sector", "group", "grid_index", "easting_m", "northing_m", "source", "crs", "radius_m", "coverage_mode"])
                    writer.writeheader()
                    for station in self.plan["stations"]:
                        writer.writerow(dict(station, crs=self.plan["metadata"]["crs"], radius_m=self.plan["metadata"]["radius_m"], coverage_mode=self.plan["metadata"]["coverage_mode"]))
            self.report.appendPlainText(f"Saved {path}")
        except Exception as exc:
            self.report.setPlainText(str(exc))
