"""Slope-specific display options around the original MintPy camera controls.

Only widgets are configured here. The view owns rendering and the slope panel
owns the physical model; these display settings never write observation values.
"""
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QCheckBox, QColorDialog, QComboBox, QDoubleSpinBox, QFormLayout,
    QGridLayout, QGroupBox, QLabel, QPushButton, QSizePolicy, QVBoxLayout,
)


def configure_controls(view):
    """Keep TerrainView's Camera section and reuse its scale/display widgets.

    ``view.colors()`` and ``view.appearance()`` are the renderer callbacks.
    The caller connects ``motion_gain`` to its timeline/motion-display setting.
    """
    if getattr(view, 'slope_display_group', None) is not None:
        return view.camera_controls
    panel=view.sidebar.widget()
    view.camera_controls=panel
    panel.setStyleSheet(
        'QWidget {font-size:11px;} QGroupBox {padding:0;margin-top:12px;}'
        'QLineEdit,QComboBox,QDoubleSpinBox {padding:2px 3px;}'
        'QPushButton {padding:3px 6px;min-height:16px;}'
        'QToolButton {padding:2px;min-height:0;}'
    )
    for group in panel.findChildren(QGroupBox):
        group.setVisible(group.title()=='Camera')

    def section(title, position):
        group=QGroupBox(title)
        layout=QVBoxLayout(group)
        layout.setContentsMargins(6,8,6,5);layout.setSpacing(4)
        view.side_layout.insertWidget(position,group)
        return group,layout

    view.slope_scale_group,scale=section('표시 배율',2)
    scale_form=QFormLayout();scale.addLayout(scale_form)
    view.motion_gain.setDecimals(3);view.motion_gain.setRange(.001,1_000_000)
    view.motion_gain.setSuffix(' ×')
    view.motion_gain.setToolTip('변위만 확대해서 표시합니다. 1×는 원래 변위이며 분석 수치와 내보내기는 바뀌지 않습니다.')
    view.vertical.setRange(.1,100);view.vertical.setSuffix(' ×')
    view.vertical.setToolTip('초기 사면과 변위를 포함한 전체 높이축의 표시 배율입니다. 원본 높이·변위·분석 수치는 바뀌지 않습니다.')
    scale_form.addRow('변위 표시 배율',view.motion_gain)
    scale_form.addRow('높이축 배율 (Z)',view.vertical)
    for control in (view.motion_gain,view.vertical):control.show()
    note=QLabel('배율은 화면 표시에만 적용됩니다. 수치·CSV는 실제 변위입니다.')
    note.setWordWrap(True);scale.addWidget(note)

    view.slope_display_group,display=section('색상 · 격자',3)
    form=QFormLayout();display.addLayout(form)
    view.slope_color_source=QComboBox()
    for label,key in (('수직 변위 (m)','up'),('사면 높이 (m)','height'),('단색','solid')):
        view.slope_color_source.addItem(label,key)
    view.slope_color_source.setToolTip('색상은 표시 배율을 적용하기 전의 수직 변위 또는 사면 높이를 나타냅니다.')
    form.addRow('색칠할 값',view.slope_color_source)
    view.slope_cmap=QComboBox()
    # Same choices and order as core.viewer.Viewer.cmap.
    view.slope_cmap.addItems(['RdBu_r','viridis','turbo','terrain','gray','coolwarm'])
    form.addRow('색상표',view.slope_cmap)
    view.slope_auto_range=QCheckBox('색상 범위 자동')
    view.slope_auto_range.setChecked(True);display.addWidget(view.slope_auto_range)

    def value_field(value):
        field=QDoubleSpinBox();field.setDecimals(6);field.setRange(-1_000_000_000,1_000_000_000)
        field.setValue(value);field.setKeyboardTracking(False)
        return field
    view.slope_vmin=value_field(-.05);view.slope_vmax=value_field(.05)
    form.addRow('최솟값 (m)',view.slope_vmin);form.addRow('최댓값 (m)',view.slope_vmax)
    view.solid_rgb=(42,176,184)
    view.slope_solid=QPushButton('단색 선택…')
    view.slope_solid.setToolTip('단색 표면에 사용할 색을 선택합니다.')
    form.addRow('단색',view.slope_solid)
    view.brightness.setToolTip('화면의 색상 밝기를 조정합니다. 수치·색상 범위는 바뀌지 않습니다.')
    form.addRow('밝기',view.brightness);view.brightness.show()
    view.slope_color_status=QLabel();view.slope_color_status.setWordWrap(True)
    view.slope_color_status.setStyleSheet('color:#eea653;')
    display.addWidget(view.slope_color_status)

    toggles=QGridLayout();toggles.setHorizontalSpacing(6);toggles.setVerticalSpacing(3)
    display.addLayout(toggles)
    view.grid.setText('원본 격자선');view.edges.setText('삼각형 망')
    view.grid.setToolTip('원본 격자 간격의 사각 구분선입니다. 삼각형 대각선은 표시하지 않습니다.')
    view.edges.setToolTip('렌더링용 삼각형 메시를 추가로 표시합니다. 원본 격자선과 별개이며 기본값은 꺼짐입니다.')
    view.baseline.setText('초기 사면선')
    view.show_axes=QCheckBox('좌표축');view.show_axes.setChecked(True)
    for index,control in enumerate((view.grid,view.baseline,view.edges,view.show_axes)):
        toggles.addWidget(control,index//2,index%2);control.show()
    view.show_axes.toggled.connect(view.appearance)
    view.slope_display_note=QLabel('빨강: 상단선 · 주황: 하단선\n원본 격자의 양 끝 관측점을 연결합니다.')
    view.slope_display_note.setWordWrap(True);display.addWidget(view.slope_display_note)
    view.note.hide();view.control_hint.show()
    view.mode_actions['pick'].setText('사면 부분 선택')

    def update_enabled(*_,redraw=True):
        solid=view.slope_color_source.currentData()=='solid'
        automatic=view.slope_auto_range.isChecked()
        view.slope_cmap.setEnabled(not solid);view.slope_auto_range.setEnabled(not solid)
        view.slope_vmin.setEnabled(not solid and not automatic)
        view.slope_vmax.setEnabled(not solid and not automatic)
        view.slope_solid.setEnabled(solid)
        if redraw:view.colors()

    def choose_solid():
        color=QColorDialog.getColor(QColor(*view.solid_rgb),view,'사면 표면 색상')
        if color.isValid():
            view.solid_rgb=(color.red(),color.green(),color.blue())
            view.slope_solid.setText(color.name().upper())
            view.colors()

    view.slope_color_source.currentIndexChanged.connect(update_enabled)
    view.slope_auto_range.toggled.connect(update_enabled)
    view.slope_cmap.currentTextChanged.connect(view.colors)
    view.slope_vmin.valueChanged.connect(view.colors);view.slope_vmax.valueChanged.connect(view.colors)
    view.slope_solid.clicked.connect(choose_solid)
    update_enabled(redraw=False)
    for group in (view.slope_scale_group,view.slope_display_group):
        for layout in group.findChildren(QFormLayout):
            layout.setVerticalSpacing(3);layout.setHorizontalSpacing(5)
            layout.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
            layout.setRowWrapPolicy(QFormLayout.RowWrapPolicy.DontWrapRows)
        for combo in group.findChildren(QComboBox):
            combo.setMinimumContentsLength(4)
            combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            combo.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Fixed)
        for kind in (QComboBox,QDoubleSpinBox,QPushButton):
            for control in group.findChildren(kind):control.setFixedHeight(24)
    return panel
