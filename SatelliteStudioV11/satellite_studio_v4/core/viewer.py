from __future__ import annotations
from satellite_studio_v4.app.agent_files import open_data_file, save_data_file
import csv
from types import SimpleNamespace
from datetime import datetime
from pathlib import Path
import numpy as np
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QPushButton, QLabel,
    QComboBox, QSlider, QLineEdit, QTabWidget, QFileDialog, QMessageBox, QPlainTextEdit, QDialog, QFormLayout, QSizePolicy)
from matplotlib.figure import Figure
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg, NavigationToolbar2QT
from . import raster
from .jobs import background
from .result_files import discover_results, RASTER_SUFFIXES, final_timeseries, missing_timeseries_message, is_primary
from .result_labels import result_label


class Viewer(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.info = None
        self.data = None
        self.series = None
        self.generation = 0
        self.point_generation = 0
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(4)
        top = QHBoxLayout()
        open_btn = QPushButton('Open File')
        open_btn.clicked.connect(self.choose_file)
        top.addWidget(open_btn)
        series_btn = QPushButton('Open Time Series')
        series_btn.clicked.connect(self.open_timeseries)
        top.addWidget(series_btn)
        self.filename = QLabel('Open a GeoTIFF or HDF5 result file')
        top.addWidget(self.filename, 1)
        large = QPushButton('Expand View')
        large.clicked.connect(self.expand_view)
        top.addWidget(large)
        layout.addLayout(top)
        file_row = QHBoxLayout()
        file_row.addWidget(QLabel('Result File'))
        self.result_file = QComboBox()
        self.result_file.setPlaceholderText('Open a result file or select an existing results folder')
        self.result_file.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.result_file.setMinimumContentsLength(30)
        self.result_file.currentIndexChanged.connect(self.result_file_changed)
        file_row.addWidget(self.result_file, 1)
        self.file_controls=QWidget();self.file_controls.setLayout(file_row);layout.addWidget(self.file_controls)
        controls = QHBoxLayout()
        self.dataset = QComboBox()
        self.dataset.currentTextChanged.connect(self.dataset_changed)
        self.cmap = QComboBox()
        self.cmap.addItems(['RdBu_r', 'viridis', 'turbo', 'terrain', 'gray', 'coolwarm'])
        self.cmap.currentTextChanged.connect(self.draw)
        self.vmin, self.vmax = QLineEdit(), QLineEdit()
        for edit in (self.vmin, self.vmax):
            edit.setMaximumWidth(100)
            edit.setPlaceholderText('Auto')
            edit.editingFinished.connect(self.draw)
        controls.addWidget(QLabel('Dataset'))
        controls.addWidget(self.dataset, 1)
        controls.addWidget(self.cmap)
        controls.addWidget(QLabel('Min'))
        controls.addWidget(self.vmin)
        controls.addWidget(QLabel('Max'))
        controls.addWidget(self.vmax)
        self.color_controls=QWidget();self.color_controls.setLayout(controls);layout.addWidget(self.color_controls)
        self.source_rows=(file_row,controls)
        self.tabs = QTabWidget()
        self.map_figure, self.ts_figure = Figure(), Figure()
        self.map_canvas = self.add_plot('2D Map', self.map_figure)
        self.ts_canvas = self.add_plot('Pixel Time Series', self.ts_figure)
        from .terrain_view import TerrainView
        self.terrain = TerrainView(self)
        self.tabs.addTab(self.terrain, '3D Terrain · GPU')
        self.terrain.pixelSelected.connect(self.terrain_pixel)
        self.terrain.timeSeriesRequested.connect(self.open_terrain_timeseries)
        self.terrain_source_form=QFormLayout();self.terrain.source_options.addLayout(self.terrain_source_form)
        self.terrain_source_form.setVerticalSpacing(2)
        self.terrain_source_form.setHorizontalSpacing(5)
        self.terrain_source_form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        self.terrain_source_form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.DontWrapRows)
        self.controls_in_sidebar=False
        self.metadata = QPlainTextEdit()
        self.metadata.setReadOnly(True)
        self.tabs.addTab(self.metadata, 'Metadata')
        self.tabs.currentChanged.connect(self.tab_changed)
        self.map_gesture = None
        self.map_canvas.mpl_connect('button_press_event', self.map_press)
        self.map_canvas.mpl_connect('motion_notify_event', self.map_move)
        self.map_canvas.mpl_connect('button_release_event', self.map_release)
        self.map_canvas.mpl_connect('figure_leave_event', self.map_leave)
        self.map_canvas.mpl_connect('resize_event', self.layout_map)
        for canvas in (self.map_canvas, self.ts_canvas):
            canvas.mpl_connect('scroll_event', self.scroll_zoom)
        layout.addWidget(self.tabs, 1)
        row = QHBoxLayout()
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setEnabled(False)
        self.slider.valueChanged.connect(self.load_preview)
        self.date = QLabel('')
        row.addWidget(QLabel('Date / Slice'))
        row.addWidget(self.slider, 1)
        row.addWidget(self.date)
        self.play = QPushButton('Play dates')
        self.play.setCheckable(True)
        self.play.toggled.connect(self.play_dates)
        self.animation = QTimer(self)
        self.animation.setInterval(500)
        self.animation.timeout.connect(self.next_date)
        row.addWidget(self.play)
        layout.addLayout(row)
        self.status = QLabel('Click to inspect a pixel · Toolbar: zoom / pan / reset')
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.gesture_hint=QLabel('Wheel: zoom · 2D: drag to pan, click for time series · 3D: controls on the right')
        layout.addWidget(self.gesture_hint)
        exports = QHBoxLayout()
        for label, fn in [('Save PNG', self.save_png), ('Save Time Series CSV', self.save_csv), ('Save GeoTIFF', self.save_tiff)]:
            button = QPushButton(label)
            button.clicked.connect(fn)
            exports.addWidget(button)
        exports.addStretch()
        layout.addLayout(exports)

    def add_plot(self, title, figure):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        canvas = FigureCanvasQTAgg(figure)
        layout.addWidget(NavigationToolbar2QT(canvas, self))
        layout.addWidget(canvas, 1)
        self.tabs.addTab(page, title)
        return canvas

    def expand_view(self):
        if getattr(self, 'large_dialog', None):
            self.large_dialog.raise_()
            return
        dialog = QDialog(self)
        self.large_dialog = dialog
        dialog.setWindowTitle('Satellite Studio · Expanded View')
        box = QVBoxLayout(dialog)
        box.setContentsMargins(2, 2, 2, 2)
        close = QPushButton('Return to Workspace (Esc)')
        close.clicked.connect(dialog.reject)
        box.addWidget(close)
        position = self.layout().indexOf(self.tabs)
        box.addWidget(self.tabs, 1)
        def restore(*_):
            self.layout().insertWidget(position, self.tabs, 1)
            self.large_dialog = None
            dialog.deleteLater()
        dialog.finished.connect(restore)
        dialog.showMaximized()

    def error(self, message):
        self.status.setText(message)
        QMessageBox.warning(self, 'Check Results', message)

    def choose_file(self):
        path, _ = open_data_file(self, 'Open Result File', '', 'Raster (*.h5 *.he5 *.hdf5 *.tif *.tiff);;All Files (*)')
        if path:
            self.open_file(path)

    def open_timeseries(self):
        if self.info:
            folder = Path(self.info.path).parent
            candidate = final_timeseries(folder)
            if candidate is not None:
                self.open_file(str(candidate))
                self.tabs.setCurrentIndex(0)
                return
            message = missing_timeseries_message(folder)
            if message:
                self.status.setText(message)
                self.choose_file()
                return
        self.status.setText('No time-series file was found in this folder. Select a timeseries*.h5 file.')
        self.choose_file()

    def open_terrain_timeseries(self):
        self.open_timeseries()
        self.tabs.setCurrentIndex(2)

    def scroll_zoom(self, event):
        ax = event.inaxes
        if ax is None or ax not in (getattr(self, 'ax', None), getattr(self, 'surface_ax', None),
                                    self.ts_figure.axes[0] if self.ts_figure.axes else None):
            return
        factor = 1.2 ** (-event.step)
        for getter, setter, center in ((ax.get_xlim, ax.set_xlim, event.xdata),
                                       (ax.get_ylim, ax.set_ylim, event.ydata)):
            a, b = getter()
            c = (a+b)/2 if hasattr(ax, 'get_zlim') or center is None else center
            setter(c+(a-c)*factor, c+(b-c)*factor)
        if hasattr(ax, 'get_zlim'):
            a, b = ax.get_zlim()
            c = (a+b)/2
            ax.set_zlim(c+(a-c)*factor, c+(b-c)*factor)
        event.canvas.draw_idle()

    def set_result_files(self, paths, root, selected=None):
        selected = selected or (self.info.path if self.info else None)
        selected = str(Path(selected).resolve()) if selected else None
        self.result_file.blockSignals(True)
        self.result_file.clear()
        root = Path(root).resolve()
        unique = sorted({Path(p).resolve() for p in paths if Path(p).suffix.lower() in RASTER_SUFFIXES},
                        key=lambda p: (not is_primary(p), str(p)))
        self.result_root, self.result_paths = root, unique
        for file in unique:
            relative = file.relative_to(root) if file.is_relative_to(root) else file
            self.result_file.addItem(f'{result_label(file)}  —  {relative}', str(file))
            self.result_file.setItemData(self.result_file.count()-1, str(file), Qt.ItemDataRole.ToolTipRole)
        self.result_file.setCurrentIndex(self.result_file.findData(selected) if selected else -1)
        self.result_file.blockSignals(False)

    def result_file_changed(self, index):
        path = self.result_file.itemData(index)
        if path:
            self.open_file(path)

    def open_file(self, path, view_mode='', spatial_threshold=0.0):
        context = (self.result_root, list(self.result_paths)) if Path(path).resolve() in getattr(self, 'result_paths', []) else None
        self.generation += 1
        token = self.generation
        self.info = self.data = self.series = None
        self.point_generation += 1
        self.dataset.blockSignals(True)
        self.dataset.clear()
        self.dataset.blockSignals(False)
        self.slider.setEnabled(False)
        self.filename.setText(Path(path).name)
        self.play.setChecked(False)
        self.terrain.clear()
        for figure, canvas in ((self.map_figure, self.map_canvas), (self.ts_figure, self.ts_canvas)):
            figure.clear()
            canvas.draw_idle()
        self.status.setText('Reading file structure...')
        def read():
            info = raster.inspect(path)
            if view_mode:
                from .view_masks import attach
                info = attach(info, view_mode, spatial_threshold)
            root, paths = context or discover_results(path)
            return info, root, paths
        def done(result):
            if token != self.generation:
                return
            info, root, paths = result
            self.set_result_files(paths, root, info.path)
            self.opened(info, token)
        def failed(message):
            if token == self.generation:
                self.error(message)
        background(read, done, failed)

    def opened(self, info, token):
        if token != self.generation:
            return
        self.info = info
        self.filename.setText(Path(info.path).name+' · '+info.mask_label)
        self.filename.setToolTip(info.path)
        self.dataset.blockSignals(True)
        self.dataset.clear()
        self.dataset.addItems(info.datasets)
        self.dataset.blockSignals(False)
        self.metadata.setPlainText(f'File: {info.path}\nCRS: {info.crs or "Unknown / radar coordinates"}\n'
                                   f'Grid: {info.transform}\n\nDatasets:\n' +
                                   '\n'.join(f'{k}: {v}' for k, v in info.shapes.items()) + '\n\nAttributes:\n' +
                                   '\n'.join(f'{k} = {v}' for k, v in info.attrs.items()))
        self.dataset_changed()

    def dataset_changed(self, *_):
        if not self.info or not self.dataset.currentText():
            return
        if self.info.dataset_units:
            self.info.attrs['UNIT']=self.info.dataset_units.get(self.dataset.currentText(),'unknown')
        shape = self.info.shapes[self.dataset.currentText()]
        self.slider.blockSignals(True)
        self.slider.setRange(0, shape[0]-1 if len(shape) == 3 else 0)
        self.slider.setValue(0)
        self.slider.setEnabled(len(shape) == 3)
        self.slider.blockSignals(False)
        self.series = None
        self.point_generation += 1
        self.ts_figure.clear()
        message = ('Click a pixel on the 2D map.\nTurn off toolbar pan/zoom mode first.'
                   if len(shape) == 3 else
                   'This dataset has no time axis.\nClick the map to link a matching time-series file, or use Open Time Series.')
        self.ts_figure.text(.5, .5, message, ha='center', va='center')
        self.ts_canvas.draw_idle()
        self.vmin.clear()
        self.vmax.clear()
        self.load_preview()

    def load_preview(self, *_):
        if not self.info:
            return
        self.generation += 1
        token = self.generation
        info, ds, index = self.info, self.dataset.currentText(), self.slider.value()
        self.date.setText(info.dates[index] if len(info.dates) == self.slider.maximum()+1 else str(index))
        self.status.setText('Loading preview...')
        background(lambda: raster.preview(info, ds, index), lambda data: self.loaded(data, token), self.error)

    def loaded(self, data, token):
        if token != self.generation:
            return
        self.data = data
        self.draw()

    def draw(self, *_):
        if self.data is None or self.info is None:
            return
        # The native 2D map owns its rendering; do not redraw a hidden Matplotlib
        # figure for every file/date change in that view.
        if getattr(self,'v2_map',None) is not None and self.tabs.currentIndex()==4:return
        try:
            finite = self.data[np.isfinite(self.data)]
            lo = float(self.vmin.text()) if self.vmin.text() else float(np.percentile(finite, 2)) if finite.size else 0
            hi = float(self.vmax.text()) if self.vmax.text() else float(np.percentile(finite, 98)) if finite.size else 1
            if lo > hi:
                raise ValueError('The minimum must not exceed the maximum.')
            if lo == hi:
                hi = lo + 1e-9
        except ValueError as exc:
            self.status.setText(f'Check color range: {exc}')
            return
        if self.tabs.currentIndex()==2:
            self.draw_surface()
            self.status.setText('3D terrain · Smooth dates uses display-only interpolation between acquisitions.')
            return
        self.map_figure.clear()
        self.ax = self.map_figure.add_subplot(111)
        h, w = self.info.shapes[self.dataset.currentText()][-2:]
        im = self.ax.imshow(self.data, origin='upper', extent=(-0.5, w-0.5, h-0.5, -0.5),
                            cmap=self.cmap.currentText(), vmin=lo, vmax=hi, interpolation='nearest')
        self.ax.set_xlabel('Pixel column')
        self.ax.set_ylabel('Pixel row')
        self.ax.set_title(f'{self.dataset.currentText()}  |  {self.date.text()}')
        self.colorbar = self.map_figure.colorbar(im, ax=self.ax, label=str(self.info.attrs.get('UNIT', 'unknown unit')))
        self.layout_map()
        self.map_canvas.draw_idle()
        self.status.setText(f'{w:,} × {h:,} source  ·  {self.data.shape[1]} × {self.data.shape[0]} preview  ·  '
                            f'CRS: {self.info.crs or "Unknown / radar coordinates"}  ·  2D/CSV/GeoTIFF retain source values; 3D vertical estimates are labeled separately')
        if self.tabs.currentIndex() == 2:
            self.draw_surface()

    def layout_map(self, *_):
        if self.info is None or not hasattr(self, 'colorbar'):
            return
        width, height = self.map_canvas.get_width_height()
        h, w = self.info.shapes[self.dataset.currentText()][-2:]
        plot_h = max(40, height-100)
        plot_w = min(plot_h*w/h, max(40, width-170))
        plot_h = plot_w*h/w
        x, y = (width-plot_w-70)/2, (height-plot_h)/2
        self.ax.set_position([x/width, y/height, plot_w/width, plot_h/height])
        self.colorbar.ax.set_position([(x+plot_w+25)/width, y/height, 15/width, plot_h/height])

    def map_press(self, event):
        self.map_gesture = None
        if (self.info is None or self.data is None or event.button != 1
                or event.inaxes != getattr(self, 'ax', None)
                or self.map_canvas.toolbar.mode):
            return
        self.map_gesture = dict(x=event.x, y=event.y, xdata=event.xdata, ydata=event.ydata,
                                xlim=self.ax.get_xlim(), ylim=self.ax.get_ylim(),
                                inverse=self.ax.transData.inverted().frozen(),
                                generation=self.generation, dragged=False)

    def map_move(self, event):
        gesture = self.map_gesture
        if gesture is None or event.x is None or event.y is None:
            return
        if gesture['generation'] != self.generation:
            self.map_gesture = None
            return
        if np.hypot(event.x-gesture['x'], event.y-gesture['y']) >= 5:
            gesture['dragged'] = True
        if not gesture['dragged']:
            return
        start = gesture['inverse'].transform((gesture['x'], gesture['y']))
        current = gesture['inverse'].transform((event.x, event.y))
        dx, dy = current-start
        self.ax.set_xlim(np.asarray(gesture['xlim'])-dx)
        self.ax.set_ylim(np.asarray(gesture['ylim'])-dy)
        self.map_canvas.draw_idle()

    def map_leave(self, event):
        # Release outside the canvas must never leave a latched drag or select a pixel.
        self.map_gesture = None

    def map_release(self, event):
        gesture = self.map_gesture
        self.map_move(event)
        self.map_gesture = None
        if (gesture is None or gesture['dragged'] or gesture['generation'] != self.generation
                or event.button != 1 or event.inaxes != getattr(self, 'ax', None)):
            return
        row, col = int(np.floor(gesture['ydata']+.5)), int(np.floor(gesture['xdata']+.5))
        h, w = self.info.shapes[self.dataset.currentText()][-2:]
        if not (0 <= row < h and 0 <= col < w):
            return
        if self.confirm_timeseries(row, col):
            self.clicked(SimpleNamespace(inaxes=self.ax, button=1,
                                         xdata=gesture['xdata'], ydata=gesture['ydata']))

    def confirm_timeseries(self, row, col):
        dialog = QMessageBox(self.large_dialog if getattr(self, 'large_dialog', None) else self)
        dialog.setWindowTitle('Pixel Time Series')
        dialog.setText(f'Show the time series at this location?\nRow {row}, column {col}')
        yes = dialog.addButton('Yes', QMessageBox.ButtonRole.YesRole)
        no = dialog.addButton('No', QMessageBox.ButtonRole.NoRole)
        dialog.setDefaultButton(no)
        dialog.exec()
        return dialog.clickedButton() == yes

    def clicked(self, event):
        if self.info is None or self.data is None or event.inaxes != getattr(self, 'ax', None) or event.button != 1:
            return
        if self.map_canvas.toolbar and self.map_canvas.toolbar.mode:
            return
        row, col = int(np.floor(event.ydata+0.5)), int(np.floor(event.xdata+0.5))
        self.select_native_pixel(row, col)

    def select_native_pixel(self, row, col):
        info, ds, index = self.info, self.dataset.currentText(), self.slider.value()
        token = self.generation
        self.point_generation += 1
        point_token = self.point_generation
        def done(result):
            if token != self.generation or point_token != self.point_generation:
                return
            value, series, series_info, series_ds = result
            coords = info.transform * (col+0.5, row+0.5) if info.transform else None
            self.status.setText(f'row={row}, col={col}  ·  Value={value:.8g} {info.attrs.get("UNIT", "")}  ·  '
                                f'Coordinates={coords if coords else "radar pixel"}  ·  {info.crs or "Unknown CRS"}')
            self.series = series
            self.series_info, self.series_ds = series_info, series_ds
            self.selected = (row, col)
            if series is None:
                self.status.setText(self.status.text() + ' · No matching time series: use Open Time Series.')
            if series is not None:
                self.ts_figure.clear()
                ax = self.ts_figure.add_subplot(111)
                x = list(range(len(series)))
                if len(series_info.dates) == len(series):
                    try:
                        x = [datetime.strptime(d, '%Y%m%d') for d in series_info.dates]
                    except ValueError:
                        pass
                ax.plot(x, series, '.-', linewidth=1, markersize=3)
                if not np.isfinite(series).any():
                    ax.text(.5, .5, 'This pixel has no valid observations. Select another pixel.',
                            transform=ax.transAxes, ha='center')
                ax.set_title(f'row={row}, col={col} · {Path(series_info.path).name}')
                ax.set_ylabel(str(series_info.attrs.get('UNIT', 'unknown unit')))
                ax.grid(alpha=.25)
                self.ts_figure.autofmt_xdate()
                self.ts_figure.tight_layout()
                self.ts_canvas.draw_idle()
                self.tabs.setCurrentIndex(1)
        background(lambda: raster.linked_pixel(info, ds, row, col, index), done, self.error)

    def surface_press(self, event):
        if event.inaxes == getattr(self, 'surface_ax', None) and hasattr(self, 'surface_detail'):
            self.surface_detail.set_visible(False)
            self.surface_fast.set_visible(True)
            self.surface_canvas.draw_idle()

    def surface_release(self, event):
        if hasattr(self, 'surface_detail'):
            self.surface_detail.set_visible(True)
            self.surface_fast.set_visible(False)
            self.surface_canvas.draw_idle()

    def tab_changed(self, index):
        self.move_result_controls(index==2)
        self.status.setVisible(index!=2);self.gesture_hint.setVisible(index!=2)
        if index == 2:
            self.draw_surface()
        elif index == 0:
            self.draw()

    def move_result_controls(self,sidebar):
        if sidebar==self.controls_in_sidebar:return
        self.controls_in_sidebar=sidebar
        fields=[('File',self.result_file),('Dataset',self.dataset),('Color',self.cmap),('Min',self.vmin),('Max',self.vmax)]
        self.file_controls.setVisible(not sidebar);self.color_controls.setVisible(not sidebar)
        if sidebar:
            self.result_file.setPlaceholderText('Select a result')
            for combo in (self.result_file,self.dataset,self.cmap):
                combo.setMinimumContentsLength(4)
                combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
                combo.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Fixed)
            for label,widget in fields:
                widget.setFixedHeight(24)
                self.terrain_source_form.addRow(label,widget)
        else:
            self.result_file.setPlaceholderText('Open a result file or select an existing results folder')
            for combo in (self.result_file,self.dataset,self.cmap):
                combo.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Fixed)
            for _,widget in fields:
                widget.setMinimumHeight(0);widget.setMaximumHeight(16777215)
            while self.terrain_source_form.rowCount():
                row=self.terrain_source_form.takeRow(0)
                if row.labelItem:row.labelItem.widget().deleteLater()
            self.result_file.setMinimumContentsLength(30)
            self.source_rows[0].addWidget(self.result_file,1)
            for position,widget in [(1,self.dataset),(2,self.cmap),(4,self.vmin),(6,self.vmax)]:
                self.source_rows[1].insertWidget(position,widget)

    def draw_surface(self):
        if self.data is None or self.info is None:
            return
        lo = float(self.vmin.text()) if self.vmin.text() else None
        hi = float(self.vmax.text()) if self.vmax.text() else None
        self.terrain.set_source(self.info,self.dataset.currentText(),self.slider.value(),self.cmap.currentText(),lo,hi)

    def terrain_pixel(self,row,col):
        if self.confirm_timeseries(row,col):
            self.clicked(SimpleNamespace(inaxes=self.ax,button=1,xdata=col,ydata=row))

    def play_dates(self,active):
        if active and self.slider.maximum()>0:
            self.animation.start();self.play.setText('Pause')
        else:
            self.animation.stop();self.play.setText('Play dates')
            self.play.setChecked(False)

    def next_date(self):
        if self.terrain.busy or self.terrain.animating:
            return
        self.slider.setValue((self.slider.value()+1) % (self.slider.maximum()+1))

    def save_png(self):
        if self.data is None:
            return
        path, _ = save_data_file(self, 'Save Image', 'map.png', 'PNG (*.png)')
        if path:
            try:
                if self.tabs.currentIndex()==2:
                    self.terrain.save_png(path)
                else:
                    figure = self.ts_figure if self.tabs.currentIndex()==1 else self.map_figure
                    figure.savefig(path, dpi=180)
                self.status.setText(f'Image saved: {path}')
            except Exception as exc:
                self.error(str(exc))

    def save_csv(self):
        if self.series is None:
            self.error('Select a pixel with time-series data first.')
            return
        path, _ = save_data_file(self, 'Save Time Series', 'timeseries.csv', 'CSV (*.csv)')
        if path:
            try:
                with open(path, 'w', encoding='utf-8-sig', newline='') as f:
                    writer = csv.writer(f)
                    writer.writerow(['date_or_index', 'value', 'unit', 'row', 'column', 'source', 'dataset'])
                    dates = self.series_info.dates if len(self.series_info.dates) == len(self.series) else list(range(len(self.series)))
                    for date, value in zip(dates, self.series):
                        writer.writerow([date, value, self.series_info.attrs.get('UNIT', ''), *self.selected,
                                         self.series_info.path, self.series_ds])
                self.status.setText(f'CSV saved: {path}')
            except Exception as exc:
                self.error(str(exc))

    def save_tiff(self):
        if self.info is None:
            return
        path, _ = save_data_file(self, 'Export at Original Resolution', 'result.tif', 'GeoTIFF (*.tif)')
        if path:
            info, ds, index = self.info, self.dataset.currentText(), self.slider.value()
            self.status.setText('Saving GeoTIFF...')
            background(lambda: raster.export_tiff(info, ds, index, path),
                       lambda _: self.status.setText(f'GeoTIFF saved: {path}'), self.error)
