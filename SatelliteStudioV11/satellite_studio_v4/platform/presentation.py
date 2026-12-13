"""Shared desktop presentation. No processing, metadata or persistence policy."""
from PySide6.QtWidgets import QApplication, QWidget, QLabel, QTreeWidget, QAbstractItemView, QToolButton
from PySide6.QtGui import QPalette, QColor, QIcon, QPainter
import re
import sys
from pathlib import Path
VERSION = '1.0'

def moran_hover_text(distance, value):
    return f'거리: {distance:g} m\nMoran I: {value:.10g}'

def spatial_choice_title(title):
    return {'4 neighbours': '상하좌우 4곳', '8 neighbours': '대각선 포함 8곳', 'Metric distance band': '원형 거리 구간', 'Square distance band': '정방형 링 / 거리 구간', 'Binary': '동일 가중치 (Binary)', 'Row standardized': '행별 합 1 (Row)', 'Selected map / acquisition': '현재 선택한 지도', 'End minus start · LOS displacement': '기간 변위 · 종료−시작', 'Period LOS velocity · dated OLS': '기간 속도 · 선형 추세', 'Full period': '전체 기간', 'Partial period': '부분 기간', 'Euclidean radius · metres': '원형 거리 구간', 'Square / Queen ring · metres': '정방형 링', 'Disjoint rings': '독립 링 (안쪽, 바깥쪽]', 'Cumulative radii': '누적 거리 이내'}.get(title, title)

def spatial_parameter_label(key, label):
    """Compact captions; the complete definition remains on the field tooltip."""
    captions = {'roi': '분석 범위', 'kind': '주변 지점 기준', 'normalization': '이웃 가중치', 'radius': '바깥 거리 (m)', 'inner': '안쪽 거리 (m)', 'seed': '난수 시드', 'row': '지점 1 행', 'column': '지점 1 열', 'row2': '지점 2 행', 'column2': '지점 2 열', 'roi': 'Analysis extent', 'secondary_epoch': 'Secondary date index', 'start': 'Start date', 'end': 'End date', 'exclude': 'Exclude dates', 'min_samples': 'Min. acquisitions', 'row': 'Point 1 row', 'column': 'Point 1 column', 'permutations': 'Permutations (0: off)', 'cutoff': 'Active below', 'aoi_bounds': 'AOI bounds (m)', 'window': 'Window (cells)', 'region1': 'Region 1 extent', 'region2': 'Region 2 extent', 'angle': 'Direction (°)', 'tolerance_angle': 'Half-width (°)', 'sill': 'Signal variance (value²)', 'noise': 'Noise variance (value²)', 'dem_provenance': 'DEM provenance', 'predictor_description': 'Predictor provenance', 'covariance_path': 'Error covariance', 'tolerance': 'Max. leaf std. dev.', 'radii': 'Distance bins (m)', 'minimum_days': 'Min. segment (days)', 'window_days': 'Window (days)', 'max_gap': 'Max. gap (days)', 'time_bins': 'Time bins (days)'}
    captions.update(input_map='분석할 값', period_scope='분석 기간', geometry='이웃 모양', bin_type='구간 방식', roi='분석 범위', start='시작 날짜', end='종료 날짜', exclude='제외 날짜', min_samples='최소 관측 수', row='지점 1 행', column='지점 1 열', permutations='검정 반복 횟수', cutoff='기준값', aoi_bounds='영역 경계 (m)', window='이동창 (칸)', region1='영역 1 범위', region2='영역 2 범위', angle='방향 (°)', tolerance_angle='방향 허용폭 (°)', radii='거리 구간 (m)', minimum_days='최소 기간 (일)', window_days='시간창 (일)', max_gap='최대 간격 (일)', time_bins='시간 구간 (일)', secondary_path='비교 파일', secondary_dataset='비교 데이터셋', secondary_epoch='비교 날짜 번호', correction='다중검정 보정', alpha='유의수준', alternative='검정 방향', minimum='최소 표본 수', clusters='군집 수', neighbours='최대 이웃 수', power='거리 차수', degree='다항식 차수', period_min='최소 주기 (일)', period_max='최대 주기 (일)', steps='주기 분할 수')
    return captions.get(key, label.split(' · ')[0])

