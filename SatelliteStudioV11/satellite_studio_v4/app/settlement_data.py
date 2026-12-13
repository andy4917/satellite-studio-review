"""V5 measured settlement plates: plain XLSX input and native-grid lookup.

Coordinates, when provided, are longitude / latitude (EPSG:4326); displacement
is stored in millimetres with the original sign. These records are display/comparison inputs,
never SKATER candidates or coverage constraints. XLSX support uses OOXML only
and does not run Excel, external links, macros or workbook formulas.
"""
from __future__ import annotations

import csv
import copy
import datetime as dt
from functools import lru_cache
import math
import os
from pathlib import Path, PurePosixPath
import re
import tempfile
import xml.etree.ElementTree as ET
import zipfile

import numpy as np


SCHEMA_VERSION = 1
REGISTRY_SHEET = '실측값 데이터 목록'
GUIDE_SHEET = '작성안내'
REGISTRY_HEADERS = ('실측값 데이터 ID', '표시명', '현장명', '경도', '위도', '설치일', '비고')
RECORD_HEADERS = ('측정일', '누적침하량(mm)', '비고')
INPUT_SIGN_KEY = '입력 부호'
_S = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'
_R = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
_P = 'http://schemas.openxmlformats.org/package/2006/relationships'
_C = 'http://schemas.openxmlformats.org/package/2006/content-types'
_NS = {'s': _S}


class SettlementInputError(ValueError):
    """A workbook has invalid or ambiguous settlement data."""


def day(value):
    """Parse a real calendar date as numpy days, accepting InSAR YYYYMMDD."""
    if isinstance(value, bytes):
        value = value.decode('utf-8')
    if isinstance(value, dt.datetime):
        value = value.date()
    text = str(value).strip()
    if re.fullmatch(r'\d{8}', text):
        text = text[:4] + '-' + text[4:6] + '-' + text[6:]
    if not re.fullmatch(r'\d{4}-\d{2}-\d{2}', text):
        raise SettlementInputError(f'날짜는 YYYY-MM-DD 형식이어야 합니다: {text}')
    try:
        return np.datetime64(dt.date.fromisoformat(text), 'D')
    except (ValueError, OverflowError) as exc:
        raise SettlementInputError(f'존재하지 않는 날짜입니다: {text}') from exc


def _date(value, location, date1904=False, optional=False):
    if value is None or value == '':
        if optional:
            return ''
        raise SettlementInputError(f'{location}: 날짜가 비어 있습니다.')
    try:
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            if not math.isfinite(value) or value != math.floor(value):
                raise ValueError('날짜에는 시각이나 소수를 넣지 마세요.')
            serial = int(value)
            if date1904:
                result = dt.date(1904, 1, 1) + dt.timedelta(days=serial)
            else:
                if serial == 60:
                    raise ValueError('1900-02-29는 존재하지 않는 날짜입니다.')
                result = dt.date(1899, 12, 31) + dt.timedelta(days=serial - (1 if serial > 60 else 0))
            return result.isoformat()
        # Some spreadsheet writers use the OOXML ISO-date cell type rather
        # than a serial number. Midnight retains the date-only contract.
        if isinstance(value, str) and re.fullmatch(r'\d{4}-\d{2}-\d{2}T00:00:00(?:\.0+)?(?:Z|\+00:00)?', value):
            value = value[:10]
        return str(day(value))
    except (ValueError, TypeError, OverflowError) as exc:
        raise SettlementInputError(f'{location}: 올바른 날짜를 입력하세요. {exc}') from exc


def _number(value, location):
    if value is None or value == '' or isinstance(value, bool):
        raise SettlementInputError(f'{location}: 숫자를 입력하세요.')
    try:
        number = float(value)
    except (ValueError, TypeError) as exc:
        raise SettlementInputError(f'{location}: 숫자를 입력하세요.') from exc
    if not math.isfinite(number):
        raise SettlementInputError(f'{location}: 유한한 숫자를 입력하세요.')
    return number


def _text(value):
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return '' if value is None else str(value).strip()


