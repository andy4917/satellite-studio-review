import os
import sys
from pathlib import Path
import pytest
from satellite_studio_v4.app.startup_cache import configure_matplotlib_cache


@pytest.fixture
def installed(tmp_path, monkeypatch):
    runtime = tmp_path / 'installed' / '_internal'
    fonts = runtime / 'matplotlib' / 'mpl-data' / 'fonts' / 'ttf'
    fonts.mkdir(parents=True)
    font = fonts / 'Example.ttf'
    font.write_bytes(b'font-fixture')
    monkeypatch.setattr(sys, 'frozen', True, raising=False)
    monkeypatch.setattr(sys, '_MEIPASS', str(runtime), raising=False)
    monkeypatch.setattr(sys, 'executable', str(runtime.parent / 'Studio.exe'))
    monkeypatch.setenv('LOCALAPPDATA', str(tmp_path / 'local'))
    monkeypatch.setenv('MPLCONFIGDIR', str(tmp_path / 'pyinstaller-temp'))
    return runtime, font


def test_installed_build_reuses_cache_and_leaves_no_probe(installed):
    cache = configure_matplotlib_cache()
    assert cache.is_dir() and str(cache) == os.environ['MPLCONFIGDIR']
    assert list(cache.iterdir()) == []
    (cache / 'fontlist.json').write_text('existing cached fonts')
    assert configure_matplotlib_cache() == cache
    assert (cache / 'fontlist.json').read_text() == 'existing cached fonts'


def test_updated_runtime_fonts_select_fresh_cache(installed):
    runtime, font = installed
    before = configure_matplotlib_cache()
    font.write_bytes(b'updated-font-fixture')
    after = configure_matplotlib_cache()
    assert after != before


def test_onefile_keeps_temporary_cache(installed, monkeypatch):
    old = os.environ['MPLCONFIGDIR']
    monkeypatch.setattr(sys, '_MEIPASS', str(installed[0].parent / '_MEI123'))
    assert configure_matplotlib_cache() is None
    assert os.environ['MPLCONFIGDIR'] == old


def test_source_keeps_user_configuration(installed, monkeypatch):
    old = os.environ['MPLCONFIGDIR']
    monkeypatch.setattr(sys, 'frozen', False)
    assert configure_matplotlib_cache() is None
    assert os.environ['MPLCONFIGDIR'] == old


def test_unwritable_cache_falls_back(installed, monkeypatch):
    old = os.environ['MPLCONFIGDIR']
    def denied(*args, **kwargs):
        raise PermissionError('Read-only cache')
    monkeypatch.setattr(Path, 'mkdir', denied)
    assert configure_matplotlib_cache() is None
    assert os.environ['MPLCONFIGDIR'] == old


def test_missing_user_location_keeps_temporary_cache(installed, monkeypatch):
    old = os.environ['MPLCONFIGDIR']
    monkeypatch.delenv('LOCALAPPDATA')
    assert configure_matplotlib_cache() is None
    assert os.environ['MPLCONFIGDIR'] == old
