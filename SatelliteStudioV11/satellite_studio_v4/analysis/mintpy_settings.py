"""Protected MintPy parameters: edit numbers, serialize native MintPy values."""
from satellite_studio_v4.core.form_scroll import FormScrollArea
from dataclasses import dataclass
import math


@dataclass(frozen=True)
class Parameter:
    key: str
    label: str
    default: float
    legacy: float
    modes: tuple = ()
    minimum: float = 0
    maximum: float = 1
    decimals: int = 2

    @property
    def help(self):
        return ' / '.join(self.modes) if self.modes else f'{self.minimum:g} ~ {self.maximum:g}'

    def encode(self, value):
        value = float(value)
        maximum = len(self.modes)-1 if self.modes else self.maximum
        if not math.isfinite(value) or not self.minimum <= value <= maximum:
            raise ValueError(self.key + ': 허용 범위를 벗어난 값입니다.')
        if self.modes:
            if value != int(value):
                raise ValueError(self.key + ': 정수 코드를 입력하세요.')
            return self.modes[int(value)]
        if not self.decimals and value != int(value):
            raise ValueError(self.key + ': 정수를 입력하세요.')
        return str(int(value)) if not self.decimals else format(value, '.12g')

    def decode(self, text):
        text = text.strip()
        if text.lower() == 'auto' and 'auto' not in self.modes:
            raise ValueError('Keep explicit auto unchanged')
        if self.modes:
            if text.lower() in ('true', 'false'):
                text = 'yes' if text.lower() == 'true' else 'no'
            return self.modes.index(text)
        value = float(text)
        self.encode(value)
        return value


PARAMETERS = (
    Parameter('mintpy.network.coherenceBased', '간섭쌍 평균 공간 코히런스 선별 · no=끔 / yes=켬', 0, 0, ('no','yes')),
    Parameter('mintpy.network.minCoherence', '간섭쌍 평균 하한 · coherenceBased=yes일 때만 사용', 0, .7),
    Parameter('mintpy.network.keepMinSpanTree', '날짜 연결 유지 · yes이면 일부 낮은 평균 간섭쌍도 보존', 1, 1, ('no','yes')),
    Parameter('mintpy.networkInversion.maskDataset', '간섭쌍 안의 격자 관측 제외 · no=끔 / coherence=공간 코히런스 / connectComponent=연결영역', 0, 0, ('no','coherence','connectComponent')),
    Parameter('mintpy.networkInversion.maskThreshold', '격자별 공간 코히런스 하한 · maskDataset=coherence일 때 사용', 0, .4),
    Parameter('mintpy.networkInversion.minTempCoh', '계산 후 격자 시간 코히런스 하한 · 결과 마스크 생성', .2, .7),
    Parameter('mintpy.networkInversion.weightFunc', '관측 가중치 · var=위상 분산 역수 / fim=정보량 / coh=코히런스 / no=균등', 0, 0, ('var','fim','coh','no')),
    Parameter('mintpy.networkInversion.minRedundancy', '격자별 날짜당 최소 간섭쌍 수', 1, 1, minimum=1, maximum=1000, decimals=0),
    Parameter('mintpy.unwrapError.method', 'MintPy 추가 언래핑 오류 보정 · ASF 언래핑과 별도', 0, 0, ('no','bridging','phase_closure','bridging+phase_closure')),
    Parameter('mintpy.unwrapError.connCompMinArea', '언래핑 보정 최소 연결영역 면적 · 픽셀', 2500, 2500, minimum=1, maximum=10000000, decimals=0),
    Parameter('mintpy.unwrapError.numSample', '위상 폐합 보정 표본 수', 100, 100, minimum=2, maximum=100000, decimals=0),
    Parameter('mintpy.unwrapError.bridgePtsRadius', '언래핑 연결점 반경 · 픽셀', 50, 50, minimum=1, maximum=10000, decimals=0),
    Parameter('mintpy.troposphericDelay.method', '대류권 보정 · no=끔 / height_correlation=고도상관 / pyaps=별도 기상자료 필요', 0, 0, ('no','height_correlation','pyaps')),
    Parameter('mintpy.troposphericDelay.polyOrder', '고도상관 보정 다항식 차수', 1, 1, minimum=1, maximum=3, decimals=0),
    Parameter('mintpy.troposphericDelay.looks', '고도상관 계수 추정용 멀티룩', 8, 8, minimum=1, maximum=100, decimals=0),
    Parameter('mintpy.troposphericDelay.minCorrelation', '고도·위상 상관 최소값', 0, 0),
    Parameter('mintpy.deramp', '공간 추세 제거 · no=끔 / linear=선형 / quadratic=이차', 0, 0, ('no','linear','quadratic')),
    Parameter('mintpy.topographicResidual', 'DEM 오차 보정 · no=끔 / yes=켬', 1, 1, ('no','yes')),
    Parameter('mintpy.topographicResidual.polyOrder', 'DEM 오차 보정의 시간 변위 모델 차수', 2, 2, minimum=1, maximum=5, decimals=0),
    Parameter('mintpy.ionosphericDelay.method', '전리층 보정 · split_spectrum은 별도 전리층 간섭쌍 필요', 0, 0, ('no','split_spectrum')),
    Parameter('mintpy.reference.minCoherence', '기준격자 자동 선택 평균 코히런스 하한 · 결과 마스크와 별도', .85, .85),
    Parameter('mintpy.solidEarthTides', '고체 지구조석 보정 · no=끔 / yes=켬', 0, 0, ('no','yes')),
)
BY_KEY = {p.key: p for p in PARAMETERS}


