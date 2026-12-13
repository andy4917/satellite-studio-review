"""One-use API-key handoff to the app's existing credential helpers.

The controller supplies its own approved session secrets directory, never a
directory taken from request arguments. Keys are not written to widgets,
responses, history or diagnostics. VWorld retains current-user DPAPI storage;
Google retains the application's existing in-memory storage policy.
"""
from __future__ import annotations

import os
from pathlib import Path
import stat


PROVIDERS = ('vworld', 'google')
MAX_SECRET_BYTES = 4096


class CredentialError(ValueError):
    """A fixed, credential-free message suitable for a controller response."""


def _is_link(info):
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, 'st_file_attributes', 0) & getattr(stat, 'FILE_ATTRIBUTE_REPARSE_POINT', 0x400))


def _approved_file(secret_file, secrets_dir):
    try:
        root = Path(secrets_dir)
        candidate = Path(secret_file)
        if not root.is_absolute() or '..' in root.parts or '..' in candidate.parts:
            raise ValueError()
        if not candidate.is_absolute():
            candidate = root / candidate
        if candidate.parent != root or ':' in candidate.name or candidate.name.endswith((' ', '.')):
            raise ValueError()
        # Resolve no links: the caller's approved directory and all of its
        # ancestors must be real directories, not symlinks or Windows junctions.
        for directory in (root, *root.parents):
            info = directory.lstat()
            if _is_link(info) or not stat.S_ISDIR(info.st_mode):
                raise ValueError()
        info = candidate.lstat()
        if (_is_link(info) or not stat.S_ISREG(info.st_mode)
                or info.st_nlink != 1 or not 0 < info.st_size <= MAX_SECRET_BYTES):
            raise ValueError()
        return candidate, info
    except (OSError, ValueError, TypeError):
        raise CredentialError('Use a regular, single-use key file in this session secrets directory (1–4096 bytes).') from None


def _open_consuming(path):
    """Open without following links; Windows deletes this exact file on close."""
    if os.name != 'nt':
        return os.open(path, os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0)), False
    import ctypes
    from ctypes import wintypes
    import msvcrt

    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.CreateFileW.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                                  ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE)
    kernel.CreateFileW.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    kernel.CloseHandle.restype = wintypes.BOOL
    # No sharing prevents a concurrent replace/write. OPEN_REPARSE_POINT avoids
    # traversing a final link; DELETE_ON_CLOSE consumes the opened object even
    # when parsing or storage fails, without a path-based deletion race.
    handle = kernel.CreateFileW(str(path), 0x80000000 | 0x00010000, 0, None, 3,
                                0x00200000 | 0x04000000 | 0x08000000, None)
    if handle == ctypes.c_void_p(-1).value:
        raise OSError('Cannot open the one-use key file.')
    try:
        descriptor = msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY)
    except Exception:
        kernel.CloseHandle(handle)
        raise
    return descriptor, True


def _consume(secret_file, secrets_dir):
    path, expected = _approved_file(secret_file, secrets_dir)
    descriptor = None
    try:
        descriptor, deleted_on_close = _open_consuming(path)
        with os.fdopen(descriptor, 'rb') as stream:
            descriptor = None
            actual = os.fstat(stream.fileno())
            if (_is_link(actual) or not stat.S_ISREG(actual.st_mode) or actual.st_nlink != 1
                    or (actual.st_dev, actual.st_ino) != (expected.st_dev, expected.st_ino)
                    or not 0 < actual.st_size <= MAX_SECRET_BYTES):
                raise ValueError()
            if not deleted_on_close:
                current = path.lstat()
                if _is_link(current) or (current.st_dev, current.st_ino) != (actual.st_dev, actual.st_ino):
                    raise ValueError()
                path.unlink()
            raw = stream.read(MAX_SECRET_BYTES + 1)
        # The plaintext handoff is gone before a key reaches a storage helper.
        if not 0 < len(raw) <= MAX_SECRET_BYTES:
            raise ValueError()
        key = raw.decode('utf-8').strip()
        if not key or any(char.isspace() or ord(char) < 32 or ord(char) == 127 for char in key):
            raise ValueError()
        return key
    except (OSError, ValueError, UnicodeError):
        raise CredentialError('The one-use key file could not be consumed or did not contain a valid key.') from None
    finally:
        if descriptor is not None:
            os.close(descriptor)


def status(window):
    """Report key presence only; this does not verify a provider account."""
    from .map_canvas import google_api_key
    from .map_keys import vworld_api_key
    try:
        return {'vworld': {'configured': bool(vworld_api_key())},
                'google': {'configured': bool(google_api_key())}}
    except Exception:
        raise CredentialError('Credential configuration status is unavailable.') from None


def _refresh_controls(window, provider):
    from .map_controls import ProviderControls
    from .map_canvas import ProviderGeoRasterCanvas
    # Existing widgets receive only public provider/status values. No secret
    # input widget or modal dialog is created and focus is never requested.
    canvases = window.findChildren(ProviderGeoRasterCanvas)
    for canvas in canvases:
        if canvas.provider != provider:
            continue
        if provider == 'google':
            canvas.session = ''
            canvas.session_expiry = 0
        canvas.set_provider(provider)
    for controls in window.findChildren(ProviderControls):
        controls.sync(controls.canvas.provider)
        controls.key_button.setProperty('agentKeyConfigured',
                                        bool(status(window).get(controls.canvas.provider, {}).get('configured', False)))
        if controls.canvas.provider == provider:
            controls.key_button.setToolTip('API key configured. Use the map to check provider access.')


def set_api_key(window, provider, secret_file, *, secrets_dir):
    """Consume a session-approved file and use the app's existing key policy."""
    if provider not in PROVIDERS:
        raise CredentialError('Supported API-key providers are vworld and google.')
    key = _consume(secret_file, secrets_dir)
    try:
        if provider == 'vworld':
            from .map_keys import set_vworld_api_key
            set_vworld_api_key(key, remember=True)
        else:
            from .map_canvas import set_google_api_key
            set_google_api_key(key)
    except Exception:
        raise CredentialError('The key file was consumed, but the provider key could not be saved.') from None
    finally:
        key = None
    try:
        _refresh_controls(window, provider)
    except Exception:
        # The helper has committed the key. Do not report a storage failure or
        # expose a third-party widget exception containing provider information.
        raise CredentialError('The provider key was configured, but the map controls could not refresh.') from None
    return {'provider': provider, 'configured': True}