def _read_xml(archive, name):
    try:
        info = archive.getinfo(name)
        if info.file_size > 64 * 1024 * 1024:
            raise SettlementInputError('시트가 너무 큽니다. 파일을 나누어 가져오세요.')
        return ET.fromstring(archive.read(info))
    except (KeyError, ET.ParseError) as exc:
        raise SettlementInputError(f'올바른 XLSX 구성 파일이 없습니다: {name}') from exc


def _col_index(reference):
    match = re.fullmatch(r'([A-Z]+)([1-9][0-9]*)', reference or '')
    if not match:
        raise SettlementInputError(f'잘못된 셀 주소입니다: {reference}')
    index = 0
    for char in match[1]:
        index = index * 26 + ord(char) - ord('A') + 1
    return index - 1


def _rows(archive, target, strings, sheet_name, field_layout=False):
    root = _read_xml(archive, target)
    if not field_layout and root.find('s:mergeCells', _NS) is not None:
        raise SettlementInputError(f'{sheet_name}: 병합 셀을 해제하고 한 셀에 값 하나만 입력하세요.')
    rows = []
    previous = 0
    for node in root.findall('s:sheetData/s:row', _NS):
        number = int(node.get('r', previous + 1))
        if number <= previous:
            raise SettlementInputError(f'{sheet_name}: 행 번호가 중복되거나 잘못되었습니다.')
        previous = number
        row = {}
        for cell in node.findall('s:c', _NS):
            ref = cell.get('r', '')
            index = _col_index(ref)
            if index in row:
                raise SettlementInputError(f'{sheet_name}!{ref}: 중복 셀입니다.')
            if not field_layout and cell.find('s:f', _NS) is not None:
                raise SettlementInputError(f'{sheet_name}!{ref}: 수식 대신 계산된 값을 입력하세요.')
            kind = cell.get('t', 'n')
            raw = cell.findtext('s:v', default='', namespaces=_NS)
            if kind == 'inlineStr':
                value = ''.join(node.text or '' for node in cell.findall('s:is//s:t', _NS))
            elif kind == 's':
                try:
                    si = int(raw)
                    if si < 0:
                        raise ValueError()
                    value = strings[si]
                except (ValueError, IndexError) as exc:
                    raise SettlementInputError(f'{sheet_name}!{ref}: 문자열 참조가 잘못되었습니다.') from exc
            elif kind in ('str', 'd'):
                value = raw
            elif kind == 'b':
                value = bool(int(raw))
            elif kind == 'e':
                raise SettlementInputError(f'{sheet_name}!{ref}: 엑셀 오류 값입니다 ({raw}).')
            elif raw == '':
                value = None
            else:
                value = _number(raw, f'{sheet_name}!{ref}')
            row[index] = value
        if any(value not in (None, '') for value in row.values()):
            rows.append((number, row))
    return rows


def _table(rows, headers, sheet):
    if not rows or rows[0][0] != 1:
        raise SettlementInputError(f'{sheet}: 첫 번째 행에 열 제목이 필요합니다.')
    header = rows[0][1]
    if tuple(_text(header.get(i)) for i in range(len(headers))) != headers:
        raise SettlementInputError(f'{sheet}: 첫 행의 열 순서를 확인하세요: {", ".join(headers)}')
    for row_num, row in rows:
        if any(i >= len(headers) and value not in ('', None) for i, value in row.items()):
            raise SettlementInputError(f'{sheet} {row_num}행: 양식에 없는 열에 값이 있습니다.')
    return [(number, [row.get(i) for i in range(len(headers))]) for number, row in rows[1:]]


def _input_sign(rows):
    """Optional guide metadata; older templates retain their down-positive contract."""
    declarations = [(number, _text(row.get(1))) for number, row in rows
                    if _text(row.get(0)) == INPUT_SIGN_KEY]
    if not declarations:
        return 'down'
    if len(declarations) > 1:
        raise SettlementInputError(f'{GUIDE_SHEET}: {INPUT_SIGN_KEY} 행이 중복되었습니다.')
    number, value = declarations[0]
    if value not in ('up', 'down'):
        raise SettlementInputError(f'{GUIDE_SHEET} {number}행: {INPUT_SIGN_KEY}는 up(침하 음수) 또는 down(침하 양수)이어야 합니다.')
    return value


