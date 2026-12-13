"""Resolve user-activated document links against the active Studio project."""
from pathlib import Path
import re
from urllib.parse import unquote

from PySide6.QtCore import QUrl


DOCUMENTS = {'.xlsx', '.xls', '.xlsm', '.csv', '.tsv', '.pdf', '.txt', '.png', '.jpg', '.jpeg',
             '.tif', '.tiff', '.docx', '.pptx', '.gif', '.bmp', '.webp', '.svg'}
# Images shown inline in chat. GeoTIFF rasters stay links: they can be very large.
IMAGES = {'.png', '.jpg', '.jpeg', '.gif', '.bmp', '.webp', '.svg'}
LINK = re.compile(r'\[([^\]\n]+)\]\(\s*(?:<([^>\n]+)>|((?:[^()\n]|\([^()\n]*\))+?))\s*\)|`([^`\n]+)`')


def local_document(target, project):
    target = unquote(target.strip())
    if target.startswith('sandbox:'):
        target = target[len('sandbox:'):]
    elif target.lower().startswith('file:'):
        target = QUrl(target).toLocalFile()
    if re.match(r'^/[a-zA-Z]:[/\\]', target):
        target = target[1:]
    if not target or target.startswith(('//', '\\\\')) or re.match(r'^(?![a-zA-Z]:[/\\])[\w+.-]+:', target):
        return None
    path = Path(target)
    if path.suffix.lower() not in DOCUMENTS:
        return None
    if not path.is_absolute():
        if not project:
            return None
        path = Path(project) / path
    try:
        path = path.resolve(strict=True)
        if path.suffix.lower() in DOCUMENTS and path.is_file():
            return path
    except (OSError, ValueError, RuntimeError):
        pass
    return None


def file_links(text, project):
    for match in LINK.finditer(text):
        if match.start() and text[match.start()-1] == '!':
            continue
        label, escaped, target, code = match.groups()
        path = local_document(escaped or target or code, project)
        if path:
            yield match.start(), match.end(), label or code, path