def spatial_parameter_hint(key, label):
    hints = {'input_map': '현재 지도: 선택 관측일의 변위 또는 열린 속도 지도. 기간 변위: 종료일−시작일의 LOS 변위(m). 기간 속도: 기간 안의 관측값에 실제 날짜를 사용한 선형회귀(m/year, 1년=365.25일). 원본은 변경하지 않습니다.', 'period_scope': '전체 기간은 자료의 첫 관측일부터 마지막 관측일까지, 부분 기간은 선택한 시작·종료일을 포함합니다. 속도 계산에는 제외 날짜와 최소 관측 수를 적용합니다.', 'geometry': '원형은 직선거리, 정방형은 max(|Δx|, |Δy|)로 거리를 정합니다. 20m 정방형 격자에서 첫 20m 링은 각각 4곳과 8곳입니다. 유효 이웃만 사용합니다.', 'bin_type': '독립 링은 직전 거리 초과~현재 거리 이하만, 누적 방식은 현재 거리 이하의 모든 이웃을 사용합니다. 자기 자신은 제외합니다.', 'roi': '비워두면 전체 영역. 일부만 분석하려면 시작행,끝행,시작열,끝열을 입력하세요. 0부터 세며 끝 번호는 포함하지 않습니다.', 'kind': '상하좌우 4곳, 대각선 포함 8곳, 원형 거리 구간, 정방형 거리 구간 중 선택합니다. 정방형은 지도 X/Y축 기준 max(|Δx|, |Δy|) 거리입니다. 안쪽 초과~바깥쪽 이하, 자기 자신 제외. 마스크·결측을 통과한 유효 격자만 계산합니다.', 'angle': '동쪽 0°, 북쪽 90°. 양방향 축을 기준으로 허용폭 내의 이웃을 사용합니다. 비우면 모든 방향입니다.', 'normalization': '동일 가중치는 이웃마다 1, 행별 합 1은 각 지점의 이웃 가중치 합을 1로 맞춥니다.', 'radius': '거리 이웃 방식에서 사용할 바깥쪽 반경입니다. 단위: m.', 'inner': '거리 이웃 방식에서 제외할 안쪽 반경입니다. 0이면 안쪽 제외 구역이 없습니다.', 'permutations': '0이면 통계값만 계산합니다. 양수를 입력하면 그 횟수만큼 순열 검정을 수행합니다. 횟수가 많으면 시간이 더 걸립니다.', 'seed': '같은 입력과 같은 시드로 무작위 계산을 재현합니다. 순열 검정이 0회이면 사용하지 않습니다.', 'start': 'YYYYMMDD 형식. 비워두면 자료의 첫 관측일부터 사용합니다.', 'end': 'YYYYMMDD 형식. 비워두면 자료의 마지막 관측일까지 사용합니다.', 'exclude': '제외할 관측 날짜를 YYYYMMDD 형식으로 입력하고 여러 날짜는 쉼표로 구분합니다.', 'row': '행은 위에서부터 0부터 셉니다. 지도에서 지점 1 선택을 이용할 수도 있습니다.', 'column': '열은 왼쪽에서부터 0부터 셉니다. 지도에서 지점 1 선택을 이용할 수도 있습니다.'}
    return hints.get(key, label) + '\n\n' + label if key in hints else label

def spatial_method_title(spec):
    names = {'S008': "전체 군집성 · Moran's I", 'S009': "거리·방향별 Moran's I", 'S013': '지점별 군집·이상값 · LISA', 'S047': '두 지도 사이의 공간 연관', 'S048': '두 지도의 지점별 공간 연관'}
    return spec['id'] + ' · ' + names.get(spec['id'], spec['name'])