def load_workbook(path):
    """Read the V5 workbook, returning independent JSON-compatible originals.

    Installation dates, coordinate pairs and non-ID labels are optional. A plate can have an
    empty record sheet for coordinates-only import; half-empty measurement
    rows, duplicate dates and unregistered measurement sheets are rejected.
    """
    path = Path(path)
    if path.suffix.lower() == '.xls':
        return _load_field_xls(path)
    try:
        archive = zipfile.ZipFile(path)
    except (OSError, zipfile.BadZipFile) as exc:
        raise SettlementInputError('읽을 수 있는 .xlsx 파일을 선택하세요.') from exc
    with archive:
        if sum(item.file_size for item in archive.infolist()) > 128 * 1024 * 1024:
            raise SettlementInputError('엑셀 파일이 너무 큽니다. 파일을 나누어 가져오세요.')
        book = _read_xml(archive, 'xl/workbook.xml')
        props = book.find('s:workbookPr', _NS)
        date1904 = props is not None and props.get('date1904', '').lower() in ('1', 'true')
        relationships = _read_xml(archive, 'xl/_rels/workbook.xml.rels')
        rels = {}
        for rel in relationships:
            if rel.get('TargetMode') == 'External':
                continue
            target = rel.get('Target', '')
            if target.startswith('/'):
                target = target.lstrip('/')
            else:
                target = str(PurePosixPath('xl') / target)
            if '..' in PurePosixPath(target).parts:
                raise SettlementInputError('외부 경로를 참조하는 엑셀 파일은 지원하지 않습니다.')
            rels[rel.get('Id')] = target
        strings = []
        if 'xl/sharedStrings.xml' in archive.namelist():
            shared = _read_xml(archive, 'xl/sharedStrings.xml')
            strings = [''.join(item.text or '' for item in si.findall('.//s:t', _NS)) for si in shared]
        sheets = {}
        seen = set()
        for sheet in book.findall('s:sheets/s:sheet', _NS):
            name = sheet.get('name', '')
            if not name or name.casefold() in seen:
                raise SettlementInputError('시트 이름이 비어 있거나 중복되었습니다.')
            seen.add(name.casefold())
            target = rels.get(sheet.get(f'{{{_R}}}id'))
            if not target:
                raise SettlementInputError(f'{name}: 시트 연결 정보를 읽을 수 없습니다.')
            sheets[name] = target
        old_registry='침하판 목록'
        if REGISTRY_SHEET not in sheets and old_registry in sheets:
            sheets[REGISTRY_SHEET]=sheets.pop(old_registry)
        if REGISTRY_SHEET not in sheets:
            return _field_data(path, {name: _rows(archive, target, strings, name, field_layout=True)
                                     for name, target in sheets.items()}, date1904)
        input_positive = _input_sign(_rows(archive, sheets[GUIDE_SHEET], strings, GUIDE_SHEET)) if GUIDE_SHEET in sheets else 'down'
        rows = _rows(archive, sheets[REGISTRY_SHEET], strings, REGISTRY_SHEET)
        if rows and _text(rows[0][1].get(0))=='침하판 ID':
            rows[0][1][0]=REGISTRY_HEADERS[0]
        plates = []
        ids = set()
        for number, values in _table(rows, REGISTRY_HEADERS, REGISTRY_SHEET):
            identifier, name, site, lon, lat, installed, note = values
            identifier = _text(identifier)
            location = f'{REGISTRY_SHEET} {number}행'
            if not identifier or len(identifier) > 31 or re.search(r'[\\/*?:\[\]]', identifier) or identifier.startswith("'") or identifier.endswith("'"):
                raise SettlementInputError(f'{location}: 실측값 데이터 ID는 시트 이름으로 사용할 수 있는 1~31자여야 합니다.')
            if identifier.casefold() in ids:
                raise SettlementInputError(f'{location}: 실측값 데이터 ID가 중복됩니다: {identifier}')
            ids.add(identifier.casefold())
            if identifier in (GUIDE_SHEET, REGISTRY_SHEET) or identifier not in sheets:
                raise SettlementInputError(f'{location}: ID와 같은 이름의 측정 시트가 필요합니다: {identifier}')
            missing_lon, missing_lat = _text(lon) == '', _text(lat) == ''
            if missing_lon != missing_lat:
                raise SettlementInputError(f'{location}: 경도·위도는 둘 다 입력하거나 둘 다 비워 두세요.')
            if missing_lon:
                lon = lat = None
            else:
                lon = _number(lon, location + ' 경도')
                lat = _number(lat, location + ' 위도')
                if not -180 <= lon <= 180 or not -90 <= lat <= 90:
                    raise SettlementInputError(f'{location}: EPSG:4326 경도(-180~180), 위도(-90~90)를 입력하세요.')
            plate = dict(id=identifier, name=_text(name) or identifier, site=_text(site), lon=lon, lat=lat,
                         installed=_date(installed, location + ' 설치일', date1904, optional=True), note=_text(note), records=[])
            seen_dates = set()
            records = _rows(archive, sheets[identifier], strings, identifier)
            for row_num, values in _table(records, RECORD_HEADERS, identifier):
                observed, value, comment = values
                location = f'{identifier} {row_num}행'
                observed = _date(observed, location + ' 측정일', date1904)
                value = _number(value, location + ' 누적침하량(mm)')
                if observed in seen_dates:
                    raise SettlementInputError(f'{location}: 측정일이 중복됩니다: {observed}')
                seen_dates.add(observed)
                plate['records'].append(dict(date=observed, value_mm=value, note=_text(comment)))
            plate['records'].sort(key=lambda record: record['date'])
            plates.append(plate)
        if not plates:
            raise SettlementInputError('실측값 데이터 목록에 실측값 데이터를 한 개 이상 입력하세요.')
        extra = set(sheets) - {GUIDE_SHEET, REGISTRY_SHEET} - {plate['id'] for plate in plates}
        if extra:
            raise SettlementInputError('목록에 등록되지 않은 시트가 있습니다: ' + ', '.join(sorted(extra)))
    return dict(schema_version=SCHEMA_VERSION, crs='EPSG:4326', source_path=str(path.resolve()),
                source_format='v5_template', input_unit='mm', input_positive=input_positive, plates=plates)


