"""Credential handoff tests use only synthetic keys and isolated temporary files."""
import json
import os
from pathlib import Path
import traceback
from types import SimpleNamespace

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import pytest

from satellite_studio_v4.app import agent_credentials as credentials
from satellite_studio_v4.app import map_canvas, map_keys


@pytest.fixture
def isolated(tmp_path, monkeypatch):
    directory = tmp_path / 'session' / 'secrets'
    directory.mkdir(parents=True)
    storage = tmp_path / 'private' / 'vworld.dpapi'
    monkeypatch.setattr(map_keys, 'credential_path', lambda: storage)
    monkeypatch.setattr(map_keys, '_vworld_key', '')
    monkeypatch.setattr(map_canvas, '_session_key', '')
    for name in ('SATELLITE_STUDIO_VWORLD_KEY', 'SATELLITE_STUDIO_GOOGLE_MAPS_KEY', 'GOOGLE_MAPS_API_KEY'):
        monkeypatch.delenv(name, raising=False)
    window = SimpleNamespace(findChildren=lambda kind: [])
    return directory, storage, window


def handoff(directory, payload=b'synthetic-test-key\n'):
    path = directory / 'handoff.key'
    path.write_bytes(payload)
    return path


def test_status_exposes_only_presence(isolated, monkeypatch):
    directory, storage, window = isolated
    assert credentials.status(window) == {'vworld': {'configured': False}, 'google': {'configured': False}}
    monkeypatch.setattr(map_keys, '_vworld_key', 'synthetic-vworld-private')
    monkeypatch.setattr(map_canvas, '_session_key', 'synthetic-google-private')
    result = credentials.status(window)
    assert result == {'vworld': {'configured': True}, 'google': {'configured': True}}
    assert 'private' not in json.dumps(result)
    assert not storage.exists()


def test_google_handoff_is_deleted_before_existing_setter(isolated, monkeypatch, capsys):
    directory, storage, window = isolated
    path = handoff(directory)
    original = map_canvas.set_google_api_key
    calls = []

    def setter(key):
        assert not path.exists()
        calls.append(key)
        original(key)

    monkeypatch.setattr(map_canvas, 'set_google_api_key', setter)
    result = credentials.set_api_key(window, 'google', path, secrets_dir=directory)
    assert result == {'provider': 'google', 'configured': True}
    assert calls == ['synthetic-test-key']
    assert map_canvas.google_api_key() == 'synthetic-test-key'
    assert not storage.exists()
    assert list(directory.iterdir()) == []
    assert 'synthetic-test-key' not in json.dumps(result) + capsys.readouterr().out


def test_vworld_uses_existing_encrypted_storage_policy(isolated, monkeypatch):
    directory, storage, window = isolated
    path = handoff(directory)
    calls = []

    def protect(raw, decrypt=False):
        assert not path.exists()
        calls.append((raw, decrypt))
        return b'isolated-encrypted-fixture'

    monkeypatch.setattr(map_keys, '_protect', protect)
    result = credentials.set_api_key(window, 'vworld', path.name, secrets_dir=directory)
    assert result == {'provider': 'vworld', 'configured': True}
    assert calls == [(b'synthetic-test-key', False)]
    assert storage.read_bytes() == b'isolated-encrypted-fixture'
    assert map_keys._vworld_key == 'synthetic-test-key'
    assert not path.exists()


@pytest.mark.parametrize('payload', [b' ', b'contains space', b'line\nbreak', b'null\x00byte', b'bad\xffutf8', b'control\x7f'])
def test_invalid_file_contents_are_consumed_without_mutating_key(isolated, payload):
    directory, storage, window = isolated
    path = handoff(directory, payload)
    with pytest.raises(credentials.CredentialError) as error:
        credentials.set_api_key(window, 'google', path, secrets_dir=directory)
    assert not path.exists()
    assert not map_canvas._session_key
    assert not storage.exists()
    assert 'contains space' not in str(error.value)


def test_outside_and_nested_paths_are_rejected_without_reading_or_deleting(isolated, tmp_path):
    directory, storage, window = isolated
    outside = tmp_path / 'unrelated.key'
    outside.write_bytes(b'unrelated-test-file')
    nested = directory / 'nested'
    nested.mkdir()
    nested_file = handoff(nested)
    for path in (outside, nested_file, directory / '..' / 'outside.key'):
        with pytest.raises(credentials.CredentialError):
            credentials.set_api_key(window, 'google', path, secrets_dir=directory)
    assert outside.read_bytes() == b'unrelated-test-file'
    assert nested_file.exists()
    assert not map_canvas._session_key


@pytest.mark.parametrize('payload', [b'', b'x' * 4097])
def test_empty_or_oversized_file_is_not_read(isolated, payload, monkeypatch):
    directory, storage, window = isolated
    path = handoff(directory, payload)
    monkeypatch.setattr(credentials, '_open_consuming', lambda path: pytest.fail('Rejected file was opened'))
    with pytest.raises(credentials.CredentialError):
        credentials.set_api_key(window, 'google', path, secrets_dir=directory)
    assert path.exists()
    assert not map_canvas._session_key


