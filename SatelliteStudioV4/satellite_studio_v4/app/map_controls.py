"""Compact provider controls reusable in the result drawer and local library."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QWidget, QHBoxLayout, QComboBox, QPushButton, QInputDialog, QLineEdit, QSizePolicy
from .map_canvas import PROVIDERS, google_api_key, set_google_api_key


class ProviderControls(QWidget):
    def __init__(self, canvas, parent=None):
        super().__init__(parent)
        self.canvas = canvas
        layout = QHBoxLayout(self); layout.setContentsMargins(0, 0, 0, 0)
        self.combo = QComboBox()
        for key, label in PROVIDERS: self.combo.addItem(label, key)
        self.combo.setMinimumWidth(0)
        self.combo.setMinimumContentsLength(8)
        self.combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        layout.addWidget(self.combo, 1)
        self.key_button = QPushButton('지도 키')
        self.key_button.setToolTip('Google Maps 공식 API 키 · 이번 실행에만 적용')
        layout.addWidget(self.key_button)
        self.combo.currentIndexChanged.connect(self.change)
        self.key_button.clicked.connect(self.configure_key)
        canvas.provider_changed.connect(self.sync)
        self.sync(canvas.provider)

    def sync(self, provider):
        blocked = self.combo.blockSignals(True)
        self.combo.setCurrentIndex(self.combo.findData(provider))
        self.combo.setToolTip(self.combo.currentText())
        self.combo.blockSignals(blocked)

    def change(self):
        provider = self.combo.currentData()
        if provider == 'google' and not google_api_key():
            self.configure_key()
        if not self.canvas.set_provider(provider): self.sync(self.canvas.provider)

    def configure_key(self):
        key, accepted = QInputDialog.getText(self, 'Google 위성 지도 연결',
            'Map Tiles API를 활성화한 Google Maps Platform 키를 입력하세요.\n'
            'Google 사용량 요금이 적용됩니다. 키는 이번 실행의 메모리에만 보관합니다.\n'
            '재시작 후에는 환경변수 SATELLITE_STUDIO_GOOGLE_MAPS_KEY도 사용할 수 있습니다.',
            QLineEdit.EchoMode.Password)
        if accepted and key.strip():
            set_google_api_key(key)
            self.canvas.session = ''; self.canvas.session_expiry = 0
            self.canvas.set_provider('google')


def add_provider_controls(map_view):
    """Return a QWidget; caller may reparent this into a collapsible tool drawer."""
    existing = getattr(map_view, 'provider_controls', None)
    if existing is not None: return existing
    controls = ProviderControls(map_view.canvas, map_view)
    map_view.provider_controls = controls
    map_view.canvas.attribution_changed.connect(map_view.attribution.setText)
    map_view.attribution.setText(map_view.canvas.attribution())
    map_view.attribution.setWordWrap(True)
    map_view.basemap.setText('배경지도')
    return controls