def _load_field_xls(path):
    """Read BIFF values without launching Excel or evaluating formulas."""
    try:
        import xlrd
    except ImportError as exc:
        raise SettlementInputError('XLS 읽기 구성요소(xlrd)가 없습니다. 배포 패키지를 확인하세요.') from exc
    try:
        book = xlrd.open_workbook(str(path), on_demand=True)
        try:
            sheets = {}
            for sheet in book.sheets():
                rows = []
                for row in range(sheet.nrows):
                    values = {col: sheet.cell_value(row, col) for col in range(sheet.ncols)
                              if sheet.cell_value(row, col) not in ('', None)}
                    if values:
                        rows.append((row + 1, values))
                sheets[sheet.name] = rows
            return _field_data(path, sheets, bool(book.datemode))
        finally:
            book.release_resources()
    except (xlrd.XLRDError, OSError) as exc:
        raise SettlementInputError(f'XLS 파일을 읽을 수 없습니다: {exc}') from exc


def _field_data(path, sheets, date1904=False):
    """Recognize the landfill register, using date and cumulative-cm columns.

    Each plate occupies eight columns. The cumulative value is stored exactly
    as supplied (cm -> mm only), including reinstall offsets and genuine rises.
    Coordinates are optional and can be joined later by plate ID.
    """
    plates, seen_ids = [], set()
    compact = lambda value: re.sub(r'\s+', '', _text(value))
    for sheet_name, rows in sheets.items():
        blocks = []
        by_number = dict(rows)
        for number, row in rows[:20]:
            for col, value in row.items():
                match = re.fullmatch(r'관리번호[:：]([1-4][A-F]-[1-5])', compact(value))
                if match:
                    blocks.append((match[1], number, col))
        for identifier, label_row, col in blocks:
            if identifier in seen_ids:
                raise SettlementInputError(f'실측값 데이터 ID가 중복됩니다: {identifier}')
            header_row = next((number for number, row in rows if label_row < number <= label_row + 6
                               and compact(row.get(col + 1)) == '일자'
                               and compact(row.get(col + 6)) in ('누계', '누적')), None)
            if header_row is None or not any('침하량(cm)' in compact(value).lower()
                    for number, row in rows if label_row < number <= header_row
                    for key, value in row.items() if col <= key < col + 8):
                raise SettlementInputError(f'{sheet_name} {identifier}: 측정일·침하량(cm) 누계 열을 확인하세요.')
            records, dates_seen = [], set()
            for number, row in rows:
                if number <= header_row:
                    continue
                observed, value = row.get(col + 1), row.get(col + 6)
                if observed in ('', None) and value in ('', None):
                    continue
                location = f'{sheet_name} {identifier} {number}행'
                observed = _date(observed, location + ' 측정일', date1904)
                value = _number(value, location + ' 누계(cm)')
                if observed in dates_seen:
                    raise SettlementInputError(f'{location}: 측정일이 중복됩니다: {observed}')
                dates_seen.add(observed)
                records.append(dict(date=observed, value_mm=value * 10., note=_text(row.get(col + 7))))
            records.sort(key=lambda record: record['date'])
            if not records:
                raise SettlementInputError(f'{identifier}: 누적 측정값이 없습니다.')
            seen_ids.add(identifier)
            plates.append(dict(id=identifier, name=identifier, site='', lon=None, lat=None,
                               installed='', note='', records=records))
    if not plates:
        raise SettlementInputError('표준 입력 양식 또는 관리번호·측정일·침하량(cm) 누계가 있는 측정대장을 선택하세요.')
    return dict(schema_version=SCHEMA_VERSION, crs='EPSG:4326', source_path=str(Path(path).resolve()),
                source_format='landfill_register', input_unit='cm', input_positive='up',
                value_conversion='cm × 10 = mm; original sign retained', plates=plates)


