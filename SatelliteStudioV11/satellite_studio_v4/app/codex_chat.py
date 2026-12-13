"""Connection picker and single, detachable Studio chat surface."""
from math import ceil
import os
from pathlib import Path
from time import monotonic
from uuid import uuid4
from .chat_activity import ActivityGroup

from PySide6.QtCore import QEasingCurve, QPoint, Qt, QSize, QTimer, QUrl, QVariantAnimation, Signal
from PySide6.QtGui import (QColor, QFont, QFontMetricsF, QIcon, QPainter, QPalette, QPen, QPixmap,
                           QDesktopServices, QTextCharFormat, QTextCursor)
from PySide6.QtWidgets import (
    QApplication, QDialog, QDockWidget, QFileDialog, QFrame, QHBoxLayout, QLabel, QMenu, QPlainTextEdit,
    QPushButton, QScrollArea, QSizePolicy, QTextBrowser, QTextEdit, QToolButton, QVBoxLayout, QWidget,
)


def control_icon(symbol, color):
    canvas = QPixmap(32, 32)
    canvas.fill(Qt.GlobalColor.transparent)
    painter = QPainter(canvas)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.scale(2, 2)
    painter.setPen(QPen(QColor(color), 1.45, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    if symbol == 'check':
        painter.drawLine(2, 8, 6, 12)
        painter.drawLine(6, 12, 14, 4)
    elif symbol == 'close':
        painter.drawLine(4, 4, 12, 12)
        painter.drawLine(4, 12, 12, 4)
    elif symbol == 'send':
        painter.drawLine(8, 13, 8, 3)
        painter.drawLine(8, 3, 4, 7)
        painter.drawLine(8, 3, 12, 7)
    elif symbol == 'stop':
        painter.fillRect(4, 4, 8, 8, QColor(color))
    else:
        painter.drawRect(2, 3, 12, 10)
        if symbol == 'dock':
            painter.drawLine(10, 3, 10, 13)
        else:
            painter.drawLine(6, 1, 15, 1)
            painter.drawLine(15, 1, 15, 9)
    painter.end()
    return QIcon(canvas)


def plain_label(text=''):
    label = QLabel(text)
    label.setTextFormat(Qt.TextFormat.PlainText)
    return label


class ConnectionPicker(QDialog):
    def __init__(self, connection):
        super().__init__(connection.window)
        self.connection = connection
        self.path = ''
        self.claude_path = ''
        self.searched = False
        self.setObjectName('agentConnectionPicker')
        self.setProperty('agentSecret', True)
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        self.resize(510, 330)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(12)
        header = QHBoxLayout()
        self.heading = plain_label()
        font = self.heading.font()
        font.setBold(True)
        self.heading.setFont(font)
        header.addWidget(self.heading, 1)
        self.search = QPushButton()
        self.search.clicked.connect(self.discover)
        header.addWidget(self.search)
        layout.addLayout(header)
        self.row = QPushButton()
        self.row.setMinimumHeight(40)
        self.row.setStyleSheet('text-align:left; padding-left:14px; font-weight:600;')
        self.row.clicked.connect(self.connect_selected)
        layout.addWidget(self.row)
        self.detail = plain_label()
        self.detail.setWordWrap(True)
        self.detail.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.detail, 1)
        self.browse = QPushButton()
        self.browse.clicked.connect(self.choose_executable)
        layout.addWidget(self.browse, 0, Qt.AlignmentFlag.AlignLeft)
        self.claude_row = QPushButton()
        self.claude_row.setMinimumHeight(40)
        self.claude_row.setStyleSheet('text-align:left; padding-left:14px; font-weight:600;')
        self.claude_row.clicked.connect(self.connect_claude)
        layout.addWidget(self.claude_row)
        self.claude_detail = plain_label()
        self.claude_detail.setWordWrap(True)
        self.claude_detail.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.claude_detail, 1)
        self.claude_browse = QPushButton()
        self.claude_browse.clicked.connect(self.choose_claude)
        layout.addWidget(self.claude_browse, 0, Qt.AlignmentFlag.AlignLeft)
        actions = QHBoxLayout()
        self.more = QToolButton()
        self.more.setMenu(connection.menu)
        self.more.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        actions.addWidget(self.more)
        actions.addStretch()
        # One button opens a window for every connected agent.
        self.chat = QPushButton()
        self.chat.setObjectName('primary')
        self.chat.clicked.connect(self.open_chat)
        actions.addWidget(self.chat)
        layout.addLayout(actions)
        self.update_controls()

    def discover(self):
        from .codex_session import find_codex
        from .claude_session import find_claude, valid_claude
        self.path = find_codex()
        if not self.path:
            saved = self.connection.window.state.value('codex/executable', '', type=str)
            self.path = saved if self._valid_executable(saved) else ''
        saved = self.connection.window.state.value('claude/executable', '', type=str)
        self.claude_path = find_claude(saved if valid_claude(saved) else '')
        self.searched = True
        self.connection.codex_detail = ''
        self.connection.claude_detail = ''
        self.update_controls()

    def choose_claude(self):
        from .claude_session import valid_claude
        tr = self.connection.text
        pattern = 'Claude Code (claude.exe claude.cmd)' if os.name == 'nt' else 'Claude Code (claude)'
        filename, _ = QFileDialog.getOpenFileName(self, tr('Claude Code 실행 파일 선택', 'Select the Claude Code executable'),
                                                  '', pattern)
        if not filename:
            return
        self.searched = True
        if valid_claude(filename):
            self.claude_path = filename
            self.connection.window.state.setValue('claude/executable', filename)
            self.connection.claude_detail = ''
        else:
            self.connection.claude_detail = tr('Claude Code 실행 파일을 선택하세요.', 'Select the Claude Code executable.')
        self.update_controls()

    def connect_claude(self):
        c = self.connection
        if c.claude.state == 'login_required':
            c.claude.retry_sign_in()
            return
        if not self.claude_path or c.claude.state in ('ready', 'busy', 'connecting'):
            return
        if not c.bridge or not c.bridge.enabled:
            c.set_enabled(True)
        if c.bridge and c.bridge.enabled:
            c.claude.connect_agent(self.claude_path)
        else:
            self.update_controls()


    @staticmethod
    def _valid_executable(filename):
        expected = 'codex.exe' if os.name == 'nt' else 'codex'
        return bool(filename and Path(filename).is_absolute() and Path(filename).name.casefold() == expected
                    and Path(filename).is_file() and os.access(filename, os.X_OK))

    def choose_executable(self):
        tr = self.connection.text
        title = tr('Codex CLI 실행 파일 선택', 'Select the Codex CLI executable')
        pattern = 'Codex CLI (codex.exe)' if os.name == 'nt' else 'Codex CLI (codex)'
        filename, _ = QFileDialog.getOpenFileName(self, title, '', pattern)
        if not filename:
            return
        self.searched = True
        if self._valid_executable(filename):
            self.path = filename
            self.connection.window.state.setValue('codex/executable', filename)
            self.connection.codex_detail = ''
        else:
            self.connection.codex_detail = tr('Codex CLI 실행 파일을 선택하세요.', 'Select the Codex CLI executable.')
        self.update_controls()

    def connect_selected(self):
        if self.connection.codex.state == 'login_required':
            self.connection.codex.login()
            return
        if not self.path or self.connection.codex.state in ('ready', 'busy', 'connecting'):
            return
        if not self.connection.bridge or not self.connection.bridge.enabled:
            self.connection.set_enabled(True)
        if self.connection.bridge and self.connection.bridge.enabled:
            self.connection.codex.connect_agent(self.path)
        else:
            self.update_controls()

    def open_chat(self):
        self.hide()
        self.connection.open_chats()

    def update_controls(self):
        c = self.connection
        tr = c.text
        state = c.codex.state
        connected = state in ('ready', 'busy')
        self.setWindowTitle(tr('AI 에이전트 연결', 'AI agent connection'))
        self.heading.setText(tr('이 PC의 에이전트', 'Agents on this PC'))
        self.search.setText(tr('연결 찾기', 'Find agents'))
        self.search.setEnabled(not c.qa_disabled and state not in ('connecting', 'busy'))
        self.browse.setText(tr('Codex 실행 파일 직접 선택…', 'Choose Codex executable…'))
        self.browse.setVisible(self.searched and not connected and state == 'disconnected'
                               and not c.qa_disabled and (not self.path or bool(c.codex_detail)))
        self.row.setVisible(bool(self.path) or connected or state == 'connecting')
        self.row.setEnabled((bool(self.path) or connected) and state != 'connecting' and not c.qa_disabled)
        self.row.setIcon(control_icon('check', '#38ac85') if connected else QIcon())
        self.row.setText('Codex  ·  ' + tr('연결됨', 'Connected') if connected else
                         ('Codex  ·  ' + tr('연결 중…', 'Connecting…') if state == 'connecting' else
                          'Codex  ·  ' + tr('선택하여 연결', 'Select to connect')))
        if state == 'login_required':
            self.row.setText(tr('Codex  ·  브라우저에서 로그인', 'Codex  ·  Sign in with your browser'))
        self.row.setToolTip(str(self.path))
        if c.qa_disabled:
            detail = tr('이 검증 실행에서는 연결이 꺼져 있습니다.', 'Agent connections are disabled in this verification run.')
        elif c.start_error and not c.bridge:
            detail = tr('Studio 연결을 시작할 수 없습니다. 연결 설정에서 다시 시도하세요.',
                        'Studio could not start the connection. Retry from connection settings.')
        elif c.codex_detail and not connected:
            detail = c.codex_detail
        elif connected and not c.in_workspace():
            detail = tr('Codex가 연결되었습니다. 프로젝트를 열면 채팅을 시작할 수 있습니다.',
                        'Codex is connected. Open a project to start chatting.')
        elif connected:
            detail = tr('채팅 열기를 누르면 Codex 채팅창이 열립니다.',
                        'Choose Open chat to open the Codex chat window.')
        elif state == 'connecting':
            detail = tr('Codex 로그인과 Studio 연결을 확인하고 있습니다.', 'Checking the Codex account and Studio connection.')
        elif self.path:
            detail = tr('위의 Codex를 선택하면 현재 로그인으로 연결합니다.',
                        'Select Codex to connect with your current sign-in.')
        elif self.searched:
            detail = tr('이 PC에서 Codex를 찾지 못했습니다. 설치 경로를 직접 선택하거나 설치 후 다시 찾아보세요.',
                        'Codex was not found. Choose its executable or install Codex and search again.')
        else:
            detail = tr('연결 찾기를 눌러 이 PC에 설치된 Codex와 Claude Code를 찾으세요.',
                        'Choose Find agents to locate Codex and Claude Code on this PC.')
        self.detail.setText(detail)
        self.more.setText(tr('연결 설정', 'Settings'))
        claude_connected = self._update_claude()
        self.chat.setText(tr('채팅 열기', 'Open chat'))
        self.chat.setEnabled((connected or claude_connected) and c.in_workspace())

    def _update_claude(self):
        c = self.connection
        tr = c.text
        state = c.claude.state if (c._claude or self.claude_path) else 'disconnected'
        connected = state in ('ready', 'busy')
        self.claude_browse.setText(tr('Claude Code 실행 파일 직접 선택…', 'Choose Claude Code executable…'))
        self.claude_browse.setVisible(self.searched and state == 'disconnected' and not c.qa_disabled
                                      and (not self.claude_path or bool(c.claude_detail)))
        self.claude_row.setVisible(bool(self.claude_path) or connected or state in ('connecting', 'login_required'))
        self.claude_row.setEnabled((bool(self.claude_path) or connected) and state != 'connecting' and not c.qa_disabled)
        self.claude_row.setIcon(control_icon('check', '#38ac85') if connected else QIcon())
        self.claude_row.setToolTip(str(self.claude_path))
        if connected:
            self.claude_row.setText('Claude  ·  ' + tr('연결됨', 'Connected'))
        elif state == 'connecting':
            self.claude_row.setText('Claude  ·  ' + tr('연결 중…', 'Connecting…'))
        elif state == 'login_required':
            self.claude_row.setText('Claude  ·  ' + tr('로그인 후 눌러서 다시 연결', 'Sign in, then select to reconnect'))
        else:
            self.claude_row.setText('Claude  ·  ' + tr('선택하여 연결', 'Select to connect'))
        if c.qa_disabled:
            detail = ''
        elif state == 'login_required':
            detail = c.claude.detail or tr('Claude Code에 로그인하세요.', 'Sign in to Claude Code.')
        elif c.claude_detail and not connected:
            detail = c.claude_detail
        elif connected and not c.in_workspace():
            detail = tr('Claude가 연결되었습니다. 프로젝트를 열면 채팅을 시작할 수 있습니다.',
                        'Claude is connected. Open a project to start chatting.')
        elif connected:
            detail = tr('채팅 열기를 누르면 Claude 채팅창이 열립니다.',
                        'Choose Open chat to open the Claude chat window.')
        elif state == 'connecting':
            detail = tr('Claude Code 로그인과 Studio 연결을 확인하고 있습니다.',
                        'Checking the Claude Code sign-in and Studio connection.')
        elif self.claude_path:
            detail = tr('Claude를 선택하면 Claude Code 로그인으로 연결합니다. Codex와 함께 연결할 수 있습니다.',
                        'Select Claude to connect with your Claude Code sign-in. It can run alongside Codex.')
        elif self.searched:
            detail = tr('이 PC에서 Claude Code를 찾지 못했습니다. 실행 파일을 직접 선택하세요.',
                        'Claude Code was not found. Choose its executable.')
        else:
            detail = ''
        self.claude_detail.setText(detail)
        self.claude_detail.setVisible(bool(detail))
        return connected


