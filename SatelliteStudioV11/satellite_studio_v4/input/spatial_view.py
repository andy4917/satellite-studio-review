"""Use the standard free map in the spatial workbench's primary Map tab."""
import numpy as np
from PySide6.QtWidgets import QLabel
from .maps import MapView
from .spatial_payload import figure_payload

def install(workspace):
    if hasattr(workspace, 'v2_map'):
        return
    page = workspace.canvas.parentWidget()
    layout = page.layout()
    view = MapView(page, compact_controls=True)
    view.caption.setWordWrap(True)
    status = QLabel('드래그 이동 · 휠 확대 · 클릭 지점 값')
    status.setWordWrap(True)
    status.hide()
    # Retain the scientific figure for exports, not as a framed map or extra tab.
    layout.replaceWidget(workspace.canvas, view)
    workspace.canvas.hide()
    workspace.toolbar.hide()
    layout.insertWidget(layout.indexOf(workspace.count), status)
    # Keep the analysis form and map visually separate on laptop-size windows.
    layout.setContentsMargins(12, 8, 8, 8)
    layout.setSpacing(8)
    workspace.splitter.setHandleWidth(16)
    workspace.splitter.setStyleSheet('QSplitter::handle:horizontal { background:transparent; }')
    workspace.v2_map = view
    workspace.v2_map_status = status
    state = {}

    def sync():
        output = figure_payload(workspace.layer, workspace.figure)
        if output is None:
            state.clear()
            view.canvas.clear_data()
            view.payload = None
            view.caption.setText('데이터를 확인하면 지도가 표시됩니다.')
            view.scale_label.clear()
            status.setText('드래그 이동 · 휠 확대 · 클릭 지점 값')
            status.hide()
            return
        payload, title, unit = output
        artist = next(axis.images[0] for axis in workspace.figure.axes if axis.images)
        state['array'] = np.ma.asarray(artist.get_array()).astype(float).filled(np.nan)
        state['extent'] = artist.get_extent()
        # Switching display masks or map results must not reset the viewport.
        identity = (id(workspace.layer), payload['values'].shape, str(payload['transform']), str(payload['crs']))
        view.show_data(payload, title.replace('\n', ' · '), unit, state.get('identity') != identity)
        state['identity'] = identity

    def point(row, col):
        values = state.get('array')
        if values is None or not (0 <= row < values.shape[0] and 0 <= col < values.shape[1]):
            return
        left, right, bottom, top = state['extent']
        x = left + (col + .5) * (right - left) / values.shape[1]
        y = top + (row + .5) * (bottom - top) / values.shape[0]
        value = f'{values[row,col]:.10g} {view.unit}' if np.isfinite(values[row,col]) else '유효값 없음'
        status.setText(f'행 {row}, 열 {col} · X {x:.6g}, Y {y:.6g} · {value}')
        status.show()
        view.canvas.mark(row, col)
        choice = workspace.pick.currentIndex()
        suffix = '2' if choice == 2 else ''
        if choice and 'row' + suffix in workspace.fields:
            workspace.fields['row' + suffix].setText(str(row))
            workspace.fields['column' + suffix].setText(str(col))
            workspace.status.setText(f'Point {choice} · row {row}, column {col}')

    workspace._sync_free_map = sync
    view.point.connect(point)
    sync()
