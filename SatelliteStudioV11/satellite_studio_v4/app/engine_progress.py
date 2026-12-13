"""Passive, bounded presentation of the installer's existing append-only log.

This module never starts, stops or changes an installer.  Percentages are copied
from package output, not estimated for the whole installation.  A GUI can poll
once per second and append the returned lines as one batch.
"""
from __future__ import annotations

import codecs
from collections import OrderedDict
import json
from pathlib import Path
import re
import time


_ANSI = re.compile(r'\x1b\[[0-?]*[ -/]*[@-~]')
_PACKAGE = re.compile(
    r'^([^|]+?)\s*\|\s*([^|]+?)\s*\|[^|]*\|\s*(\d{1,3}(?:\.\d+)?)%'
)
_MAX_BUFFER = 8192
_MAX_PENDING = 2048
_MAX_SEEN = 4096


class InstallLogTail:
    """Read at most 64 KiB and return at most ``max_lines`` messages per poll.

    ``start_offset`` should be the log size just before starting an installation,
    so earlier attempts do not appear in the new GUI log.  ``poll(final=True)``
    freezes the current end of the file on its first call.  Subsequent polls drain
    only that snapshot, including a final line without a newline.  Poll until
    ``pending`` is false; no call blocks waiting for new installer output.

    ``last_activity`` is the monotonic time when bytes were last read.  It is not
    proof of process liveness.  Read errors are available as ``error`` and do not
    propagate into the installation callback.
    """

    def __init__(self, path, start_offset=0, max_bytes=65536, max_lines=24,
                 language='ko'):
        self.path = Path(path)
        self.offset = max(0, int(start_offset))
        self.max_bytes = max(1, min(65536, int(max_bytes)))
        self.max_lines = max(1, min(64, int(max_lines)))
        self.language = language
        self.last_activity = None
        self.error = None
        self.pending = False
        self._identity = None
        self._stop_at = None
        self._frozen = False
        self._final_flushed = False
        self._buffer = ''
        self._decoder = codecs.getincrementaldecoder('utf-8')(errors='replace')
        self._messages = OrderedDict()
        self._seen = OrderedDict()
        self._percent = {}
        try:
            stat = self.path.stat()
            self._identity = (stat.st_dev, stat.st_ino)
            self.pending = stat.st_size > self.offset
        except OSError:
            pass  # The first installation may not have created its log yet.

    def _text(self, ko, en):
        return en if self.language == 'en' else ko

    def _reset(self):
        self.offset = 0
        self._buffer = ''
        self._decoder.reset()
        self._messages.clear()
        self._seen.clear()
        self._percent.clear()
        self._final_flushed = False

    def _queue(self, key, message):
        # A single package's many redraws become its latest percentage.  Updating
        # an existing OrderedDict entry preserves its place in the next batch.
        message = message[:600]
        if self._seen.get(key) == message:
            return
        self._seen[key] = message
        self._seen.move_to_end(key)
        if len(self._seen) > _MAX_SEEN:
            self._seen.popitem(last=False)
        self._messages[key] = message
        if len(self._messages) > _MAX_PENDING:
            self._messages.popitem(last=False)

    def _line(self, raw, partial=False):
        line = _ANSI.sub('', raw).replace('\b', '').strip()
        if not line:
            return
        match = _PACKAGE.match(line)
        if match:
            name, size, value = match.groups()
            name, size = name.strip(), size.strip()
            percent = float(value)
            if not 0 <= percent <= 100:
                return
            previous = self._percent.get(name, -1)
            if percent <= previous:
                return
            # Conda can redraw an old percentage after another progress row.
            self._percent[name] = percent
            if len(self._percent) > _MAX_SEEN:
                self._percent.pop(next(iter(self._percent)))
            number = f'{percent:g}'
            label = self._text('패키지 진행', 'Package progress')
            self._queue(('package', name), f'{label}: {name} · {number}% ({size})')
            return

        headings = (
            ('Collecting package metadata', '패키지 목록 확인', 'Package metadata'),
            ('Solving environment:', '호환 패키지 조합 계산', 'Resolving compatible packages'),
            ('Downloading and Extracting Packages:', '패키지 다운로드 및 압축 해제', 'Downloading and extracting packages'),
            ('Preparing transaction:', '패키지 설치 준비', 'Preparing package installation'),
            ('Verifying transaction:', '패키지 파일 확인', 'Verifying package files'),
            ('Executing transaction:', '패키지 설치 적용', 'Applying package installation'),
        )
        for prefix, ko, en in headings:
            if line.startswith(prefix):
                complete = bool(re.search(r'\bdone\s*$', line))
                state = self._text('완료', 'complete') if complete else self._text('진행 중', 'in progress')
                suffix = ''
                if prefix == 'Solving environment:' and not complete:
                    suffix = self._text(' · 이 단계는 퍼센트를 제공하지 않습니다.', ' · This step does not report a percentage.')
                self._queue(('step', prefix), f'{self._text(ko, en)}: {state}{suffix}')
                return

        # A partial byte/chunk must not turn a filename or error into many lines.
        if partial:
            return
        if line.startswith(('Downloading ', 'Using cached ')):
            if '.metadata' not in line and re.search(r'\.(?:whl|tar\.gz|zip)(?:\s|$)', line):
                prefix, _, detail = line.partition(' ')
                if prefix == 'Using':
                    detail = detail.removeprefix('cached ')
                    label = self._text('pip 캐시 사용', 'pip cached package')
                else:
                    label = self._text('pip 다운로드', 'pip download')
                self._queue(('pip', detail.split()[0]), f'{label}: {detail}')
            return
        if line.startswith('Installing collected packages:'):
            self._queue(('pip', 'install'), self._text(
                'MintPy 및 Python 패키지 설치 중 · 개별 설치 퍼센트는 제공되지 않습니다.',
                'Installing MintPy and Python packages · Individual install percentages are not reported.'))
        elif line.startswith('Successfully installed '):
            self._queue(('pip', 'success'), self._text('MintPy 및 Python 패키지 설치 완료', 'MintPy and Python packages installed'))
        elif line == 'No broken requirements found.':
            self._queue(('validation', 'pip'), self._text('패키지 의존성 검증 통과', 'Package dependency validation passed'))
        elif line.startswith('Installation '):
            result = re.fullmatch(r'Installation (complete|failed); total duration (\d+(?:\.\d+)?)s', line)
            if result:
                status, seconds = result.groups()
                minutes, seconds = divmod(int(float(seconds)), 60)
                duration = self._text(f'총 {minutes}분 {seconds:02d}초', f'total {minutes}m {seconds:02d}s')
                title = (self._text('엔진 설치 및 최종 검증 완료', 'Engine installation and final validation complete')
                         if status == 'complete' else self._text('엔진 설치 실패', 'Engine installation failed'))
                self._queue(('installation', 'terminal'), f'{title} · {duration}')
        elif line.startswith('{'):
            try:
                result = json.loads(line)
            except (ValueError, TypeError):
                return
            if isinstance(result, dict) and {'python', 'mintpy', 'gdal', 'checks'} <= result.keys():
                detail = f"Python {result['python']} · MintPy {result['mintpy']} · GDAL {result['gdal']}"
                self._queue(('validation', 'native'), self._text('엔진 구성 검사 통과: ', 'Native engine checks passed: ') + detail)
        elif line.startswith(('ERROR:', 'Error:', 'CondaError:', 'LibMambaUnsatisfiableError:',
                              'CondaHTTPError:', 'Command exception after ')):
            self._queue(('error', line), self._text('설치 로그: ', 'Installer log: ') + line)

    def _feed(self, text):
        self._buffer += text
        parts = re.split(r'[\r\n]', self._buffer)
        self._buffer = parts.pop()
        for line in parts:
            self._line(line)
        # Spinner headers need to be visible before their eventual newline.
        self._line(self._buffer, partial=True)
        if len(self._buffer) > _MAX_BUFFER:
            self._buffer = self._buffer[-_MAX_BUFFER:]

    def _take(self):
        result = []
        for _ in range(min(self.max_lines, len(self._messages))):
            _, message = self._messages.popitem(last=False)
            result.append(message)
        return result

    def poll(self, final=False):
        """Return a bounded batch; first ``final=True`` freezes the read boundary."""
        try:
            stat = self.path.stat()
            identity = (stat.st_dev, stat.st_ino)
            replaced = self._identity is not None and identity != self._identity
            truncated = stat.st_size < self.offset
            if self._frozen and (replaced or truncated):
                # Do not follow a new installation's log during a finishing drain.
                self._stop_at = self.offset
                self._buffer = ''
                self._decoder.reset()
                self._final_flushed = True
            elif replaced or truncated:
                self._reset()
            self._identity = identity
            if final and not self._frozen:
                self._frozen = True
                self._stop_at = stat.st_size
            end = min(stat.st_size, self._stop_at) if self._frozen else stat.st_size
            # Drain queued UI rows before reading another block.  This bounds both
            # parsing cost and outstanding rows even for a very chatty installer.
            if not self._messages and self.offset < end:
                with self.path.open('rb') as stream:
                    stream.seek(self.offset)
                    block = stream.read(min(self.max_bytes, end - self.offset))
                if block:
                    self.offset += len(block)
                    self.last_activity = time.monotonic()
                    self._feed(self._decoder.decode(block))
            if self._frozen and self.offset >= end and not self._final_flushed:
                self._feed(self._decoder.decode(b'', final=True))
                if self._buffer:
                    self._line(self._buffer)
                    self._buffer = ''
                self._final_flushed = True
            self.error = None
            result = self._take()
            self.pending = bool(self._messages) or self.offset < end
            return result
        except OSError as exc:
            self.error = str(exc)
            # A final drain cannot wait forever on a removed or inaccessible log.
            if final:
                self._frozen = True
                self._stop_at = self.offset
                self._final_flushed = True
            result = self._take()
            self.pending = bool(self._messages)
            return result
