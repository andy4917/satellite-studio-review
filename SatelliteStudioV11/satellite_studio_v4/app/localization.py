"""V4 localization over the preserved legacy language service.

``install(window)`` is idempotent. Call ``window.v4_localization.refresh()``
after binding a project. Newly added V4 panels may implement set_language(code).
Canonical getters, item data, indices, paths and editable values stay unchanged.
"""
from __future__ import annotations

import html
import re
from string import Formatter
from types import MethodType
from weakref import WeakKeyDictionary

from PySide6.QtCore import QObject, Qt, QSize, QRect, QPersistentModelIndex
from PySide6.QtGui import QAction, QFontMetrics
from PySide6.QtWidgets import (QWidget, QLabel, QAbstractButton, QGroupBox, QMenu,
    QLineEdit, QComboBox, QTabBar, QTabWidget, QListWidget, QPlainTextEdit, QTextEdit,
    QProgressBar, QSpinBox, QDoubleSpinBox)
from shiboken6 import isValid
from satellite_studio_v4.input.language import native, ROLE, LITERAL_ROLE, write_model_data
from .localization_catalog import KO_EN, EN_KO
from .workspace_locale import translate_workspace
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

# Match the whole status before the legacy word translator. Captured IDs, paths and
# externally supplied error details are literal even when they contain UI words.
_RESEARCH_STATUSES = (
    ('Download Selected Ready Jobs ({n})', '선택한 다운로드 가능 작업 받기 ({n})'),
    ('Select All Shown ({n})', '표시된 작업 전체 선택 ({n})'),
    ('Erase Selected Records ({n})', '선택한 기록 지우기 ({n})'),
    ('Displaying {n} ASF results…', 'ASF 응답 {n}건을 표에 표시하는 중…'),
    ('{n} results. Select one reference scene to find its ASF baseline stack.',
     '검색 결과 {n}건. 기준 장면 하나를 선택하면 SBAS 스택을 찾을 수 있습니다.'),
    ('{n} results. Select one reference scene to find its ASF baseline stack. Result limit reached. Refine the filters or increase the limit.',
     '검색 결과 {n}건. 기준 장면 하나를 선택하면 SBAS 스택을 찾을 수 있습니다. 결과 상한에 도달했습니다. 검색 조건이나 결과 상한을 조정하세요.'),
    ('{n} compatible scenes. Select scenes to create interferograms or download raw sources. See stack observations for {m} excluded entries.',
     '호환 장면 {n}건. 장면을 선택해 간섭쌍을 만들거나 원본을 내려받을 수 있습니다. 제외된 {m}건은 스택 관측 내역에서 확인하세요.'),
    ('{n} candidate pairs · {m} unique sources · {p} connected components · {q} isolated scenes · {r} outside chosen channel. Processing progress and result downloads appear in InSAR Jobs.',
     '간섭쌍 후보 {n}개 · 원본 장면 {m}개 · 연결 그룹 {p}개 · 고립 장면 {q}개 · 선택 채널 밖의 장면 {r}개. InSAR 작업 상태에서 진행 상황과 다운로드를 확인하세요.'),
    ('ASF account verified · {payload}', 'ASF 계정 확인됨 · {payload}'),
    ('Checking HyP3 account, credit cost and {n} job definitions…', 'HyP3 계정, 예상 크레딧 및 작업 {n}건 확인 중…'),
    ('{n} pairs prepared. Sign in through Search / Processing; submission will continue after login.',
     '간섭쌍 {n}개 준비 완료. 검색 / 처리에서 로그인하면 제출 절차를 계속합니다.'),
    ('Submitting pairs {n}–{m} of {p} to ASF…', 'ASF에 전체 {p}개 중 {n}~{m}번 간섭쌍 제출 중…'),
    ('{n} InSAR jobs submitted to ASF. Status refreshes every 30 seconds. Download is enabled when result ZIPs are ready.',
     'ASF에 InSAR 작업 {n}건을 제출했습니다. 상태는 30초마다 갱신되며 ZIP이 준비되면 다운로드할 수 있습니다.'),
    ('{n} files queued for download. Open Downloads for live progress, Pause / Resume and Refresh.',
     '파일 {n}개를 다운로드 대기열에 추가했습니다. 다운로드 탭에서 진행 확인, 일시 정지, 재개 및 새로 고침을 할 수 있습니다.'),
    ('{n} / {m} files complete and verified.', '파일 {m}개 중 {n}개 다운로드 및 검증 완료.'),
    ('{n} / {m} files complete and verified. All downloads complete.', '파일 {m}개 중 {n}개 다운로드 및 검증 완료. 모든 다운로드를 마쳤습니다.'),
    ('File verification finished: {n} valid, {m} missing or invalid.', '파일 검증 완료 · 유효 {n}개, 누락 또는 오류 {m}개.'),
    ('Saved files checked: {n} missing or invalid. Refresh Local Files runs a full integrity check.',
     '저장 파일 확인 완료 · 누락 또는 오류 {n}개. 전체 무결성 검사는 로컬 파일 새로 고침에서 실행하세요.'),
    ('{n} records erased from this list. Saved files are kept. Right-click to restore.',
     '목록에서 기록 {n}개를 숨겼습니다. 저장된 파일은 유지됩니다. 오른쪽 클릭으로 복원하세요.'),
    ('{n} finished records erased from this PC list. ASF jobs and saved files are kept. Right-click to restore.',
     '이 PC의 목록에서 완료 기록 {n}개를 숨겼습니다. ASF 작업과 저장 파일은 유지됩니다. 오른쪽 클릭으로 복원하세요.'),
    ('Save {n} selected products in a new folder on a common grid.', '선택한 제품 {n}개를 공통 격자에 맞춰 새 폴더에 저장합니다.'),
    ('Download could not start: {payload}', '다운로드를 시작하지 못했습니다: {payload}'),
    ('Nothing submitted: {payload}', '제출을 중단했습니다: {payload}'),
    ('Account verified; job sync failed. {payload}', '계정을 확인했으나 작업 동기화에 실패했습니다. {payload}'),
    ('Account sync failed; previous results retained. {payload}', '계정 동기화에 실패해 이전 결과를 유지합니다. {payload}'),
    ('Submission stopped; some jobs may have been accepted. Refresh Status / check Vertex. No automatic repeat was sent. {payload}',
     '제출을 중단했습니다. 일부 작업은 접수됐을 수 있으므로 ASF 상태 또는 Vertex를 확인하세요. 자동으로 재제출하지 않았습니다. {payload}'),
    ('Local file check failed: {payload}', '로컬 파일 검사 실패: {payload}'),
    ('Extraction failed: {payload}', '압축 해제 실패: {payload}'),
    ('Pair plan saved: {payload}', '간섭쌍 계획 저장 완료: {payload}'),
    ('Could not read the download history. Restore the original file and reopen the project. {payload}',
     '다운로드 기록을 읽을 수 없어 원본을 보존했습니다. 파일을 복구한 뒤 프로젝트를 다시 여세요. {payload}'),
    ('Selected product search area  {payload}', '선택한 자료의 검색 범위  {payload}'),
    ('Saved project search area  {payload}', '현재 프로젝트의 저장 범위  {payload}'),
)