def apply_coordinate_mapping(data, path):
    """Join separate WGS84 or UTM52N coordinates; preserve unmapped records."""
    from pyproj import Transformer
    path = Path(path)
    try:
        text = path.read_text(encoding='utf-8-sig')
    except UnicodeDecodeError:
        text = path.read_text(encoding='cp949')
    reader = csv.DictReader(text.splitlines())
    fields = set(reader.fieldnames or [])
    if 'gauge_id' not in fields:
        raise SettlementInputError('좌표 매핑 CSV에는 gauge_id 열이 필요합니다.')
    projected = {'x_utm52n', 'y_utm52n'} <= fields
    if not projected and not {'lon', 'lat'} <= fields:
        raise SettlementInputError('좌표 열은 lon, lat 또는 x_utm52n, y_utm52n(EPSG:32652)이 필요합니다.')
    transform = Transformer.from_crs('EPSG:32652', 'EPSG:4326', always_xy=True) if projected else None
    locations = {}
    for index, row in enumerate(reader, 2):
        identifier = _text(row['gauge_id'])
        if not identifier or identifier in locations:
            raise SettlementInputError(f'좌표 매핑 {index}행: ID가 비었거나 중복되었습니다.')
        a, b = ('x_utm52n', 'y_utm52n') if projected else ('lon', 'lat')
        x, y = _number(row[a], f'{index}행 {a}'), _number(row[b], f'{index}행 {b}')
        lon, lat = transform.transform(x, y) if projected else (x, y)
        if not np.isfinite([lon, lat]).all() or not (-180 <= lon <= 180 and -90 <= lat <= 90):
            raise SettlementInputError(f'좌표 매핑 {index}행: 좌표 범위를 확인하세요.')
        locations[identifier] = (lon, lat)
    result = copy.deepcopy(data)
    matched = 0
    for plate in result['plates']:
        if plate['id'] in locations:
            plate['lon'], plate['lat'] = locations[plate['id']]
            matched += 1
    if not matched:
        raise SettlementInputError('입력된 실측값 데이터 ID와 일치하는 좌표가 없습니다.')
    result['coordinate_source'] = str(path.resolve())
    result['coordinate_mapping'] = dict(matched=matched, total=len(result['plates']),
        unmapped=[p['id'] for p in result['plates'] if p.get('lon') is None or p.get('lat') is None])
    return result


