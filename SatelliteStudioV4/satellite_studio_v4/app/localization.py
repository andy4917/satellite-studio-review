"""V4 localization over the preserved legacy language service.

``install(window)`` is idempotent. Call ``window.v4_localization.refresh()``
after binding a project. Newly added V4 panels may implement set_language(code).
Canonical getters, item data, indices, paths and editable values stay unchanged.
"""
from __future__ import annotations

import html
import re
from types import MethodType
from weakref import WeakKeyDictionary

from PySide6.QtCore import QObject, Qt, QSize, QRect, QPersistentModelIndex
from PySide6.QtGui import QAction, QFontMetrics
from PySide6.QtWidgets import (QWidget, QLabel, QAbstractButton, QGroupBox, QMenu,
    QLineEdit, QComboBox, QTabBar, QTabWidget, QListWidget, QPlainTextEdit, QTextEdit,
    QProgressBar, QSpinBox, QDoubleSpinBox)
from shiboken6 import isValid
from satellite_studio_v4.input.language import native, ROLE, write_model_data
from .localization_catalog import KO_EN, EN_KO
from satellite_studio_v4.input.locale_catalog import KO_EN as LEGACY_KO_EN, EN_KO as LEGACY_EN_KO


# Templates only capture literal payloads. Never translate a captured filename,
# user name, identifier, date, number or unit by word replacement.
_TEMPLATES = (
    (r'검증 준비 완료 · ([\d,]+)개 간섭쌍 · ([\d,]+)개 관측일', 'READY TO VALIDATE · {0} pairs · {1} acquisition dates',
     r'READY TO VALIDATE · ([\d,]+) pairs · ([\d,]+) acquisition dates', '검증 준비 완료 · {0}개 간섭쌍 · {1}개 관측일'),
    (r'입력 범위 ([\d,]+)개, 서로 다른 윤곽 ([\d,]+)개\. 동일한 윤곽은 정확히 겹칩니다\.', '{0} input footprints, {1} distinct outlines. Identical outlines overlap exactly.',
     r'([\d,]+) input footprints, ([\d,]+) distinct outlines\. Identical outlines overlap exactly\.', '입력 범위 {0}개, 서로 다른 윤곽 {1}개. 동일한 윤곽은 정확히 겹칩니다.'),
    (r'선택 영역: 원본 격자 ([\d,]+) × ([\d,]+)개\. 주황색 윤곽은 원본 격자로 변환한 실제 저장 범위입니다\. 저장 후 데이터 검사를 실행하세요\.', 'Selected: {0} × {1} source pixels. Orange outline is the exact saved crop after conversion to the source grid. Save, then run Check Data.',
     r'Selected: ([\d,]+) × ([\d,]+) source pixels\. Orange outline is the exact saved crop after conversion to the source grid\. Save, then run Check Data\.', '선택 영역: 원본 격자 {0} × {1}개. 주황색 윤곽은 원본 격자로 변환한 실제 저장 범위입니다. 저장 후 데이터 검사를 실행하세요.'),
    (r'자동 저장 위치  (.+)', 'Storage location  {0}', r'Storage location  (.+)', '자동 저장 위치  {0}'),
    (r'저장 위치  (.+)', 'Storage location  {0}', r'Storage location  (.+)', '저장 위치  {0}'),
    (r'현재 파일  (.+)', 'Current file  {0}', r'Current file  (.+)', '현재 파일  {0}'),
    (r'확인된 궤도  (.+)', 'Confirmed orbit  {0}', r'Confirmed orbit  (.+)', '확인된 궤도  {0}'),
    (r'([\d,]+)개 작업물  ·  ([\d,]+)개 프로젝트', '{0} runs  ·  {1} projects', r'([\d,]+) runs  ·  ([\d,]+) projects', '{0}개 작업물  ·  {1}개 프로젝트'),
    (r'간섭쌍 ([\d,]+)개 · 관측일 ([\d,]+)개 · (.*)', '{0} pairs · {1} acquisition dates · {2}', r'([\d,]+) pairs · ([\d,]+) acquisition dates · (.*)', '간섭쌍 {0}개 · 관측일 {1}개 · {2}'),
    (r'확인사항 ([\d,]+)건 · MintPy 검증 필요', '{0} findings · MintPy validation required', r'([\d,]+) findings · MintPy validation required', '확인사항 {0}건 · MintPy 검증 필요'),
    (r'검사 정보 ([\d,]+)건', '{0} check findings', r'([\d,]+) check findings', '검사 정보 {0}건'),
    (r'엔진 실행 오류 · ([\d,]+)건', 'Engine execution errors · {0}', r'Engine execution errors · ([\d,]+)', '엔진 실행 오류 · {0}건'),
    (r'분석 시작 전 수정 필요 · ([\d,]+)건', 'Corrections required before analysis · {0}', r'Corrections required before analysis · ([\d,]+)', '분석 시작 전 수정 필요 · {0}건'),
    (r'([\d,]+) / ([\d,]+) 확인', '{0} / {1} checked', r'([\d,]+) / ([\d,]+) checked', '{0} / {1} 확인'),
    (r'관측 그룹 ([\d,]+)', 'Observation group {0}', r'Observation group ([\d,]+)', '관측 그룹 {0}'),
    (r'선택 지점 · 행 (\d+), 열 (\d+) · 시계열 (.*?) · (.*?) · 별도 품질 마스크 미적용',
     'Selected point · row {0}, column {1} · time series {2} · {3} · no separate quality mask applied',
     r'Selected point · row (\d+), column (\d+) · time series (.*?) · (.*?) · no separate quality mask applied',
     '선택 지점 · 행 {0}, 열 {1} · 시계열 {2} · {3} · 별도 품질 마스크 미적용'),
    (r'선택 영역 · 유효 ([\d,]+) 격자 · 평균 (.*?) · 최소 (.*?) · 최대 (.*?) · 차이 (.*?) · 별도 품질 마스크 미적용',
     'Selected area · {0} valid cells · mean {1} · min {2} · max {3} · range {4} · no separate quality mask applied',
     r'Selected area · ([\d,]+) valid cells · mean (.*?) · min (.*?) · max (.*?) · range (.*?) · no separate quality mask applied',
     '선택 영역 · 유효 {0} 격자 · 평균 {1} · 최소 {2} · 최대 {3} · 차이 {4} · 별도 품질 마스크 미적용'),
)
_PREFIXES = {
    'MintPy 산출물 · ': 'MintPy outputs · ',
    '파일 표시 오류: ': 'File display error: ',
    '자동 저장 완료 · ': 'Autosaved · ', '자동 저장 실패 · ': 'Autosave failed · ',
    '작업 저장 실패 · ': 'Save work failed · ',
    'V4 기본 설치: ': 'V4 default installation: ', '설치 로그: ': 'Installation log: ',
    '검증 로그: ': 'Validation log: ', '엔진 설치 로그: ': 'Engine installation log: ',
    '등록된 진단 마스크: ': 'Registered diagnostic mask: ', '목록 읽기 실패 · ': 'Library read failed · ',
    'GeoTIFF 저장 완료 · ': 'GeoTIFF saved · ', 'Google Earth용 범위 저장 완료 · ': 'Google Earth extent saved · ',
    'V4 복사본을 열었습니다 · ': 'Opened the V4 copy · ', '저장된 품질 기록 · ': 'Saved quality record · ',
    '엔진 설치 또는 검증에 실패했습니다: ': 'Engine installation or validation failed: ',
    '엔진 Python 실행 파일을 찾을 수 없습니다: ': 'Engine Python executable not found: ',
    '엔진 브리지 리소스가 누락되었습니다: ': 'Engine bridge resources are missing: ',
}


