"""Official, visible-viewport basemap clients. Analysis arrays remain unchanged.

Google uses the documented Map Tiles API, a user's key and viewport attribution.
It has no disk cache. GSI aerial photography covers Japan; OSM is worldwide.
"""
from __future__ import annotations
import html
import json
import math
import os
import time
from collections import OrderedDict
from email.utils import parsedate_to_datetime
from urllib.parse import urlencode, quote

import numpy as np
from affine import Affine
from pyproj import Transformer
from PySide6.QtCore import Qt, Signal, QObject, QSettings, QUrl, QByteArray, QPointF
from PySide6.QtGui import QColor, QPen, QPainterPath, QPixmap
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkRequest, QNetworkReply
from satellite_studio_v4.input.geo_map import GeoRasterCanvas, M, georeference
from matplotlib import colormaps
from .map_keys import vworld_api_key

_session_key = ''


def google_api_key():
    return _session_key or os.environ.get('SATELLITE_STUDIO_GOOGLE_MAPS_KEY', '').strip() or os.environ.get('GOOGLE_MAPS_API_KEY', '').strip()


def set_google_api_key(key):
    # Do not place a credential into a project file, exported result, or log.
    global _session_key
    _session_key = str(key).strip()


PROVIDERS = (('osm', 'OSM 지도'), ('gsi', 'GSI 항공사진 · 일본'),
             ('google', 'Google 위성 · API 키'), ('vworld', '브이월드 위성 · API 키'))


def vworld_tile_url(key, z, x, y):
    """WMTS GoogleMapsCompatible grid; REST path is matrix/ROW/COL, not z/x/y."""
    if not 6 <= z <= 19 or not 0 <= x < 2**z or not 0 <= y < 2**z:
        raise ValueError('브이월드 타일 범위를 벗어났습니다.')
    return f'https://api.vworld.kr/req/wmts/1.0.0/{quote(key, safe="")}/Satellite/{z}/{y}/{x}.jpeg'


class BasemapChoice(QObject):
    changed = Signal(str)

    def preferred(self):
        value = QSettings('Satellite Studio', 'V11').value('map/provider')
        return value if value in dict(PROVIDERS) else None

    def choose(self, provider):
        QSettings('Satellite Studio', 'V11').setValue('map/provider', provider)
        self.changed.emit(provider)


basemap_choice = BasemapChoice()