def test_hardlink_cannot_import_unapproved_file(isolated, tmp_path):
    directory, storage, window = isolated
    outside = tmp_path / 'outside.key'
    outside.write_bytes(b'outside-synthetic-key')
    inside = directory / 'linked.key'
    os.link(outside, inside)
    with pytest.raises(credentials.CredentialError):
        credentials.set_api_key(window, 'google', inside, secrets_dir=directory)
    assert outside.read_bytes() == b'outside-synthetic-key'
    assert inside.exists()


def test_symlink_cannot_import_unapproved_file(isolated, tmp_path):
    directory, storage, window = isolated
    outside = tmp_path / 'outside.key'
    outside.write_bytes(b'outside-synthetic-key')
    inside = directory / 'linked.key'
    try:
        inside.symlink_to(outside)
    except OSError:
        pytest.skip('Symlink creation is not available for this Windows account')
    with pytest.raises(credentials.CredentialError):
        credentials.set_api_key(window, 'google', inside, secrets_dir=directory)
    assert outside.read_bytes() == b'outside-synthetic-key'
    assert inside.is_symlink()


def test_windows_reparse_attribute_is_treated_as_link():
    assert credentials._is_link(SimpleNamespace(st_mode=0o100600, st_file_attributes=0x400))


@pytest.mark.parametrize('linked_part', ['file', 'directory'])
def test_reparse_file_or_parent_is_rejected_before_opening(isolated, monkeypatch, linked_part):
    directory, storage, window = isolated
    path = handoff(directory)
    original = Path.lstat
    target = path if linked_part == 'file' else directory

    def lstat(candidate, *args, **kwargs):
        if candidate == target:
            return SimpleNamespace(st_mode=0o100600 if linked_part == 'file' else 0o40700,
                                   st_file_attributes=0x400, st_nlink=1, st_size=18)
        return original(candidate, *args, **kwargs)

    monkeypatch.setattr(Path, 'lstat', lstat)
    monkeypatch.setattr(credentials, '_open_consuming', lambda path: pytest.fail('A reparse point was opened'))
    with pytest.raises(credentials.CredentialError):
        credentials.set_api_key(window, 'google', path, secrets_dir=directory)
    assert not map_canvas._session_key


def test_unknown_provider_does_not_consume_file(isolated):
    directory, storage, window = isolated
    path = handoff(directory)
    with pytest.raises(credentials.CredentialError):
        credentials.set_api_key(window, 'not-a-supported-provider', path, secrets_dir=directory)
    assert path.exists()


def test_storage_failure_consumes_handoff_and_preserves_previous_key(isolated, monkeypatch, capsys):
    directory, storage, window = isolated
    storage.parent.mkdir()
    storage.write_bytes(b'old-encrypted-credential')
    monkeypatch.setattr(map_keys, '_vworld_key', 'old-synthetic-key')
    path = handoff(directory)

    def protect(raw, decrypt=False):
        raise RuntimeError(raw.decode())

    monkeypatch.setattr(map_keys, '_protect', protect)
    with pytest.raises(credentials.CredentialError) as error:
        credentials.set_api_key(window, 'vworld', path, secrets_dir=directory)
    assert not path.exists()
    assert storage.read_bytes() == b'old-encrypted-credential'
    assert map_keys._vworld_key == 'old-synthetic-key'
    public_error = ''.join(traceback.format_exception(error.value))
    assert 'synthetic-test-key' not in public_error + capsys.readouterr().out


def test_status_failure_does_not_echo_helper_exception(isolated, monkeypatch):
    directory, storage, window = isolated

    def unavailable():
        raise OSError('synthetic-hidden-credential')

    monkeypatch.setattr(map_keys, 'vworld_api_key', unavailable)
    with pytest.raises(credentials.CredentialError) as error:
        credentials.status(window)
    assert 'synthetic-hidden-credential' not in ''.join(traceback.format_exception(error.value))


def test_visible_controls_refresh_without_secret_text_or_focus_change(isolated, monkeypatch):
    from PySide6.QtWidgets import QApplication, QLineEdit, QVBoxLayout, QWidget
    from satellite_studio_v4.app.map_controls import ProviderControls

    directory, storage, _ = isolated
    app = QApplication.instance() or QApplication([])
    window = QWidget()
    layout = QVBoxLayout(window)
    focused = QLineEdit('ordinary project label')
    layout.addWidget(focused)
    canvas = map_canvas.ProviderGeoRasterCanvas(window)
    canvas.provider = 'google'
    canvas.session = 'old-test-session'
    canvas.session_expiry = 999
    controls = ProviderControls(canvas, window)
    layout.addWidget(controls)
    calls = []
    monkeypatch.setattr(canvas, 'set_provider', lambda provider: calls.append(provider) or True)
    window.show()
    focused.setFocus()
    app.processEvents()
    before = app.focusWidget()
    try:
        result = credentials.set_api_key(window, 'google', handoff(directory), secrets_dir=directory)
        assert result['configured'] is True
        assert calls == ['google']
        assert canvas.session == '' and canvas.session_expiry == 0
        assert app.focusWidget() is before
        assert controls.key_button.property('agentKeyConfigured') is True
        assert focused.text() == 'ordinary project label'
        visible_text = ' '.join(w.text() + w.toolTip() for w in window.findChildren(QLineEdit))
        assert 'synthetic-test-key' not in visible_text + controls.key_button.toolTip()
    finally:
        window.close()
        window.deleteLater()