STYLE = '\nQWidget {font-family:"Segoe UI", "Malgun Gothic"; font-size:12px; color:#e4edf8;}\nQMainWindow, QDialog, QWidget#home {background:#0e1b2e;}\nQLabel {background:transparent;}\nQLabel#heading, QLabel#pageTitle {font-size:23px;font-weight:600;color:#e4edf8;padding:4px 0 12px;}\nQLabel#muted {color:#a1b3ca;}\nQLabel#groupTitle {font-size:12px;font-weight:600;color:#a1b3ca;padding:12px 0 4px;}\nQWidget#sidebar {background:#091424;}\nQLabel#brand {color:#f3f6fc;font-size:18px;font-weight:600;padding:18px 4px 6px;}\nQLabel#sidebarCaption {color:#a1b3ca;font-size:11px;padding:4px;}\nQListWidget#navigation {background:transparent;color:#a1b3ca;border:0;padding:0;outline:0;}\nQListWidget#navigation::item {padding:13px 10px;margin:2px 0;border:0;border-left:3px solid transparent;border-radius:0;}\nQListWidget#navigation::item:selected {background:#203b5a;color:#f3f6fc;border-left:3px solid #86abd5;}\nQListWidget#navigation::item:hover:!selected {background:#182b43;}\nQWidget#sidebar QPushButton {background:#182b43;color:#f3f6fc;border:1px solid #2c405a;}\nQWidget#topbar {background:#0e1b2e;border-bottom:1px solid #2c405a;}\nQLabel#topTitle {font-size:18px;font-weight:600;padding:8px 0;color:#e4edf8;}\nQLabel#engineBadge {font-size:11px;color:#a1b3ca;padding:6px 0;background:transparent;border:0;}\nQWidget#workspaceHeader {background:#0e1b2e;border-bottom:1px solid #2c405a;}\nQWidget#workspaceHeader QLabel {font-size:12px;font-weight:600;color:#e4edf8;}\nQWidget#card {background:#132238;border:1px solid #2c405a;border-radius:3px;}\nQPushButton, QToolButton {background:#132238;color:#e4edf8;border:1px solid #2c405a;border-radius:3px;padding:6px 11px;min-height:19px;}\nQPushButton:hover, QToolButton:hover {background:#182b43;border-color:#526e8e;}\nQPushButton:pressed, QToolButton:pressed {background:#203b5a;}\nQPushButton:focus, QToolButton:focus {border-color:#526e8e;}\nQPushButton:checked, QToolButton:checked {background:#315b89;border:2px solid #86abd5;color:#ffffff;font-weight:600;}\nQPushButton:checked:hover, QToolButton:checked:hover {background:#3e6c9c;border:2px solid #86abd5;color:#ffffff;}\nQPushButton:disabled, QToolButton:disabled {background:#132238;color:#72849d;border-color:#2c405a;}\nQPushButton#primary, QPushButton[role="primary"] {background:#315b89;color:#f3f6fc;border:1px solid #315b89;font-weight:600;}\nQPushButton#primary:hover, QPushButton[role="primary"]:hover {background:#3e6c9c;}\nQPushButton#primary:disabled, QPushButton[role="primary"]:disabled {background:#182b43;color:#72849d;border-color:#182b43;}\nQPushButton[role="danger"] {color:#eda99f;background:#132238;border-color:#77535b;}\nQLineEdit, QPlainTextEdit, QTextEdit, QComboBox, QAbstractSpinBox {background:#132238;color:#e4edf8;border:1px solid #2c405a;border-radius:3px;padding:5px;selection-background-color:#203b5a;selection-color:#e4edf8;}\nQLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus, QAbstractSpinBox:focus {border-color:#526e8e;}\nQLineEdit:disabled, QComboBox:disabled, QAbstractSpinBox:disabled {background:#132238;color:#72849d;}\nQComboBox::drop-down {border:0;width:20px;}\nQComboBox QAbstractItemView {background:#132238;color:#e4edf8;selection-background-color:#203b5a;selection-color:#e4edf8;}\nQListWidget, QTreeWidget, QTableWidget, QTableView {background:#132238;alternate-background-color:#17283e;color:#e4edf8;border:1px solid #2c405a;border-radius:3px;outline:0;selection-background-color:#203b5a;selection-color:#e4edf8;}\nQTreeWidget::item, QTableWidget::item {padding:5px 4px;border-bottom:1px solid #2c405a;}\nQTreeWidget::item:selected, QTableWidget::item:selected, QListWidget::item:selected {background:#203b5a;color:#e4edf8;}\nQListWidget::item {padding:9px;border-bottom:1px solid #182b43;}\nQHeaderView::section {background:#182b43;color:#a1b3ca;font-size:11px;font-weight:600;padding:8px 6px;border:0;border-right:1px solid #2c405a;border-bottom:1px solid #2c405a;}\nQTabWidget::pane {background:#132238;border:1px solid #2c405a;border-radius:0;}\nQTabBar::tab {background:transparent;color:#a1b3ca;padding:10px 15px;border:0;border-bottom:2px solid transparent;}\nQTabBar::tab:selected {color:#e4edf8;border-bottom:2px solid #315b89;font-weight:600;}\nQTabBar::tab:hover:!selected {background:#182b43;}\nQWidget#spatialControls QLineEdit, QWidget#spatialControls QComboBox {padding:3px; min-height:18px;}\nQWidget#spatialControls QPushButton {padding:3px 7px; min-height:20px;}\nQWidget#spatialControls QTabBar::tab {padding:8px 14px;}\nQToolBar#spatialMapToolbar QToolButton {padding:2px; min-height:18px;}\nQGroupBox {font-weight:600;border:1px solid #2c405a;border-radius:3px;margin-top:15px;padding:15px 10px 10px;background:#132238;}\nQGroupBox::title {subcontrol-origin:margin;left:10px;padding:0 4px;color:#a1b3ca;}\nQCheckBox, QRadioButton {spacing:6px;}\nQCheckBox::indicator {width:14px;height:14px;border:1px solid #526e8e;border-radius:2px;background:#132238;}\nQCheckBox::indicator:checked {background:#315b89;border-color:#315b89;}\nQCheckBox::indicator:disabled {background:#2c405a;border-color:#2c405a;}\nQProgressBar {background:#182b43;border:0;border-radius:2px;min-height:16px;text-align:center;color:#e4edf8;font-size:11px;}\nQProgressBar::chunk {background:#315b89;}\nQPlainTextEdit#processingLog {background:#091424;color:#a1b3ca;border:0;border-radius:3px;font-family:Consolas;font-size:11px;padding:9px;}\nQScrollArea {background:transparent;border:0;}\nQSplitter::handle {background:#2c405a;width:4px;height:4px;}\nQStatusBar {background:#0e1b2e;color:#a1b3ca;font-size:11px;border-top:1px solid #2c405a;}\nQMenuBar {background:#0e1b2e;color:#e4edf8;padding:3px;}\nQMenuBar::item:selected, QMenu::item:selected {background:#203b5a;color:#e4edf8;}\nQMenu {background:#132238;color:#e4edf8;border:1px solid #2c405a;padding:5px;}\nQMenu::item {padding:7px 26px 7px 12px;}\nQMenu::separator {height:1px;background:#2c405a;margin:4px;}\nQToolTip {background:#091424;color:#f3f6fc;border:1px solid #526e8e;padding:7px;}\nQScrollBar:vertical {background:#132238;width:10px;margin:0;}\nQScrollBar::handle:vertical {background:#526e8e;min-height:28px;border-radius:3px;}\nQScrollBar:horizontal {background:#132238;height:10px;margin:0;}\nQScrollBar::handle:horizontal {background:#526e8e;min-width:28px;border-radius:3px;}\nQScrollBar::add-line, QScrollBar::sub-line {width:0;height:0;}\nQSlider::groove:horizontal {height:4px;background:#2c405a;}\nQSlider::handle:horizontal {width:12px;margin:-5px 0;background:#315b89;border:1px solid #315b89;border-radius:3px;}\n'
_ASSETS = (Path(sys._MEIPASS) if getattr(sys, 'frozen', False) else Path(__file__).resolve().parents[2]) / 'assets'
STYLE += f'''\nQComboBox::down-arrow {{image:url("{(_ASSETS / 'chevron-dark.svg').as_posix()}");width:12px;height:8px;}}\n'''