def sample_plate(records, target_dates):
    """Sample original records at target days, linear inside each actual pair.

    No endpoint extrapolation occurs. Targets outside measured support remain
    NaN; a single observation can only support its exact date. Caller chooses
    the InSAR display interval, so outside originals can bracket its edges.
    """
    targets = np.asarray([day(value) for value in target_dates], dtype='datetime64[D]')
    result = np.full(len(targets), np.nan, dtype=float)
    if not records:
        return result
    dates = np.asarray([day(record['date']) for record in records], dtype='datetime64[D]')
    values = np.asarray([record['value_mm'] for record in records], dtype=float)
    if not np.isfinite(values).all():
        raise SettlementInputError('실측값 데이터 측정값에는 유한한 숫자가 필요합니다.')
    order = np.argsort(dates)
    dates, values = dates[order], values[order]
    if len(dates) > 1 and np.any(np.diff(dates).astype(int) <= 0):
        raise SettlementInputError('실측값 데이터 측정일이 중복됩니다.')
    supported = (targets >= dates[0]) & (targets <= dates[-1])
    result[supported] = np.interp(targets[supported].astype('int64'), dates.astype('int64'), values)
    return result


@lru_cache(maxsize=16)
def _plate_transformer(crs):
    """Reuse immutable CRS operations, never point coordinates or cell validity."""
    from pyproj import Transformer
    return Transformer.from_crs('EPSG:4326', crs, always_xy=True)


def plate_cell(plate, grid):
    """Find the source cell containing a measured point; ignore region edits."""
    try:
        lon, lat = float(plate['lon']), float(plate['lat'])
    except (KeyError, TypeError, ValueError):
        return None
    if not np.isfinite([lon, lat]).all() or not (-180 <= lon <= 180 and -90 <= lat <= 90):
        return None
    transform = _plate_transformer(str(grid.crs))
    x, y = transform.transform(lon, lat)
    if not np.isfinite([x, y]).all():
        return None
    a, b, c, d, e, f = tuple(grid.transform)[:6]
    determinant = a * e - b * d
    if not determinant:
        raise SettlementInputError('격자 좌표 변환 행렬이 올바르지 않습니다.')
    def pixel_floor(value):
        # Decimal origins/spacing and CRS transforms can put a mathematically
        # exact edge a few ulps to either side. Snap only numerical noise, then
        # retain half-open cells: left/top included, right/bottom excluded.
        nearest = round(value)
        if abs(value - nearest) <= 1e-9:
            value = float(nearest)
        return math.floor(value)
    column = pixel_floor((e * (x - c) - b * (y - f)) / determinant)
    row = pixel_floor((-d * (x - c) + a * (y - f)) / determinant)
    height, width = grid.shape
    if 0 <= row < height and 0 <= column < width and bool(grid.valid_mask[row, column]):
        return row, column
    return None


def _tag(parent, tag, text=None, **attrs):
    node = ET.SubElement(parent, f'{{{_S}}}{tag}', {key: str(value) for key, value in attrs.items()})
    if text is not None:
        node.text = str(text)
    return node


def _xml(root):
    return ET.tostring(root, encoding='utf-8', xml_declaration=True)


def _worksheet(rows, dates=(), widths=()):
    root = ET.Element(f'{{{_S}}}worksheet')
    views = _tag(root, 'sheetViews')
    view = _tag(views, 'sheetView', workbookViewId=0)
    _tag(view, 'pane', ySplit=1, topLeftCell='A2', activePane='bottomLeft', state='frozen')
    if widths:
        cols = _tag(root, 'cols')
        for index, width in enumerate(widths, 1):
            _tag(cols, 'col', min=index, max=index, width=width, customWidth=1)
    data = _tag(root, 'sheetData')
    for number, row in enumerate(rows, 1):
        line = _tag(data, 'row', r=number)
        for index, value in enumerate(row):
            if value is None or value == '':
                continue
            ref = chr(ord('A') + index) + str(number)
            if number > 1 and index in dates:
                date_value = dt.date.fromisoformat(str(value))
                serial = (date_value - dt.date(1899, 12, 30)).days
                cell = _tag(line, 'c', r=ref, s=1)
                _tag(cell, 'v', serial)
            elif isinstance(value, (int, float)):
                cell = _tag(line, 'c', r=ref)
                _tag(cell, 'v', value)
            else:
                cell = _tag(line, 'c', r=ref, t='inlineStr')
                text = _tag(_tag(cell, 'is'), 't', value)
                text.set('{http://www.w3.org/XML/1998/namespace}space', 'preserve')
    return _xml(root)


