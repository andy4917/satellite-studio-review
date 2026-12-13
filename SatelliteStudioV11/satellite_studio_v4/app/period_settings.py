"""Per-analysis controls. Persist data keys and ISO dates independently of UI language."""
from PySide6.QtCore import QDate,QSignalBlocker,Signal
from PySide6.QtWidgets import QWidget,QFormLayout,QComboBox,QDateEdit,QSpinBox,QLabel
from ..analysis.calendar_series import day,windows
from .spatial_controls import set_choice_enabled

UNITS={'total':'선택 기간 전체','annual':'연간','quarterly':'분기별','monthly':'월간','weekly':'주간','observed':'관측 시점'}
QUANTITIES={'change':'구간 변위','cumulative':'기준일 대비 누적변위','rate':'구간 평균속도','ols':'관측값 회귀속도','stored':'연말 관측 누적값'}
def unit_label(q):return 'mm/년' if q in ('rate','ols') else 'mm'


class PeriodSettings(QWidget):
    changed=Signal()
    def __init__(self,key):
        super().__init__()
        self.key=key;self.dates=[];self.updating=False
        form=QFormLayout(self);form.setContentsMargins(0,0,0,0)
        self.year=QComboBox();form.addRow('기간 선택',self.year)
        self.start=QDateEdit();self.end=QDateEdit()
        for text,field in [('시작 기준일',self.start),('종료 경계일',self.end)]:
            field.setCalendarPopup(True);field.setDisplayFormat('yyyy-MM-dd');field.setKeyboardTracking(False)
            form.addRow(text,field)
        self.unit=QComboBox();self.quantity=QComboBox()
        for u,label in UNITS.items():self.unit.addItem(label,u)
        for q,label in QUANTITIES.items():
            if (key!='slope' or q=='cumulative') and (q!='stored' or key=='skater'):self.quantity.addItem(label,q)
        self.unit.setCurrentIndex(self.unit.findData({'skater':'annual','slope':'observed','moran':'total'}.get(key,'annual')))
        self.quantity.setCurrentIndex(self.quantity.findData({'skater':'cumulative','slope':'cumulative','moran':'ols','comparison':'rate'}.get(key,'change')))
        form.addRow('집계 단위',self.unit);form.addRow('분석할 값',self.quantity)
        self.gap=QSpinBox();self.gap.setRange(0,36525);self.gap.setSpecialValueText('제한 없음')
        form.addRow('최대 보간 간격 (일)',self.gap)
        self.minimum=QSpinBox();self.minimum.setRange(2,9999);self.minimum.setValue(3)
        form.addRow('회귀 최소 관측 수',self.minimum)
        if key=='slope':form.setRowVisible(self.minimum,False)
        self.period=QComboBox()
        if key in ('moran','cover'):form.addRow('계산할 구간',self.period)
        else:self.period.hide()
        if key in ('skater','rank'):
            for field in (self.start,self.end,self.minimum,self.gap):
                form.setRowVisible(field,False)
            for combo,visible in ((self.unit,('annual','monthly')),(self.quantity,('change','cumulative'))):
                for i in range(combo.count()):
                    if combo.itemData(i) not in visible:
                        combo.view().setRowHidden(i,True)
                        set_choice_enabled(combo,i,False)
            for combo,labels in ((self.unit,{'annual':'연도별','monthly':'월별'}),
                                 (self.quantity,{'change':'구간식','cumulative':'누적식'})):
                for data,label in labels.items():combo.setItemText(combo.findData(data),label)
            form.labelForField(self.quantity).setText('연결망 계산' if key=='skater' else '순위 계산값')
        if key=='skater':
            self.cut=QComboBox()
            self.cut.addItem('누적식','cumulative');self.cut.addItem('구간식','change')
            form.addRow('분할 계산',self.cut)
            self.cut.currentIndexChanged.connect(self.changed)
        self.summary=QLabel();self.summary.setWordWrap(True)
        form.addRow(self.summary)
        self.partial = key=='skater'
        self.year.currentIndexChanged.connect(self.choose_year)
        self.start.dateChanged.connect(self.edited_date);self.end.dateChanged.connect(self.edited_date)
        self.quantity.currentIndexChanged.connect(self.rebuild);self.unit.currentIndexChanged.connect(self.rebuild)
        self.gap.valueChanged.connect(self.rebuild);self.minimum.valueChanged.connect(self.rebuild)
        self.period.currentIndexChanged.connect(self.changed)
        self.rebuild()

    def config(self):
        return dict(start=self.start.date().toString('yyyy-MM-dd'),end=self.end.date().toString('yyyy-MM-dd'),
                    quantity=self.quantity.currentData(),unit=self.unit.currentData(),gap=self.gap.value(),
                    minimum=self.minimum.value(),selected=self.period.currentData(),partial=self.partial,
                    **({'scope':self.year.currentData()} if self.key in ('skater','rank') else {}),
                    **({'cut':self.cut.currentData()} if self.key=='skater' else {}))

    def bind(self,dates):
        self.dates=tuple(dates)
        if not self.dates:return
        low,high=(QDate.fromString(str(d),'yyyy-MM-dd') for d in (min(map(day,dates)),max(map(day,dates))))
        self.updating=True
        try:
            self.unit.setCurrentIndex(self.unit.findData({'skater':'annual','slope':'observed','moran':'total'}.get(self.key,'annual')))
            self.quantity.setCurrentIndex(self.quantity.findData({'skater':'cumulative','slope':'cumulative','moran':'ols','comparison':'rate'}.get(self.key,'change')))
            self.partial = self.key=='skater'
            self.gap.setValue(0);self.minimum.setValue(3)
            self.year.clear();self.year.addItem('직접 설정',None);self.year.addItem('전체 기간','all')
            for year in range(low.year(),high.addDays(-1).year()+1):self.year.addItem(str(year),year)
            self.year.setCurrentIndex(1)
            if self.key in ('skater','rank'):
                self.year.view().setRowHidden(0,True)
                set_choice_enabled(self.year,0,False)
                if self.key=='skater':self.cut.setCurrentIndex(0)
                self.unit.setEnabled(True)
            for control,value in ((self.start,low),(self.end,high)):
                control.setDateRange(low,high);control.setDate(value)
        finally:self.updating=False
        self.rebuild()

    def choose_year(self,*_):
        value=self.year.currentData()
        if self.updating or value is None:return
        self.updating=True
        try:
            if self.key in ('skater','rank'):
                self.unit.setEnabled(value=='all')
                self.partial=self.key=='skater'
            if self.key in ('skater','rank'):
                self.unit.setCurrentIndex(self.unit.findData('annual' if value=='all' else 'monthly'))
                if self.quantity.currentData()=='stored':
                    self.quantity.setCurrentIndex(self.quantity.findData('cumulative'))
            self.start.setDate(self.start.minimumDate() if value=='all' else max(self.start.minimumDate(),QDate(value,1,1)))
            self.end.setDate(self.end.maximumDate() if value=='all' else min(self.end.maximumDate(),QDate(value+1,1,1)))
        finally:self.updating=False
        self.rebuild()

    def edited_date(self,*_):
        if self.updating:return
        self.year.setCurrentIndex(0);self.rebuild()

    def rebuild(self,*_):
        if self.updating:return
        self.updating=True
        try:
            if self.quantity.currentData()=='stored' and self.unit.currentData()!='observed':
                with QSignalBlocker(self.quantity):self.quantity.setCurrentIndex(self.quantity.findData('cumulative'))
            only=self.unit.currentData()=='observed'
            idx=self.quantity.findData('stored')
            if idx>=0:set_choice_enabled(self.quantity,idx,only and self.key!='skater')
            config=self.config();periods=windows(self.dates,config) if self.dates else []
            with QSignalBlocker(self.period):
                self.period.clear()
                for label,a,b in periods:self.period.addItem(str(label),label)
                idx=self.period.findData(config['selected'])
                self.period.setCurrentIndex(idx if idx>=0 else self.period.count()-1)
            if self.dates:
                text=f"{config['start']} → {config['end']} · {len(periods)}개 구간"
                if self.key=='rank':
                    unit='연도별' if config['unit']=='annual' else ('월별' if config['unit']=='monthly' else self.unit.currentText())
                    text+=f'\n{unit} 구간의 블록 내 순위를 계산합니다.'
                if periods:
                    _,a,b=periods[-1]
                    if config['quantity']=='cumulative':a=config['start']
                    text+=f"\n마지막 값 기준  {a} → {b}"
                else:text+='\n날짜 범위 또는 집계 단위를 조정하세요.'
                self.summary.setText(text)
            else:self.summary.setText('InSAR 시계열을 불러오면 관측 기간을 자동 입력합니다.')
            self.minimum.setEnabled(config['quantity']=='ols')
            self.gap.setEnabled(config['quantity'] not in ('ols','stored'))
        finally:self.updating=False
        self.changed.emit()

    def restore(self,config):
        if not config:return
        self.updating=True
        try:
            self.partial=config.get('partial',False)
            self.year.setCurrentIndex(0)
            for c,k in ((self.start,'start'),(self.end,'end')):c.setDate(QDate.fromString(config[k],'yyyy-MM-dd'))
            for c,k in ((self.unit,'unit'),(self.quantity,'quantity')):c.setCurrentIndex(c.findData(config[k]))
            self.gap.setValue(config.get('gap',0));self.minimum.setValue(config.get('minimum',3))
            if self.key in ('skater','rank'):
                scope=config.get('scope')
                i=self.year.findData(scope)
                self.year.setCurrentIndex(max(0,i))
                self.unit.setEnabled(not isinstance(scope,int))
                if isinstance(scope,int):self.unit.setCurrentIndex(self.unit.findData('monthly'))
                if self.key=='skater':self.cut.setCurrentIndex(max(0,self.cut.findData(config.get('cut','cumulative'))))
        finally:self.updating=False
        self.rebuild()
        idx=self.period.findData(config.get('selected'))
        if idx>=0:self.period.setCurrentIndex(idx)