def style_tables(root):
    for table in root.findChildren(QTreeWidget):
        table.setAlternatingRowColors(True)
        table.setUniformRowHeights(True)
        table.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
LIGHT_COLORS = {'#0e1b2e': '#f5f7fa', '#091424': '#edf1f7', '#132238': '#ffffff', '#17283e': '#f5f8fc', '#182b43': '#e9eff7', '#203b5a': '#dbe8f8', '#2c405a': '#cbd6e4', '#526e8e': '#6b829f', '#315b89': '#245b97', '#3e6c9c': '#174c86', '#86abd5': '#4b88ca', '#e4edf8': '#24354c', '#f3f6fc': '#172d49', '#a1b3ca': '#556b86', '#72849d': '#8391a4', '#eda99f': '#a43c30', '#77535b': '#c79690'}

def current_theme():
    app = QApplication.instance()
    return 'light' if app and app.property('studioTheme') == 'light' else 'dark'

def theme_color(value, mode=None):
    return LIGHT_COLORS.get(value, value) if (mode or current_theme()) == 'light' else value

def style_for(mode=None):
    css = re.sub('#[0-9a-f]{6}', lambda m: theme_color(m[0], mode), STYLE)
    if (mode or current_theme()) == 'light':
        css = css.replace('chevron-dark.svg', 'chevron-light.svg')
    return css + '\nQPushButton#primary:enabled, QPushButton[role="primary"]:enabled {color:#ffffff;}\n'

