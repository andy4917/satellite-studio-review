"""Unified input UI; orbit identity still belongs to verified data, never a tab."""
from satellite_studio_v4.core.form_scroll import FormScrollArea
from pathlib import Path
from types import MethodType
from PySide6.QtCore import Qt,QTimer
from PySide6.QtWidgets import (QWidget,QVBoxLayout,QHBoxLayout,QFormLayout,QLabel,
    QGroupBox,QScrollArea)
from .check_status import CheckStatusPanel,extract_issues
from satellite_studio_v4.input.language import set_label_text


def detected_orbit(report):
    if not report:return None
    values=set();unknown=False
    def direction(item):
        nonlocal unknown
        if isinstance(item,dict):
            if 'values' in item:direction(item['values'])
            else:
                for value in item.values():direction(value)
        elif isinstance(item,(list,tuple)):
            for value in item:direction(value)
        else:
            text=str(item).strip().upper()
            if text.startswith('ASC'):values.add('ASC')
            elif text.startswith('DESC'):values.add('DESC')
            else:unknown=True
    def visit(value):
        if isinstance(value,dict):
            for key,item in value.items():
                if key.lower() in ('direction','orbit_direction','flightdirection'):
                    direction(item)
                elif key not in ('messages','config','settings'):visit(item)
        elif isinstance(value,(list,tuple)):
            for item in value:visit(item)
    visit(report)
    return 'MIXED' if len(values)>1 else (next(iter(values)) if len(values)==1 and not unknown else None)


def input_columns(root, spacing=16):
    # Long inspection reports must not scroll the settings out of view.
    columns=QHBoxLayout()
    columns.setSpacing(14)
    root.addLayout(columns,1)
    forms=[]
    for name,stretch in (('inputChecks',48),('inputSettings',52)):
        scroll=FormScrollArea()
        scroll.setObjectName(name)
        scroll.setFrameShape(QScrollArea.NoFrame)
        columns.addWidget(scroll,stretch)
        content=QWidget()
        body=QVBoxLayout(content)
        body.setContentsMargins(0,0,0,0)
        panel=QGroupBox()
        panel.setObjectName('v4InputPanel')
        panel.setStyleSheet('QGroupBox#v4InputPanel { margin-top:0; padding:0; }')
        body.addWidget(panel)
        form=QVBoxLayout(panel)
        form.setContentsMargins(16,16,16,16)
        if name=='inputChecks':
            form.setSpacing(spacing)
            body.addStretch()
        else:
            form.setSpacing(10)
            title=QLabel('분석 설정')
            title.setObjectName('groupTitle')
            form.addWidget(title)
        scroll.setWidget(content)
        forms.append(form)
    return forms