def write_template(path):
    """Write five fictional plate examples, plain cells, no fills or merges."""
    path = Path(path)
    guide = [
        ('항목', '내용'),
        ('양식 버전', '1'),
        ('예시 데이터', '모든 좌표와 측정값은 가상 예시이며 실제 자료로 교체해야 합니다.'),
        ('좌표계', 'EPSG:4326'),
        ('경도', '도 단위의 경도이며 미터 단위 측량 X좌표가 아닙니다.'),
        ('위도', '도 단위의 위도이며 미터 단위 측량 Y좌표가 아닙니다.'),
        ('실측값 데이터 ID', '목록의 ID와 개별 측정 시트 이름이 정확히 같아야 합니다.'),
        ('실측값 데이터 추가', '목록에 행을 추가하고 측정 시트를 복사하여 ID와 같은 이름으로 바꿉니다.'),
        ('실측값 데이터 삭제', '목록의 행과 해당 측정 시트를 함께 삭제합니다.'),
        ('날짜 형식', 'YYYY-MM-DD'),
        ('누적침하량 단위', 'mm'),
        (INPUT_SIGN_KEY, 'down'),
        ('입력 부호 설명', 'up은 침하 음수·상향 양수, down은 침하 양수·상향 음수입니다. 원자료와 같은 값을 선택하며 프로그램은 부호를 바꾸지 않습니다.'),
        ('누적침하량 부호', '침하 양수, 융기 음수'),
        ('측정 기준', '실측값 데이터별 동일한 기준에서 산출한 누적침하량을 입력합니다.'),
        ('측정일', '실측값 데이터마다 한 날짜에 측정값 하나만 입력합니다.'),
        ('결측값', '측정하지 않은 날짜의 행은 생략하고 0으로 채우지 않습니다.'),
        ('위치만 등록', '개별 측정 시트의 제목 행은 유지하고 측정값을 비워둡니다.'),
        ('선택 항목', '표시명, 현장명, 설치일, 비고는 생략할 수 있습니다.'),
        ('좌표 미확인', '경도·위도를 둘 다 비우면 측정기록은 보존하고 지도에서 제외합니다. 한쪽만 비울 수 없습니다. 좌표 매핑 CSV로 나중에 연결할 수 있습니다.'),
        ('표시 반경', '프로그램 안에서 설정합니다.'),
        ('수식', '수식 대신 값으로 붙여넣기를 사용합니다.'),
        ('셀 구성', '첫 행은 열 제목이며 한 셀에 값 하나를 입력하고 셀을 병합하지 않습니다.'),
    ]
    registry = [REGISTRY_HEADERS]
    measurements = [
        [0, 12.5, 18.2, 24.1, 28.6, 32], [0, 8.3, 13.7, 17.2, 20.4, 22.1],
        [0, 15.2, 24.8, 32.4, 39.1, 44.5], [0, 4.2, 7.8, 10.1, 12, 13.6],
        [0, 10.1, 16.4, 22.3, 26.8, 30.2],
    ]
    records = []
    for index, values in enumerate(measurements):
        identifier = f'SP-{index + 1:03d}'
        registry.append((identifier, f'실측값 데이터 {index + 1}', '가상 현장', round(127.0 + index * .001, 6),
                         round(37.0 + index % 3 * .001, 6), '2026-01-01', '가상 예시'))
        rows = [RECORD_HEADERS] + [(f'2026-{month:02d}-01', value, '기준 측정' if month == 1 else '가상 측정')
                                  for month, value in enumerate(values, 1)]
        records.append((identifier, _worksheet(rows, dates=(0,), widths=(16, 22, 35))))
    return _write_sheets(path,guide,registry,records)