def register_surface(widget):
    widget.setProperty('studioThemed', True)
    widget.setStyleSheet(style_for() if widget.isWindow() and widget.parentWidget() is None else '')

def configure_app(app, mode='dark'):
    mode = 'light' if mode == 'light' else 'dark'
    app.setProperty('studioTheme', mode)
    palette = QPalette()
    colors = {'Window': '#0e1b2e', 'WindowText': '#e4edf8', 'Base': '#132238', 'AlternateBase': '#17283e', 'Text': '#e4edf8', 'Button': '#0e1b2e', 'ButtonText': '#e4edf8', 'Highlight': '#203b5a', 'HighlightedText': '#e4edf8', 'ToolTipBase': '#091424', 'ToolTipText': '#f3f6fc', 'PlaceholderText': '#72849d'}
    for name, value in colors.items():
        for group in (QPalette.ColorGroup.Active, QPalette.ColorGroup.Inactive, QPalette.ColorGroup.Disabled):
            palette.setColor(group, getattr(QPalette.ColorRole, name), QColor(theme_color(value, mode)))
    for role in (QPalette.ColorRole.Text, QPalette.ColorRole.ButtonText, QPalette.ColorRole.WindowText):
        palette.setColor(QPalette.ColorGroup.Disabled, role, QColor(theme_color('#72849d', mode)))
    app.setPalette(palette)
    import matplotlib
    matplotlib.rcParams.update({'figure.facecolor': theme_color('#0e1b2e'), 'axes.facecolor': theme_color('#132238'), 'text.color': theme_color('#e4edf8'), 'axes.labelcolor': theme_color('#e4edf8'), 'xtick.color': theme_color('#a1b3ca'), 'ytick.color': theme_color('#a1b3ca'), 'axes.edgecolor': theme_color('#526e8e')})

def style_figure(figure):
    figure.set_facecolor(theme_color('#0e1b2e'))
    for text in figure.texts:
        text.set_color(theme_color('#e4edf8'))
    for ax in figure.axes:
        ax.set_facecolor(theme_color('#132238'))
        for label in (ax.title, ax._left_title, ax._right_title, ax.xaxis.label, ax.yaxis.label, ax.xaxis.offsetText, ax.yaxis.offsetText):
            label.set_color(theme_color('#e4edf8'))
        ax.tick_params(axis='both', colors=theme_color('#a1b3ca'))
        for spine in ax.spines.values():
            spine.set_edgecolor(theme_color('#526e8e'))
        for line in ax.get_xgridlines() + ax.get_ygridlines():
            line.set_color(theme_color('#526e8e'))
        for text in ax.texts:
            text.set_color(theme_color('#e4edf8'))
        legend = ax.get_legend()
        if legend:
            legend.get_frame().set_facecolor(theme_color('#132238'))
            for text in legend.get_texts():
                text.set_color(theme_color('#e4edf8'))

