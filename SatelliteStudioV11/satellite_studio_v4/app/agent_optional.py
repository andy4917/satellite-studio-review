"""Keep optional agent integration failures outside the ordinary application path."""
import logging


def install_for_window(window):
    try:
        from .agent_connection import install
        return install(window)
    except Exception as error:
        logging.error('Optional AI connection could not start (%s); manual Studio remains available.',
                      type(error).__name__)
        # The native MintPy status remains usable even if optional initialization
        # failed midway through arranging the two badges.
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QHBoxLayout, QLabel, QWidget
        fallback = QWidget(window)
        layout = QHBoxLayout(fallback)
        layout.setContentsMargins(0, 0, 6, 0)
        engine = window.engine_connection_badge
        engine.setParent(fallback)
        layout.addWidget(engine)
        badge = QLabel('● AI 에이전트 미연결', fallback)
        badge.setObjectName('agentConnectionBadge')
        badge.setProperty('localeKeep', True)
        badge.setProperty('connectionState', 'disconnected')
        badge.setStyleSheet('font-size:11px;padding:3px 10px;color:#808080;')
        badge.setToolTip('AI 연결을 시작하지 못했습니다. 일반 기능은 계속 사용할 수 있습니다.')
        layout.addWidget(badge)
        window.agent_connection_badge = badge
        window.connection_badges = fallback
        window.menuBar().setCornerWidget(fallback, Qt.Corner.TopRightCorner)
        engine.show()
        return None
