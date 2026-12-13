"""Render the current Studio-owned approval or follow-up question beside the composer."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QComboBox, QFrame, QHBoxLayout, QLabel, QLineEdit,
                               QPushButton, QScrollArea, QVBoxLayout, QWidget)

from .codex_approvals import (COMMAND, FILES, MCP, PERMISSIONS, QUESTIONS, form_content, form_questions,
                              permission_prompt, provider_caption)
from .spatial_controls import set_choice_enabled


class RequestCard(QFrame):
    def __init__(self, session):
        super().__init__()
        self.session = session
        self.manager = session.requests
        self.setObjectName('codexRequestCard')
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.layout_box = QVBoxLayout(self)
        self.layout_box.setContentsMargins(12, 10, 12, 10)
        self.uid = None
        self.content = None
        self.inputs = {}
        self.manager.changed.connect(self.refresh)
        self.refresh()

    def apply_theme(self, dark):
        surface, border, ink = ('#242424', '#393939', '#f1f1f1') if dark else ('#fafafa', '#dedede', '#252525')
        button = '#383838' if dark else '#ececec'
        primary, primary_ink = ('#eaeaea', '#212121') if dark else ('#292929', '#ffffff')
        self.setStyleSheet(f'QFrame#codexRequestCard {{background:{surface};border:1px solid {border};border-radius:12px;}}'
                           f'QFrame#codexRequestCard QLabel {{background:transparent;color:{ink};font-size:13px;}}'
                           'QLabel#codexRequestTitle {font-weight:600;}'
                           f'QPushButton {{color:{ink};background:{button};border:0;border-radius:7px;'
                           'min-height:20px;padding:3px 9px;font-size:12px;}'
                           f'QPushButton#codexAccept {{color:{primary_ink};background:{primary};}}'
                           f'QPushButton#codexAccept:disabled {{color:{ink};background:{button};}}'
                           f'QPushButton:focus {{border:1px solid {ink};}}')

    def refresh(self):
        uid = next(iter(self.manager.requests), None)
        if uid is None:
            self.hide()
        if uid == self.uid and self.content is not None:
            return
        self.uid = uid
        if self.content is not None:
            self.layout_box.removeWidget(self.content)
            self.content.hide()
            self.content.deleteLater()
            self.content = None
        self.inputs = {}
        if uid is None:
            return
        _, _, method, params = self.manager.requests[uid]
        tr = self.session._tr
        self.form_fields = form_questions(params) if method == MCP else None
        self.content = QWidget()
        box = QVBoxLayout(self.content)
        box.setContentsMargins(0, 0, 0, 0)
        title = tr('Codex 질문', 'Question from Codex') if method == QUESTIONS else tr('허용 요청', 'Permission request')
        heading = QLabel(title)
        heading.setObjectName('codexRequestTitle')
        box.addWidget(heading)
        if method != QUESTIONS:
            details = QLabel()
            details.setTextFormat(Qt.PlainText)
            details.setWordWrap(True)
            details.setTextInteractionFlags(Qt.TextSelectableByMouse | Qt.TextSelectableByKeyboard)
            prompt = getattr(self.manager, 'prompt_text', None)
            details.setText(prompt(method, params) if prompt else permission_prompt(self.session, method, params))
            details.setAccessibleName(tr('요청 설명', 'Permission summary'))
            box.addWidget(details)
        if method == QUESTIONS or self.form_fields:
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            scroll.setFrameShape(QFrame.NoFrame)
            panel = QWidget()
            form = QVBoxLayout(panel)
            form.setContentsMargins(0, 0, 0, 0)
            for question in self.form_fields or params.get('questions', []):
                self._add_question(form, question)
            scroll.setWidget(panel)
            scroll.setFixedHeight(min(145, max(65, panel.sizeHint().height()+6)))
            box.addWidget(scroll)
        buttons = QHBoxLayout()
        buttons.addStretch()
        deny = QPushButton(tr('건너뛰기', 'Skip') if method == QUESTIONS else tr('거절', 'Decline'))
        self.accept = QPushButton(tr('답변 보내기', 'Send answer') if method == QUESTIONS else tr('이번 요청 허용', 'Allow once'))
        self.accept.setObjectName('codexAccept')
        if method == PERMISSIONS:
            self.accept.setText(tr('이번 작업에 허용', 'Allow for this task'))
        elif method == FILES and params.get('grantRoot'):
            self.accept.setText(tr('폴더 쓰기 허용', 'Allow folder access'))
        deny.clicked.connect(lambda: self.manager.respond(uid, False))
        self.accept.clicked.connect(lambda: self.manager.respond(uid, True, self._values()))
        buttons.addWidget(deny)
        buttons.addWidget(self.accept)
        box.addLayout(buttons)
        self.layout_box.addWidget(self.content)
        if method in (QUESTIONS, MCP):
            self._validate()
            if method == MCP and self.form_fields is None:
                self.accept.hide()
        elif method == COMMAND and params.get('availableDecisions') is not None:
            self.accept.setEnabled('accept' in params['availableDecisions'])
        self.show()

    def _add_question(self, form, question):
        tr = self.session._tr
        label = QLabel()
        label.setTextFormat(Qt.PlainText)
        caption = question['question'] or tr('요청한 값', 'Requested value')
        label.setText(caption)
        label.setWordWrap(True)
        form.addWidget(label)
        options = question.get('options') or []
        combo = None
        edit = None
        if options:
            combo = QComboBox()
            combo.setAccessibleName(caption)
            combo.setPlaceholderText(tr('선택하세요', 'Choose an option'))
            for option in options:
                name = option['label']
                if self.form_fields:
                    name = provider_caption(name)
                combo.addItem(name or tr('제공자 화면에서 확인할 선택지', 'Option requiring the provider interface'),
                              option.get('value', option['label']))
                if not name:
                    set_choice_enabled(combo,combo.count()-1,False)
                combo.setItemData(combo.count()-1, option.get('description', ''), Qt.ToolTipRole)
            if question.get('isOther'):
                combo.addItem(tr('직접 입력', 'Write an answer'), None)
            combo.setCurrentIndex(-1)
            form.addWidget(combo)
        if not options or question.get('isOther'):
            edit = QLineEdit()
            edit.setAccessibleName(caption)
            edit.setMaxLength(min(8192, (question.get('spec') or {}).get('maxLength', 8192)))
            if question.get('isSecret'):
                edit.setEchoMode(QLineEdit.Password)
            if combo is not None:
                edit.hide()
                combo.currentIndexChanged.connect(lambda index: edit.setVisible(index >= 0 and combo.currentData() is None))
            edit.textChanged.connect(self._validate)
            form.addWidget(edit)
        if combo is not None:
            combo.currentIndexChanged.connect(self._validate)
        self.inputs[question['id']] = combo, edit

    def _values(self):
        values = {}
        for uid, (combo, edit) in self.inputs.items():
            if combo is not None:
                if combo.currentIndex() < 0:
                    continue
                if combo.currentData() is not None:
                    values[uid] = combo.currentData()
                    continue
            if edit is not None and edit.text().strip():
                values[uid] = edit.text().strip()
        return values

    def _validate(self, *_):
        if hasattr(self, 'accept'):
            values = self._values()
            if self.form_fields is not None:
                self.accept.setEnabled(form_content(self.form_fields, values) is not None)
            else:
                self.accept.setEnabled(len(values) == len(self.inputs))