def _write_sheets(path,guide,registry,records):
    sheets = [(GUIDE_SHEET, _worksheet(guide, widths=(22, 90))),
              (REGISTRY_SHEET, _worksheet(registry, dates=(5,), widths=(18, 18, 20, 16, 16, 16, 35)))] + records
    workbook = ET.Element(f'{{{_S}}}workbook')
    _tag(workbook, 'workbookPr', date1904=0)
    sheet_nodes = _tag(workbook, 'sheets')
    rels = ET.Element(f'{{{_P}}}Relationships')
    contents = ET.Element(f'{{{_C}}}Types')
    for extension, kind in [('rels', 'application/vnd.openxmlformats-package.relationships+xml'), ('xml', 'application/xml')]:
        ET.SubElement(contents, f'{{{_C}}}Default', Extension=extension, ContentType=kind)
    for index, (name, _) in enumerate(sheets, 1):
        node = _tag(sheet_nodes, 'sheet', name=name, sheetId=index)
        node.set(f'{{{_R}}}id', f'rId{index}')
        ET.SubElement(rels, f'{{{_P}}}Relationship', Id=f'rId{index}', Type=f'{_R}/worksheet', Target=f'worksheets/sheet{index}.xml')
        ET.SubElement(contents, f'{{{_C}}}Override', PartName=f'/xl/worksheets/sheet{index}.xml',
                      ContentType='application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml')
    ET.SubElement(rels, f'{{{_P}}}Relationship', Id='rStyles', Type=f'{_R}/styles', Target='styles.xml')
    for name, kind in [('workbook', 'sheet.main'), ('styles', 'styles')]:
        ET.SubElement(contents, f'{{{_C}}}Override', PartName=f'/xl/{name}.xml',
                      ContentType=f'application/vnd.openxmlformats-officedocument.spreadsheetml.{kind}+xml')
    styles = ET.Element(f'{{{_S}}}styleSheet')
    _tag(_tag(styles, 'numFmts', count=1), 'numFmt', numFmtId=164, formatCode='yyyy-mm-dd')
    font = _tag(_tag(styles, 'fonts', count=1), 'font')
    _tag(font, 'sz', val=11)
    _tag(font, 'name', val='맑은 고딕')
    fills = _tag(styles, 'fills', count=2)
    for pattern in ('none', 'gray125'):
        _tag(_tag(fills, 'fill'), 'patternFill', patternType=pattern)
    _tag(_tag(styles, 'borders', count=1), 'border')
    _tag(_tag(styles, 'cellStyleXfs', count=1), 'xf', numFmtId=0, fontId=0, fillId=0, borderId=0)
    formats = _tag(styles, 'cellXfs', count=2)
    for number_format in (0, 164):
        _tag(formats, 'xf', numFmtId=number_format, fontId=0, fillId=0, borderId=0, xfId=0, applyNumberFormat=1)
    _tag(_tag(styles, 'cellStyles', count=1), 'cellStyle', name='Normal', xfId=0, builtinId=0)
    root_rels = ET.Element(f'{{{_P}}}Relationships')
    ET.SubElement(root_rels, f'{{{_P}}}Relationship', Id='rId1', Type=f'{_R}/officeDocument', Target='xl/workbook.xml')
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix='.plate-template-', suffix='.xlsx', dir=path.parent)
    os.close(fd)
    try:
        with zipfile.ZipFile(temporary, 'w', compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr('[Content_Types].xml', _xml(contents))
            archive.writestr('_rels/.rels', _xml(root_rels))
            archive.writestr('xl/workbook.xml', _xml(workbook))
            archive.writestr('xl/_rels/workbook.xml.rels', _xml(rels))
            archive.writestr('xl/styles.xml', _xml(styles))
            for index, (_, data) in enumerate(sheets, 1):
                archive.writestr(f'xl/worksheets/sheet{index}.xml', data)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
    return path