class UnifiedInput(QWidget):
    def __init__(self,w):
        super().__init__();self.workspace=w;self.orbit=None;self._updating=False;self._was_checking=False;self._failure='';self._signature=None
        root=QVBoxLayout(self);root.setContentsMargins(20,16,20,16);root.setSpacing(12)
        title=QLabel('데이터 인풋');title.setObjectName('v4PageTitle');title.setStyleSheet('font-size:22px;font-weight:600;padding:4px 0;');root.addWidget(title)
        caption=QLabel('Sentinel-1 버스트 또는 전체 SLC로 만든 ASF HyP3 간섭쌍을 사용합니다. ZIP은 먼저 압축을 풀고 폴더를 선택하세요. 원본 SLC SAFE는 자료 검색/처리에서 간섭쌍 생성이 먼저 필요합니다.');caption.setWordWrap(True);root.addWidget(caption)
        form,settings=input_columns(root)
        fl=QFormLayout();fl.setContentsMargins(0,0,0,0);fl.setVerticalSpacing(10);fl.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow);form.addLayout(fl)
        from satellite_studio_v4.analysis.multi_view import path_row
        fl.addRow('간섭쌍 폴더',path_row(w.input_path,'전처리 간섭쌍 폴더 선택',True))
        self.orbit_label=QLabel('궤도 방향 · 데이터 체크 후 표시');fl.addRow(self.orbit_label)
        w.output_path.setReadOnly(True);w.output_path.setText(str(w.project.root/'analysis'/w.v3_tracks.active))
        self.saved=QLabel('저장 위치  '+str(w.project.root));self.saved.setWordWrap(True);fl.addRow(self.saved)
        sl=QVBoxLayout();sl.setContentsMargins(0,0,0,0);sl.setSpacing(10);form.addLayout(sl)
        row=QHBoxLayout()
        for button,title in [(w.check,'1  데이터 체크'),(w.validate_button,'2  MintPy 검증'),(w.start,'3  해석 시작')]:
            button.setText(title);button.setMinimumHeight(42);row.addWidget(button)
        sl.addLayout(row);w.scan_status.hide()
        self.check_status=CheckStatusPanel();self.ready=self.check_status.title;sl.addWidget(self.check_status)
        w.check_details.setText('전체 검사 보고서');w.cancel_check.setText('검사 중단')
        row=QHBoxLayout();row.addWidget(w.check_details);row.addWidget(w.cancel_check);row.addStretch();sl.addLayout(row)
        al=QVBoxLayout();al.setContentsMargins(0,0,0,0);al.setSpacing(10);form.addLayout(al)
        w.area_button.setText('지도에서 영역 선택');w.clear_area_button.setText('선택 영역 지우기')
        row=QHBoxLayout();row.addWidget(w.area_button);row.addWidget(w.clear_area_button);row.addStretch();al.addLayout(row);al.addWidget(w.area_status);w.area_status.setWordWrap(True)
        of=QFormLayout()
        of.setContentsMargins(0,0,0,0)
        of.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        of.addRow('기준 날짜',w.reference_date)
        of.addRow('마지막 단계',w.endstep)
        of.addRow('메모리',w.memory)
        settings.addLayout(of)
        settings.addWidget(QLabel('추가 설정'))
        w.extra_cfg.use_outer_scroll()
        settings.addWidget(w.extra_cfg,1)
        tracks=w.v3_tracks;tracks.hide()
        try:w.input_path.textChanged.disconnect(tracks.live_changed)
        except (RuntimeError,TypeError):pass
        capture=tracks.capture
        def safe_capture(t):
            w.project.data.setdefault('v4',{})['input_path']=w.input_path.text()
            if self.orbit in ('ASC','DESC'):capture()
        tracks.capture=MethodType(safe_capture,tracks)
        previous=w.refresh_buttons
        def refresh(current):
            previous();self.update_state()
        w.refresh_buttons=MethodType(refresh,w)
        w.input_path.textChanged.connect(self.input_changed)
        old=w.invalidate_scan
        def invalidate(current):
            self._failure='';old();self.orbit=None;self.update_state()
        w.invalidate_scan=MethodType(invalidate,w)
        # Direct actions also require a verified direction; hiding track tabs must
        # not silently label an unknown/mixed input as ascending.
        for method in ('validate_mintpy','start_workflow'):
            fn=getattr(w,method)
            def guarded(current,fn=fn):
                self.update_state()
                if self.orbit not in ('ASC','DESC'):
                    current.error('데이터 체크에서 단일 ASC 또는 DESC 궤도를 확인해야 합니다.');return
                if current.report:current.report.pop('analysis_error',None)
                return fn()
            setattr(w,method,MethodType(guarded,w))
        for button,method in ((w.validate_button,'validate_mintpy'),(w.start,'start_workflow')):
            button.clicked.disconnect();button.clicked.connect(lambda checked=False,key=method:getattr(w,key)())
        w.job.finished.connect(self.execution_finished)
        self._timer=QTimer(self);self._timer.setInterval(200);self._timer.timeout.connect(self.poll_state);self._timer.start()
        self.update_state()

    def poll_state(self):
        w=self.workspace
        signature=(w.checking,w.preparing,w.job.active,w.validation_pending,w.scan_status.text(),id(w.report),bool(w.python),w.start.isEnabled())
        if signature!=self._signature:self._signature=signature;self.update_state()

    def input_changed(self,*_):
        self.orbit=None;self._failure='';self.update_state()

    def execution_finished(self,code,cancelled):
        w=self.workspace
        if w.report and code!=0 and not cancelled:
            tail='\n'.join(w.log.toPlainText().splitlines()[-36:])[-7000:]
            message=tail or f'엔진 종료 코드: {code}. 전체 로그를 확인하세요.'
            validation=w.report.get('engine_validation')
            if isinstance(validation,dict) and str(validation.get('status','')).upper() in ('FAIL','FAILED','ERROR'):
                if not validation.get('error'):validation['error']=message
            else:w.report['analysis_error']={'message':message,'exit_code':code,'path':str(w.last_run or '')}
        elif w.report and code==0:w.report.pop('analysis_error',None)
        self.update_state()

    def update_state(self):
        if self._updating:return
        self._updating=True
        try:
            w=self.workspace;report=w.report or {};scan_text=w.scan_status.text();direction=detected_orbit(report);self.orbit=direction
            if w.checking:self._failure='';self._checked_path=w.input_path.text()
            elif self._was_checking and not report and getattr(self,'_checked_path',None)==w.input_path.text():self._failure=scan_text
            self._was_checking=w.checking
            if direction in ('ASC','DESC'):
                w.v3_tracks.active=direction
                w.project.data.setdefault('v3',{})['active_track']=direction
                output=str(w.project.root/'analysis'/direction)
                if w.output_path.text()!=output:w.output_path.setText(output)
                set_label_text(self.orbit_label,'확인된 궤도  '+('ASC · 상승궤도' if direction=='ASC' else 'DESC · 하강궤도'))
                w.v3_tracks.capture()
            else:
                set_label_text(self.orbit_label,'ASC / DESC 혼합 · 궤도별 폴더를 선택하세요' if direction=='MIXED' else '궤도 방향 · 데이터 체크 후 표시')
                w.start.setEnabled(False);w.validate_button.setEnabled(False)
            tone='idle';detail='간섭쌍 폴더를 선택하고 데이터 체크를 실행하세요.'
            if w.job.active:
                text='해석 진행 중' if not w.validation_pending else 'MintPy 엔진 검증 중';tone='preparing';detail='실행 진행 상황은 화면 아래에서 확인할 수 있습니다.'
            elif w.preparing:text='분석 자료 준비 중';tone='preparing';detail='선택한 영역과 설정으로 입력 자료를 준비합니다.'
            elif w.checking:text='데이터 검사 중';tone='checking';detail='간섭쌍, 좌표 격자와 관측 날짜 연결 상태를 확인합니다.'
            elif report.get('analysis_error'):
                text='해석 실행 중 오류가 발생했습니다';tone='error';detail='아래 엔진 오류와 실행 폴더를 확인하세요. 전체 로그도 열 수 있습니다.'
            elif isinstance(report.get('engine_validation'),dict) and str(report['engine_validation'].get('status','')).upper() in ('FAIL','FAILED','ERROR','CANCELLED','STOPPED'):
                text='MintPy 엔진 검증을 완료하지 못했습니다';tone='error';detail='실패한 단계와 엔진 오류를 아래에서 확인하세요. 설정은 자동으로 완화하지 않습니다.'
            elif self._failure:
                text='데이터 검사를 완료하지 못했습니다';tone='error';detail=self._failure
                if 'cancel' in self._failure.lower():text='검사가 중단되었습니다';tone='warning'
            elif direction=='MIXED':text='ASC / DESC가 섞여 있습니다';tone='warning';detail='같은 궤도의 간섭쌍만 포함한 폴더를 선택하고 다시 검사하세요.'
            elif w.start.isEnabled():text='해석 준비 완료';tone='success';detail='MintPy 검증을 통과했습니다. 해석 시작을 누르세요.'
            elif report.get('status')=='READY' and direction:
                text='자료 확인 완료';tone='success';detail='이제 MintPy 검증을 실행하세요.' if w.python else '엔진 및 도움말에서 엔진을 연결한 뒤 MintPy 검증을 실행하세요.'
            elif report:
                text='입력 자료 확인이 필요합니다';tone='warning';detail='아래 검사 내용을 확인하고 해당 자료를 수정한 뒤 다시 검사하세요.'
                if not direction:detail+=' 궤도 방향을 확정하지 못해 분석을 시작할 수 없습니다.'
            else:text='입력 대기'
            issues=[item for item in extract_issues(report) if item.severity!='info']
            if issues and not (w.job.active or w.preparing or w.checking):
                text+=f' · 확인사항 {len(issues)}건'
                if tone!='error':tone='warning'
            if report and not w.checking:
                detail=f"간섭쌍 {report.get('count',len(report.get('pairs',[]))):,}개 · 관측일 {len(report.get('dates',[])):,}개 · {direction or '궤도 미확인'}\n"+detail
            display_report=report
            if self._failure and not report and not w.checking:
                display_report={'messages':[{'code':'SCAN_FAILED','severity':'ERROR','message':self._failure,'path':w.input_path.text(),
                    'action':'입력 경로와 검사 원문을 확인한 뒤 데이터 체크를 다시 실행하세요.'}]}
                detail='아래 오류 원문과 관련 폴더를 확인하세요.'
            self.check_status.set_state(text,detail,tone=tone,checking=w.checking,progress_text=scan_text,report=display_report)
        finally:self._updating=False