def translate(value, code, fallback=None, protected=()):
    """Translate reviewed complete text/templates; leave template payloads literal."""
    if not isinstance(value, str) or not value or code not in ('ko', 'en'):
        return value
    if value in protected:
        return value
    mapping = KO_EN if code == 'en' else EN_KO
    stripped = value.strip()
    legacy = LEGACY_KO_EN if code == 'en' else LEGACY_EN_KO
    if stripped not in mapping and stripped in legacy:
        return value.replace(stripped, legacy[stripped], 1)
    if stripped in mapping:
        return value.replace(stripped, mapping[stripped], 1)
    # Do not turn canonical text already in the selected language into a partial
    # legacy translation of a known phrase.
    if stripped in (EN_KO if code == 'en' else KO_EN):
        return value
    # Result selectors mix a literal filename with a reviewed description.
    # Translate only that description, retaining the path and scientific identifier.
    if '  —  ' in value:
        description, filename = value.split('  —  ', 1)
        return translate(description, code, protected=protected) + '  —  ' + filename
    if ' · ' in value:
        payload, description = value.rsplit(' · ', 1)
        translated = translate(description, code, protected=protected)
        if translated != description:
            return translate(payload, code, fallback, protected) + ' · ' + translated
    for ko, en in (('지도 좌표 — ', 'Map Coordinates — '),
                   ('자료: ', 'Data: '), ('지도: ', 'Map: '), ('그림: ', 'Figure: '),
                   ('보고서: ', 'Report: '), ('텍스트: ', 'Text: '),
                   ('표: ', 'Table: '), ('결과: ', 'Result: ')):
        before, after = (ko, en) if code == 'en' else (en, ko)
        if value.startswith(before):
            tail=value[len(before):]
            return after + (translate(tail,code,protected=protected) if en=='Map Coordinates — ' else tail)
    for korean, english, en_pattern, ko_format in _TEMPLATES:
        match = re.fullmatch(korean if code == 'en' else en_pattern, value, re.DOTALL)
        if match:
            return (english if code == 'en' else ko_format).format(*match.groups())
    prefixes = _PREFIXES if code == 'en' else {v: k for k, v in _PREFIXES.items()}
    for before, after in prefixes.items():
        if value.startswith(before):
            return after + value[len(before):]
    if '\n' in value:
        output = []
        for line in value.splitlines(keepends=True):
            body = line.rstrip('\r\n')
            output.append(translate(body, code, fallback, protected) + line[len(body):])
        return ''.join(output)
    if fallback:
        return fallback(value)
    return value


