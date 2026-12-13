"""Image-led project launcher with explicit, validated project creation."""
from satellite_studio_v4.core.folder_picker import choose_directory
import json
import sys
from pathlib import Path
from PySide6.QtCore import Qt, Signal, QRectF, QTimer
from PySide6.QtGui import QPainter, QPixmap, QColor, QLinearGradient
from PySide6.QtWidgets import (QWidget, QFrame, QVBoxLayout, QHBoxLayout, QLabel,
    QLineEdit, QPushButton, QFileDialog, QListWidget, QListWidgetItem, QButtonGroup,
    QScrollArea)
from .project import validate_project_name
from .presentation import STYLE, VERSION

HUB_STYLE = STYLE + """
QWidget#projectHub {background:transparent;}
QWidget#hubPanel {background:rgba(10,20,36,242);border-left:1px solid #293b52;}
QWidget#hubContent {background:#0e1b2e;}
QLabel#hubBrand {font-size:25px;font-weight:600;color:#f2f6fc;}
QLabel#sceneLabel {font-size:32px;font-weight:500;color:#f2f6fc;}
QLabel#hubVersion {font-size:11px;color:#a6b6cb;}
QLabel#hubTitle {font-size:23px;font-weight:600;color:#eaf0f8;}
QLabel#formTitle {font-size:15px;font-weight:600;color:#eaf0f8;}
QLabel#fieldCaption {font-size:11px;color:#a0b1c8;}
QListWidget#recentProjects {background:transparent;border:0;}
QListWidget#recentProjects::item {padding:12px 0;border-bottom:1px solid #283a50;}
QListWidget#recentProjects::item:selected {background:#203b5a;color:#f0f6ff;}
QPushButton#moduleChoice {text-align:left;padding:10px 12px;border-width:2px;border-style:solid;min-height:20px;max-height:20px;}
QPushButton#moduleChoice:checked {border-width:2px;background:#223f61;border-color:#688ab4;color:#f0f6ff;}
QFrame#hubDivider {background:#293b52;max-height:1px;}
"""

