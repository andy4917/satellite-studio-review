from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices, QFont
from PySide6.QtWidgets import QTextBrowser

from test_live_control import app
from satellite_studio_v4.app.codex_chat import MessageBody
from satellite_studio_v4.app.codex_chat import Transcript


def test_render_markdown_on_completion_without_opening_resources(app, tmp_path, monkeypatch):
    opened = []
    monkeypatch.setattr(QDesktopServices, 'openUrl', lambda url: opened.append(url.toString()))
    source = ('**굵은 글씨**와 `code`\n\n- 관측\n- 검토\n\n[안내](https://example.org/guide) '
              '[실행](custom:action) ![위성 사진](file:///unread.png)\n\n<script>alert(0)</script>')
    body = MessageBody()
    body.append_chunk(source)
    assert QTextBrowser.toPlainText(body) == source
    body.link_files(tmp_path)
    assert body.toPlainText() == source
    visible = QTextBrowser.toPlainText(body)
    assert '**' not in visible and 'https:' not in visible and '위성 사진' in visible
    block = body.document().begin()
    formats, lists = [], 0
    while block.isValid():
        lists += bool(block.textList())
        it = block.begin()
        while not it.atEnd():
            formats.append((it.fragment().text(), it.fragment().charFormat()))
            it += 1
        block = block.next()
    assert any(t == '굵은 글씨' and fmt.fontWeight() >= QFont.Bold for t, fmt in formats)
    assert lists and not any(fmt.isImageFormat() for _, fmt in formats)
    assert [fmt.anchorHref() for _, fmt in formats if fmt.isAnchor()] == ['https://example.org/guide']
    assert not opened
    body.anchorClicked.emit(QUrl('javascript:alert(1)'))
    body.anchorClicked.emit(QUrl('file:///unread.exe'))
    body.anchorClicked.emit(QUrl('https://example.org/guide'))
    assert opened == ['https://example.org/guide']
    body.append_chunk(' 추가')
    assert QTextBrowser.toPlainText(body) == source + ' 추가'


def test_existing_document_path_inside_fenced_code_is_literal(app, tmp_path):
    (tmp_path/'result.csv').touch()
    source = '```python\nprint("`result.csv`")\n```'
    body = MessageBody(source)
    body.link_files(tmp_path)
    assert 'print("`result.csv`")' in QTextBrowser.toPlainText(body)


def test_raw_line_endings_and_unicode_spacing_survive_finalization(app):
    source = '**안내**\r\n\r\n두\u00a0단어'
    body = MessageBody(source)
    body.link_files(None)
    assert body.toPlainText() == source


def test_korean_bubble_fits_styled_document_and_keeps_narrow_width(app):
    chat = Transcript()
    chat.setStyleSheet('QWidget {font-size:12px; font-family:"Segoe UI","Malgun Gothic";}')
    chat.resize(400, 300)
    chat.show()
    try:
        short = chat.user_message('제출해')
        long = chat.user_message('이전 프로젝트의 분석 설정을 확인해 줘. ' * 8)
        app.processEvents()
        assert short.document().firstBlock().layout().lineCount() == 1
        assert long.document().firstBlock().layout().lineCount() > 1
        chat.resize(265, 320)
        app.processEvents()
        assert short.document().firstBlock().layout().lineCount() == 1
        assert long.width() < chat.viewport().width()
    finally:
        chat.close()


def test_chunked_markdown_uses_final_prose_line_height_and_paragraph_spacing(app):
    body = MessageBody()
    body.resize(315, 100)
    body.show()
    try:
        source = '검토했습니다.\n\n**읽기 완료** 및 `파일` 확인\n\n- 자료 정리\n- 경로 확인'
        for char in source:
            body.append_live_text(char)
        app.processEvents()
        assert body.toPlainText() == source
        displayed = QTextBrowser.toPlainText(body)
        assert '**' not in displayed and '`' not in displayed
        assert displayed.startswith('검토했습니다.\n읽기 완료')
        def offsets():
            block = body.document().begin()
            result = []
            while block.isValid():
                result.append((block.layout().position().y(), block.layout().lineCount()))
                block = block.next()
            return result
        streamed = offsets(), body.height()
        body.link_files(None)
        app.processEvents()
        assert (offsets(), body.height()) == streamed
        assert QTextBrowser.toPlainText(body) == displayed
        assert body.toPlainText() == source
    finally:
        body.close()


def test_narrow_chat_keeps_code_and_all_table_columns_accessible(app):
    body = MessageBody()
    body.resize(220, 300)
    body.show()
    try:
        code = 'C:/data/' + 'long_project_directory/' * 15
        source = '```\n' + code + '\n```'
        body.setPlainText(source)
        body.link_files(None)
        app.processEvents()
        assert body.document().firstBlock().layout().lineCount() > 1
        assert body.horizontalScrollBar().maximum() == 0
        assert QTextBrowser.toPlainText(body).strip() == code
        source = '|' + 'column|' * 30 + '\n|' + '---|' * 30 + '\n|' + '123|' * 30 + '\n\nEnd'
        body.setPlainText(source)
        body.link_files(None)
        app.processEvents()
        scrollbar = body.horizontalScrollBar()
        assert scrollbar.isVisible() and scrollbar.maximum() > 0
        scrollbar.setValue(scrollbar.maximum())
        assert scrollbar.value() > 0 and body.document().size().height() <= body.viewport().height() + 1
        body.resize(1600, body.height())
        app.processEvents()
        assert not scrollbar.isVisible()
        assert body.document().size().height() <= body.viewport().height() + 1
    finally:
        body.close()
