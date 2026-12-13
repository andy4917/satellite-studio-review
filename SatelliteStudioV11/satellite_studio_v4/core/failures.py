"""Evidence-based failure labels shared by the desktop and engine installer."""
from dataclasses import dataclass
import re


_LABELS = {
    'data': '데이터·설정 오류',
    'engine': '엔진·실행 환경 오류',
    'network': '네트워크·다운로드 오류',
    'storage': '파일 접근·저장 공간 오류',
    'program': '프로그램 처리 오류',
    'unknown': '원인 미확정',
}
_ACTIONS = {
    'data': '표시된 입력 파일, 좌표계, 메타데이터와 분석 설정을 확인하세요.',
    'engine': '선택한 Python 엔진의 패키지와 DLL을 확인하고 엔진 검증을 다시 실행하세요.',
    'network': '인터넷 연결, 다운로드 주소, 프록시와 인증서 오류 내용을 확인한 뒤 다시 시도하세요.',
    'storage': '표시된 경로의 접근 권한, 파일 잠금, 경로 길이와 디스크 여유 공간을 확인하세요.',
    'program': '전체 오류 로그와 재현 순서를 개발자에게 전달해 해당 처리 코드를 확인하세요.',
    'unknown': '원본 오류와 전체 로그를 확인해 원인을 추가로 진단해야 합니다.',
}

# Match explicit evidence rather than generic ValueError/RuntimeError or stage
# names. Later causal lines take precedence over earlier warnings in a job.
_RULES = (
    ('network', re.compile(
        r'(?:ConnectionError|ConnectTimeout|ReadTimeout|SSLError|HTTPError|URLError|'
        r'ProxyError|NameResolutionError)\b|connection (?:refused|reset|timed out)|'
        r'getaddrinfo failed|certificate_verify_failed|certificate verify failed|'
        r'HTTP(?: Error)?\s+[45]\d\d|failed to establish a new connection', re.I)),
    ('storage', re.compile(
        r'PermissionError:|\[Errno (?:13|28|30|36)\]|\[WinError (?:5|112|206)\]|'
        r'no space left on device|disk quota exceeded|disk (?:is )?full|'
        r'permission denied|access is denied|read-only file system|'
        r'액세스가 거부|디스크 공간이 부족|파일 이름이나 확장명이 너무|'
        r'작업 경로가 너무 깁니다|Windows 경로 길이 제한|path too long', re.I)),
    ('engine', re.compile(
        r'(?:ModuleNotFoundError|ImportError):|no module named|DLL load failed|'
        r'(?:cannot|could not|failed to) load.*(?:DLL|shared library)|'
        r'(?:could not find|could not load).*Qt platform plugin|'
        r'numpy\.dtype size changed|binary incompatibility|'
        r'Python 3\.11 engine required|MintPy 1\.6\.4 required|NumPy < 2 required|'
        r'GDAL data directory missing|PROJ database missing|'
        r'Select python\.exe from a MintPy environment|Connect an engine first', re.I)),
    ('program', re.compile(
        r'(?:IndexError|AttributeError|NameError|UnboundLocalError|SyntaxError|IndentationError):', re.I)),
    ('data', re.compile(
        r'no pixel found with valid phase value|reference y/x have nan|'
        r'no reference y/x found|no pixel with average spatial coherence|'
        r'input reference point is (?:OUT of data coverage|in masked OUT area)|'
        r'zero interferogram left|no DEM file found for mintpy\.load\.demFile|'
        r'no input GUNW files found|mintpy\.load\.demFile is required|'
        r'the reference date is not an acquisition date|reference date conflicts|'
        r'Data Check must be READY|Input data changed or no longer passes validation|'
        r'Select an input folder first|The input path does not exist|'
        r'Choose an output folder|Use mintpy\.\* = value for extra settings|'
        r'HyP3 DEM이 없습니다|conncomp 파일이 필요|'
        r'AOI (?:CRS differs|is not aligned|is outside)|'
        r'Baseline unavailable for MintPy inversion', re.I)),
)


@dataclass(frozen=True)
class Failure:
    category: str
    label: str
    evidence: str
    stage: str
    message: str

    @property
    def summary(self):
        lines = [f'[오류 구분] {self.label}']
        if self.stage:
            lines.append(f'[발생 단계] {self.stage}')
        lines.extend((f'[판단 근거] {self.evidence}', f'[다음 확인] {_ACTIONS[self.category]}'))
        return '\n'.join(lines)


def classify_failure(message, *, stage='', category=None):
    if isinstance(message, Failure):
        return message
    text = str(message)
    if category is not None:
        if category not in _LABELS:
            raise ValueError(f'Unknown failure category: {category}')
        return Failure(category, _LABELS[category], '해당 입력 또는 실행 조건을 프로그램이 직접 확인했습니다.', stage, text)
    for line in reversed(text.splitlines()):
        for detected, pattern in _RULES:
            if pattern.search(line):
                return Failure(detected, _LABELS[detected], line.strip(), stage, text)
    return Failure('unknown', _LABELS['unknown'], '현재 오류 메시지만으로 원인을 특정할 수 없습니다.', stage, text)


def format_failure(message, *, stage='', category=None):
    if isinstance(message, str) and message.startswith('[오류 구분] '):
        return message
    failure = classify_failure(message, stage=stage, category=category)
    return failure.summary + '\n\n[원본 오류]\n' + failure.message
