"""Reuse Matplotlib's font cache only for an installed, fixed-runtime build."""
import hashlib
import os
from pathlib import Path
import sys
import tempfile


def configure_matplotlib_cache():
    """Undo the one-file cache isolation hook for the installed onedir layout.

    A portable one-file executable gets a different extraction directory on
    every launch, so its font paths must keep the default temporary cache.
    Source execution also keeps the user's normal Matplotlib configuration.
    """
    if not getattr(sys, 'frozen', False) or not os.environ.get('LOCALAPPDATA'):
        return None
    try:
        runtime = Path(sys._MEIPASS).resolve()
        expected = (Path(sys.executable).resolve().parent / '_internal').resolve()
        if runtime != expected:
            return None
        fonts = runtime / 'matplotlib' / 'mpl-data' / 'fonts' / 'ttf'
        files = sorted(fonts.glob('*.ttf'))
        if not files:
            return None
        # Invalidate once after a runtime update, without scanning system fonts
        # before each launch. Matplotlib versions also version their cache file.
        fingerprint = [str(runtime)]
        for path in files:
            stat = path.stat()
            fingerprint.append(f'{path.name}:{stat.st_size}:{stat.st_mtime_ns}')
        token = hashlib.sha256('\n'.join(fingerprint).encode('utf-8')).hexdigest()[:16]
        cache = Path(os.environ['LOCALAPPDATA']) / 'SatelliteStudioV11' / 'cache' / ('matplotlib-' + token)
        cache.mkdir(parents=True, exist_ok=True)
        # A read-only cache must not make startup fail; retain the runtime hook's
        # writable temporary directory if the persistent location is unavailable.
        with tempfile.TemporaryFile(dir=cache):
            pass
        os.environ['MPLCONFIGDIR'] = str(cache)
        return cache
    except (OSError, AttributeError, ValueError):
        return None
