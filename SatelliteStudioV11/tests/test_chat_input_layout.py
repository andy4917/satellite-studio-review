import pytest
from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QInputMethodEvent, QKeyEvent
from PySide6.QtWidgets import QApplication

from satellite_studio_v4.app.codex_chat import MessageInput


@pytest.fixture(scope='module')
def app():
    return QApplication.instance() or QApplication([])


def test_composer_grows_for_wrapped_draft_and_shrinks_after_send(app):
    field = MessageInput()
    field.resize(260, 30)
    field.show()
    app.processEvents()
    field.setPlainText('제출해')
    field.fit_lines()
    one_line = field.height()
    field.setPlainText('한글과 숫자 123을 입력합니다. ' * 150)
    field.fit_lines()
    assert one_line < field.height() <= field.fontMetrics().lineSpacing() * 5 + 4
    field.clear()
    field.fit_lines()
    assert field.height() == one_line
    field.close()


def test_enter_does_not_send_uncommitted_korean_composition(app):
    field = MessageInput()
    sends = []
    field.submitted.connect(lambda: sends.append(field.toPlainText()))
    field.setPlainText('제출')
    field.inputMethodEvent(QInputMethodEvent('해', []))
    enter = lambda: QKeyEvent(QEvent.KeyPress, Qt.Key_Return, Qt.NoModifier)
    field.keyPressEvent(enter())
    assert not sends
    commit = QInputMethodEvent()
    commit.setCommitString('해')
    field.inputMethodEvent(commit)
    field.keyPressEvent(enter())
    assert sends == [field.toPlainText()] and '해' in sends[0]