class Localization(QObject):
    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.language = window.language
        self._refreshing = False
        self._panel_codes = WeakKeyDictionary()
        self._check_stamps = WeakKeyDictionary()
        self._choice_states = WeakKeyDictionary()
        self._text_cache = {}
        self._original_apply = self.language.apply
        self._original_text = self.language.text
        self._raw_widgets = set()
        owner = self

        def text(language, value):
            if not isinstance(value,str) or not value:return value
            key=(language.lang,language.revision,value)
            if key not in owner._text_cache:
                if len(owner._text_cache)>=4096:owner._text_cache.clear()
                owner._text_cache[key]=translate(value, language.lang, owner._original_text, language.protected)
            return owner._text_cache[key]

        def apply(language):
            owner._prepare_literals()
            owner._original_apply()
            owner.refresh(prepared=True)

        self.language.text = MethodType(text, self.language)
        self.language.apply = MethodType(apply, self.language)
        # The existing timer holds its original bound method, so reconnect only
        # that service's callback. Menus and the hub already call self.apply().
        self.language.timer.timeout.disconnect(self._original_apply)
        self.language.timer.timeout.connect(self.refresh_visible)
        self.language.scheduled_apply=self.refresh_visible
        self.language.cache.clear()
        self.language.revision += 1
        self.language.apply()

    def _prepare_literals(self, widgets=None):
        self._raw_widgets.clear()
        # A QComboBox's private popup also exposes its model. Let only the
        # combo owner translate it while signals are blocked; visiting the
        # popup first otherwise emits currentTextChanged during a language switch.
        combos=self.window.findChildren(QComboBox) if widgets is None else (w for w in widgets if isinstance(w,QComboBox))
        for combo in combos:
            combo.view().setProperty('localeKeep', True)
        for _, workspace in getattr(self.window, 'sessions', {}).values():
            cloud = getattr(workspace, 'v4_cloud', None)
            viewer = getattr(workspace, 'viewer', None)
            raw = []
            if cloud is not None:
                raw += [cloud.selection_title, cloud.list, cloud.result_picker]
            if viewer is not None:
                raw += [viewer.dataset]
            plates=getattr(workspace,'v3_plates',None)
            if plates is not None:
                raw += [getattr(plates,name) for name in ('sector_choice','station_choice','group_choice') if hasattr(plates,name)]
            catalog=getattr(workspace,'v4_result_catalog',None)
            if catalog is not None:raw += [catalog.choice]
            for widget in raw:
                if not isValid(widget):
                    continue
                widget.setProperty('localeKeep', True)
                self._raw_widgets.add(widget)
                if isinstance(widget, QComboBox):
                    widget.view().setProperty('localeKeep', True)
                    self._raw_widgets.add(widget.view())

    def _property(self, obj, getter, setter):
        self.language.property_text(obj, getter, setter)

    def _model_state(self,model):
        state=self._choice_states.get(model)
        if state is None:
            state={'dirty':True,'language':None};self._choice_states[model]=state
            def changed(*_):
                state['dirty']=True
                if not self._refreshing and not self.language.busy and not self.language.pending:
                    from PySide6.QtCore import QTimer
                    self.language.pending=True;QTimer.singleShot(0,self.language.scheduled)
            for name in ('dataChanged','modelReset','layoutChanged','rowsInserted','rowsRemoved','rowsMoved',
                         'columnsInserted','columnsRemoved','columnsMoved'):
                getattr(model,name).connect(changed)
        return state

    def _choices(self, obj):
        """DisplayRole only; canonical ROLE preserves currentText semantics."""
        model = obj.model();state=self._model_state(model)
        stamp=(self.language.lang,self.language.revision)
        if not state['dirty'] and state['language']==stamp:return
        blocked = obj.blockSignals(True)
        try:
            for row in range(model.rowCount()):
                index = QPersistentModelIndex(model.index(row, 0))
                if not index.isValid():return
                raw = model.data(index, Qt.DisplayRole)
                if not isinstance(raw, str):
                    continue
                record = model.data(index, ROLE)
                source = record[0] if isinstance(record, list) and len(record) == 2 and record[1] == raw else raw
                # UI choices use only the reviewed catalog, without fuzzy word
                # translation of arbitrary scientific identifiers.
                rendered = translate(source, self.language.lang)
                if rendered != raw:
                    write_model_data(model, index, [source, rendered], ROLE)
                    if not index.isValid():return
                    write_model_data(model, index, rendered, Qt.DisplayRole)
                    if not index.isValid():return
        finally:
            obj.blockSignals(blocked)
        state.update(dirty=False,language=stamp)

    def _tabs(self, bar):
        records = bar.property('_locale_tabs') or {}
        previous=dict(records)
        for index in range(bar.count()):
            raw = native(bar, 'tabText', index)
            record = records.get(str(index))
            source = record[0] if record and raw == record[1] else raw
            rendered = self.language.text(source)
            if raw != rendered:
                bar.setTabText(index, rendered)
            records[str(index)] = [source, rendered]
        if records!=previous:
            bar.setProperty('_locale_tabs', records)
        parent=bar.parentWidget()
        if isinstance(parent, QTabWidget) and parent.property('_locale_tabs')!=records:
            parent.setProperty('_locale_tabs', records)

    def _checks(self, panel):
        """Translate explanations, but retain verbatim engine/check evidence."""
        stamp = (self.language.lang, getattr(panel, '_issue_fingerprint', None))
        if self._check_stamps.get(panel) == stamp:
            return
        self._check_stamps[panel] = stamp
        if not panel.issues:
            return
        tr = self.language.text
        cards = []
        for issue in panel.issues:
            label = {'error': '입력 확인', 'warning': '확인사항', 'info': '검사 정보'}[issue.severity]
            files = '<br>'.join(html.escape(path) for path in issue.files) or tr('보고서에 특정 파일이 지정되지 않았습니다.')
            action = ('<br><b>' + tr('조치 원문') + '</b> ' + html.escape(issue.original_action)) if issue.original_action else ''
            cards.append('<div style="margin-bottom:12px"><b>[' + html.escape(tr(label)) + '] ' + html.escape(tr(issue.title)) +
                '</b><br><b>' + tr('할 일') + '</b> ' + html.escape(tr(issue.action)) +
                '<br><b>' + tr('검사 원문') + '</b> ' + html.escape(issue.message) + action +
                '<br><b>' + tr('관련 파일 / 폴더') + '</b><br>' + files +
                '<br><span style="font-size:11px">' + html.escape(tr(issue.source)) + ' · ' + html.escape(tr(issue.basis)) + '</span></div>')
        panel.issues_view.setHtml('<html><body style="font-size:12px">' + ''.join(cards) + '</body></html>')

    def _cloud(self, cloud):
        state=self._model_state(cloud.list.model())
        stamp=(self.language.lang,self.language.revision)
        if not state['dirty'] and state['language']==stamp:return
        for index in range(cloud.list.count()):
            item = cloud.list.item(index)
            entry = item.data(Qt.UserRole)
            if entry is None:
                continue
            source = cloud.entry_label(entry, 'ko')
            rendered = cloud.entry_label(entry, self.language.lang, self.language.text)
            if native(item, 'text') != rendered:
                item.setData(ROLE, [source, rendered]); item.setText(rendered)
                width = max(100, cloud.list.viewport().width() - 20)
                bounds = QFontMetrics(cloud.list.font()).boundingRect(QRect(0, 0, width, 10000), int(Qt.TextWordWrap), rendered)
                item.setSizeHint(QSize(width, max(120, bounds.height() + 48)))
        state.update(dirty=False,language=stamp)

    def refresh_visible(self):
        """Refresh changed text on the displayed page without walking hidden tools.

        A language switch and project bind still translate every page before it
        is shown. Show/Polish events also call this path, so dynamic text written
        while a page was hidden is translated before its next paint.
        """
        if self._refreshing or self.language.busy or not isValid(self.window):return
        widgets=[obj for obj in self.language.app.allWidgets() if isValid(obj) and obj.isVisible()]
        if not widgets:return
        actions=set(self.window.findChildren(QAction))
        for top in self.language.app.topLevelWidgets():
            if top.isVisible():actions.update(top.findChildren(QAction))
        self._prepare_literals(widgets)
        self._original_apply(objects=[*widgets,*actions])
        # The legacy pass also includes dialogs; V4's kept-label adapter owns
        # only our window and its current visible descendants.
        own=[obj for obj in widgets if obj is self.window or self.window.isAncestorOf(obj)]
        self.refresh(prepared=True,widgets=own,actions=list(actions))

    def refresh(self, prepared=False, widgets=None, actions=None):
        if self._refreshing or not isValid(self.window):
            return
        self._refreshing = True
        try:
            full=widgets is None
            if not prepared:self._prepare_literals(widgets)
            if full:widgets = self.window.findChildren(QWidget)
            if actions is None:actions = self.window.findChildren(QAction)
            panels = [obj for obj in (self.window.findChildren(QObject) if full else widgets)
                      if obj is not self and type(obj).__module__.startswith('satellite_studio_v4.app.')]
            for panel in panels:
                setter = getattr(panel, 'set_language', None)
                if setter is not None and self._panel_codes.get(panel) != self.language.lang:
                    self._panel_codes[panel] = self.language.lang
                    setter(self.language.lang)
                if type(panel).__name__ == 'CheckStatusPanel':
                    panel.issues_view.setProperty('localeKeep', True)
                    panel.issues_view.setProperty('localeRawContent', True)
                    self._raw_widgets.add(panel.issues_view)
                    self._checks(panel)
                if type(panel).__name__ == 'CloudView':
                    self._cloud(panel)
            for obj in [self.window, *widgets, *actions]:
                if not isValid(obj):continue
                if isinstance(obj,QComboBox):
                    self._property(obj,'placeholderText','setPlaceholderText')
                if obj in self._raw_widgets or obj.property('localeRawContent'):
                    continue
                # Legacy translated controls already participate in Language;
                # this pass additionally handles V4's deliberately kept labels.
                for getter, setter in (('windowTitle', 'setWindowTitle'), ('toolTip', 'setToolTip'), ('statusTip', 'setStatusTip')):
                    if hasattr(obj, getter):
                        self._property(obj, getter, setter)
                if isinstance(obj, (QLabel, QAbstractButton, QAction)):
                    self._property(obj, 'text', 'setText')
                if isinstance(obj, (QGroupBox, QMenu)):
                    self._property(obj, 'title', 'setTitle')
                if isinstance(obj, (QLineEdit, QPlainTextEdit, QTextEdit)):
                    self._property(obj, 'placeholderText', 'setPlaceholderText')
                if isinstance(obj,(QSpinBox,QDoubleSpinBox)):
                    for key in ('prefix','suffix','specialValueText'):
                        self._property(obj,key,'set'+key[0].upper()+key[1:])
                if isinstance(obj, QProgressBar):
                    self._property(obj, 'format', 'setFormat')
                if isinstance(obj, QTabBar):
                    self._tabs(obj)
                if isinstance(obj, QComboBox) and obj.objectName() != 'languageSelector':
                    self._choices(obj)
                if isinstance(obj, QListWidget) and obj.objectName() == 'v4Navigation':
                    self._choices(obj)

        finally:
            self._refreshing = False

    def set_language(self, code):
        self.language.set_language(code)


def install(window):
    manager = getattr(window, 'v4_localization', None)
    if manager is None:
        manager = Localization(window)
        window.v4_localization = manager
    else:
        manager.refresh()
    return manager