class ProviderGeoRasterCanvas(GeoRasterCanvas):
    attribution_changed = Signal(str)
    provider_changed = Signal(str)
    reference_changed = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.provider = 'osm'
        self.generation = 0
        self.imagery_network = QNetworkAccessManager(self)  # intentionally no disk cache
        self.session = ''
        self.session_expiry = 0
        self.session_pending = False
        self.google_failed = False
        self.viewport_pending = False
        self.viewport_signature = None
        self.google_max_zoom = 22
        self.google_attribution = ''
        self.footprint_only = False
        self.color_limits = (None, None)
        self.source_payload = None
        self.reference_visible = False
        self.reference_pixel = None
        self.selected_cell = None
        self.geometry_signature = None
        # Decoded pixels only: at most 64 MiB in the revisit cache and 128 MiB
        # displayed (Qt object/driver overhead is additional). No prefetching.
        self.tile_cache_limit = 64 * 1024 * 1024
        self.tile_display_limit = 128 * 1024 * 1024
        self.tile_cache = OrderedDict()
        self.tile_cache_bytes = 0
        self.tile_attributions = {}
        self.tile_stats = dict(requests=0, cache_hits=0, received=0, failed=0)

        basemap_choice.changed.connect(self.follow_provider)
        self.restore_provider()

    def follow_provider(self, provider):
        if self.provider != provider:
            self.set_provider(provider)

    def restore_provider(self, saved=None):
        provider = basemap_choice.preferred() or saved
        if provider in dict(PROVIDERS):
            self.follow_provider(provider)

    def choose_provider(self, provider):
        if self.set_provider(provider):
            basemap_choice.choose(provider)
            return True
        return False

    def attribution(self):
        if self.provider == 'google':
            sources = dict.fromkeys([self.google_attribution, *self.tile_attributions.values()])
            return '<span style="font-size:14px;font-weight:600">Google Maps</span> · ' + html.escape(' · '.join(s for s in sources if s) or '공식 지도 세션 연결 대기')
        if self.provider == 'gsi':
            return ('<a href="https://maps.gsi.go.jp/development/ichiran.html">출처: 일본 국토지리원 (GSI)</a>'
                    ' · Landsat8 (GSI, TSIC, GEO Grid/AIST; USGS), GEBCO, NASA/USGS · GRUS © Axelspace')
        if self.provider == 'vworld':
            return '<a href="https://www.vworld.kr">© 국토교통부 · 브이월드</a> · 배경사진 촬영일은 해석 관측일과 다를 수 있습니다.'
        return '<a href="https://www.openstreetmap.org/copyright">© OpenStreetMap contributors</a>'

    def _drop_tiles(self):
        self.timer.stop()
        self.generation += 1
        self.queue = []
        self.wanted = set()
        replies = list(self.pending.values())
        self.pending.clear()
        for reply in replies:
            reply.abort()
        for item in self.tiles.values():
            self.scene().removeItem(item)
        self.tiles = {}
        self.failed.clear()
        self.tile_cache.clear()
        self.tile_cache_bytes = 0
        self.tile_attributions.clear()

    def set_provider(self, provider):
        if provider not in dict(PROVIDERS):
            raise ValueError('지원하지 않는 배경지도입니다.')
        if provider == 'google' and not google_api_key():
            self.map_status.emit('Google 위성 지도: API 키 설정이 필요합니다. OSM / GSI를 사용할 수 있습니다.')
            return False
        if provider == 'vworld' and not vworld_api_key():
            self.map_status.emit('브이월드 위성 지도: 지도 키 버튼에서 API 키를 입력하세요.')
            return False
        self._drop_tiles()
        self.provider = provider
        self.session_pending = False
        self.viewport_pending = False
        self.viewport_signature = None
        self.google_failed = False
        self.attribution_changed.emit(self.attribution())
        self.provider_changed.emit(provider)
        self.map_status.emit(dict(PROVIDERS)[provider] + ' 불러오는 중…')
        self.schedule()
        return True

    def clear_data(self):
        self._drop_tiles()
        self.session_pending = False
        self.viewport_pending = False
        self.viewport_signature = None
        self.footprint_only = False
        self.source_payload = None
        self.payload = None
        self.selected_cell = None
        self.geometry_signature = None
        super().clear_data()
        self._set_reference(None)

    def set_data(self, payload, cmap='viridis', reset=True):
        rendered = self._display_payload(payload, cmap, *self.color_limits)
        geo = georeference(payload)
        geometry = ((tuple(geo[0]), geo[1].to_string()) if geo else None,
                    payload['values'].shape, payload['stride'], payload['row_offset'], payload['col_offset'])
        geometry_changed = geometry != self.geometry_signature
        cell = self.selected_cell if not reset and not geometry_changed else None
        # Recolouring a result keeps its map. A newly loaded project cannot show
        # tiles or late replies from the previous project's view.
        if reset or geometry_changed:
            self._drop_tiles()
            self.viewport_pending = False
            self.viewport_signature = None
            self.session_pending = False
        self.footprint_only = False
        result = super().set_data(rendered, cmap, reset)
        self.geometry_signature = geometry
        self.source_payload = payload
        self.payload = payload
        self._set_reference(payload.get('reference_pixel'))
        self.selected_cell = None
        if cell is not None: self.mark(*cell)
        self.attribution_changed.emit(self.attribution())
        if self.geo:
            self.map_status.emit(dict(PROVIDERS)[self.provider] + ' · 배경사진의 촬영일은 해석 관측일과 다를 수 있습니다.')
        return result

    @staticmethod
    def _display_payload(payload, cmap, low, high):
        if low is None and high is None: return payload
        if 'rendered_rgba' in payload:
            raise ValueError('분류색이 지정된 지도에는 연속 색상 범위를 적용할 수 없습니다.')
        values = payload['values']
        finite = values[np.isfinite(values)]
        auto_low, auto_high = np.percentile(finite, [2, 98]) if finite.size else (0., 1.)
        if auto_low == auto_high: auto_high = auto_low + max(abs(auto_low) * .01, 1e-9)
        lower = float(auto_low if low is None else low)
        upper = float(auto_high if high is None else high)
        if not math.isfinite(lower) or not math.isfinite(upper) or lower >= upper:
            raise ValueError('색상 최솟값은 최댓값보다 작아야 합니다. 비워 둔 값은 2–98 백분위로 계산됩니다.')
        rgba = colormaps[cmap](np.clip(np.nan_to_num((values - lower) / (upper - lower)), 0, 1), bytes=True)
        rgba[~np.isfinite(values), 3] = 0
        return dict(payload, rendered_rgba=np.ascontiguousarray(rgba), color_range=(lower, upper))

    def set_color_limits(self, low=None, high=None):
        """Change display colours only; source values, transform and picking stay native."""
        def number(value):
            if value is None or value == '': return None
            try: value = float(value)
            except (TypeError, ValueError): raise ValueError('색상 범위에는 유한한 숫자를 입력하세요.') from None
            if not math.isfinite(value): raise ValueError('색상 범위에는 유한한 숫자를 입력하세요.')
            return value
        low, high = number(low), number(high)
        if low is not None and high is not None and low >= high:
            raise ValueError('색상 최솟값은 최댓값보다 작아야 합니다.')
        if self.source_payload is not None:
            self._display_payload(self.source_payload, self.cmap, low, high)
        self.color_limits = (low, high)
        if self.source_payload is not None:
            return self.set_data(self.source_payload, self.cmap, reset=False)
        return None

    def mark(self, row, col):
        self.selected_cell = (row, col)
        super().mark(row, col)

    def _set_reference(self, reference):
        if reference != self.reference_pixel:
            self.reference_pixel = reference
            self.reference_changed.emit(reference)
            self.viewport().update()

    def set_reference_visible(self, visible):
        self.reference_visible = visible
        self.viewport().update()

    def drawForeground(self, painter, rect):
        super().drawForeground(painter, rect)
        reference = getattr(self, 'reference_pixel', None)
        if reference is None or not self.reference_visible:
            return
        row, column = reference[:2]
        point = self.source_point(row, column) if self.geo else QPointF(column, row)
        if not (math.isfinite(point.x()) and math.isfinite(point.y())):
            return
        center = painter.worldTransform().map(point)
        painter.save()
        try:
            painter.resetTransform()
            painter.translate(center)
            path = QPainterPath()
            path.moveTo(0, -7);path.lineTo(7, 0);path.lineTo(0, 7);path.lineTo(-7, 0);path.closeSubpath()
            path.moveTo(-10, 0);path.lineTo(10, 0);path.moveTo(0, -10);path.lineTo(0, 10)
            for color, width in (('#17242d', 4), ('#32ffe0', 2)):
                painter.setPen(QPen(QColor(color), width))
                painter.drawPath(path)
        finally:
            painter.restore()

    def set_footprint(self, points):
        self.clear_data()
        if not points:
            self.map_status.emit('좌표 정보가 없어 지도 위치를 추정하지 않습니다.')
            return
        xs, ys = zip(*points)
        west, east, south, north = min(xs), max(xs), min(ys), max(ys)
        if east <= west or north <= south or east - west > 180:
            self.map_status.emit('이 범위의 지도 미리보기를 지원하지 않습니다.')
            return
        # A transparent frame establishes navigation without loading any result cells.
        self.set_data(dict(values=np.full((2, 2), np.nan), stride=1, row_offset=0, col_offset=0,
                           transform=Affine((east-west)/2, 0, west, 0, -(north-south)/2, north), crs='EPSG:4326'))
        self.footprint_only = True
        if self.outline: self.scene().removeItem(self.outline)
        if self.grid: self.scene().removeItem(self.grid); self.grid = None
        tr = Transformer.from_crs(4326, 3857, always_xy=True)
        outline = QPainterPath()
        for index, (lon, lat) in enumerate(points):
            x, y = tr.transform(lon, lat)
            outline.moveTo(x, -y) if index == 0 else outline.lineTo(x, -y)
        outline.closeSubpath()
        pen = QPen(QColor('#ffba55'), 2.5); pen.setCosmetic(True)
        self.outline = self.scene().addPath(outline, pen, QColor(255, 177, 61, 30))
        self.outline.setZValue(10)
        self.fit()

    def refresh_tiles(self):
        if not self.geo or not self.basemap or not self.isVisible(): return
        if self.provider == 'google':
            if self.google_failed: return
            if not self.session or time.time() >= self.session_expiry:
                if self.session:
                    self._drop_tiles()
                    self.session = ''
                    self.viewport_signature = None
                    self.viewport_pending = False
                self._create_session()
                return
        max_zoom = {'osm': 19, 'gsi': 18, 'google': 22, 'vworld': 19}[self.provider]
        scale = abs(self.transform().m11())
        min_zoom = {'gsi': 2, 'vworld': 6}.get(self.provider, 0)
        z = max(min_zoom, min(max_zoom, round(math.log2(max(1e-12, scale*2*M/256)))))
        rect = self.mapToScene(self.viewport().rect()).boundingRect()
        if self.provider == 'google':
            west, north = self.to_lonlat.transform(max(-M, rect.left()), -max(-M, rect.top()))
            east, south = self.to_lonlat.transform(min(M, rect.right()), -min(M, rect.bottom()))
            signature = (z, round(north, 6), round(south, 6), round(east, 6), round(west, 6))
            if signature != self.viewport_signature:
                self._viewport(signature)
                return
            z = min(z, self.google_max_zoom)
        n = 2**z; span = 2*M/n
        x0 = max(0, int((rect.left()+M)//span)); x1 = min(n-1, int((rect.right()+M)//span))
        y0 = max(0, int((rect.top()+M)//span)); y1 = min(n-1, int((rect.bottom()+M)//span))
        keys = [(z, x, y) for x in range(x0, x1+1) for y in range(y0, y1+1)]
        if len(keys) > 100: return
        self.wanted = set(keys)
        # A pan can make in-flight tiles irrelevant. Free those network slots so
        # the current viewport never waits behind up to four stale requests.
        for key, reply in list(self.pending.items()):
            if key not in self.wanted:
                self.pending.pop(key, None)
                reply.abort()
        for key in keys:
            if key not in self.tiles:
                cached = self._cached_tile(key)
                if cached is not None: self._add_tile(key, cached)
        self._trim_tiles(rect)
        self.queue = [key for key in keys if key not in self.tiles and key not in self.pending and key not in self.failed]
        self.pump()

    @staticmethod
    def _pixel_bytes(pixmap):
        return pixmap.width() * pixmap.height() * max(4, (pixmap.depth() + 7) // 8)

    def _cache_expiry(self, reply):
        # Google imagery is intentionally not retained in the revisit LRU.
        # Its on-screen tiles live only in the current authenticated session.
        if self.provider == 'google': return 0
        now = time.time()
        def header(name): return bytes(reply.rawHeader(name)).decode('ascii', errors='ignore').strip()
        directives = {}
        for value in header('Cache-Control').lower().split(','):
            name, _, argument = value.strip().partition('=')
            directives[name] = argument.strip('"')
        if 'no-store' in directives or 'no-cache' in directives: return 0
        try:
            age = max(0, int(header('Age') or '0'))
            if header('Date'):
                age = max(age, now - parsedate_to_datetime(header('Date')).timestamp())
            if 'max-age' in directives: return now + max(0, int(directives['max-age']) - age)
            if header('Expires'): return parsedate_to_datetime(header('Expires')).timestamp()
        except (ValueError, TypeError, OverflowError): return 0
        # OSM permits this fallback when freshness information is unavailable.
        return now + 7 * 86400 if self.provider == 'osm' else 0

    def _cache_tile(self, key, pixmap, reply):
        expiry = self._cache_expiry(reply)
        size = self._pixel_bytes(pixmap)
        if expiry <= time.time() or size > self.tile_cache_limit: return
        cache_key = (self.provider, *key)
        previous = self.tile_cache.pop(cache_key, None)
        if previous: self.tile_cache_bytes -= previous[2]
        self.tile_cache[cache_key] = (pixmap, expiry, size)
        self.tile_cache_bytes += size
        while self.tile_cache_bytes > self.tile_cache_limit:
            _, entry = self.tile_cache.popitem(last=False)
            self.tile_cache_bytes -= entry[2]

    def _cached_tile(self, key):
        cache_key = (self.provider, *key)
        entry = self.tile_cache.pop(cache_key, None)
        if entry is None: return None
        if entry[1] <= time.time():
            self.tile_cache_bytes -= entry[2]
            return None
        self.tile_cache[cache_key] = entry
        self.tile_stats['cache_hits'] += 1
        return entry[0]

    def _add_tile(self, key, pixmap):
        if key in self.tiles: return
        size = self._pixel_bytes(pixmap)
        displayed = sum(self._pixel_bytes(item.pixmap()) for item in self.tiles.values())
        for old_key in list(self.tiles):
            if displayed + size <= self.tile_display_limit: break
            if old_key not in self.wanted:
                displayed -= self._pixel_bytes(self.tiles[old_key].pixmap())
                self._remove_tile(old_key)
        if displayed + size > self.tile_display_limit:
            self.failed.add(key)
            self.map_status.emit('지도 표시 메모리 한도 도달 · 범위를 좁히거나 배경을 다시 선택하세요.')
            return
        z, x, y = key; span = 2*M/2**z
        item = self.scene().addPixmap(pixmap)
        item.setScale(span/pixmap.width()); item.setPos(-M+x*span, -M+y*span)
        item.setZValue(-10)
        item.setTransformationMode(Qt.TransformationMode.SmoothTransformation)
        self.tiles[key] = item
        if self.provider == 'google': self.tile_attributions[key] = self.google_attribution

    def _remove_tile(self, key):
        self.scene().removeItem(self.tiles.pop(key))
        self.tile_attributions.pop(key, None)

    def _trim_tiles(self, rect=None):
        """Keep an overlapping old zoom level until its replacement is complete."""
        rect = rect or self.mapToScene(self.viewport().rect()).boundingRect()
        complete = bool(self.wanted) and self.wanted.issubset(self.tiles)
        for key, item in list(self.tiles.items()):
            if key not in self.wanted and (complete or not item.sceneBoundingRect().intersects(rect)):
                self._remove_tile(key)
            else:
                item.setZValue(-10 if key in self.wanted else -20)
        size = sum(self._pixel_bytes(item.pixmap()) for item in self.tiles.values())
        # Bound repeated zoom failures: retain at most 100 fallback tiles and
        # remove the oldest fallback first. Never hide a newly loaded tile.
        fallback = [key for key in self.tiles if key not in self.wanted]
        while fallback and (len(fallback) > 100 or size > self.tile_display_limit):
            key = fallback.pop(0)
            size -= self._pixel_bytes(self.tiles[key].pixmap())
            self._remove_tile(key)
        if self.provider == 'google': self.attribution_changed.emit(self.attribution())

    def _request(self, url, google=False):
        request = QNetworkRequest(QUrl(url))
        request.setRawHeader(b'User-Agent', b'SatelliteStudio/6.0 (interactive geographic result viewer)')
        request.setTransferTimeout(15000)
        if google:
            request.setAttribute(QNetworkRequest.Attribute.CacheLoadControlAttribute, QNetworkRequest.CacheLoadControl.AlwaysNetwork)
            request.setAttribute(QNetworkRequest.Attribute.CacheSaveControlAttribute, False)
        return request

    def _create_session(self):
        if self.session_pending: return
        self.session_pending = True
        generation = self.generation
        request = self._request('https://tile.googleapis.com/v1/createSession?' + urlencode({'key': google_api_key()}), True)
        request.setHeader(QNetworkRequest.KnownHeaders.ContentTypeHeader, 'application/json')
        body = QByteArray(json.dumps(dict(mapType='satellite', language='ko-KR', region='KR')).encode())
        reply = self.imagery_network.post(request, body)
        def done():
            if generation != self.generation: reply.deleteLater(); return
            self.session_pending = False
            try:
                data = json.loads(bytes(reply.readAll()))
                if reply.error() != QNetworkReply.NetworkError.NoError or not data.get('session'): raise ValueError()
                self.session = data['session']; self.session_expiry = float(data['expiry'])
                self.schedule()
            except (ValueError, KeyError, TypeError):
                self.google_failed = True
                self.map_status.emit('Google 지도 연결 실패 · Map Tiles API 활성화, 키 제한 및 결제 계정을 확인하세요.')
            reply.deleteLater()
        reply.finished.connect(done)

    def _viewport(self, signature):
        if self.viewport_pending: return
        self.viewport_pending = True
        generation = self.generation
        z, north, south, east, west = signature
        query = dict(session=self.session, key=google_api_key(), zoom=z, north=north, south=south, east=east, west=west)
        reply = self.imagery_network.get(self._request('https://tile.googleapis.com/tile/v1/viewport?' + urlencode(query), True))
        def done():
            if generation != self.generation: reply.deleteLater(); return
            self.viewport_pending = False
            try:
                data = json.loads(bytes(reply.readAll()))
                if reply.error() != QNetworkReply.NetworkError.NoError or not data.get('copyright'): raise ValueError()
                self.google_attribution = data['copyright']
                self.viewport_signature = signature
                rectangles = data.get('maxZoomRects', [])
                limits = []
                for lon, lat in ((west, south), (west, north), (east, south), (east, north), ((west+east)/2, (south+north)/2)):
                    levels = [int(r['maxZoom']) for r in rectangles
                              if r.get('south', 90) <= lat <= r.get('north', -90)
                              and r.get('west', 180) <= lon <= r.get('east', -180)]
                    if levels: limits.append(max(levels))
                self.google_max_zoom = max(0, min(limits)) if limits else 19
                self.attribution_changed.emit(self.attribution())
                self.schedule()
            except (ValueError, TypeError):
                self.google_failed = True
                self.map_status.emit('Google 지도 출처 정보를 가져오지 못했습니다. 지도 공급자를 다시 선택하여 재시도하세요.')
            reply.deleteLater()
        reply.finished.connect(done)

    def pump(self):
        while self.queue and len(self.pending) < 4 and self.basemap and self.isVisible():
            key = self.queue.pop(0); z, x, y = key
            if key not in self.wanted or key in self.tiles or key in self.pending: continue
            if self.provider == 'google':
                url = f'https://tile.googleapis.com/v1/2dtiles/{z}/{x}/{y}?' + urlencode(dict(session=self.session, key=google_api_key()))
            elif self.provider == 'gsi':
                url = f'https://cyberjapandata.gsi.go.jp/xyz/seamlessphoto/{z}/{x}/{y}.jpg'
            elif self.provider == 'vworld':
                url = vworld_tile_url(vworld_api_key(), z, x, y)
            else:
                url = f'https://tile.openstreetmap.org/{z}/{x}/{y}.png'
            network = self.network if self.provider == 'osm' else self.imagery_network
            reply = network.get(self._request(url, self.provider == 'google'))
            self.tile_stats['requests'] += 1
            self.pending[key] = reply
            generation = self.generation
            reply.finished.connect(lambda k=key, r=reply, g=generation: self._received(k, r, g))
        if self.wanted and self.wanted.issubset(self.tiles):
            self._trim_tiles()
            self.map_status.emit(dict(PROVIDERS)[self.provider] + ' · 주황선: 실제 결과 데이터 범위')

    def _received(self, key, reply, generation):
        if generation != self.generation or self.pending.get(key) is not reply:
            reply.deleteLater(); return
        self.pending.pop(key, None)
        pixmap = QPixmap()
        ok = reply.error() == QNetworkReply.NetworkError.NoError and pixmap.loadFromData(reply.readAll())
        if ok:
            self.tile_stats['received'] += 1
            self._cache_tile(key, pixmap, reply)
            if key in self.wanted and self.geo and self.basemap:
                self._add_tile(key, pixmap)
                self._trim_tiles()
        elif not ok:
            self.tile_stats['failed'] += 1
            self.failed.add(key)
            if key in self.wanted:
                self.map_status.emit('배경사진 범위 없음 또는 연결 실패 · GSI는 일본 지역 제공' if self.provider == 'gsi'
                                     else '브이월드 연결 실패 · API 키 유효기간·등록 조건·영상 제공 범위를 확인하세요. 분석 데이터는 유지됩니다.' if self.provider == 'vworld'
                                     else '배경지도 연결 실패 · 분석 데이터 유지 · 배경을 다시 선택하여 재시도')
        reply.deleteLater(); self.pump()

    def hideEvent(self, event):
        self.timer.stop()
        super().hideEvent(event)
