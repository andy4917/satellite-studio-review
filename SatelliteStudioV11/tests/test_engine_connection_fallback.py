from pathlib import Path
from types import MethodType, SimpleNamespace
from unittest.mock import Mock

from satellite_studio_v4.core import main_window


def workspace():
    value = {'path': ''}
    field = SimpleNamespace(text=lambda: value['path'], setText=lambda text: value.update(path=text))
    result = SimpleNamespace(python_path=field, catalog_loading=False, preparing=False,
        job=SimpleNamespace(active=False), engine_status=Mock(), settings=Mock(), tools=Mock(),
        append_log=Mock(), refresh_buttons=Mock(), error=Mock(), python=None)
    result.connect_engine = MethodType(main_window.MainWindow.connect_engine, result)
    return result


def synchronous_background(call, done, failed):
    try:
        data = call()
    except Exception as exc:
        failed(str(exc))
    else:
        done(data)


def test_automatic_connection_skips_broken_old_engine(tmp_path, monkeypatch):
    broken, healthy = tmp_path / 'old.exe', tmp_path / 'new.exe'
    broken.touch()
    healthy.touch()
    w = workspace()
    w.python_path.setText(str(broken))
    monkeypatch.setattr(main_window, 'candidates', lambda: [broken, healthy])
    monkeypatch.setattr(main_window, 'background', synchronous_background)
    def catalog(path):
        if path == broken:
            raise RuntimeError('GDAL import failed')
        return {'version': '1.6.4', 'tools': []}
    monkeypatch.setattr(main_window, 'catalog', catalog)
    main_window.MainWindow.auto_connect(w)
    assert w.python == healthy
    assert not w.catalog_loading
    w.error.assert_not_called()


def test_failed_autodetection_leaves_install_available(tmp_path, monkeypatch):
    path = tmp_path / 'old.exe'
    path.touch()
    w = workspace()
    monkeypatch.setattr(main_window, 'candidates', lambda: [path])
    monkeypatch.setattr(main_window, 'background', synchronous_background)
    monkeypatch.setattr(main_window, 'catalog', Mock(side_effect=RuntimeError('broken')))
    main_window.MainWindow.auto_connect(w)
    assert w.python is None and not w.catalog_loading
    assert 'Install MintPy' in w.engine_status.setText.call_args.args[0]
    w.refresh_buttons.assert_called()
    w.error.assert_not_called()


def test_manual_connection_reports_selected_engine_error(tmp_path, monkeypatch):
    path = tmp_path / 'selected.exe'
    path.touch()
    w = workspace()
    w.python_path.setText(str(path))
    monkeypatch.setattr(main_window, 'background', synchronous_background)
    monkeypatch.setattr(main_window, 'catalog', Mock(side_effect=RuntimeError('selected engine failed')))
    w.connect_engine()
    w.error.assert_called_once_with('selected engine failed')
