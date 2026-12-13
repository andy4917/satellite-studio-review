"""Verified Windows engine recipe; installation never solves a new package set."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import platform
import struct
import sys


LOCK_HASHES = {
    'conda-win-64.lock': '6d4ae9f1f5092cfbc5c69d59cf9433fb918e46e26f3d09b335bb040523934f4a',
    'pip-win-64.lock': '8a7467aba44198bf4e170825043ea633b6d4a45c96de09183980263a73f1b063',
}


def verified_locks(resource_root):
    """Fail before installing if this platform or the bundled recipe is wrong."""
    machine = platform.machine().lower()
    native_arch = os.environ.get('PROCESSOR_ARCHITEW6432', '').lower()
    if (sys.platform != 'win32' or struct.calcsize('P') != 8
            or machine not in ('amd64', 'x86_64') or native_arch == 'arm64'):
        raise RuntimeError('V11 엔진 자동 설치는 Windows 64비트(x64)용입니다. '
                           '이 PC의 운영체제 또는 CPU 환경은 지원 대상과 다릅니다.')
    if sys.getwindowsversion().major < 10:
        raise RuntimeError('V11 엔진 설치에는 Windows 10 이상이 필요합니다.')
    folder = Path(resource_root) / 'assets' / 'engine'
    paths = []
    for filename, expected in LOCK_HASHES.items():
        path = folder / filename
        try:
            actual = hashlib.sha256(path.read_bytes()).hexdigest()
        except OSError as exc:
            raise RuntimeError('엔진 고정 설치 목록을 읽을 수 없습니다. V11 Setup으로 프로그램을 다시 설치하세요. '
                               + filename) from exc
        if actual != expected:
            raise RuntimeError('엔진 고정 설치 목록의 무결성 검사에 실패했습니다. '
                               'V11 Setup으로 프로그램을 다시 설치하세요. ' + filename)
        paths.append(path)
    return tuple(paths)
