"""Native V8 agent badge and connection controls, independent of MintPy.

No desktop input hooks, synthetic keys, focus switching, or network listener are
installed. The green state requires a valid authenticated client lease.
"""
from __future__ import annotations

import os
import logging
from pathlib import Path

from PySide6.QtCore import QObject, QTimer, Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QApplication, QHBoxLayout, QMenu, QSizePolicy, QStyle, QToolButton, QWidget


class AgentConnection(QObject):
    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.bridge = None
        self.start_error = False
        self.picker = None
        self.chat = None
        self._codex = None
        self.codex_detail = ''
        self._claude = None
        self.claude_detail = ''
        self.claude_chat = None
        if hasattr(window, 'shell'):
            window.shell.currentChanged.connect(self.workspace_changed)
        if hasattr(window, 'session_stack'):
            window.session_stack.currentChanged.connect(self.workspace_changed)
        self.qa_disabled = os.environ.get('SATELLITE_STUDIO_AGENT_CONTROL_DISABLED') == '1'
        self.badge = QToolButton(window)
        self.badge.setObjectName('agentConnectionBadge')
        self.badge.setProperty('localeKeep', True)
        self.badge.setProperty('localeRawContent', True)
        self.badge.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.badge.setAutoRaise(True)
        self.badge.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        self.badge.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
        self.menu = QMenu(self.badge)
        self.enable_action = self.menu.addAction('AI 에이전트 연결 사용')
        self.enable_action.setCheckable(True)
        self.disconnect_action = self.menu.addAction('현재 에이전트 연결 해제')
        self.menu.addSeparator()
        self.folder_action = self.menu.addAction('연결 정보 폴더 열기')
        self.badge.clicked.connect(self.open_picker)
        self.enable_action.toggled.connect(self.set_enabled)
        self.disconnect_action.triggered.connect(self.disconnect)
        self.folder_action.triggered.connect(self.open_connection_folder)
        container = QWidget(window)
        container.setObjectName('connectionBadges')
        container.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
        layout = QHBoxLayout(container)
        layout.setContentsMargins(0, 0, 6, 0)
        layout.setSpacing(2)
        engine_badge = window.engine_connection_badge
        window.menuBar().setCornerWidget(container, Qt.Corner.TopRightCorner)
        layout.addWidget(engine_badge)
        layout.addWidget(self.badge)
        engine_badge.show()
        window.agent_connection_badge = self.badge
        window.connection_badges = container
        if not self.qa_disabled:
            self.ensure_bridge()
        self.timer = QTimer(self)
        self.timer.setInterval(500)
        self.timer.timeout.connect(self.refresh)
        self.timer.start()
        changed = getattr(getattr(window, 'language', None), 'changed', None)
        if changed is not None:
            changed.connect(self.refresh)
        self.refresh()

    def text(self, korean, english):
        language = getattr(getattr(self.window, 'language', None), 'lang', 'ko')
        if language == 'ja':
            from .ui_messages import reviewed
            if korean == 'ko' and english == 'en':
                return language
            return reviewed(korean, language) or english
        return korean if language == 'ko' else english

    @property
    def codex(self):
        if self._codex is None:
            from .codex_session import CodexSession
            self._codex = CodexSession(self.window)
            self._codex.state_changed.connect(self.codex_changed)
            self._codex.error.connect(self.codex_error)
        return self._codex

    @property
    def claude(self):
        if self._claude is None:
            from .claude_session import ClaudeSession
            self._claude = ClaudeSession(self.window)
            self._claude.state_changed.connect(self.claude_changed)
            self._claude.error.connect(self.claude_error)
        return self._claude

    def claude_error(self, detail):
        self.claude_detail = detail
        if self.picker:
            self.picker.update_controls()

    def claude_changed(self, state, detail):
        self.claude_detail = detail if state != 'ready' else ''
        if self.picker:
            self.picker.update_controls()
        self.refresh()

    def open_chats(self):
        """Open a chat window for every connected agent; docked ones stay where they are."""
        if not self.in_workspace():
            return
        targets = []
        if self._codex is not None:
            self._codex.sync_project()
            if self._codex.state in ('ready', 'busy'):
                targets.append(self._chat_dock('Codex'))
        if self._claude is not None:
            self._claude.sync_project()
            if self._claude.state in ('ready', 'busy'):
                targets.append(self._chat_dock('Claude'))
        for index, dock in enumerate(targets):
            dock.open_floating(index, len(targets))

    def _chat_dock(self, provider):
        from .codex_chat import ChatDock
        enable_free_docking(self.window)
        if provider == 'Codex':
            if self.chat is None:
                self.chat = ChatDock(self)
                self.window.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.chat)
                self.chat.hide()
            return self.chat
        if self.claude_chat is None:
            self.claude_chat = ChatDock(self, self.claude, 'Claude')
            self.window.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.claude_chat)
            self.claude_chat.hide()
        return self.claude_chat

    def open_claude_chat(self):
        if not self.in_workspace():
            return
        self.claude.sync_project()
        if self.claude.state not in ('ready', 'busy'):
            return
        self._chat_dock('Claude').open_floating()

    def codex_error(self, detail):
        self.codex_detail = detail
        if self.picker:
            self.picker.update_controls()

    def codex_changed(self, state, detail):
        self.codex_detail = detail
        if self.picker:
            self.picker.update_controls()
        self.refresh()

    def open_picker(self):
        from .codex_chat import ConnectionPicker
        if not self.in_workspace():
            return
        self.codex.sync_project()
        if self.picker is None:
            self.picker = ConnectionPicker(self)
        self.picker.update_controls()
        self.picker.show()
        self.picker.raise_()
        self.picker.activateWindow()

    def open_desktop_chat(self):
        from uuid import UUID
        if not self.in_workspace():
            return
        self.codex.sync_project()
        if self.codex.state not in ('ready', 'busy') or not self.codex.thread:
            return
        try:
            thread = UUID(self.codex.thread)
        except ValueError:
            return
        if QDesktopServices.openUrl(QUrl('codex://threads/' + str(thread))):
            if self.picker:
                self.picker.hide()
        else:
            self.window.statusBar().showMessage(self.text('Codex 앱을 열 수 없습니다.', 'Could not open Codex.'), 5000)

    def open_chat(self):
        if not self.in_workspace():
            return
        self.codex.sync_project()
        if self.codex.state not in ('ready', 'busy'):
            return
        self._chat_dock('Codex').open_floating()

    def in_workspace(self):
        from .live_control import project_editor_open
        return project_editor_open(self.window)

    def workspace_changed(self, *_):
        if self._codex:
            self._codex.sync_project()
        if self._claude:
            self._claude.sync_project()
        for chat in (self.chat, self.claude_chat):
            if chat and not self.in_workspace():
                chat.hide()
        if self.picker:
            if not self.in_workspace():
                self.picker.hide()
            self.picker.update_controls()

    def ensure_bridge(self):
        if self.bridge is not None or self.qa_disabled:
            return
        from .live_control import start
        try:
            self.bridge = getattr(self.window, '_live_control', None) or start(self.window)
            enabled = self.window.state.value('agent_control/enabled', True)
            if enabled is False or str(enabled).lower() in ('false', '0'):
                self.bridge.set_enabled(False)
            self.bridge.connection_changed.connect(self.refresh)
            self.start_error = False
        except Exception as exc:
            # Keep Studio usable when a local endpoint cannot be created.
            self.start_error = True
            logging.warning('Optional AI agent connection unavailable (%s).', type(exc).__name__)

    def set_enabled(self, enabled):
        if self.qa_disabled:
            return
        if enabled:
            self.ensure_bridge()
        if not enabled and self._codex:
            self._codex.disconnect_agent()
        if not enabled and self._claude:
            self._claude.disconnect_agent()
        if self.bridge:
            self.bridge.set_enabled(enabled)
        self.window.state.setValue('agent_control/enabled', bool(enabled))
        self.window.state.sync()
        self.refresh()

    def disconnect(self):
        if self._codex:
            self._codex.disconnect_agent()
        if self._claude:
            self._claude.disconnect_agent()
        if self.bridge:
            self.bridge.revoke('user_disconnected')
        self.refresh()

    def open_connection_folder(self):
        if self.bridge:
            path = self.bridge.discovery_root or self.bridge.directory
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    def refresh(self):
        try:
            self._refresh()
        except Exception:
            # Status presentation is optional and must never interrupt a manual
            # command or create a modal error dialog in the user's workflow.
            try:
                self.badge.setText('● ' + self.text('AI 에이전트 미연결', 'AI Agent Disconnected'))
                self.badge.setProperty('connectionState', 'disconnected')
            except Exception:
                pass

    def fit_badges(self):
        # QMenuBar caches the width of its corner widget. Reserve space for
        # both current labels, including padding, when either one changes.
        container = self.window.connection_badges
        layout = container.layout()
        engine = self.window.engine_connection_badge
        engine.ensurePolished()
        button_width = max(self.badge.minimumWidth(), self.badge.sizeHint().width())
        margins = layout.contentsMargins()
        width = (engine.sizeHint().width() + button_width + layout.spacing()
                 + margins.left() + margins.right() + 4)
        if container.minimumWidth() != width:
            container.setFixedWidth(width)
            layout.activate()
            container.updateGeometry()
            bar = self.window.menuBar()
            bar.updateGeometry()
            # The native Windows menu bar repositions a corner widget only
            # during a resize. Trigger layout with the current size so a timer
            # update cannot push the rightmost text outside the window.
            if bar.isVisible():
                from PySide6.QtGui import QResizeEvent
                QApplication.sendEvent(bar, QResizeEvent(bar.size(), bar.size()))

    def _refresh(self):
        state = self.bridge.connection_state() if self.bridge else {'enabled': False, 'connected': False}
        connected = state['connected']
        label = self.text('AI 에이전트 연결 완료', 'AI Agent Connected') if connected else self.text('AI 에이전트 미연결', 'AI Agent Disconnected')
        if label != getattr(self, '_badge_label', None):
            self._badge_label = label
            self.badge.setText('● ' + label)
            self.badge.setAccessibleName(label)
            self.badge.setProperty('connectionState', 'connected' if connected else 'disconnected')
            self.badge.setStyleSheet('QToolButton {font-size:11px;padding:3px 10px;color:' + ('#248272' if connected else '#808080') + ';}')
            self.badge.ensurePolished()
            # QToolButton's native hint may elide Korean text after a live status or
            # DPI change. Reserve the measured full label plus CSS/menu-arrow space.
            indicator = self.badge.style().pixelMetric(QStyle.PixelMetric.PM_MenuButtonIndicator, None, self.badge)
            self.badge.setMinimumWidth(self.badge.fontMetrics().horizontalAdvance(self.badge.text()) + 28 + max(12, indicator))
            self.badge.updateGeometry()
            self.fit_badges()
        if connected:
            tip = self.text('연결된 에이전트: ', 'Connected agent: ') + str(state['name'])
            tip += self.text('\n관찰 모드', '\nObserve mode') if state.get('mode') == 'observe' else self.text('\n지원 모드', '\nAssist mode')
            tip += self.text('\n현재 프로그램의 기능만 제어합니다. 마우스·키보드 입력은 점유하지 않습니다.',
                             '\nControls only this application; your mouse and keyboard remain available.')
        elif self.qa_disabled:
            tip = self.text('이 검증 실행에서는 에이전트 연결이 꺼져 있습니다.', 'Agent control is disabled for this verification run.')
        elif self.start_error:
            tip = self.text('로컬 연결 정보를 만들 수 없습니다. 연결 사용을 다시 눌러 시도하세요.',
                            'The local endpoint could not be created. Enable the connection to retry.')
        elif not state['enabled']:
            tip = self.text('메뉴에서 AI 에이전트 연결 사용을 켜세요.', 'Enable agent control from this menu.')
        else:
            tip = self.text('인증된 에이전트 연결을 기다리는 중입니다.', 'Waiting for an authenticated agent connection.')
        if self.bridge:
            tip += '\n' + str(self.bridge.discovery_root or self.bridge.directory)
        self.badge.setToolTip(tip)
        previous = self.enable_action.blockSignals(True)
        self.enable_action.setChecked(bool(state['enabled']))
        self.enable_action.blockSignals(previous)
        self.enable_action.setEnabled(not self.qa_disabled)
        self.disconnect_action.setEnabled(connected or any(s and s.state != 'disconnected' for s in (self._codex, self._claude)))
        self.folder_action.setEnabled(self.bridge is not None)
        self.enable_action.setText(self.text('AI 에이전트 연결 사용', 'Enable AI agent control'))
        self.disconnect_action.setText(self.text('현재 에이전트 연결 해제', 'Disconnect current agent'))
        self.folder_action.setText(self.text('연결 정보 폴더 열기', 'Open connection information folder'))
        appearance = self.text('ko', 'en'), QApplication.instance().property('studioTheme'), self.in_workspace()
        if getattr(self, '_last_appearance', None) != appearance:
            self._last_appearance = appearance
            self.workspace_changed()
            if self.chat:
                self.chat.update_title()
                self.chat.update_state(self.codex.state, self.codex_detail)
            if self.claude_chat:
                self.claude_chat.update_title()
                self.claude_chat.update_state(self.claude.state, self.claude_detail)


def enable_free_docking(window):
    """Chats can dock on either side, stack above/below each other, and animate into place."""
    from PySide6.QtWidgets import QMainWindow
    options = window.dockOptions()
    wanted = (QMainWindow.DockOption.AnimatedDocks | QMainWindow.DockOption.AllowNestedDocks
              | QMainWindow.DockOption.AllowTabbedDocks)
    if (options & wanted) != wanted:
        window.setDockOptions(options | wanted)


def install(window):
    """Call once after Window creates its MintPy connection badge."""
    if getattr(window, '_agent_connection', None) is None:
        window._agent_connection = AgentConnection(window)
    return window._agent_connection
