from types import SimpleNamespace
from zipfile import ZipFile
import pytest
from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices, QTextCursor
from PySide6.QtWidgets import QApplication

from satellite_studio_v4.app.agent_workbook import read_workbook
from satellite_studio_v4.app.chat_file_links import file_links, local_document
from satellite_studio_v4.app.codex_chat import MessageBody, Transcript
from satellite_studio_v4.app.codex_shared import operation_detail
from satellite_studio_v4.app.live_control import CommandError
from satellite_studio_v4.app.settlement_data import write_template


@pytest.fixture(scope='module')
def app():
    return QApplication.instance() or QApplication([])


def korean(ko, en):
    return ko


def test_default_fold_and_separate_user_text(app):
    history = Transcript()
    activity = MessageBody('›_   명령 실행  ·  진행 중\nfilename', muted=True)
    history.add_activity(activity, activity.toPlainText(), korean)
    group = activity.activity_group
    other = MessageBody('›_   명령 실행  ·  완료\ncommand', muted=True)
    history.add_activity(other, other.toPlainText(), korean)
    assert group is other.activity_group and group.panel.isHidden()
    assert group.toggle.text() == '작업 내역 2개 · 1개 진행 중'
    group.toggle.click()
    assert not group.panel.isHidden() and history.expanded_groups() == {0: True}
    group.update_body(activity, '›_   명령 실행  ·  완료')
    assert group.toggle.text() == '작업 내역 2개'
    assert group.toggle.toolTip() == '2개 완료'
    history.user_message('follow-up')
    after = MessageBody('›_   명령 실행  ·  완료', muted=True)
    history.add_activity(after, after.toPlainText(), korean)
    assert after.activity_group is not group and after.activity_group.panel.isHidden()
    assert 'follow-up' in history.toPlainText()


def test_long_chat_reflows_during_native_dock_drag(app):
    from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
    from PySide6.QtGui import QMouseEvent
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QDockWidget, QLabel, QMainWindow
    from satellite_studio_v4.app.panel_splitter import protect_central_viewport
    window = QMainWindow()
    window.setCentralWidget(QLabel('지도'))
    protect_central_viewport(window)
    history = Transcript()
    dock = QDockWidget(window)
    dock.setWidget(history)
    window.addDockWidget(Qt.RightDockWidgetArea, dock)
    for _ in range(46):
        history.user_message('제출해')
    window.resize(1120, 640)
    window.show()
    window.resizeDocks([dock], [320], Qt.Horizontal)
    QTest.qWait(140)
    x = (window.centralWidget().geometry().right() + dock.geometry().left()) // 2
    def event(kind, delta, button, buttons):
        point = QPoint(x + delta, 220)
        app.sendEvent(window, QMouseEvent(kind, QPointF(point), QPointF(window.mapToGlobal(point)),
                                         button, buttons, Qt.NoModifier))
        app.processEvents()
    event(QEvent.MouseButtonPress, 0, Qt.LeftButton, Qt.LeftButton)
    previous = dock.width()
    for offset in (-25, -55, -85):
        event(QEvent.MouseMove, offset, Qt.NoButton, Qt.LeftButton)
        assert dock.width() > previous + 15
        previous = dock.width()
        assert history.bubbles[-1].document().firstBlock().layout().lineCount() == 1
    history.verticalScrollBar().setValue(0)
    app.processEvents()
    assert history.bubbles[0].isVisible() and history.bubbles[0].toPlainText() == '제출해'
    event(QEvent.MouseButtonRelease, -85, Qt.LeftButton, Qt.NoButton)
    QTest.qWait(160)
    assert all(body.isVisible() and body.document().firstBlock().layout().lineCount() == 1
               for body in history.bubbles)
    window.close()


def test_document_link_is_user_activated_and_archive_keeps_source(app, tmp_path, monkeypatch):
    doc = tmp_path / '결과 A (2).xlsx'
    doc.touch()
    source = f'[실측값 데이터 표](<{doc}>) 또는 `{doc.name}`'
    links = list(file_links(source, tmp_path))
    assert [row[3] for row in links] == [doc, doc]
    assert not local_document('//server/secret.xlsx', None)
    assert not local_document('https://example.org/output.xlsx', None)
    assert not local_document('notepad.exe', tmp_path)
    opened = []
    monkeypatch.setattr(QDesktopServices, 'openUrl', lambda url: opened.append(url.toLocalFile()))
    body = MessageBody(source)
    body.link_files(tmp_path)
    assert body.toPlainText() == source
    cursor = QTextCursor(body.document())
    cursor.movePosition(QTextCursor.MoveOperation.NextCharacter)
    url = QUrl(cursor.charFormat().anchorHref())
    assert url.isLocalFile() and not opened
    body.anchorClicked.emit(url)
    assert len(opened) == 1 and local_document(opened[0], None) == doc
    body.anchorClicked.emit(QUrl('https://example.org/'))
    assert len(opened) == 1


def test_expandable_output_and_diff_are_public_and_bounded():
    detail = operation_detail(dict(type='commandExecution', command='abc --token secret',
                                   aggregatedOutput='password=secret\n' + 'z' * 6200, exitCode=1), korean)
    assert 'secret' not in detail and '[redacted]' in detail and '종료 코드 1' in detail
    assert '생략' in detail
    assert '-old\n+new' in operation_detail(dict(type='fileChange', changes=[
        dict(path='test.py', diff='@@ -1 +1 @@\n-old\n+new')]), korean)


def test_workbook_cells_and_range_validation(tmp_path):
    path = tmp_path / '측정.xlsx'
    write_template(path)
    workflow = SimpleNamespace(resolve_read_path=lambda args, uid: path)
    query = dict(path=str(path), sheet='SP-001', start_row=3, start_column=2, rows=2, columns=1)
    got = read_workbook(workflow, query, 'q')
    assert 'SP-005' in got['sheets'] and got['rows'] == [
        {'row': 3, 'values': [12.5]}, {'row': 4, 'values': [18.2]}]
    with pytest.raises(CommandError):
        read_workbook(workflow, dict(query, start_row=0), 'q')
    with pytest.raises(CommandError):
        read_workbook(workflow, dict(query, sheet='missing'), 'q')


def test_sparse_shared_strings_and_uncached_formulas(tmp_path):
    template = tmp_path / 'template.xlsx'
    file = tmp_path / 'values.xlsx'
    write_template(template)
    with ZipFile(template) as src, ZipFile(file, 'w') as dst:
        for item in src.namelist():
            if item != 'xl/worksheets/sheet1.xml':
                dst.writestr(item, src.read(item))
        ns = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'
        dst.writestr('xl/worksheets/sheet1.xml',
            f'<worksheet xmlns="{ns}"><sheetData><row r="7"><c r="B7" t="s"><v>0</v></c>'
            '<c r="D7"><f>SUM(A1:A2)</f><v></v></c></row></sheetData></worksheet>')
        dst.writestr('xl/sharedStrings.xml', f'<sst xmlns="{ns}"><si><r><t>현</t></r><r><t>장</t></r></si></sst>')
    workflow = SimpleNamespace(resolve_read_path=lambda args, uid: file)
    result = read_workbook(workflow, dict(path=str(file), start_row=6, columns=4), 'id')
    assert result['rows'] == [{'row': 7, 'values': [None, '현장', None, '=SUM(A1:A2)']}]