def parse_config(text, legacy_pair=None, legacy_threshold=.7, existing=False):
    """Retain unsupported values verbatim instead of silently resetting them."""
    values = {p.key: p.legacy if existing else p.default for p in PARAMETERS}
    extras = {}
    if legacy_pair is not None:
        values['mintpy.network.coherenceBased'] = int(bool(legacy_pair))
        values['mintpy.network.minCoherence'] = float(legacy_threshold)
    for line in text.splitlines():
        clean = line.split('#', 1)[0].strip()
        if not clean:
            continue
        key, sep, value = clean.partition('=')
        key, value = key.strip(), value.strip()
        if not sep or not key.startswith('mintpy.'):
            raise ValueError('기존 추가 설정을 읽을 수 없습니다: ' + line)
        if key in BY_KEY:
            try:
                values[key] = BY_KEY[key].decode(value)
                extras.pop(key, None)
                continue
            except (ValueError, TypeError):
                pass
        extras[key] = value
    return values, extras


def serialize_config(values, extras=None):
    options = {p.key: p.encode(values[p.key]) for p in PARAMETERS if p.key not in (extras or {})}
    options.update(extras or {})
    return '\n'.join(f'{key} = {value}' for key,value in options.items()) + '\n'


def default_config():
    return serialize_config({p.key:p.default for p in PARAMETERS})


from PySide6.QtCore import Signal
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel,
    QDoubleSpinBox, QComboBox, QPlainTextEdit, QPushButton)


class NumberEdit(QDoubleSpinBox):
    def textFromValue(self, value):
        return format(value, '.12g')