class MessageInput(QPlainTextEdit):
    submitted = Signal()

    def __init__(self):
        super().__init__()
        self.composing = False
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.document().setDocumentMargin(0)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.measure = QTimer(self)
        self.measure.setSingleShot(True)
        self.measure.timeout.connect(self.fit_lines)
        self.textChanged.connect(self.measure.start)
        self.setFixedHeight(28)

    def fit_lines(self):
        line = self.fontMetrics().lineSpacing()
        maximum = 5 * line
        layout = self.document().documentLayout()
        block = self.document().firstBlock()
        height = 0
        while block.isValid() and height < maximum:
            height += layout.blockBoundingRect(block).height()
            block = block.next()
        target = max(28, min(ceil(height), maximum) + 4)
        if target != self.height():
            self.setFixedHeight(target)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if event.oldSize().width() != event.size().width():
            self.measure.start()

    def inputMethodEvent(self, event):
        self.composing = bool(event.preeditString())
        super().inputMethodEvent(event)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and event.modifiers() in (
                Qt.KeyboardModifier.NoModifier, Qt.KeyboardModifier.ControlModifier):
            if self.composing:
                QApplication.inputMethod().commit()
            else:
                self.submitted.emit()
            event.accept()
        else:
            super().keyPressEvent(event)


class MessageBody(QTextBrowser):
    """Selectable text with a document-height viewport inside the shared scroll area."""
    def __init__(self, text='', *, bubble=False, muted=False):
        super().__init__()
        from .chat_markdown import ChatDocument, chat_font, prose_block
        font = chat_font(muted)
        self.setFont(font)
        self.setDocument(ChatDocument(self))
        self.document().setDefaultFont(font)
        self.document().setIndentWidth(22)
        self.bubble = bubble
        self.muted = muted
        self.activity_text = '' if muted else None
        self.file_source = None
        self.source_chunks = []
        self.live_prose = None
        self.web_links = set()
        self.setOpenLinks(False)
        self.setOpenExternalLinks(False)
        self.anchorClicked.connect(self.open_document)
        self.setReadOnly(True)
        self.setUndoRedoEnabled(False)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setProperty('localeKeep', True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff if bubble
                                          else Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.setMinimumWidth(0)
        self.document().setDocumentMargin(0)
        self.apply_theme()
        self.textCursor().setBlockFormat(prose_block(line_height=20 if muted else 22))
        # Streaming inserts change the document size many times per frame. Resize the
        # row once per event-loop pass so the transcript relayouts once, not per token.
        self._fit_pending = QTimer(self)
        self._fit_pending.setSingleShot(True)
        self._fit_pending.setInterval(0)
        self._fit_pending.timeout.connect(self.fit)
        self.document().documentLayout().documentSizeChanged.connect(self.schedule_fit)
        self.horizontalScrollBar().rangeChanged.connect(self.schedule_fit)
        self.append_chunk(text)
        self.fit()

    def apply_theme(self):
        from satellite_studio_v4.platform.presentation import current_theme
        dark = current_theme() == 'dark'
        self.link_color = '#c3a5ff' if dark else '#59349d'
        if self.file_source is not None:
            from .chat_markdown import recolor_links
            recolor_links(self.document(), self.link_color)
        if self.bubble:
            fill, ink = ('#49327e', '#ffffff') if dark else ('#ece4fb', '#35254d')
            style = f'background:{fill}; color:{ink}; border-radius:15px; padding:8px 13px; font-size:14px;'
        else:
            ink = ('#a5a5a5' if dark else '#626268') if self.muted else ('#f0f0f0' if dark else '#212126')
            style = f'background:transparent; color:{ink}; padding:0; font-size:{13 if self.muted else 14}px;'
        self.setStyleSheet('QTextEdit {border:0; font-family:"Segoe UI","Malgun Gothic",sans-serif; ' + style + '}')

    def schedule_fit(self, *_):
        if not self._fit_pending.isActive():
            self._fit_pending.start()

    def fit(self, *_):
        self._fit_pending.stop()
        height = ceil(self.document().size().height()) + (16 if self.bubble else 1)
        if not self.bubble and self.horizontalScrollBar().maximum() > 0:
            height += self.horizontalScrollBar().sizeHint().height()
        if height != self.height():
            self.setFixedHeight(max(18, height))

    def append_chunk(self, text):
        if self.activity_text is not None:
            self.activity_text += text
            return
        if self.file_source is not None:
            self.setPlainText(self.file_source)
        self.source_chunks.append(text)
        cursor = QTextCursor(self.document())
        cursor.movePosition(QTextCursor.MoveOperation.End)
        cursor.beginEditBlock()
        cursor.insertText(text)
        cursor.endEditBlock()

    def open_document(self, url):
        from .chat_file_links import local_document
        from .chat_markdown import web_link
        if web_link(url) and url.toString() in self.web_links:
            QDesktopServices.openUrl(url)
            return
        path = local_document(url.toLocalFile(), None) if url.isLocalFile() else None
        if path:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    def append_live_text(self, text):
        from .chat_markdown import LiveProse
        if self.live_prose is None:
            previous = self.toPlainText()
            if previous:
                self.setPlainText('')
            self.live_prose = LiveProse()
            if previous:
                self.source_chunks = [previous]
                self.live_prose.append(self.document(), previous)
        self.source_chunks.append(text)
        self.live_prose.append(self.document(), text)

    def contextMenuEvent(self, event):
        from .chat_file_links import local_document
        url = QUrl(self.anchorAt(event.pos()))
        path = local_document(url.toLocalFile(), None) if url.isLocalFile() else None
        if not path:
            return super().contextMenuEvent(event)
        menu = self.createStandardContextMenu()
        menu.addSeparator()
        translate = getattr(self, 'translate', lambda ko, en: ko)
        menu.addAction(translate('파일 열기', 'Open file'), lambda: self.open_document(url))
        menu.addAction(translate('파일이 있는 폴더 열기', 'Open containing folder'),
                       lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(path.parent))))
        menu.addAction(translate('파일 경로 복사', 'Copy file path'),
                       lambda: QApplication.clipboard().setText(str(path)))
        menu.exec(event.globalPos())
        menu.deleteLater()

    def toPlainText(self):
        if self.activity_text is not None:
            return self.activity_text
        return self.file_source if self.file_source is not None else ''.join(self.source_chunks)

    def setPlainText(self, text):
        if self.activity_text is not None:
            self.activity_text = text
            return
        self.file_source = None
        self.live_prose = None
        self.source_chunks = [text]
        self.web_links.clear()
        from .chat_markdown import prose_block
        cursor = QTextCursor(self.document())
        cursor.beginEditBlock()
        cursor.select(QTextCursor.Document)
        cursor.removeSelectedText()
        cursor.setBlockFormat(prose_block(line_height=20 if self.muted else 22))
        cursor.insertText(text, QTextCharFormat())
        cursor.endEditBlock()

    def materialize_activity(self):
        if self.activity_text is not None:
            text, self.activity_text = self.activity_text, None
            self.append_chunk(text)

    def link_files(self, project):
        from .chat_markdown import needs_render, render
        source = self.toPlainText()
        if self.file_source is not None or not source:
            return
        if self.live_prose is not None and not needs_render(source, project):
            # The streamed styling already matches the final Markdown. Re-rendering
            # would only reflow the finished reply and make it jump.
            self.live_prose = None
            self.file_source = source
            self.source_chunks.clear()
            return
        self.setUpdatesEnabled(False)
        try:
            self.web_links = render(self.document(), source, project, self.link_color)
            self.live_prose = None
            self.file_source = source
            self.source_chunks.clear()
            self.fit()
        finally:
            self.setUpdatesEnabled(True)

    def wheelEvent(self, event):
        event.ignore()