class ProjectHub(QWidget):
    create_requested = Signal(str, str, str)
    open_requested = Signal(str)
    browse_requested = Signal()

    def __init__(self, default_parent, parent=None):
        super().__init__(parent)
        self.setObjectName('projectHub')
        self.setStyleSheet(HUB_STYLE)
        self.module = 'insar'
        root = Path(sys._MEIPASS) if getattr(sys, 'frozen', False) else Path(__file__).resolve().parents[2]
        self.earth_hero = QPixmap(str(root/'assets/welcome-sentinel1.jpg'))
        self.nisar_hero = QPixmap(str(root/'assets/welcome-nisar.jpg'))
        self.hero = self.earth_hero
        self.setMinimumSize(960, 620)
        outer = QHBoxLayout(self); outer.setContentsMargins(0, 0, 0, 0); outer.setSpacing(0)
        scene = QVBoxLayout(); scene.setContentsMargins(40, 36, 32, 36)
        brand = QLabel('Satellite Studio'); brand.setObjectName('hubBrand'); scene.addWidget(brand)
        scene.addStretch()
        self.scene_label = QLabel('Sentinel-1'); self.scene_label.setObjectName('sceneLabel'); scene.addWidget(self.scene_label)
        version = QLabel('Version  '+VERSION); version.setObjectName('hubVersion'); scene.addWidget(version)
        outer.addLayout(scene, 1)
        panel = QWidget(); panel.setObjectName('hubPanel'); panel.setFixedWidth(410)
        panel_layout = QVBoxLayout(panel); panel_layout.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea(); scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        content = QWidget(); content.setObjectName('hubContent'); content.setMinimumHeight(730)
        form = QVBoxLayout(content); form.setContentsMargins(28, 34, 28, 24); form.setSpacing(12)
        title = QLabel('Projects'); title.setObjectName('hubTitle'); form.addWidget(title); form.addSpacing(14)
        heading = QLabel('New project'); heading.setObjectName('formTitle'); form.addWidget(heading)
        modes = QHBoxLayout(); self.mode_group = QButtonGroup(self); self.mode_buttons = {}
        for module, text in [('insar', 'Sentinel-1')]:
            button = QPushButton(text); button.setObjectName('moduleChoice'); button.setFixedHeight(44); button.setCheckable(True)
            button.clicked.connect(lambda checked=False, m=module: self.select_module(m))
            self.mode_group.addButton(button); self.mode_buttons[module] = button; modes.addWidget(button)
        self.mode_buttons['insar'].setChecked(True); form.addLayout(modes)
        self.nisar_card = QFrame(); self.nisar_card.setObjectName('nisarCard')
        nisar_layout = QVBoxLayout(self.nisar_card); nisar_layout.setContentsMargins(0,0,0,0)
        self.nisar_mode = QPushButton('NISAR  ·  곧 출시'); self.nisar_mode.setObjectName('moduleChoice'); self.nisar_mode.setFixedHeight(44); self.nisar_mode.setEnabled(False)
        self.nisar_mode.setToolTip('Coming soon. NISAR projects are not available in Version 1.0.')
        nisar_layout.addWidget(self.nisar_mode)
        form.addWidget(self.nisar_card)
        label = QLabel('Project name'); label.setObjectName('fieldCaption'); form.addWidget(label)
        self.name = QLineEdit(); self.name.setPlaceholderText('Coastal Monitoring'); self.name.setMaxLength(100); form.addWidget(self.name)
        label = QLabel('Location'); label.setObjectName('fieldCaption'); form.addWidget(label)
        row = QHBoxLayout()
        self.location = QLineEdit(str(default_parent)); self.location.setCursorPosition(0)
        self.location.setToolTip('A new folder with the project name is created here.'); row.addWidget(self.location)
        browse = QPushButton('…'); browse.setFixedWidth(36); browse.setAccessibleName('Choose project location')
        browse.clicked.connect(self.choose_parent); row.addWidget(browse); form.addLayout(row)
        self.destination = QLabel(); self.destination.setObjectName('fieldCaption'); self.destination.setWordWrap(True); form.addWidget(self.destination)
        self.message = QLabel(); self.message.setWordWrap(True); self.message.setStyleSheet('color:#f1a69a;font-size:11px;'); form.addWidget(self.message)
        self.create = QPushButton('Create Project'); self.create.setObjectName('primary'); self.create.setDefault(True)
        self.create.clicked.connect(self.submit); form.addWidget(self.create)
        self.name.returnPressed.connect(self.submit)
        self.name.textChanged.connect(self.validate); self.location.textChanged.connect(self.validate)
        form.addSpacing(12)
        divider = QFrame(); divider.setObjectName('hubDivider'); divider.setFixedHeight(1); form.addWidget(divider)
        recent_header = QHBoxLayout()
        recent_heading = QLabel('Recent'); recent_heading.setObjectName('formTitle'); recent_header.addWidget(recent_heading)
        recent_header.addStretch()
        existing = QPushButton('Open…'); existing.setToolTip('Open an existing project'); existing.clicked.connect(self.browse_requested)
        recent_header.addWidget(existing); form.addLayout(recent_header)
        self.recent = QListWidget(); self.recent.setObjectName('recentProjects'); self.recent.setMinimumHeight(130)
        self.recent.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.recent.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self._recent_path = None
        self._recent_open_timer = QTimer(self)
        self._recent_open_timer.setSingleShot(True)
        self._recent_open_timer.timeout.connect(self._dispatch_recent)
        self.recent.itemActivated.connect(self.open_item)
        self.recent.setToolTip('Double-click a project, or select it and press Enter.')
        form.addWidget(self.recent, 1)
        scroll.setWidget(content); panel_layout.addWidget(scroll); outer.addWidget(panel)
        self.validate()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor('#091323'))
        if not self.hero.isNull():
            # Draw from the original pixels on each resize, never from a scaled cache.
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            scale = max(self.width()/self.hero.width(), self.height()/self.hero.height())
            width, height = self.hero.width()*scale, self.hero.height()*scale
            painter.drawPixmap(QRectF((self.width()-width)/2, (self.height()-height)/2, width, height),
                               self.hero, QRectF(self.hero.rect()))
        shade = QLinearGradient(0, 0, 0, self.height())
        shade.setColorAt(0, QColor(6, 15, 28, 45)); shade.setColorAt(.45, QColor(6, 15, 28, 0))
        shade.setColorAt(1, QColor(6, 15, 28, 175))
        painter.fillRect(self.rect(), shade)
        # Keep attribution visible on the scene, outside the project panel.
        credit_font = painter.font(); credit_font.setPixelSize(11)
        painter.setFont(credit_font); painter.setPen(QColor('#a6b6cb'))
        credit = 'Image: NASA/JPL-Caltech' if self.module == 'nisar' else 'Image: © ESA/ATG medialab'
        painter.drawText(QRectF(40, self.height()-25, self.width()-482, 18),
                         Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, credit)

    def open_item(self, item):
        path = item.data(Qt.ItemDataRole.UserRole)
        if isinstance(path, str) and path and item.flags() & Qt.ItemFlag.ItemIsEnabled:
            self._recent_path = path
            self._recent_open_timer.start(0)

    def _dispatch_recent(self):
        path, self._recent_path = self._recent_path, None
        if path:
            self.open_requested.emit(path)

    def choose_parent(self):
        value = choose_directory(self, 'Project location', self.location.text())
        if value:
            self.location.setText(value)

    def validate(self):
        name = self.name.text(); error = ''
        try:
            validate_project_name(name)
            if not self.location.text().strip() or not Path(self.location.text()).is_absolute():
                raise ValueError('Choose an absolute folder path.')
            if (Path(self.location.text()) / name).exists():
                raise ValueError('This folder already exists. Choose another name or open the project.')
        except ValueError as exc:
            error = str(exc)
        self.create.setEnabled(not error)
        self.destination.setText(str(Path(self.location.text()) / name) if name else '')
        self.message.setText(error if name else '')
        self.message.setVisible(bool(error and name))

    def submit(self):
        self.validate()
        if self.create.isEnabled():
            self.create_requested.emit(self.name.text(), self.location.text(), self.module)


    def select_module(self,module):
        if module != 'insar':return False
        self.module='insar';self.mode_buttons['insar'].setChecked(True)
        self.hero=self.earth_hero;self.scene_label.setText('Sentinel-1');self.update()
        return True

    def set_recent(self, entries):
        self.recent.clear()
        for name, path, available in entries:
            try:
                module = json.loads(Path(path).read_text(encoding='utf-8')).get('module', 'insar')
            except (OSError, ValueError):
                module = 'insar'
            if module != 'insar':continue
            label = 'Sentinel-1'
            item = QListWidgetItem(f'{name}\n{label}  ·  {Path(path).parent}')
            item.setData(Qt.ItemDataRole.UserRole, path); item.setToolTip(path)
            if not available:
                item.setText(f'{name}\nMissing / unavailable  ·  {Path(path).parent}')
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEnabled)
            self.recent.addItem(item)
        if not entries:
            item = QListWidgetItem('No recent projects'); item.setFlags(Qt.ItemFlag.NoItemFlags); self.recent.addItem(item)
