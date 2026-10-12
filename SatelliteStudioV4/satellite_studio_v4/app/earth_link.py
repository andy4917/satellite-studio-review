"""Export an actual result footprint for Google Earth using documented KML.

This contains user-data geometry only: no basemap imagery, credentials, browser
launch, data upload, or network requests. KML/KMZ can be opened in Earth Pro or
via Earth web's local KML file menu. LookAt gives an approximate overhead fit.
"""
from __future__ import annotations
import math
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZipFile, ZIP_DEFLATED

from pyproj import Geod, Transformer

KML_NAMESPACE = 'http://www.opengis.net/kml/2.2'
ET.register_namespace('', KML_NAMESPACE)


def _points(points):
    try: points = tuple((float(lon), float(lat)) for lon, lat in points)
    except (TypeError, ValueError): raise ValueError('범위 좌표는 (경도, 위도) 쌍이어야 합니다.') from None
    if len(set(points)) < 3:
        raise ValueError('범위를 표시하려면 서로 다른 좌표가 세 개 이상 필요합니다.')
    if any(not math.isfinite(lon) or not math.isfinite(lat) or not -180 <= lon <= 180 or not -90 <= lat <= 90 for lon, lat in points):
        raise ValueError('범위 좌표는 유효한 WGS84 경도·위도여야 합니다.')
    lon, lat = zip(*points)
    if max(lon) - min(lon) > 180:
        raise ValueError('날짜변경선을 지나는 범위는 현재 KML 저장에서 지원하지 않습니다.')
    area, _ = Geod(ellps='WGS84').polygon_area_perimeter(lon, lat)
    if abs(area) < .001: raise ValueError('결과 범위의 면적이 0입니다.')
    if points[0] != points[-1]: points += (points[0],)
    return points


def footprint_from_raster(transform, crs, width, height):
    """Densified outer raster edges as WGS84 (longitude, latitude) pairs.

    Pass the source raster transform and full dimensions, not a display preview's
    decimated dimensions. Rotated/projected transforms are supported.
    """
    if isinstance(width, bool) or isinstance(height, bool) or int(width) != width or int(height) != height or width <= 0 or height <= 0:
        raise ValueError('래스터 가로·세로 크기는 양의 정수여야 합니다.')
    try:
        converter = Transformer.from_crs(crs, 'EPSG:4326', always_xy=True)
        corners = ((0, 0), (width, 0), (width, height), (0, height), (0, 0))
        points = []
        for (x0, y0), (x1, y1) in zip(corners, corners[1:]):
            for index in range(17):
                fraction = index / 16
                x, y = transform * (x0 + (x1-x0)*fraction, y0 + (y1-y0)*fraction)
                points.append(converter.transform(x, y, errcheck=True))
        return _points(points)
    except (TypeError, ValueError, RuntimeError) as exc:
        raise ValueError('래스터의 실제 좌표계를 확인할 수 없습니다: ' + str(exc)) from exc


def footprint_kml(points, *, name='Satellite Studio 결과 범위', description=''):
    """UTF-8 KML bytes with a real-coordinate polygon and a centred LookAt."""
    points = _points(points)
    lon, lat = zip(*points)
    centre_lon = (min(lon) + max(lon)) / 2
    centre_lat = (min(lat) + max(lat)) / 2
    geod = Geod(ellps='WGS84')
    radius = max(geod.inv(centre_lon, centre_lat, x, y)[2] for x, y in points)
    def child(parent, tag, value=None, **attrs):
        node = ET.SubElement(parent, '{' + KML_NAMESPACE + '}' + tag, attrs)
        if value is not None: node.text = str(value)
        return node
    root = ET.Element('{' + KML_NAMESPACE + '}kml')
    document = child(root, 'Document'); child(document, 'name', name)
    style = child(document, 'Style', id='result-boundary')
    line = child(style, 'LineStyle'); child(line, 'color', 'ff21a5ff'); child(line, 'width', 3)
    polygon_style = child(style, 'PolyStyle'); child(polygon_style, 'color', '2021a5ff')
    placemark = child(document, 'Placemark'); child(placemark, 'name', name)
    note = ('실제 결과 래스터 범위입니다. ASF 원본 SAR 장면 전체 범위와 다를 수 있습니다.\n'
            '지형 높이·배경사진의 촬영일은 InSAR 변위값·관측일을 뜻하지 않습니다. 범위만 저장합니다.')
    child(placemark, 'description', str(description) + ('\n\n' if description else '') + note)
    look = child(placemark, 'LookAt')
    for tag, value in (('longitude', centre_lon), ('latitude', centre_lat), ('altitude', 0),
                       ('heading', 0), ('tilt', 0), ('range', max(200, radius * 2.5)), ('altitudeMode', 'clampToGround')):
        child(look, tag, value)
    child(placemark, 'styleUrl', '#result-boundary')
    polygon = child(placemark, 'Polygon')
    child(polygon, 'tessellate', 1); child(polygon, 'altitudeMode', 'clampToGround')
    ring = child(child(polygon, 'outerBoundaryIs'), 'LinearRing')
    child(ring, 'coordinates', ' '.join(f'{x:.12g},{y:.12g},0' for x, y in points))
    return ET.tostring(root, encoding='utf-8', xml_declaration=True)


def write_earth_file(path, points, *, name='Satellite Studio 결과 범위', description='') -> Path:
    """Write .kml or .kmz (doc.kml); caller handles the explicit Save dialog."""
    path = Path(path)
    if path.suffix.lower() not in ('.kml', '.kmz'):
        raise ValueError('저장 확장자는 .kml 또는 .kmz여야 합니다.')
    data = footprint_kml(points, name=name, description=description)
    if path.suffix.lower() == '.kmz':
        with ZipFile(path, 'w', compression=ZIP_DEFLATED) as archive:
            archive.writestr('doc.kml', data)
    else: path.write_bytes(data)
    return path
