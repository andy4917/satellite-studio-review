"""Readable Data Check progress and evidence, separate from engine verdicts.

Issue descriptions are translations of known scanner codes. Unknown messages
remain verbatim; this module never guesses a diagnosis or edits input files.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
import html
import re


@dataclass(frozen=True)
class CheckIssue:
    code: str
    severity: str
    title: str
    action: str
    message: str
    files: tuple[str, ...] = ()
    source: str = '입력 검사'
    basis: str = 'Studio 데이터 관측 · MintPy 실행 결과 아님'
    original_action: str = ''


# These codes and actions come from input_check/scanner.py, network.py and
# satellite_studio_v4.platform/baseline_guard.py. They are not inferred from exception text.
_KNOWN = {
    'NO_SUPPORTED_PAIRS': ('해석할 간섭쌍을 찾지 못했습니다', '다운로드한 HyP3 InSAR ZIP을 전용 폴더에 풀고 다시 검사하세요. RTC·원본 SLC·기존 MintPy 결과는 이 입력 방식의 대상이 아닙니다.'),
    'ARCHIVES_NOT_CHECKED': ('압축파일 본문은 검사하지 않았습니다', '이번 해석에 사용할 ZIP을 별도 입력 폴더에 풀고 다시 검사하세요.'),
    'MULTIPLE_PAIRS_PER_FOLDER': ('한 폴더에 간섭쌍이 여러 개 있습니다', '간섭쌍별로 폴더를 나누고 다시 검사하세요.'),
    'MISSING_METADATA': ('필수 메타데이터 항목이 없습니다', '원문에 표시된 항목을 원본 제공처의 메타데이터와 대조한 뒤 다시 검사하세요.'),
    'INVALID_METADATA': ('메타데이터를 읽거나 해석하지 못했습니다', '표시된 메타데이터 파일과 원문을 확인하고 올바른 원본 자료로 다시 검사하세요.'),
    'MISSING_FILE': ('필수 파일이 없습니다', '표시된 파일이 다운로드·압축 해제 결과에 포함되어 있는지 확인하세요.'),
    'ORBIT_DIRECTION': ('두 관측의 궤도 방향을 확인해야 합니다', 'ReferencePassDirection과 SecondaryPassDirection이 확인 가능한 동일 ASC 또는 DESC인지 확인하세요.'),
    'GRANULE_IDENTITY': ('제품 이름과 관측 식별 정보가 맞지 않습니다', '원문의 관측 ID와 파일명의 버스트·스와스·날짜·편파를 대조하세요.'),
    'GRANULE_DATE': ('관측 날짜 식별 정보가 맞지 않습니다', '원본 관측 ID와 제품의 관측 날짜를 대조하세요.'),
    'RELATIVE_ORBIT': ('상대 궤도 번호가 서로 다릅니다', '기준 관측·후속 관측·제품의 상대 궤도 정보를 확인하세요.'),
    'UNKNOWN_ORBIT': ('상대 궤도 번호를 확인하지 못했습니다', '원본 궤도 메타데이터를 확인하세요. 자료 호환성은 아직 확정되지 않았습니다.'),
    'UNSUPPORTED_PRODUCT': ('제품의 생성 방식과 관측 정보를 확인하지 못했습니다', '제품 원본 메타데이터와 상세 검사 보고서의 자료 종류를 확인하세요.'),
    'MIXED_CONDITIONS': ('서로 다른 처리 조건이 섞여 있습니다', '원문에 표시된 조건이 같은 자료끼리 분리하거나 일관된 조건으로 생성한 제품을 준비하세요.'),
    'MIXED_OBSERVATIONS': ('관측 그룹이 여러 개입니다', '버스트·스와스·편파·궤도 방향이 같은 그룹을 하나의 입력 폴더로 분리하세요.'),
    'INVALID_NETWORK': ('관측 날짜 연결망을 확인해야 합니다', '아래 날짜 연결망 항목에서 중복·날짜 오류·연결되지 않은 관측을 확인하세요.'),
    'STACK_NETWORK': ('저장된 간섭쌍 연결망을 확인해야 합니다', '제외된 간섭쌍을 포함해 전체 및 활성 날짜 연결망을 확인하세요.'),
    'SELECT_PAIR_FOLDER': ('간섭쌍 한 개만 선택되었습니다', '전체 시계열을 검사하려면 자료가 모인 입력 폴더를 선택하세요.'),
    'SINGLE_PAIR_SCOPE': ('선택한 간섭쌍 한 개만 검사합니다', '전체 관측망을 검사하려면 해당 간섭쌍이 모인 입력 폴더를 선택하세요.'),
    'ADDITIONAL_DATA': ('간섭쌍 검사 대상 이외의 자료가 있습니다', '상세 보고서에서 추가 파일·압축파일이 이번 해석에 속하는지 확인하세요.'),
    'UNREADABLE_RASTER': ('래스터 파일을 읽지 못했습니다', '관련 파일과 원문 오류를 확인하세요. 파일을 임의로 수정하지 말고 원본 자료와 대조하세요.'),
    'INVALID_DATE': ('관측 날짜 두 개를 읽지 못했습니다', '간섭쌍의 기준 관측·후속 관측 날짜를 확인하세요.'),
    'SAME_DATE_PAIR': ('기준 관측과 후속 관측 날짜가 같습니다', '서로 다른 관측 날짜로 구성된 올바른 간섭쌍을 준비하세요.'),
    'DUPLICATE_PAIR': ('중복 또는 역순 간섭쌍이 있습니다', '원문에 표시된 중복 파일을 확인하고 날짜쌍마다 사용할 유효 제품을 하나씩 정하세요.'),
    'REVERSED_DATES': ('관측 날짜 순서가 반대입니다', '기준 날짜가 후속 날짜보다 늦게 기록된 제품을 확인하세요.'),
    'DISCONNECTED_NETWORK': ('관측 연결망이 여러 부분으로 나뉘었습니다', '연결하는 간섭쌍을 추가하거나 서로 연결된 관측 부분집합을 선택하세요.'),
    'BASELINE_BLOCKER': ('기선(Baseline / bperp) 정보로 분석이 차단되었습니다', '제공처의 수정된 기선 메타데이터를 준비한 뒤 데이터 체크와 MintPy 검증을 다시 실행하세요. 값을 임의로 대체하지 않습니다.'),
}

_GRID = {
    'EXACT_MATCH': ('격자가 일치합니다', '원본 격자 확인이 끝났습니다. 실제 실행 가능 여부는 MintPy 검증에서 확인하세요.', 'info'),
    'CROP_ONLY': ('공통 영역으로 잘라야 하는 격자입니다', '분석 영역을 선택·저장한 뒤 데이터 체크를 다시 실행하세요. 같은 격자에서 공통 영역을 자르는 방식입니다.', 'warning'),
    'REPROJECT_REQUIRED': ('좌표계 또는 픽셀 간격이 다릅니다', '같은 좌표계·픽셀 간격의 입력을 준비하거나 원본 처리 조건을 확인하세요. 자동 위상 리샘플링은 활성화되어 있지 않습니다.', 'warning'),
    'ALIGNMENT_REQUIRED': ('픽셀 시작 위치가 같은 격자에 맞지 않습니다', '원본 픽셀 시작 위치를 확인하세요. 공통 영역을 자르는 것만으로는 정렬되지 않습니다.', 'warning'),
    'NOT CHECKED': ('이 자료 형식의 격자 검사는 수행하지 않았습니다', '상세 보고서의 자료 종류와 지원하는 입력 방식을 확인하세요.', 'info'),
}

_GRID_REASONS = {
    'No readable required rasters.': ('필수 래스터를 읽지 못했습니다', '파일 누락·읽기 오류 항목과 관련 파일을 확인하세요.'),
    'A required raster has no CRS.': ('필수 래스터의 좌표계 정보가 없습니다', '원본 래스터의 좌표계(CRS) 정보를 확인하세요.'),
    'Rotated, sheared or non-north-up grids are not supported.': ('회전·기울어짐이 있는 격자입니다', '북쪽이 위로 향하는 지원 격자 형식인지 원본 자료를 확인하세요.'),
    'Required rasters have no common spatial coverage.': ('래스터끼리 겹치는 공간 영역이 없습니다', '같은 분석 지역을 포함하는 간섭쌍과 보조 자료를 선택하세요.'),
    'No complete common pixels remain after inward snapping.': ('공통 영역에 완전한 픽셀이 남지 않습니다', '자료의 격자 위치와 겹치는 분석 영역을 확인하세요.'),
}


def _normal(value):
    return re.sub(r'\s+', ' ', str(value or '')).strip()


def _files(value):
    if isinstance(value, str): return (value,) if value.strip() else ()
    if isinstance(value, (list, tuple)):
        return tuple(file for item in value for file in _files(item))
    return ()


def _unique(values):
    result = []; seen = set()
    for value in values:
        key = _normal(value).casefold()
        if key and key not in seen: result.append(str(value)); seen.add(key)
    return tuple(result)


def _message_items(value):
    if isinstance(value, (str, dict)): return (value,)
    if isinstance(value, (list, tuple)):
        return tuple(item for child in value for item in _message_items(child))
    return ()


def extract_issues(report) -> list[CheckIssue]:
    """Flatten report evidence without reading files or changing scanner verdicts."""
    if not isinstance(report, dict): return []
    issues = []
    def add_messages(messages, source, *, advisory=False, baseline=False):
        for item in _message_items(messages):
            raw = item if isinstance(item, dict) else {'message': item}
            message = str(raw.get('message') or raw.get('reason') or '').strip()
            if not message: continue
            code = str(raw.get('code') or ('BASELINE_BLOCKER' if baseline else '')).upper()
            severity = str(raw.get('severity') or ('ERROR' if baseline else 'WARNING')).upper()
            severity = 'error' if severity in ('ERROR', 'FATAL', 'BLOCKED') else 'info' if severity in ('INFO', 'INFORMATION', 'PASS') else 'warning'
            if advisory and severity == 'error': severity = 'warning'
            if baseline: severity = 'error'
            title, action = _KNOWN.get(code, ('추가 확인사항', '아래 원문과 관련 파일을 확인하세요.'))
            files = _unique(file for key in ('file', 'path', 'files', 'paths', 'affected_files') for file in _files(raw.get(key)))
            basis = '기선 검증에 따른 분석 시작 차단 · 엔진 실행 실패를 뜻하지 않음' if baseline else str(raw.get('basis') or 'Studio 데이터 관측 · MintPy 실행 결과 아님')
            issues.append(CheckIssue(code, severity, title, action, message, files, source, basis, str(raw.get('action') or '')))
    add_messages(report.get('messages'), '입력 검사')
    groups = report.get('groups') if isinstance(report.get('groups'), (list, tuple)) else []
    for index, group in enumerate(groups, 1):
        if not isinstance(group, dict): continue
        label = f'관측 그룹 {index}' + (' · ' + str(group['identity']) if group.get('identity') else '')
        for name, title in (('network', '날짜 연결망'), ('active_network', '활성 날짜 연결망')):
            network = group.get(name)
            if not isinstance(network, dict): continue
            add_messages(network.get('messages'), label + ' / ' + title, advisory=True)
            if network.get('status') not in (None, '', 'PASS') and not _message_items(network.get('messages')):
                add_messages({'message': f'Network status: {network["status"]}'}, label + ' / ' + title, advisory=True)
    grid = report.get('grid')
    if isinstance(grid, dict) and (grid.get('reason') or grid.get('status')):
        status = str(grid.get('status') or '').upper(); reason = str(grid.get('reason') or '')
        title, action, severity = _GRID.get(status, ('공간 격자를 확인해야 합니다', '아래 격자 검사 원문과 관련 파일을 확인하세요.', 'warning'))
        for known_reason, translated in _GRID_REASONS.items():
            if reason == known_reason or reason.startswith(known_reason + ' '): title, action = translated; break
        related = _unique(file for name in ('mismatches', 'reprojection_files', 'fractional_origin_files', 'files') for file in _files(grid.get(name)))
        if 'has no CRS' in reason:
            rasters = report.get('rasters') if isinstance(report.get('rasters'), list) else []
            related = _unique(related + tuple(str(r['path']) for r in rasters if isinstance(r, dict) and r.get('path') and not r.get('crs')))
        else:
            reference = grid.get('reference')
            if isinstance(reference, dict) and reference.get('path'):
                related = _unique(related + _files(reference['path']))
        issues.append(CheckIssue('GRID_' + (status or 'UNKNOWN'), severity, title, action,
                                 f'{status}: {reason}' if status else reason, related, '공간 격자 검사'))
    add_messages(report.get('baseline_blockers'), '기선 검증', baseline=True)
    failure=report.get('analysis_error')
    if isinstance(failure,dict) and failure.get('message'):
        issues.append(CheckIssue('ENGINE_ANALYSIS_FAILED','error','해석 실행 실패',
            '엔진 원문과 실행 폴더를 확인하세요. 전체 실행 문맥은 화면 아래 로그 표시에서 확인할 수 있습니다.',
            str(failure['message']),_files(failure.get('path')),'MintPy 해석','실제 해석 실행 로그'))
    validation=report.get('engine_validation')
    if isinstance(validation,dict) and str(validation.get('status','')).upper() in ('FAIL','FAILED','ERROR','CANCELLED','STOPPED'):
        stages=[s for s in validation.get('stages',[]) if isinstance(s,dict) and str(s.get('status','')).upper() not in ('PASS','PASSED','SUCCESS')]
        if validation.get('error'):stages.insert(0,{'name':'검증 오류','error':validation['error']})
        if not stages:stages=[{'name':'검증 결과','error':'MintPy validation status: '+str(validation.get('status'))}]
        for stage in stages:
            name=str(stage.get('name',''));message=str(stage.get('error') or stage.get('message') or stage.get('reason') or stage.get('status',''))
            issues.append(CheckIssue('ENGINE_VALIDATION_FAILED','error','MintPy 검증 실패 · '+name,
                '아래 엔진 원문을 확인하세요. 전체 실행 문맥은 화면 아래 로그 표시에서 확인할 수 있습니다.',
                message,_unique(_files(stage.get('file'))+_files(stage.get('path'))),'MintPy / '+name,
                '실제 MintPy 검증 실행 결과'))
    # Repeated findings across groups are shown once, retaining every associated
    # file and source. Baseline blockers use their own code and remain distinct.
    merged = {}; order = []
    priority = {'info': 0, 'warning': 1, 'error': 2}
    for issue in issues:
        key = (issue.code, _normal(issue.message).casefold())
        if key not in merged: merged[key] = issue; order.append(key); continue
        previous = merged[key]
        merged[key] = replace(previous,
            severity=max((previous.severity, issue.severity), key=priority.get),
            files=_unique(previous.files + issue.files), source=' | '.join(_unique(previous.source.split(' | ') + issue.source.split(' | '))))
    return [merged[key] for key in sorted(order, key=lambda key: -priority[merged[key].severity])]


@dataclass(frozen=True)
class CheckProgress:
    current: int | None = None
    total: int | None = None
    filename: str = ''
    phase: str = ''


def parse_progress(text='', current=None, total=None, filename='') -> CheckProgress:
    """Use only real counts reported by the worker; no time-based percentages."""
    text = str(text or '').strip(); name = str(filename or '').strip()
    match = re.match(r'^Checking pair\s+(\d+)\s+of\s+(\d+)\s*:\s*(.*)$', text, flags=re.I)
    if not match: match = re.match(r'^(\d+)\s*/\s*(\d+)(?:\s*[:·]\s*|\s+|$)(.*)$', text)
    if match and current is None and total is None:
        current, total = int(match[1]), int(match[2]); name = name or match[3].strip()
    phase = ''
    if name == 'Identifying data formats' or text == 'Identifying data formats':
        phase = '자료 형식 확인 중'; name = ''
    elif text == 'Checking input pairs and coordinate grids...':
        phase = '간섭쌍과 좌표 격자 검사 중'
    valid = (isinstance(current, int) and not isinstance(current, bool) and isinstance(total, int)
             and not isinstance(total, bool) and 0 <= current <= total and 0 < total <= 2147483647)
    return CheckProgress(current if valid else None, total if valid else None, name, phase)


from PySide6.QtCore import Qt
from satellite_studio_v4.input.language import set_label_text, display_text
from PySide6.QtWidgets import (QFrame, QVBoxLayout, QHBoxLayout, QLabel, QProgressBar,
                              QTextBrowser, QToolButton, QWidget, QSizePolicy)


class CheckStatusPanel(QFrame):
    """Compact status card with immediately readable findings and source files."""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('v4CheckStatusPanel')
        self.issues = []; self._issue_fingerprint = None
        layout = QVBoxLayout(self); layout.setContentsMargins(14, 12, 14, 12); layout.setSpacing(8)
        row = QHBoxLayout(); row.setSpacing(9)
        self.badge = QLabel('대기'); self.badge.setAlignment(Qt.AlignmentFlag.AlignCenter); self.badge.setMinimumWidth(54)
        row.addWidget(self.badge)
        self.title = QLabel('입력 대기'); self.title.setWordWrap(True)
        row.addWidget(self.title, 1); layout.addLayout(row)
        self.detail = QLabel(); self.detail.setWordWrap(True); self.detail.setTextFormat(Qt.TextFormat.PlainText)
        self.detail.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse); layout.addWidget(self.detail)
        self.progress_area = QWidget(); progress_layout = QVBoxLayout(self.progress_area); progress_layout.setContentsMargins(0, 2, 0, 2); progress_layout.setSpacing(4)
        self.progress_label = QLabel(); self.progress_label.setTextFormat(Qt.TextFormat.PlainText); progress_layout.addWidget(self.progress_label)
        self.progress = QProgressBar(); self.progress.setTextVisible(False); self.progress.setFixedHeight(7); progress_layout.addWidget(self.progress)
        self.current_filename = QLabel(); self.current_filename.setWordWrap(True); self.current_filename.setTextFormat(Qt.TextFormat.PlainText)
        self.current_filename.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse); progress_layout.addWidget(self.current_filename)
        layout.addWidget(self.progress_area)
        self.issues_toggle = QToolButton(); self.issues_toggle.setCheckable(True); self.issues_toggle.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.issues_toggle.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed); self.issues_toggle.setStyleSheet('text-align:left; padding:4px 0; border:0; font-weight:600;')
        layout.addWidget(self.issues_toggle)
        self.issues_view = QTextBrowser(); self.issues_view.setOpenExternalLinks(False); self.issues_view.setOpenLinks(False)
        self.issues_view.setReadOnly(True); self.issues_view.setMinimumHeight(112); self.issues_view.setMaximumHeight(240)
        self.issues_view.setStyleSheet('QTextBrowser { background:transparent; border:0; }')
        layout.addWidget(self.issues_view)
        self.issues_toggle.toggled.connect(self._expanded)
        self.set_state('입력 대기', '폴더를 선택한 뒤 데이터 체크를 실행하세요.')

    def _expanded(self, expanded):
        self.issues_view.setVisible(bool(expanded and self.issues))
        self.issues_toggle.setArrowType(Qt.ArrowType.DownArrow if expanded else Qt.ArrowType.RightArrow)

    def _render_issues(self):
        tr = display_text
        cards = []
        for issue in self.issues:
            label = {'error': '입력 확인', 'warning': '확인사항', 'info': '검사 정보'}[issue.severity]
            color = {'error': '#d66060', 'warning': '#d6a253', 'info': '#67a4bd'}[issue.severity]
            files = '<br>'.join(html.escape(path) for path in issue.files) or tr('보고서에 특정 파일이 지정되지 않았습니다.')
            original_action = ('<br><b>'+tr('조치 원문')+'</b> ' + html.escape(issue.original_action)) if issue.original_action else ''
            cards.append(f'<div style="margin-bottom:12px"><b style="color:{color}">[{tr(label)}] {html.escape(tr(issue.title))}</b>'
                         f'<br><b>{tr("할 일")}</b> {html.escape(tr(issue.action))}'
                         f'<br><b>{tr("검사 원문")}</b> {html.escape(issue.message)}{original_action}'
                         f'<br><b>{tr("관련 파일 / 폴더")}</b><br>{files}'
                         f'<br><span style="font-size:11px">{html.escape(tr(issue.source))} · {html.escape(tr(issue.basis))}</span></div>')
        self.issues_view.setHtml('<html><body style="font-size:12px">' + ''.join(cards) + '</body></html>')

    def set_state(self, title, detail='', tone='idle', checking=False, progress_text='', report=None,
                  current=None, total=None, filename=''):
        colors = {'idle': ('대기', '#52758a'), 'preparing': ('준비 중', '#3b83a0'), 'checking': ('검사 중', '#367ca8'),
                  'success': ('완료', '#248272'), 'warning': ('확인 필요', '#a5742f'), 'error': ('실패', '#ae5353')}
        tone = 'checking' if checking and tone == 'idle' else tone
        badge, accent = colors.get(tone, colors['idle'])
        set_label_text(self.badge,badge); self.badge.setStyleSheet(f'background:transparent; border:0; border-left:2px solid {accent}; border-radius:0; padding:3px 8px;')
        self.setStyleSheet('QFrame#v4CheckStatusPanel { border:1px solid rgba(128,145,163,60); border-radius:3px; background:transparent; }'
                          f'QProgressBar {{ border:0; border-radius:3px; background:rgba(120,140,160,40); }}'
                          f'QProgressBar::chunk {{ border-radius:3px; background:{accent}; }}')
        self.title.setTextFormat(Qt.TextFormat.PlainText); set_label_text(self.title,str(title or ''))
        set_label_text(self.detail,str(detail or '')); self.detail.setVisible(bool(detail))
        state = parse_progress(progress_text, current, total, filename)
        self.progress_area.setVisible(bool(checking))
        if checking:
            if state.total is not None:
                self.progress.setRange(0, state.total); self.progress.setValue(state.current)
                set_label_text(self.progress_label,(state.phase + ' · ' if state.phase else '') + f'{state.current:,} / {state.total:,} 확인')
            else:
                self.progress.setRange(0, 0)
                set_label_text(self.progress_label,state.phase or '진행 상황을 확인하는 중…')
            set_label_text(self.current_filename,'현재 파일  ' + state.filename if state.filename else '')
            self.current_filename.setVisible(bool(state.filename))
            self.current_filename.setToolTip(state.filename)
        else:
            self.progress.setRange(0, 1); self.progress.setValue(1 if tone == 'success' else 0)
            self.current_filename.clear()
        issues = extract_issues(report)
        fingerprint = tuple((i.code, i.severity, i.message, i.files, i.source, i.action, i.original_action) for i in issues)
        changed = fingerprint != self._issue_fingerprint
        self.issues = issues
        problems = [i for i in issues if i.severity != 'info']
        baseline = any(i.code == 'BASELINE_BLOCKER' for i in problems)
        if problems:
            engine_failed=any(i.code.startswith('ENGINE_') for i in problems)
            set_label_text(self.issues_toggle,f'엔진 실행 오류 · {len(problems)}건' if engine_failed else f'분석 시작 전 수정 필요 · {len(problems)}건' if baseline else f'확인사항 {len(problems)}건 · MintPy 검증 필요')
        else: set_label_text(self.issues_toggle,f'검사 정보 {len(issues)}건')
        self.issues_toggle.setVisible(bool(issues))
        if changed:
            self._issue_fingerprint = fingerprint
            self._render_issues()
            self.issues_toggle.setChecked(bool(problems))
        self._expanded(self.issues_toggle.isChecked())