def theme_canvas(canvas):
    if not getattr(canvas, '_studio_theme_draw', False):
        original_draw = canvas.draw

        def draw(*args, **kwargs):
            from satellite_studio_v4.input.language import active_language
            language=active_language()
            if language is not None:
                from ..app.analysis_captions import figure_text
                figure_text(canvas.figure,language)
            style_figure(canvas.figure)
            layout = getattr(canvas, '_studio_raster_layout', None)
            if layout:
                layout()
            frame = getattr(canvas, '_studio_frame', None)
            if frame:
                frame.graph_layout()
            return original_draw(*args, **kwargs)
        canvas.draw = draw
        canvas._studio_theme_draw = True
    style_figure(canvas.figure)

def center_raster(canvas, axes, colorbar):
    """Centre the map and colour scale as one group, preserving coordinate aspect."""

    def layout():
        if axes not in canvas.figure.axes or colorbar.ax not in canvas.figure.axes:
            return
        width, height = canvas.figure.bbox.size
        if width <= 0 or height <= 0:
            return
        from PySide6.QtCore import QRectF
        frame = getattr(canvas, '_studio_frame', None)
        ox, oy, rw, rh = (0, 0, width, height)
        if frame and frame.rect:
            fx, fy, fw, fh = frame.rect
            ox = fx * width
            oy = (1 - fy - fh) * height
            rw = fw * width
            rh = fh * height
        scale = canvas.figure.dpi / 100
        side = min(96 * scale, rw * 0.18)
        top = min((58 if '\n' in axes.get_title() else 38) * scale, rh * 0.16)
        bottom = min(65 * scale, rh * 0.18)
        gap = min(24 * scale, rw * 0.04)
        bar = min(16 * scale, rw * 0.025)
        available_w = max(1, rw - 2 * side - gap - bar)
        available_h = max(1, rh - top - bottom)
        ratio = max(float(axes.get_data_ratio()), 1e-12)
        plot_w = min(available_w, available_h / ratio)
        plot_h = plot_w * ratio
        x = ox + (rw - plot_w - gap - bar) / 2
        y = oy + bottom + (available_h - plot_h) / 2
        axes.set_anchor('C')
        axes.set_position([x / width, y / height, plot_w / width, plot_h / height])
        colorbar.ax.set_position([(x + plot_w + gap) / width, (y + plot_h * 0.09) / height, bar / width, plot_h * 0.82 / height])
        if frame:
            if frame.rect is None:
                sx = canvas.width() / width
                sy = canvas.height() / height
                frame.auto_rect = QRectF((x - side) * sx, (height - y - plot_h - top) * sy, (plot_w + gap + bar + 2 * side) * sx, (plot_h + bottom + top) * sy)
            frame.overlay.update()
    canvas._studio_raster_layout = layout
    layout()

def theme_tool_icons(root):
    for button in root.findChildren(QToolButton):
        if button.icon().isNull():
            continue
        if not hasattr(button, '_studio_source_icon'):
            button._studio_source_icon = QIcon(button.icon())
        icon = QIcon()
        for state, color in ((QIcon.State.Off, theme_color('#e4edf8')), (QIcon.State.On, '#ffffff')):
            pixmap = button._studio_source_icon.pixmap(48, 48)
            painter = QPainter(pixmap)
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
            painter.fillRect(pixmap.rect(), QColor(color))
            painter.end()
            icon.addPixmap(pixmap, QIcon.Mode.Normal, state)
            icon.addPixmap(pixmap, QIcon.Mode.Active, state)
        if button.defaultAction():
            button.defaultAction().setIcon(icon)
        else:
            button.setIcon(icon)

