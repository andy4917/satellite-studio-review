"""Read a bounded cell range for the project chat, including saved formula values."""
import math
import posixpath
import xml.etree.ElementTree as ET
from zipfile import BadZipFile, ZipFile

from .live_control import CommandError, _keys
from .settlement_data import _col_index, _read_xml


WORKBOOK_TASKS = {'read_workbook': ('엑셀 시트 읽기', 'Read Excel sheet',
    'Read an XLSX, XLSM or XLS workbook, list its sheets and return a range of cells. '
    'Default is the first sheet. Row and column numbers start at one. For a file outside '
    'the project, supply its matched path and search_id from find_local.')}
FIELDS = {'path': {'type': 'string'}, 'search_id': {'type': 'string'}, 'sheet': {'type': 'string'}}
LIMITS = {'start_row': (1, 1048576), 'start_column': (1, 16384), 'rows': (20, 60), 'columns': (12, 32)}
for name, (_, maximum) in LIMITS.items():
    FIELDS[name] = {'type': 'integer', 'minimum': 1, 'maximum': maximum}
WORKBOOK_SCHEMAS = {'read_workbook': (FIELDS, ['path'])}


def sheet_name(names, selected):
    if not names:
        raise CommandError('이 통합 문서에 워크시트가 없습니다.')
    if selected is None:
        return names[0]
    if selected not in names:
        raise CommandError('시트 이름을 확인하세요. 시트를 지정하지 않으면 시트 목록을 볼 수 있습니다.')
    return selected


def xlsx_range(path, selected, first, left, height, width):
    with ZipFile(path) as archive:
        if sum(entry.file_size for entry in archive.infolist()) > 128 * 1024 * 1024:
            raise CommandError('통합 문서가 읽기 한도를 초과합니다 (압축 해제 기준 128 MB).')
        book = _read_xml(archive, 'xl/workbook.xml')
        relations = _read_xml(archive, 'xl/_rels/workbook.xml.rels')
        targets = {}
        for rel in relations:
            if rel.get('TargetMode') == 'External' or not rel.get('Type', '').endswith('/worksheet'):
                continue
            dest = posixpath.normpath(posixpath.join('xl', rel.get('Target', ''))).lstrip('/')
            if dest.startswith('xl/'):
                targets[rel.get('Id')] = dest
        paths = {}
        for node in book.findall('{*}sheets/{*}sheet'):
            rid = next((v for k, v in node.attrib.items() if k.endswith('}id')), None)
            if rid in targets:
                paths[node.attrib['name']] = targets[rid]
        name = sheet_name(list(paths), selected)
        rows, shared = [], {}
        with archive.open(paths[name]) as stream:
            for _, row in ET.iterparse(stream, events=('end',)):
                if not row.tag.endswith('}row'):
                    continue
                number = int(row.attrib['r'])
                if number >= first + height:
                    break
                if number >= first:
                    cells = [None] * width
                    for cell in row.findall('{*}c'):
                        column = _col_index(cell.get('r')) + 1 - left
                        if not 0 <= column < width:
                            continue
                        kind = cell.get('t', 'n')
                        value = cell.findtext('{*}v')
                        if kind == 'inlineStr':
                            value = ''.join(n.text or '' for n in cell.findall('{*}is//{*}t'))
                        elif kind == 's' and value is not None:
                            shared.setdefault(int(value), []).append((cells, column))
                            value = None
                        elif kind == 'b' and value is not None:
                            value = value == '1'
                        elif kind == 'n' and value:
                            numeric = float(value)
                            if math.isfinite(numeric):
                                value = int(value) if value.lstrip('-').isdigit() else numeric
                        elif value in (None, '') and cell.findtext('{*}f'):
                            value = '=' + cell.findtext('{*}f')
                        cells[column] = value
                    rows.append({'row': number, 'values': cells})
                row.clear()
        if shared:
            index = 0
            with archive.open('xl/sharedStrings.xml') as stream:
                for _, node in ET.iterparse(stream, events=('end',)):
                    if not node.tag.endswith('}si'):
                        continue
                    if index in shared:
                        text = ''.join(n.text or '' for n in node.findall('.//{*}t'))
                        for cells, column in shared.pop(index):
                            cells[column] = text
                    if not shared:
                        break
                    node.clear()
                    index += 1
            if shared:
                raise CommandError('통합 문서에 잘못된 문자열 참조가 있습니다.')
        return list(paths), name, rows


def xls_range(path, selected, first, left, height, width):
    import xlrd
    try:
        book = xlrd.open_workbook(str(path), on_demand=True)
    except xlrd.XLRDError as error:
        raise CommandError(str(error)) from error
    try:
        names = book.sheet_names()
        name = sheet_name(names, selected)
        sheet = book.sheet_by_name(name)
        rows = []
        for index in range(first - 1, min(first - 1 + height, sheet.nrows)):
            cells = sheet.row_values(index, left - 1, left - 1 + width)
            rows.append({'row': index + 1, 'values': cells + [None] * (width - len(cells))})
        return names, name, rows
    finally:
        book.release_resources()


def read_workbook(workflow, args, request_id):
    _keys(args, FIELDS, ('path',))
    path = workflow.resolve_read_path(args, request_id)
    suffix = path.suffix.lower()
    if suffix not in ('.xls', '.xlsm', '.xlsx'):
        raise CommandError('XLS, XLSX 또는 XLSM 파일을 선택하세요.')
    bounds = []
    for key, (default, limit) in LIMITS.items():
        value = args.get(key, default)
        if type(value) is not int or not 1 <= value <= limit:
            raise CommandError(f'{key} 값은 1~{limit} 사이의 정수여야 합니다.')
        bounds.append(value)
    reader = xls_range if suffix == '.xls' else xlsx_range
    try:
        sheets, name, rows = reader(path, args.get('sheet'), *bounds)
    except (BadZipFile, KeyError, ValueError, OSError, ET.ParseError) as error:
        raise CommandError(f'통합 문서를 읽을 수 없습니다. {error}') from error
    clipped = 0
    for row in rows:
        for i, value in enumerate(row['values']):
            if isinstance(value, str) and len(value) > 512:
                row['values'][i] = value[:512]
                clipped += 1
    return dict(path=str(path), sheets=sheets, sheet=name, start_column=bounds[1],
                rows=rows, truncated_cells=clipped)
