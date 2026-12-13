"""Render completed public Markdown. Only existing local image files load inline; remote images stay text."""
import re
from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import (QColor, QFont, QImage, QTextBlockFormat, QTextCharFormat,
                           QTextCursor, QTextDocument, QTextFormat, QTextListFormat)

from .chat_file_links import IMAGES, file_links, local_document

IMAGE_MAX_WIDTH = 520


def image_path(target, project):
    url = QUrl(target)
    if url.isLocalFile():
        target = url.toLocalFile()
    path = local_document(target, project)
    return path if path is not None and path.suffix.lower() in IMAGES else None


def load_image(path, max_width=IMAGE_MAX_WIDTH):
    image = QImage(str(path))
    if image.isNull():
        return None
    if image.width() > max_width:
        image = image.scaledToWidth(max_width, Qt.SmoothTransformation)
    return image


def chat_font(muted=False):
    font = QFont()
    font.setFamilies(['Segoe UI', 'Malgun Gothic', 'sans-serif'])
    font.setPixelSize(13 if muted else 14)
    font.setWeight(QFont.Normal)
    font.setStyleStrategy(QFont.PreferOutline | QFont.PreferAntialias | QFont.NoSubpixelAntialias)
    font.setHintingPreference(QFont.PreferNoHinting)
    return font


def prose_block(fmt=None, *, gap=0, line_height=22):
    block = QTextBlockFormat(fmt) if fmt is not None else QTextBlockFormat()
    block.setLineHeight(line_height, QTextBlockFormat.MinimumHeight.value)
    block.setTopMargin(gap)
    block.setBottomMargin(0)
    return block


def paragraph_spacing(document):
    cursor = QTextCursor(document)
    block = document.begin()
    previous = None
    while block.isValid():
        fmt = block.blockFormat()
        code = fmt.hasProperty(QTextFormat.BlockCodeLanguage) or fmt.hasProperty(QTextFormat.BlockCodeFence)
        if fmt.nonBreakableLines():
            # Qt imports preformatted Markdown as an unbounded line. Keep the
            # exact code available to copy while wrapping it to a docked pane.
            fmt.setNonBreakableLines(False)
        kind = 'code' if code else ('list' if block.textList() else 'paragraph')
        gap = 0 if previous is None or kind == previous == 'code' else (2 if kind == previous == 'list' else 10)
        cursor.setPosition(block.position())
        cursor.setBlockFormat(prose_block(fmt, gap=gap))
        previous = kind
        block = block.next()