class Transcript(QScrollArea):
    def __init__(self):
        super().__init__()
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setStyleSheet('QScrollArea {background:transparent; border:0;}')
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.content = QWidget()
        self.content.setAutoFillBackground(False)
        self.rows = QVBoxLayout(self.content)
        self.rows.setContentsMargins(0, 9, 0, 10)
        self.rows.setSpacing(12)
        self.rows.addStretch(1)
        self.setWidget(self.content)
        self.content.setAutoFillBackground(False)
        self.bubbles = []
        self.follow = True
        self._scrolling = False
        self._stream_until = 0.0
        self._scroll = QVariantAnimation(self)
        self._scroll.setDuration(72)
        self._scroll.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._scroll.valueChanged.connect(self._set_scroll)
        bar = self.verticalScrollBar()
        bar.valueChanged.connect(self._scrolled)
        bar.sliderPressed.connect(self.pause_follow)
        bar.sliderReleased.connect(lambda: self._scrolled(bar.value()))
        bar.rangeChanged.connect(self._range_changed)

    def _set_scroll(self, value):
        self._scrolling = True
        try:
            self.verticalScrollBar().setValue(int(value))
        finally:
            self._scrolling = False

    def _scrolled(self, value):
        if self._scrolling:
            return
        bar = self.verticalScrollBar()
        self.follow = not bar.isSliderDown() and value >= bar.maximum() - 2
        self._scroll.stop()

    def streaming(self):
        self._stream_until = monotonic() + .12

    def _range_changed(self, minimum, maximum):
        if not self.follow:
            return
        bar = self.verticalScrollBar()
        distance = maximum - bar.value()
        if 0 < distance <= self.viewport().height() // 2 and monotonic() < self._stream_until:
            # Interpolate only the viewport offset; every received character is already visible
            # to the document before the next frame. A reader's scroll cancels this animation.
            if self._scroll.state() == QVariantAnimation.State.Running:
                self._scroll.setEndValue(maximum)
            else:
                self._scroll.setStartValue(bar.value())
                self._scroll.setEndValue(maximum)
                self._scroll.start()
        else:
            self._scroll.stop()
            self._set_scroll(maximum)

    def add_row(self, widget):
        self.rows.insertWidget(self.rows.count() - 1, widget)

    def add_activity(self, body, text, translate):
        last = self.rows.itemAt(self.rows.count() - 2) if self.rows.count() > 1 else None
        group = last.widget() if last else None
        if not isinstance(group, ActivityGroup):
            group = ActivityGroup(translate)
            group.resizing.connect(self.pause_follow)
            self.add_row(group)
        group.add(body, text)

    def pause_follow(self):
        self.follow = False
        self._scroll.stop()

    def expanded_groups(self):
        return {i: w.toggle.isChecked() for i in range(self.rows.count() - 1)
                if isinstance(w := self.rows.itemAt(i).widget(), ActivityGroup)}

    def user_message(self, text):
        wrapper = QWidget()
        wrapper.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        row = QHBoxLayout(wrapper)
        row.setContentsMargins(0, 0, 0, 0)
        body = MessageBody(text, bubble=True)
        wrapper.message_bubble = body
        body.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.bubbles.append(body)
        row.addWidget(body, 0, Qt.AlignmentFlag.AlignRight)
        self.add_row(wrapper)
        body.ensurePolished()
        metrics = QFontMetricsF(body.document().defaultFont(), body.viewport())
        body.natural_width = ceil(max((metrics.horizontalAdvance(line) for line in text.splitlines()), default=0)) + 30
        self._size_bubble(body)
        return body

    def _size_bubble(self, body):
        body.setFixedWidth(max(50, min(int(self.viewport().width() * .81), body.natural_width)))

    def resizeEvent(self, event):
        width = self.viewport().width()
        if width != getattr(self, '_wrapped_width', None):
            self._wrapped_width = width
            if self.rows.count() > 30 and self.isVisible():
                if not hasattr(self, '_resize_idle'):
                    self._resize_idle = QTimer(self)
                    self._resize_idle.setSingleShot(True)
                    self._resize_idle.timeout.connect(self._finish_resize)
                if not self._resize_idle.isActive():
                    top = -self.content.y()
                    margin = self.viewport().height()
                    for i in range(self.rows.count() - 1):
                        row = self.rows.itemAt(i).widget()
                        rect = row.geometry()
                        if not row.isHidden() and (rect.bottom() < top - margin or rect.top() > top + 2 * margin):
                            policy = row.sizePolicy()
                            policy.setRetainSizeWhenHidden(True)
                            row.setSizePolicy(policy)
                            row.reflow_deferred = True
                            row.hide()
                self._resize_idle.start(120)
            for body in self.bubbles:
                if not getattr(body.parentWidget(), 'reflow_deferred', False):
                    self._size_bubble(body)
        super().resizeEvent(event)

    def _finish_resize(self):
        for i in range(self.rows.count() - 1):
            row = self.rows.itemAt(i).widget()
            if getattr(row, 'reflow_deferred', False):
                row.reflow_deferred = False
                if hasattr(row, 'message_bubble'):
                    self._size_bubble(row.message_bubble)
                row.show()

    def scrollContentsBy(self, dx, dy):
        super().scrollContentsBy(dx, dy)
        if dy and hasattr(self, '_resize_idle') and self._resize_idle.isActive():
            top = -self.content.y()
            bottom = top + self.viewport().height()
            for i in range(self.rows.count() - 1):
                row = self.rows.itemAt(i).widget()
                rect = row.geometry()
                if getattr(row, 'reflow_deferred', False) and rect.bottom() >= top and rect.top() <= bottom:
                    row.reflow_deferred = False
                    if hasattr(row, 'message_bubble'):
                        self._size_bubble(row.message_bubble)
                    row.show()

    def hideEvent(self, event):
        if hasattr(self, '_resize_idle') and self._resize_idle.isActive():
            self._resize_idle.stop()
            self._finish_resize()
        super().hideEvent(event)

    def toPlainText(self):
        return '\n'.join(body.toPlainText() for body in self.content.findChildren(QTextEdit))


