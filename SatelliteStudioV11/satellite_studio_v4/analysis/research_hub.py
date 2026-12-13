"""One research entry point for the existing ASF and ASTER workspaces.

Provider selection only changes the visible page. Authentication, searches,
processing requests and downloads remain explicit actions in their original UI.
"""
from PySide6.QtCore import QObject, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QApplication, QWidget, QVBoxLayout, QHBoxLayout,
                               QLabel, QComboBox, QPushButton, QStackedWidget)
from shiboken6 import isValid

from .acquisition import asf_browser_url, earthdata_browser_url


class ResearchLabels(QObject):
    """Update these reviewed labels once when the user changes language."""

    def __init__(self, root):
        super().__init__(root)
        self.entries = []
        self.language = None
        self.bind_language()
        # A panel can be made before the window has installed its language menu.
        QTimer.singleShot(0, self.bind_language)

    def code(self):
        app = QApplication.instance()
        reference = getattr(app, '_studio_language', None)
        language = reference() if reference else None
        return getattr(language, 'lang', 'en') if language and isValid(language) else 'en'

    def text(self, english, korean):
        code = self.code()
        if code == 'ja':
            from satellite_studio_v4.app.localization import translate
            return translate(english, code)
        return korean if code == 'ko' else english

    def add(self, obj, setter, english, korean):
        obj.setProperty('localeKeep', True)
        self.entries.append((obj, setter, english, korean))
        getattr(obj, setter)(self.text(english, korean))
        return obj

    def bind_language(self):
        app = QApplication.instance()
        reference = getattr(app, '_studio_language', None)
        language = reference() if reference else None
        if language and isValid(language) and language is not self.language:
            self.language = language
            language.changed.connect(self.refresh)
        self.refresh()

    def refresh(self, *_):
        for obj, setter, english, korean in self.entries:
            if isValid(obj):
                getattr(obj, setter)(self.text(english, korean))
        root = self.parent()
        if isValid(root) and hasattr(root, 'refresh_research_labels'):
            root.refresh_research_labels()


class ResearchHub(QWidget):
    provider_changed = Signal(str)

    def __init__(self, project, asf, terrain, parent=None):
        super().__init__(parent)
        self.project = project
        self.asf = asf
        self.terrain = terrain
        self.labels = ResearchLabels(self)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        row = QHBoxLayout()
        label = self.labels.add(QLabel(), 'setText', 'Data source', '자료 제공처')
        row.addWidget(label)
        self.provider = QComboBox()
        self.provider.setObjectName('v3ResearchProvider')
        self.provider.setProperty('localeKeep', True)
        self.provider.addItem('ASF Vertex', 'asf')
        self.provider.addItem('ASTER GDEM / NASA Earthdata', 'aster')
        self.provider.setMinimumWidth(250)
        row.addWidget(self.provider)
        row.addStretch(1)
        self.website = self.labels.add(QPushButton(), 'setText', 'Open website', '웹사이트 열기')
        self.website.clicked.connect(self.open_website)
        row.addWidget(self.website)
        layout.addLayout(row)
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        self.summary.setProperty('localeKeep', True)
        layout.addWidget(self.summary)
        self.pages = QStackedWidget()
        self.pages.addWidget(asf)
        self.pages.addWidget(terrain)
        layout.addWidget(self.pages, 1)
        self.provider.currentIndexChanged.connect(self._selected)
        saved = project.data.get('v3', {}).get('research_provider', 'asf')
        self.show_provider(saved if saved in ('asf', 'aster') else 'asf', persist=False)
        self.labels.refresh()

    def show_provider(self, code, *, persist=True):
        index = self.provider.findData(code)
        if index < 0:
            raise ValueError('Unknown research provider: ' + str(code))
        previous = self.provider.blockSignals(True)
        self.provider.setCurrentIndex(index)
        self.provider.blockSignals(previous)
        self.pages.setCurrentIndex(index)
        self.refresh_research_labels()
        if persist:
            state = self.project.data.setdefault('v3', {})
            if state.get('research_provider') != code:
                state['research_provider'] = code
                self.project.save()
        self.provider_changed.emit(code)

    def _selected(self, index):
        self.show_provider(self.provider.itemData(index))

    def refresh_research_labels(self):
        if not hasattr(self, 'summary'):
            return
        if self.provider.currentData() == 'aster':
            english = 'ASTER terrain · search tiles, download the DEM, then view it in the separate ASTER Terrain page.'
            korean = 'ASTER 지형 · 타일 검색과 DEM 다운로드 후 별도 ASTER 지형 메뉴에서 확인합니다.'
        else:
            english = 'ASF satellite data · search ascending and descending acquisitions separately. Vertex also provides its full satellite catalogue.'
            korean = 'ASF 위성 자료 · 상승·하강 관측을 각각 검색합니다. Vertex에서 전체 위성 목록도 선택할 수 있습니다.'
        self.summary.setText(self.labels.text(english, korean))

    def open_website(self):
        if self.provider.currentData() == 'aster':
            try:
                area = self.terrain.get_bbox()
            except ValueError:
                area = None
            url = earthdata_browser_url(area)
        else:
            url = asf_browser_url()
        return QDesktopServices.openUrl(QUrl(url))
