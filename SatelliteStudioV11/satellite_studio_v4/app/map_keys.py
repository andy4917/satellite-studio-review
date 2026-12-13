"""VWorld credentials: memory/environment, or Windows current-user DPAPI only.

Never serialize these values in a project, source bundle or diagnostic log.
"""
from __future__ import annotations

import ctypes
from ctypes import wintypes
import os
from pathlib import Path

_vworld_key = None


def credential_path():
    return Path(os.environ.get('LOCALAPPDATA', str(Path.home()))) / 'SatelliteStudioV11' / 'credentials' / 'vworld.dpapi'


def _protect(data, decrypt=False):
    if os.name != 'nt':
        raise OSError('Windows 사용자 암호화 저장을 사용할 수 없습니다.')

    class Blob(ctypes.Structure):
        _fields_ = [('size', wintypes.DWORD), ('data', ctypes.POINTER(ctypes.c_ubyte))]

    buffer = ctypes.create_string_buffer(data)
    source = Blob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_ubyte)))
    target = Blob()
    crypt = ctypes.WinDLL('crypt32', use_last_error=True)
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    kernel.LocalFree.restype = ctypes.c_void_p
    if decrypt:
        operation = crypt.CryptUnprotectData
        operation.argtypes = [ctypes.POINTER(Blob), ctypes.c_void_p, ctypes.c_void_p,
                              ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(Blob)]
        ok = operation(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(target))
    else:
        operation = crypt.CryptProtectData
        operation.argtypes = [ctypes.POINTER(Blob), wintypes.LPCWSTR, ctypes.c_void_p,
                              ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(Blob)]
        ok = operation(ctypes.byref(source), 'Satellite Studio V11 VWorld', None, None, None, 1, ctypes.byref(target))
    if not ok:
        raise OSError('Windows 사용자 암호화 저장을 처리하지 못했습니다.')
    try:
        return ctypes.string_at(target.data, target.size)
    finally:
        kernel.LocalFree(target.data)


def vworld_api_key():
    global _vworld_key
    if _vworld_key is not None:
        return _vworld_key
    environmental = os.environ.get('SATELLITE_STUDIO_VWORLD_KEY', '').strip()
    if environmental:
        return environmental
    try:
        _vworld_key = _protect(credential_path().read_bytes(), decrypt=True).decode('utf-8')
    except (OSError, UnicodeError):
        _vworld_key = ''
    return _vworld_key


def set_vworld_api_key(key, remember=True):
    global _vworld_key
    key = str(key).strip()
    if not key or any(char.isspace() for char in key):
        raise ValueError('공백 없이 브이월드 API 키를 입력하세요.')
    if remember:
        encrypted = _protect(key.encode('utf-8'))
        path = credential_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix('.tmp')
        temporary.write_bytes(encrypted)
        temporary.replace(path)
    _vworld_key = key


def forget_vworld_api_key():
    global _vworld_key
    credential_path().unlink(missing_ok=True)
    _vworld_key = ''