class ChatDock(QDockWidget):
    def __init__(self, connection, session=None, provider='Codex'):
        super().__init__(connection.window)
        self.connection = connection
        self.session = session if session is not None else connection.codex
        self.provider = provider
        # Claude replies continue below the tool rows they follow, as in the Claude app.
        self.split_replies = provider != 'Codex'
        self.progress_blocks = {}
        self.displayed_rows = {}
        self.reply_body = None
        self._stream_visible = False
        self.pending_text = {}
        from .chat_archive import ChatArchive
        self.archive = ChatArchive()
        self.project_key = ''
        from .chat_undo import FileUndo
        self.file_undo = FileUndo(self)
        self.dirty_rows = {}
        self.draft_changed = False
        self.save_timer = QTimer(self)
        self.save_timer.setSingleShot(True)
        self.save_timer.setInterval(500)
        self.save_timer.timeout.connect(self.save_archive)
        self.text_flush = QTimer(self)
        self.text_flush.setSingleShot(True)
        self.text_flush.timeout.connect(self.flush_text)
        self.setObjectName('studioCodexChat' if provider == 'Codex' else f'studio{provider}Chat')
        self.setProperty('agentSecret', True)
        self.is_studio_chat = True
        self.setAllowedAreas(Qt.DockWidgetArea.RightDockWidgetArea | Qt.DockWidgetArea.LeftDockWidgetArea)
        self.setFeatures(QDockWidget.DockWidgetFeature.DockWidgetClosable |
                         QDockWidget.DockWidgetFeature.DockWidgetMovable |
                         QDockWidget.DockWidgetFeature.DockWidgetFloatable)
        from .chat_titlebar import ChatTitleBar
        title = ChatTitleBar(self)
        title.setObjectName('codexChatTitle')
        title.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        bar = QHBoxLayout(title)
        bar.setContentsMargins(16, 6, 9, 6)
        self.caption = plain_label()
        self.caption.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.caption.setStyleSheet('font-family:"Segoe UI","Malgun Gothic";font-size:14px;font-weight:600;')
        bar.addWidget(self.caption, 1)
        self.float_button = QToolButton()
        self.close_button = QToolButton()
        for button in (self.float_button, self.close_button):
            button.setAutoRaise(True)
            button.setStyleSheet('QToolButton {padding:2px;min-height:0;border:0;background:transparent;}'
                                 'QToolButton:hover {background:rgba(128,128,128,48);}')
            button.setFixedSize(26, 24)
            bar.addWidget(button)
        self.float_button.clicked.connect(lambda: self.setFloating(not self.isFloating()))
        self.close_button.clicked.connect(self.close)
        self.setTitleBarWidget(title)

        body = QWidget()
        body.setObjectName('codexChatBody')
        body.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        body.setMinimumSize(232, 220)
        layout = QVBoxLayout(body)
        layout.setContentsMargins(14, 0, 14, 12)
        layout.setSpacing(6)
        self.welcome = plain_label()
        self.welcome.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignBottom)
        self.welcome.setStyleSheet('font-size:20px;font-weight:600;padding-bottom:8px;')
        layout.addWidget(self.welcome, 1)
        self.history = Transcript()
        layout.addWidget(self.history, 1)
        self.history.hide()
        status_row = QHBoxLayout()
        self.status = plain_label()
        self.status.setWordWrap(True)
        self.status.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        status_row.addWidget(self.status, 1)
        self.desktop_status = QToolButton()
        self.desktop_status.setAutoRaise(True)
        self.desktop_status.clicked.connect(self.connection.open_desktop_chat)
        status_row.addWidget(self.desktop_status)
        layout.addLayout(status_row)
        from .codex_request_card import RequestCard
        self.request_card = RequestCard(self.session)
        layout.addWidget(self.request_card)
        self.composer = QFrame()
        self.composer.setObjectName('codexComposer')
        compose = QVBoxLayout(self.composer)
        compose.setContentsMargins(12, 10, 8, 7)
        compose.setSpacing(4)
        self.input = MessageInput()
        self.input.setProperty('localeKeep', True)
        compose.addWidget(self.input)
        footer = QHBoxLayout()
        footer.setSpacing(4)
        footer.addStretch()
        self.model_button = QToolButton()
        self.model_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.model_menu = QMenu(self.model_button)
        self.model_menu.aboutToShow.connect(self.populate_models)
        self.model_button.setMenu(self.model_menu)
        self.model_button.setStyleSheet('QToolButton {border:0;background:transparent;padding:3px 12px 3px 3px;}'
                                       'QToolButton:hover {background:rgba(128,128,128,36);}')
        footer.addWidget(self.model_button)
        self.stop_button = QToolButton()
        self.stop_button.clicked.connect(self.session.interrupt)
        self.stop_button.setFixedSize(28, 28)
        footer.addWidget(self.stop_button)
        self.send_button = QToolButton()
        self.send_button.setFixedSize(28, 28)
        self.send_button.clicked.connect(self.submit)
        footer.addWidget(self.send_button)
        compose.addLayout(footer)
        layout.addWidget(self.composer)
        self.empty_space = QWidget()
        layout.addWidget(self.empty_space, 1)
        self.setWidget(body)
        self.input.submitted.connect(self.submit)
        self.input.textChanged.connect(self.update_send)
        self.input.textChanged.connect(self.mark_draft)
        self.session.project_changed.connect(self.set_project)
        self.session.models_changed.connect(self.update_models)
        self.session.message_delta.connect(self.append_delta)
        self.session.turn_finished.connect(self.finish_turn)
        self.session.error.connect(self.show_error)
        self.session.progress.connect(self.show_progress)
        self.session.history_changed.connect(self.reconcile_history)
        self.session.state_changed.connect(self.update_state)
        self.session.input_committed.connect(self.input_committed)
        self.session.composer_changed.connect(self.update_send)
        self.session.composer_notice.connect(lambda message: self.add_message('notice', message))
        self.session.external_status_changed.connect(lambda: self.update_state(self.session.state, self.session.detail))
        self.topLevelChanged.connect(self.update_title)
        QApplication.instance().aboutToQuit.connect(self.save_archive)
        self.set_project(self.session.current_project_key)
        shared = self.session.shared_history
        if shared.thread == self.session.thread and shared.rows is not None:
            self.reconcile_history(self.project_key, shared.rows)
        self.update_title()
        self.update_state(self.session.state, '')

    def populate_models(self):
        tr = self.connection.text
        self.model_menu.clear()
        options = [('', tr(f'{self.provider} 기본 모델', f'{self.provider} default model'))]
        options += [(row['id'], row['displayName']) for row in self.session.models]
        for model_id, label in options:
            action = self.model_menu.addAction(label)
            action.setCheckable(True)
            action.setChecked(model_id == self.session.model)
            action.triggered.connect(lambda _, value=model_id: self.choose_model(value))

    def choose_model(self, model_id):
        if self.session.set_model(model_id):
            self.update_models()

    def update_models(self):
        tr = self.connection.text
        current = next((r for r in self.session.models if r['id'] == self.session.model), None)
        if not current:
            current = next((r for r in self.session.models if r['isDefault']), None)
        name = current['displayName'] if current else tr('기본 모델', 'Default model')
        self.model_button.setText(self.model_button.fontMetrics().elidedText(name, Qt.TextElideMode.ElideRight, 139))
        self.model_button.setToolTip(tr('모델 선택', 'Select model') + ' · ' + name)
        self.model_button.setAccessibleName(self.model_button.toolTip())
        self.model_button.setEnabled(self.session.state == 'ready' and bool(self.session.models))

    def sizeHint(self):
        return QSize(332, 500)

    def update_title(self, *_):
        tr = self.connection.text
        from satellite_studio_v4.platform.presentation import current_theme
        dark = current_theme() == 'dark'
        ink, background = ('#ededed', '#191919') if dark else ('#212126', '#ffffff')
        placeholder = '#a6a6a9' if dark else '#66666c'
        if getattr(self, '_dark_theme', None) != dark:
            self._dark_theme = dark
            family = 'font-family:"Segoe UI","Malgun Gothic",sans-serif;'
            self.setStyleSheet(f'QDockWidget#{self.objectName()}, QWidget#codexChatTitle, QWidget#codexChatBody '
                               f'{{background:{background};color:{ink};}}'
                               f'QWidget#codexChatBody QWidget, QWidget#codexChatTitle QWidget {{{family}}}'
                               f'QWidget#codexChatTitle QLabel, QWidget#codexChatBody QLabel {{color:{ink};}}')
            for message in self.history.content.findChildren(MessageBody):
                message.apply_theme()
            for group in self.history.content.findChildren(ActivityGroup):
                group.apply_theme()
            self.input.setStyleSheet('QPlainTextEdit {background:transparent; border:0; padding:0;'
                                     f'{family}color:{ink};font-size:15px;}}')
            self.input.measure.start()
            self.status.setStyleSheet(f'QLabel {{{family}font-size:12px;color:{placeholder};background:transparent;}}')
            self.request_card.apply_theme(dark)
            palette = self.input.palette()
            palette.setColor(QPalette.ColorRole.PlaceholderText, QColor(placeholder))
            self.input.setPalette(palette)
            selected = '#3d3d40' if dark else '#eeeef2'
            self.model_menu.setStyleSheet(f'QMenu {{background:{background};color:{ink};border:1px solid {placeholder};}}'
                                         f'QMenu::item:selected {{background:{selected};color:{ink};}}')
            self.model_button.setStyleSheet(f'QToolButton {{{family}font-size:12px;color:{ink};border:0;'
                                           'border-radius:6px;background:transparent;padding:3px 13px 3px 6px;}'
                                           'QToolButton:hover {background:rgba(128,128,128,36);}')
        surface, border = ('#333333', '#424242') if dark else ('#ffffff', '#d4d4d4')
        self.composer.setStyleSheet(f'QFrame#codexComposer {{background:{surface}; border:1px solid {border}; border-radius:15px;}}')
        fill, self.button_ink = ('#f5f5f5', '#181818') if dark else ('#232323', '#ffffff')
        off = '#6c6c6c' if dark else '#cdcdcd'
        self.send_button.setStyleSheet(f'QToolButton {{background:{fill};border:0;border-radius:14px;min-height:0;padding:0;}}'
                                       f'QToolButton:disabled {{background:{off};}}')
        self.stop_button.setStyleSheet('QToolButton {background:#6746a0;border:0;border-radius:14px;'
                                       'min-height:0;padding:0;} QToolButton:hover {background:#7853b5;}')
        self.send_button.setIcon(control_icon('send', self.button_ink))
        self.stop_button.setIcon(control_icon('stop', '#ffffff'))
        self.welcome.setText(tr('무엇을 도와드릴까요?', 'How can I help?'))
        self.close_button.setIcon(control_icon('close', ink))
        self.float_button.setIcon(control_icon('dock' if self.isFloating() else 'float', ink))
        self.setWindowTitle(tr(f'{self.provider} 채팅', f'{self.provider} chat'))
        self.caption.setText(self.windowTitle())
        self.close_button.setToolTip(tr('채팅 닫기', 'Close chat'))
        tip = tr('Studio 오른쪽에 붙이기', 'Dock to the right') if self.isFloating() else tr('새 창으로 분리', 'Detach window')
        self.float_button.setToolTip(tip)
        self.float_button.setAccessibleName(tip)
        self.close_button.setAccessibleName(self.close_button.toolTip())
        self.titleBarWidget().setToolTip(tr('제목 표시줄을 끌어 채팅창을 붙이거나 분리하세요.',
                                           'Drag the title bar to dock or detach the chat.'))
        self.input.setPlaceholderText(tr(f'{self.provider}와 함께 작업하세요', f'Work with {self.provider}'))
        self.input.setToolTip(tr('Enter로 보내기 · Shift+Enter로 줄바꿈', 'Enter to send · Shift+Enter for a new line'))
        self.update_models()
        self.update_send()

    def open_floating(self, index=0, count=1):
        """Show the chat. A hidden chat opens as its own window; several open side by side."""
        window = self.connection.window
        newly_opened = not self.isVisible()
        if newly_opened and not self.isFloating():
            self.setFloating(True)
        if newly_opened:
            available = window.screen().availableGeometry()
            self.resize(min(470, available.width() // max(1, count) - 12), min(540, available.height()))
            middle = window.frameGeometry().center()
            middle.setX(middle.x() + round((index - (count - 1) / 2) * (self.width() + 16)))
            left = max(available.left(), min(middle.x() - self.width() // 2, available.right() - self.width() + 1))
            top = max(available.top(), min(middle.y() - self.height() // 2, available.bottom() - self.height() + 1))
            self.move(QPoint(left, top))
        self.show()
        self.raise_()
        self.activateWindow()
        self.input.setFocus()

    def update_send(self):
        tr = self.connection.text
        s = self.session
        label = tr('진행 중인 작업에 보내기', 'Send to the active turn') if s.can_steer() else tr('보내기', 'Send')
        self.send_button.setToolTip(label)
        self.send_button.setAccessibleName(label)
        held = s.submission is not None or s.start_pending or s.steer_pending
        self.input.setReadOnly(held)
        can_send = not held and (s.state == 'ready' or s.can_steer()) and bool(self.input.toPlainText().strip())
        self.send_button.setEnabled(can_send)
        self.send_button.setVisible(s.state != 'busy' or can_send)
        stop = tr('전송 대기 취소', 'Cancel pending message') if held and not s.owns_writer else tr('응답 중지', 'Stop reply')
        self.stop_button.setAccessibleName(stop)
        self.stop_button.setToolTip(stop)
        self.stop_button.setVisible(s.state == 'busy')

    def update_state(self, state, detail):
        tr = self.connection.text
        texts = {'ready': tr(f'{self.provider} 연결됨', f'{self.provider} connected'), 'busy': tr('답변 작성 중…', 'Responding…'),
                 'connecting': tr('연결 중…', 'Connecting…')}
        remote = self.session.shared_history.external_status if not self.session.owns_writer else ''
        remote_text = {
            'running': tr('Codex 앱에서 작업 중입니다.', 'Working in the Codex app.'),
            'approval': tr('Codex 앱에서 승인을 기다리고 있습니다.', 'Awaiting approval in the Codex app.'),
            'input': tr('Codex 앱에서 답변을 기다리고 있습니다.', 'Awaiting your input in the Codex app.'),
            'unconfirmed': tr('Codex 앱에서 응답 상태와 승인 요청을 확인하세요.',
                              'Check the Codex app for the response status and approval requests.'),
        }
        waiting = self.session.waiting_for_writer
        show_remote = state == 'ready'
        remote_message = remote_text.get(remote, '') if show_remote else ''
        if waiting:
            remote_message = tr('Codex 앱이 이 대화를 사용 중입니다. 입력한 글은 보관되며 대화 사용이 끝나면 자동 전송됩니다.',
                                'The Codex app is using this chat. Studio is holding your message and will send it when the chat is released.')
        self.status.setText(remote_message or texts.get(state, tr('연결 끊김', 'Disconnected')))
        self.status.setToolTip(detail)
        streaming = state == 'busy' and self._stream_visible and self.session.owns_writer
        self.status.setVisible(bool(remote_message) or (state != 'ready' and not streaming))
        self.desktop_status.setText(tr('앱에서 확인', 'Open in Codex'))
        self.desktop_status.setVisible(bool(remote_message) and self.provider == 'Codex')
        self.update_models()
        self.update_send()

    def submit(self):
        text = self.input.toPlainText().strip()
        if not text or self.input.isReadOnly() or not self.connection.in_workspace():
            return
        self.session.sync_project()
        if not self.project_key or self.input.toPlainText().strip() != text:
            return
        if self.session.state == 'ready':
            self.session.send(text)
        elif self.session.can_steer():
            self.session.steer(text)

    def input_committed(self, key, text):
        if key != self.project_key:
            return
        self.history.follow = True
        self.history._set_scroll(self.history.verticalScrollBar().maximum())
        self.add_message('user', text)
        if self.input.toPlainText().strip() == text:
            self.input.clear()

    def reveal_history(self):
        self.welcome.hide()
        self.empty_space.hide()
        self.history.show()

    def render_row(self, role, text, uid, *, streaming=False):
        self.reveal_history()
        if role == 'user':
            body = self.history.user_message(text)
        else:
            body = MessageBody('' if streaming else text, muted=role == 'activity')
            if role == 'activity':
                self.history.add_activity(body, text, self.connection.text)
                self.file_undo.attach(body, uid)
            else:
                self.history.add_row(body)
        body.setAccessibleName(role)
        body.translate = self.connection.text
        body.row_kind = role
        body.row_id = uid
        self.displayed_rows[uid] = body
        if streaming:
            body.append_live_text(text)
        elif role in ('Codex', 'commentary') and text:
            body.link_files(getattr(self.connection.window.project, 'root', None))
        return body

    def add_message(self, role, text, uid=None):
        body = self.render_row(role, text, uid or uuid4().hex)
        body.provisional = uid is None
        self.mark_row(body)
        return body

    def append_delta(self, delta):
        if not delta or not self.project_key:
            return
        if self.reply_body is None:
            if self.split_replies:
                delta = delta.lstrip('\n')
                if not delta:
                    return
            self.reply_body = self.add_message('Codex', '')
            self._stream_visible = True
            self.status.hide()
        self.stream_text(self.reply_body, delta)

    def _append_stream(self, body, text):
        if body.row_kind in ('Codex', 'commentary'):
            self.history.streaming()
            body.append_live_text(text)
        else:
            body.append_chunk(text)

    def stream_text(self, body, text):
        if not text:
            return
        self.mark_row(body)
        if not getattr(body, 'received_stream', False):
            body.received_stream = True
            self._append_stream(body, text)
            return
        # Tokens arrive far faster than the screen refreshes. Lay them out together
        # once per display frame (~60 Hz) instead of once per notification.
        self.pending_text.setdefault(body, []).append(text)
        if not self.text_flush.isActive():
            self.text_flush.start(16)

    def flush_text(self):
        self.text_flush.stop()
        pending, self.pending_text = self.pending_text, {}
        for body, chunks in pending.items():
            self._append_stream(body, ''.join(chunks))

    def finish_turn(self):
        self.save_archive()
        if self.reply_body is not None:
            self.reply_body.link_files(getattr(self.connection.window.project, 'root', None))
        self.reply_body = None
        self._stream_visible = False

    def show_error(self, text):
        self.finish_turn()
        if self.project_key:
            self.add_message('notice', text)

    def show_progress(self, item_id, kind, label, detail, status):
        if not self.project_key:
            return
        body = self.progress_blocks.get(item_id)
        if body is None and self.split_replies and self.reply_body is not None:
            # Finish the text above this tool row; later text starts a new reply below it.
            self.flush_text()
            self.reply_body.link_files(getattr(self.connection.window.project, 'root', None))
            self.reply_body = None
        if body is None:
            body = self.add_message('commentary' if kind == 'commentary' else 'activity', '', item_id)
            self.progress_blocks[item_id] = body
        tr = self.connection.text
        states = {'running': tr('진행 중', 'Running'), 'done': tr('완료', 'Done'),
                  'failed': tr('실패', 'Failed'), 'interrupted': tr('중지됨', 'Stopped')}
        if kind == 'commentary':
            content = detail
        else:
            content = '›_   ' + (label or kind) + '  ·  ' + states.get(status, status)
            if detail:
                content += '\n' + detail
        previous = getattr(body, 'progress_text', '')
        if content.startswith(previous):
            self.stream_text(body, content[len(previous):])
        else:
            self.pending_text.pop(body, None)
            body.setPlainText(content)
            self.mark_row(body)
        body.progress_text = content
        if kind != 'commentary':
            body.activity_group.update_body(body, content)
        if status != 'running':
            self.flush_text()
            if kind == 'commentary':
                body.link_files(getattr(self.connection.window.project, 'root', None))
    def mark_draft(self):
        self.draft_changed = True
        if not self.save_timer.isActive():
            self.save_timer.start()

    def mark_row(self, body):
        self.dirty_rows[body.row_id] = body
        if not self.save_timer.isActive():
            self.save_timer.start()

    def save_archive(self):
        self.save_timer.stop()
        self.flush_text()
        if self.project_key:
            for uid, body in self.dirty_rows.items():
                self.archive.rows[self.project_key, uid] = body.row_kind, body.toPlainText()
            if self.draft_changed:
                self.archive.drafts[self.project_key] = self.input.toPlainText()
        self.dirty_rows.clear()
        self.draft_changed = False
        if not self.archive.save():
            self.connection.window.statusBar().showMessage(self.connection.text(
                '채팅 기록 저장을 다시 시도합니다.', 'Retrying chat history save.'), 2500)
            self.save_timer.start(1500)

    def set_project(self, key):
        if key == self.project_key:
            return
        self.save_archive()
        self.project_key = key
        rows, draft = self.archive.load(key) if key else ({}, '')
        self._show_rows(rows)
        self.input.blockSignals(True)
        self.input.setPlainText(draft)
        self.input.blockSignals(False)
        if hasattr(self, 'button_ink'):
            self.update_send()

    def _show_rows(self, rows):
        self.reply_body = None
        self._stream_visible = False
        self.progress_blocks.clear()
        self.displayed_rows.clear()
        old = self.history
        self.history = Transcript()
        self.widget().layout().replaceWidget(old, self.history)
        old.hide()
        old.deleteLater()
        self.welcome.show()
        self.empty_space.show()
        self.history.hide()
        for uid, (kind, text) in rows.items():
            self.render_row(kind, text, uid)

    def reconcile_history(self, key, rows):
        if not key or key != self.project_key:
            return
        self.save_archive()
        was_following = self.history.follow
        position = self.history.verticalScrollBar().value()
        prior = list(self.displayed_rows)
        expansion = self.history.expanded_groups()
        common = 0
        retained = {}
        first_rename = None
        for old, uid in zip(prior, rows):
            body = self.displayed_rows[old]
            kind, text = rows[uid]
            if body.row_kind != kind:
                break
            if old != uid:
                # The first canonical snapshot assigns real IDs to the messages
                # already displayed locally. Keep those documents and their selection.
                if not getattr(body, 'provisional', False) or body.toPlainText() != text:
                    break
                if first_rename is None:
                    first_rename = common
                body.provisional = False
                body.row_id = uid
            retained[uid] = body
            common += 1
        removed = prior[common:]
        if removed:
            self.reply_body = None
            self.progress_blocks.clear()
        for uid in removed:
            body = self.displayed_rows.pop(uid)
            widget = body
            group = getattr(body, 'activity_group', None)
            if group is not None:
                group.remove(body)
                if not group.statuses:
                    self.history.rows.removeWidget(group)
                    group.hide()
                    group.setParent(None)
                    group.deleteLater()
            if body.bubble:
                self.history.bubbles.remove(body)
                widget = body.parentWidget()
            self.history.rows.removeWidget(widget)
            widget.hide()
            widget.setParent(None)
            widget.deleteLater()
        self.displayed_rows = retained
        latest = next(reversed(rows), None)
        turns = self.session.shared_history.turns
        if latest and turns:
            from .codex_shared import turn_settled
            last_turn = next(reversed(turns.values()))
            if turn_settled(last_turn) or latest.partition('/')[0] != last_turn.get('id'):
                latest = None
        else:
            latest = None
        changed = {}
        for uid, (kind, text) in rows.items():
            streaming = uid == latest and kind in ('Codex', 'commentary')
            body = self.displayed_rows.get(uid)
            if body is None:
                body = self.render_row(kind, text, uid, streaming=streaming)
            elif getattr(body, 'canonical_text', None) == text:
                if getattr(body, 'remote_stream', False) and not streaming:
                    body.link_files(getattr(self.connection.window.project, 'root', None))
                    body.remote_stream = False
                continue
            elif body.toPlainText() != text:
                if streaming:
                    old_text = body.toPlainText()
                    if not text.startswith(old_text):
                        body.setPlainText('')
                        old_text = ''
                    self._append_stream(body, text[len(old_text):])
                else:
                    body.setPlainText(text)
                    if kind == 'activity':
                        body.activity_group.update_body(body, text)
                    if kind in ('Codex', 'commentary'):
                        body.link_files(getattr(self.connection.window.project, 'root', None))
            body.canonical_text = text
            body.remote_stream = streaming
            changed[uid] = kind, text
        for index, expanded in expansion.items():
            if expanded and index < self.history.rows.count() - 1:
                widget = self.history.rows.itemAt(index).widget()
                if isinstance(widget, ActivityGroup):
                    widget.toggle.setChecked(True)
        if not rows:
            self.history.hide()
            self.welcome.show()
            self.empty_space.show()
        if not was_following:
            self.history.pause_follow()
            self.history.verticalScrollBar().setValue(position)
        if first_rename is not None:
            # SQLite insertion order is the archive's display order. Replace the
            # renamed suffix atomically even when its widgets stayed on screen.
            removed = prior[first_rename:]
            changed = {uid: value for i, (uid, value) in enumerate(rows.items()) if i >= first_rename or uid in changed}
        if not self.archive.reconcile(key, removed, changed):
            self.save_timer.start(1500)