class MintPySettingsEditor(QWidget):
    textChanged = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.extras = {}
        self.loading = False
        self.controls = {}
        self.rows = {}
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0,0,0,0)
        hint = QLabel('각 줄의 = 오른쪽 값만 수정하세요. 설정 이름과 줄은 삭제되지 않습니다. 시간 기준은 결과 마스크를 생성합니다.')
        hint.setWordWrap(True);layout.addWidget(hint)
        scroll=FormScrollArea();scroll.setWidgetResizable(True);scroll.setMinimumHeight(340)
        scroll.setStyleSheet('QLabel, QDoubleSpinBox, QComboBox {font-family: Consolas, monospace; font-size: 12px;}')
        content=QWidget();code=QVBoxLayout(content);code.setSpacing(5);scroll.setWidget(content)
        for p in PARAMETERS:
            row_widget=QWidget();row=QHBoxLayout(row_widget);row.setContentsMargins(0,0,0,0);row.setSpacing(7)
            self.rows[p.key]=row_widget
            label=QLabel(p.key+' =');label.setToolTip(p.label)
            row.addWidget(label)
            if p.modes:
                control=QComboBox();control.addItems(p.modes);control.setMinimumWidth(110)
                # These entries are literal configuration tokens. The tooltip remains localized.
                control.setProperty('localeKeep',True)
                control.setProperty('localeRawContent',True)
                control.view().setProperty('localeKeep',True)
                control.currentIndexChanged.connect(self.changed)
            else:
                control=NumberEdit();control.setDecimals(12 if p.decimals else 0)
                control.setRange(p.minimum,p.maximum)
                control.setSingleStep(1 if not p.decimals else .05)
                control.setKeyboardTracking(False);control.setMinimumWidth(85)
                control.valueChanged.connect(self.changed)
            label_text=p.label
            control.setToolTip(label_text+'\n'+p.key+'\n'+(' / '.join(p.modes) if p.modes else p.help))
            self.controls[p.key]=control;row.addWidget(control)
            comment=QLabel('# '+label_text);comment.setToolTip(p.label);row.addWidget(comment)
            row.addStretch();code.addWidget(row_widget)
        code.addStretch();layout.addWidget(scroll)
        self.legacy_note=QLabel();self.legacy_note.setWordWrap(True);layout.addWidget(self.legacy_note)
        button=QPushButton('실제 MintPy 설정 코드 보기 / 복사');button.setCheckable(True);layout.addWidget(button)
        self.preview=QPlainTextEdit();self.preview.setReadOnly(True);self.preview.setMaximumHeight(180)
        self.preview.setProperty('localeRawContent',True)
        layout.addWidget(self.preview);self.preview.hide();button.toggled.connect(self.preview.setVisible)
        self.set_config(default_config())
        from satellite_studio_v4.input.language import active_language
        language=active_language()
        if language:
            language.changed.connect(self.set_language)
            self.set_language(language.lang)

    def use_outer_scroll(self):
        # In the two-column input page a single viewport handles all settings.
        scroll=self.findChild(FormScrollArea)
        if scroll is None or scroll.widget() is None:
            return
        rows=scroll.takeWidget()
        rows.setStyleSheet(scroll.styleSheet())
        self.layout().replaceWidget(scroll,rows)
        scroll.hide()
        scroll.deleteLater()

    def set_language(self,code):
        from satellite_studio_v4.app.workspace_locale import translate_workspace
        for p in PARAMETERS:
            if p.modes:
                help_text=translate_workspace(p.label,code) or p.label
                self.controls[p.key].setToolTip(help_text+'\n'+p.key+'\n'+' / '.join(p.modes))

    def changed(self,*args):
        if self.loading:return
        self.preview.setPlainText(self.toPlainText())
        self.textChanged.emit()

    def toPlainText(self):
        return serialize_config({key:control.currentIndex() if isinstance(control,QComboBox) else control.value()
                                 for key,control in self.controls.items()},self.extras)

    def setPlainText(self,text):
        self.set_config(text,existing=True)

    def set_config(self,text,legacy_pair=None,legacy_threshold=.7,existing=False):
        values,extras=parse_config(text,legacy_pair,legacy_threshold,existing)
        self.loading=True;self.extras=extras
        for key,control in self.controls.items():
            if isinstance(control,QComboBox):control.setCurrentIndex(int(values[key]))
            else:control.setValue(values[key])
            self.rows[key].setVisible(key not in extras)
        self.legacy_note.setText(('기존 사용자 설정 유지 (읽기 전용):\n'+'\n'.join(f'{key} = {value}' for key,value in extras.items())) if extras else '')
        self.legacy_note.setVisible(bool(extras))
        self.loading=False;self.changed()
