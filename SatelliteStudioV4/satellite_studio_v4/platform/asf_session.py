"""Recover this application's saved ASF session when Qt omits cookie replay.

Only the dedicated project WebEngine profile is read, in read-only mode. Existing
plaintext cookies are kept in memory and sent to the official HyP3 API for account
verification; encrypted cookies are left to Qt. No credentials are copied or logged.
"""
from pathlib import Path
import sqlite3
import time


def saved_session(storage_path):
    path = Path(storage_path) / 'Cookies'
    if not path.is_file():
        return ''
    chromium_now = int((time.time() + 11644473600) * 1_000_000)
    try:
        with sqlite3.connect(path.as_uri() + '?mode=ro', uri=True, timeout=.2) as db:
            rows = db.execute(
                "SELECT value FROM cookies WHERE name = 'asf-urs' "
                "AND host_key IN ('.asf.alaska.edu', 'asf.alaska.edu', 'hyp3-api.asf.alaska.edu') "
                "AND path = '/' AND has_expires = 1 AND expires_utc > ? "
                "AND length(encrypted_value) = 0 ORDER BY expires_utc DESC", (chromium_now,)).fetchall()
    except (sqlite3.Error, OSError, ValueError):
        return ''
    return next((value for (value,) in rows if isinstance(value, str) and value
                 and value.isascii() and not any(c in value for c in '\r\n;')), '')