class LiveProse:
    """Style incoming prose in place. Only an undecided Markdown delimiter is held."""
    tokens = re.compile(r'\\[\\*`]|\\|\*+|`+|[^\\*`]+')

    def __init__(self):
        self.pending = ''
        self.at_start = True
        self.breaks = 0
        self.previous = ''
        self.heading = 0
        self.strong = False
        self.ticks = 0
        self.fence = ''
        self.skip_header = False

    def _format(self):
        fmt = QTextCharFormat()
        if self.strong or self.heading:
            fmt.setFontWeight(QFont.Bold)
        if self.heading:
            fmt.setProperty(QTextFormat.FontSizeAdjustment, max(4 - self.heading, 0))
        if self.ticks or self.fence:
            fmt.setFontFamilies(['Cascadia Mono', 'Consolas', 'Malgun Gothic', 'monospace'])
        return fmt

    def _inline(self, cursor, text, complete_line):
        for match in self.tokens.finditer(text):
            token = match[0]
            if not complete_line and match.end() == len(text) and token in ('*', '\\', '`', '``'):
                self.pending = token
                return
            if token.startswith('`'):
                if self.ticks == 0:
                    self.ticks = len(token)
                    continue
                if self.ticks == len(token):
                    self.ticks = 0
                    continue
            if not self.ticks:
                if token == '**':
                    self.strong = not self.strong
                    continue
                if len(token) == 2 and token[0] == '\\':
                    token = token[1]
            cursor.insertText(token, self._format())

    def _start_line(self, cursor, text, complete_line):
        prefix = text.lstrip(' ')
        if not complete_line and (prefix in ('-', '+', '*', '`', '``', '~', '~~') or
                                  re.fullmatch(r'#{1,6}', prefix)):
            self.pending = text
            return ''
        fence = re.match(r'^ {0,3}(`{3,}|~{3,})', text)
        if fence and (not self.fence or fence[1].startswith(self.fence)):
            self.fence = '' if self.fence else fence[1]
            self.at_start = False
            self.skip_header = True
            return ''
        bullet = None if self.fence else re.match(r'^ {0,3}([-+*]|\d+[.)])[ \t]+', text)
        heading = None if self.fence else re.match(r'^ {0,3}(#{1,6})[ \t]+', text)
        self.heading = len(heading[1]) if heading else 0
        kind = 'heading' if heading else ('code' if self.fence else ('list' if bullet else 'paragraph'))
        new_block = self.breaks > 1 or kind != 'paragraph' or self.previous != 'paragraph'
        if self.previous and new_block:
            self.strong, self.ticks = False, 0
            gap = 0 if kind == self.previous == 'code' else (2 if kind == self.previous == 'list' else 10)
            if kind == self.previous == 'code':
                for _ in range(self.breaks - 1):
                    cursor.insertBlock(prose_block(), self._format())
            cursor.insertBlock(prose_block(gap=gap), QTextCharFormat())
        elif self.previous:
            cursor.insertText(' ', self._format())
        if heading:
            block_fmt = cursor.blockFormat()
            block_fmt.setHeadingLevel(self.heading)
            cursor.setBlockFormat(block_fmt)
            text = text[heading.end():]
        elif bullet:
            prev = cursor.block().previous()
            style = QTextListFormat.ListDecimal if bullet[1][0].isdigit() else QTextListFormat.ListDisc
            prior_list = prev.textList() if prev.isValid() else None
            if self.breaks == 1 and prior_list and prior_list.format().style() == style:
                prior_list.add(cursor.block())
            else:
                fmt = QTextListFormat()
                fmt.setIndent(1)
                fmt.setStyle(style)
                cursor.createList(fmt)
            text = text[bullet.end():]
        self.previous = kind
        self.breaks = 0
        self.at_start = False
        return text

    def append(self, document, chunk):
        if not chunk:
            return
        text, self.pending = self.pending + chunk, ''
        cursor = QTextCursor(document)
        cursor.movePosition(QTextCursor.End)
        cursor.beginEditBlock()
        lines = text.split('\n')
        for index, line in enumerate(lines):
            complete = index < len(lines) - 1
            if complete:
                line = line.removesuffix('\r')
            if line and self.at_start:
                line = self._start_line(cursor, line, complete)
            if line and not self.skip_header:
                if self.fence:
                    cursor.insertText(line, self._format())
                else:
                    self._inline(cursor, line, complete)
            if complete:
                self.breaks += 1
                self.at_start = True
                self.skip_header = False
        cursor.endEditBlock()


class ChatDocument(QTextDocument):
    """Loads only existing local image files; anything else gets a transparent placeholder."""
    project = None

    def loadResource(self, kind, url):
        if kind == QTextDocument.ResourceType.ImageResource.value or kind == QTextDocument.ResourceType.ImageResource:
            cache = self.__dict__.setdefault('_images', {})
            key = url.toString()
            if key not in cache:
                path = image_path(key, self.project)
                cache[key] = load_image(path) if path else None
            if cache[key] is not None:
                return cache[key]
        # A valid image also prevents Qt's image handler from trying the filename itself.
        placeholder = QImage(1, 1, QImage.Format_ARGB32)
        placeholder.fill(Qt.transparent)
        return placeholder


_RICH = re.compile(r'(?<![*\\])\*(?![*\s])[^*\n]+(?<![*\s])\*(?!\*)|\]\(|!\[|https?://|^\s{0,3}>|~~|^\s*\|.*\|\s*$|^\s{0,3}(?:-{3,}|\*{3,}|_{3,})\s*$', re.M)