def _research_patterns(code):
    rules = []
    for english, korean in _RESEARCH_STATUSES:
        source, target = (korean, english) if code == 'en' else (english, korean)
        parts = []
        for literal, field, _, _ in Formatter().parse(source):
            parts.append(re.escape(literal))
            if field:
                pattern = r'.+' if field == 'payload' else r'[\d,]+'
                parts.append(f'(?P<{field}>{pattern})')
        rules.append((source.partition('{')[0], re.compile(''.join(parts)), target))
    return rules


_RESEARCH_PATTERNS = {code: _research_patterns(code) for code in ('ko', 'en')}


def translate(value, code, fallback=None, protected=()):
    """Translate reviewed complete text/templates; leave template payloads literal."""
    if not isinstance(value, str) or not value or code not in ('ko', 'en','ja'):
        return value
    if value in protected:
        return value
    from .ui_messages import reviewed
    direct = reviewed(value, code)
    if direct is not None:
        return direct
    if code == 'ja' and (value.startswith('# ') or '\nmintpy.' in value):
        help_text = translate_workspace(value, code)
        if help_text is not None:
            return help_text
    from .analysis_captions import render
    specific=render(value,code)
    if specific is not None:return specific
    from .interface_locale import catalog_text
    if code=='ja':
        direct=catalog_text(value,'ja')
        if direct is not None:return direct
        english=translate(value,'en',protected=protected)
        mapped = reviewed(english, 'ja') or catalog_text(english, 'ja')
        if mapped:
            return mapped
        if match := re.fullmatch(r'(\d{2}    )(.+)', english):
            target = reviewed(match[2], 'ja') or catalog_text(match[2], 'ja')
            if target:
                return match[1] + target
        # Translate the description of a result without editing its filename.
        if '  —  ' in english:
            description, filename = english.split('  —  ', 1)
            return (catalog_text(description, 'ja') or description) + '  —  ' + filename
        if english.endswith(' · Original · No additional display mask'):
            prefix = english[:-len(' · Original · No additional display mask')]
            if prefix.startswith('Shift+drag for area statistics'):
                prefix = 'Shift+ドラッグで範囲の統計   |   クリックで地点の時系列'
            return (reviewed(prefix, 'ja') or prefix) + ' · 元データ・追加表示マスクなし'
        return english
    specialized = translate_workspace(value, code)
    if specialized is not None:
        return specialized
    mapping = KO_EN if code == 'en' else EN_KO
    stripped = value.strip()
    legacy = LEGACY_KO_EN if code == 'en' else LEGACY_EN_KO
    if stripped not in mapping and stripped in legacy:
        return value.replace(stripped, legacy[stripped], 1)
    if stripped in mapping:
        return value.replace(stripped, mapping[stripped], 1)
    for prefix, pattern, target in _RESEARCH_PATTERNS[code]:
        if stripped.startswith(prefix) and (match := pattern.fullmatch(stripped)):
            return value.replace(stripped, target.format(**match.groupdict()), 1)
    for prefix, pattern, _ in _RESEARCH_PATTERNS['ko' if code=='en' else 'en']:
        if stripped.startswith(prefix) and pattern.fullmatch(stripped):
            return value
    # The search timer appends elapsed time to the current result or progress message.
    if elapsed := re.fullmatch(r'(.+) · (?:(\d+) s elapsed|(\d+)초 경과)', stripped):
        payload = translate(elapsed[1], code, fallback, protected)
        count = elapsed[2] or elapsed[3]
        return payload + (f' · {count}초 경과' if code == 'ko' else f' · {count} s elapsed')
    # Do not turn canonical text already in the selected language into a partial
    # legacy translation of a known phrase.
    if (stripped in (EN_KO if code == 'en' else KO_EN)
            or stripped in (LEGACY_EN_KO if code == 'en' else LEGACY_KO_EN)):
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
    direct=catalog_text(value,code)
    if direct is not None:return direct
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
        switcher = getattr(self.window, 'project_switcher', None)
        if switcher is not None:
            switcher.setProperty('localeKeep', True)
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
                if not isinstance(raw, str) or index.data(LITERAL_ROLE):
                    continue
                record = model.data(index, ROLE)
                source = record[0] if isinstance(record, list) and len(record) == 2 and record[1] == raw else raw
                # UI choices use only the reviewed catalog, without fuzzy word
                # translation of arbitrary scientific identifiers.
                rendered = translate(source, self.language.lang, protected=self.language.protected)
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
                    setter('en' if self.language.lang=='ja' and type(panel).__name__ not in ('PlateComparePanel','CloudView','Legend','ResultCatalog','SpatialWorkflow') else self.language.lang)
                if type(panel).__name__ == 'CheckStatusPanel':
                    panel.issues_view.setProperty('localeKeep', True)
                    panel.issues_view.setProperty('localeRawContent', True)
                    self._raw_widgets.add(panel.issues_view)
                    self._checks(panel)
                if type(panel).__name__ == 'CloudView':
                    self._cloud(panel)
            for obj in [self.window, *widgets, *actions]:
                if not isValid(obj):continue
                figure=getattr(obj,'figure',None)
                if figure is not None and getattr(figure,'canvas',None) is obj:
                    from .analysis_captions import figure_text
                    if figure_text(figure,self.language):obj.draw_idle()
                if hasattr(obj,'horizontalHeaderItem') and not obj.property('localeRawContent'):
                    for col in range(obj.columnCount()):
                        header=obj.horizontalHeaderItem(col)
                        if header is None:continue
                        raw=header.text();prior=header.data(ROLE)
                        source=prior[0] if prior and raw==prior[1] else raw
                        shown=self.language.text(source)
                        if raw!=shown:
                            header.setData(ROLE,[source,shown])
                            header.setText(shown)
                if isinstance(obj,QComboBox):
                    self._property(obj,'placeholderText','setPlaceholderText')
                if obj in self._raw_widgets or obj.property('localeRawContent'):
                    if obj.property('localePresentationToolTip'):
                        self._property(obj,'toolTip','setToolTip')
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
                if (isinstance(obj, QComboBox) and obj.objectName() != 'languageSelector'
                        and obj is not getattr(self.window, 'project_switcher', None)):
                    self._choices(obj)
                if isinstance(obj, QListWidget) and obj.objectName() == 'studioRunHistory' and obj.count() == 1:
                    item = obj.item(0)
                    if item.data(Qt.ItemDataRole.UserRole) is None:
                        item.setText(self.language.text('저장된 실행 없음'))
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
