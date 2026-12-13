"""The V6 input layout around NISAR's existing validated product controls."""
from .input_view import input_columns
from PySide6.QtWidgets import QWidget,QVBoxLayout,QHBoxLayout,QLabel,QPushButton


class NisarInput(QWidget):
    def __init__(self,w):
        super().__init__();root=QVBoxLayout(self);root.setContentsMargins(20,16,20,16);root.setSpacing(12)
        title=QLabel('데이터 인풋');title.setObjectName('v4PageTitle');root.addWidget(title)
        caption=QLabel('NISAR GUNW 간섭쌍은 LOS 변위 해석, SME2 제품은 표층수분 분석에 사용합니다. 같은 제품·궤도·프레임의 HDF5 파일을 선택하세요.')
        caption.setWordWrap(True);root.addWidget(caption)
        form,settings=input_columns(root,9)
        row=QHBoxLayout()
        for title,fn in (('입력 파일 선택',w.choose_files),('입력 폴더 선택',w.choose_folder),('선택 제거',w.remove_files)):
            button=QPushButton(title);button.clicked.connect(fn);row.addWidget(button)
        form.addLayout(row)
        w.data_tabs.setMinimumHeight(140);w.data_tabs.setMaximumHeight(155);form.addWidget(w.data_tabs);w.data_tabs.show()
        saved=QLabel('저장 위치  '+str(w.project.root));saved.setWordWrap(True);form.addWidget(saved)
        row=QHBoxLayout()
        for button,title in ((w.check_button,'1  데이터 체크'),(w.run_mintpy,'2  MintPy 해석 시작'),(w.run_sme,'2  표층수분 분석 시작')):
            button.setText(title);button.setMinimumHeight(42);row.addWidget(button);button.show()
        form.addLayout(row)
        for label in (w.input_status,w.readiness):label.setWordWrap(True);form.addWidget(label);label.show()
        area=QPushButton('지도에서 영역 선택');area.clicked.connect(w.show_research);form.addWidget(area)
        form.addWidget(w.area_status);w.area_status.show()
        settings.addWidget(w.setup_tabs)
        w.setup_tabs.show()
        settings.addStretch()