def needs_render(source, project):
    """True when final Markdown differs from live styling: links, images, tables, quotes, rules, file paths."""
    if _RICH.search(source):
        return True
    return next(iter(file_links(source, project)), None) is not None


def web_link(url):
    return url.isValid() and url.scheme().lower() in ('http', 'https') and bool(url.host())


def inline_documents(source, project):
    parts = []
    end = 0
    for start, stop, title, path in file_links(source, project):
        parts.append(source[end:start])
        href = bytes(QUrl.fromLocalFile(str(path)).toEncoded()).decode('ascii')
        label = title.replace('\\', '\\\\').replace('[', '\\[').replace(']', '\\]')
        parts.append(f'[{label}](<{href}>)')
        if path.suffix.lower() in IMAGES:
            # A linked figure is also previewed, as in the Codex app.
            parts.append(f' ![{label}](<{href}>)')
        end = stop
    parts.append(source[end:])
    return ''.join(parts)


def document_markdown(source, project):
    fence = ''
    lines = []
    for line in source.splitlines(keepends=True):
        match = re.match(r'^ {0,3}(`{3,}|~{3,})(.*)', line)
        if match and (not fence or match[1].startswith(fence) and not match[2].strip()):
            fence = '' if fence else match[1]
            lines.append(line)
        elif fence or line.startswith(('    ', '\t')):
            lines.append(line)
        else:
            lines.append(inline_documents(line, project))
    return ''.join(lines)


def marked_fragments(document):
    entries = []
    block = document.begin()
    while block.isValid():
        it = block.begin()
        while not it.atEnd():
            fragment = it.fragment()
            fmt = fragment.charFormat()
            if fmt.isImageFormat() or fmt.isAnchor():
                entries.append((fragment.position(), fragment.length(), fmt))
            it += 1
        block = block.next()
    return reversed(entries)


def recolor_links(document, color):
    cursor = QTextCursor(document)
    for start, length, fmt in marked_fragments(document):
        cursor.setPosition(start)
        cursor.setPosition(start + length, QTextCursor.KeepAnchor)
        fmt.setForeground(QColor(color))
        cursor.setCharFormat(fmt)


def render(document, source, project, link_color):
    feature = QTextDocument.MarkdownFeature
    web_links = set()
    if isinstance(document, ChatDocument):
        document.project = project
    document.setLayoutEnabled(False)
    try:
        document.setMarkdown(document_markdown(source, project), feature.MarkdownDialectGitHub | feature.MarkdownNoHTML)
        paragraph_spacing(document)
        cursor = QTextCursor(document)
        for start, length, fmt in marked_fragments(document):
            cursor.setPosition(start)
            cursor.setPosition(start + length, QTextCursor.KeepAnchor)
            if fmt.isImageFormat():
                image_fmt = fmt.toImageFormat()
                path = image_path(image_fmt.name(), project)
                image = load_image(path) if path else None
                if image is not None:
                    href = QUrl.fromLocalFile(str(path)).toString()
                    image_fmt.setName(href)
                    image_fmt.setWidth(image.width())
                    image_fmt.setHeight(image.height())
                    image_fmt.setAnchor(True)
                    image_fmt.setAnchorHref(href)
                    image_fmt.setToolTip(str(path))
                    cursor.setCharFormat(image_fmt)
                    continue
                alt = fmt.property(QTextFormat.Property.ImageAltText) or ''
                cursor.removeSelectedText()
                if alt:
                    cursor.insertText(str(alt), QTextCharFormat())
                continue
            url = QUrl(fmt.anchorHref())
            if web_link(url):
                href = url.toString()
                web_links.add(href)
            else:
                local = local_document(fmt.anchorHref(), project)
                href = QUrl.fromLocalFile(str(local)).toString() if local else ''
            fmt.setAnchor(bool(href))
            fmt.setAnchorHref(href)
            fmt.setFontUnderline(bool(href))
            if href:
                fmt.setForeground(QColor(link_color))
                fmt.setToolTip(href)
            else:
                fmt.clearForeground()
            cursor.setCharFormat(fmt)
    finally:
        document.setLayoutEnabled(True)
    return web_links