def theme_terrain(terrain):
    renderer = terrain.renderer

    def recolor(*_):
        bg = QColor(theme_color('#0e1b2e'))
        fg = QColor(theme_color('#e4edf8'))
        rgb = (fg.redF(), fg.greenF(), fg.blueF())
        renderer.SetBackground(bg.redF(), bg.greenF(), bg.blueF())
        props = renderer.GetViewProps()
        props.InitTraversal()
        for _ in range(props.GetNumberOfItems()):
            actor = props.GetNextProp()
            if actor.IsA('vtkScalarBarActor'):
                actor.GetTitleTextProperty().SetColor(*rgb)
                actor.GetLabelTextProperty().SetColor(*rgb)
            elif actor.IsA('vtkTextActor'):
                actor.GetTextProperty().SetColor(*rgb)
            elif actor.IsA('vtkCubeAxesActor'):
                for axis in range(3):
                    actor.GetTitleTextProperty(axis).SetColor(*rgb)
                    actor.GetLabelTextProperty(axis).SetColor(*rgb)
                for axis in ('X', 'Y', 'Z'):
                    getattr(actor, 'Get' + axis + 'AxesLinesProperty')().SetColor(*rgb)
    if not getattr(terrain, '_studio_theme_observer', None):
        terrain._studio_theme_observer = renderer.AddObserver('StartEvent', recolor)
    recolor()

def apply_theme(root, mode):
    app = QApplication.instance()
    configure_app(app, mode)
    from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
    sheet=style_for(mode)
    for widget in app.allWidgets():
        if widget.property('studioThemed'):
            css=sheet if widget.isWindow() else ''
            if widget is root and hasattr(root,'theme_extension'):
                css+=root.theme_extension()
            if widget.styleSheet()!=css:widget.setStyleSheet(css)
        if isinstance(widget, FigureCanvasQTAgg):
            if not getattr(widget,'_studio_theme_draw',False):theme_canvas(widget)
            if widget.isVisible():widget.draw_idle()
            else:
                from PySide6.QtCore import QEvent,QObject
                class RefreshOnShow(QObject):
                    def eventFilter(self,canvas,event):
                        if not isinstance(event, QEvent):
                            return False
                        if event.type()==QEvent.Type.Show and getattr(canvas,'_studio_theme_pending',False):
                            canvas._studio_theme_pending=False
                            canvas.draw_idle()
                        return False
                if not hasattr(widget,'_studio_theme_filter'):
                    widget._studio_theme_filter=RefreshOnShow(widget)
                    widget.installEventFilter(widget._studio_theme_filter)
                widget._studio_theme_pending=True
        if hasattr(widget, 'renderer') and hasattr(widget, 'vtk'):
            theme_terrain(widget)
            if getattr(widget, 'initialized', False) and widget.isVisible():
                widget.vtk.GetRenderWindow().Render()
    for window in app.topLevelWidgets():
        theme_tool_icons(window)

def present_insar(workspace):
    """Adapt the preserved widgets through the host's presentation boundary."""
    register_surface(workspace)
    for label in workspace.findChildren(QLabel):
        if label.objectName() == 'brand':
            label.setText('InSAR')
        elif label.objectName() == 'sidebarCaption':
            label.setText('MintPy' if 'POWERED' in label.text() else 'WORKSPACE')
        elif label.text().startswith('Select preprocessed HyP3 data,'):
            label.hide()
        elif label.text() == 'Input Data & Analysis':
            label.setText('Analysis setup')
        elif label.text() == 'Analysis Results':
            label.setStyleSheet('font-size:18px;font-weight:600;padding:10px 0;')
        elif label.text().startswith('Double-click a result to open it.'):
            label.hide()
    workspace.results.setStyleSheet('QListWidget {font-size:13px;}')
    workspace.results.setToolTip('Double-click a result to open it. Original filenames appear below each title.')
    workspace.log.setPlaceholderText('No process output')
    style_tables(workspace)
    workspace.statusBar().hide()

def present_viewer(viewer):
    register_surface(viewer)
    from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
    for canvas in viewer.findChildren(FigureCanvasQTAgg):
        theme_canvas(canvas)
    theme_terrain(viewer.terrain)
    theme_tool_icons(viewer)
    panel = viewer.terrain.sidebar.widget()
    if panel is not None:
        panel.setStyleSheet('QWidget {font-size:11px;} QGroupBox {padding:0;margin-top:12px;} QLineEdit,QComboBox,QDoubleSpinBox {padding:2px 3px;} QPushButton {padding:3px 6px;min-height:16px;} QToolButton {padding:2px;min-height:0;}')
