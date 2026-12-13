import os
from pathlib import Path

import pytest

from satellite_studio_v4.app import codex_session


@pytest.fixture
def installation(tmp_path, monkeypatch):
    profile = tmp_path / 'Profiles' / '민 수'
    profile.mkdir(parents=True)
    commands = {}
    monkeypatch.setattr(codex_session.shutil, 'which', commands.get)
    monkeypatch.setattr(codex_session, '_msix_codex', lambda: iter(()))
    monkeypatch.setenv('NPM_CONFIG_USERCONFIG', str(profile / '.npmrc'))
    monkeypatch.setenv('APPDATA', str(profile / 'Roaming Data'))
    monkeypatch.setenv('ProgramFiles', str(tmp_path / 'Programs'))
    monkeypatch.setenv('PROCESSOR_ARCHITECTURE', 'AMD64')
    monkeypatch.delenv('NPM_CONFIG_PREFIX', raising=False)
    monkeypatch.delenv('PROCESSOR_ARCHITEW6432', raising=False)
    return profile, commands


def executable(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch()
    return path


def test_native_executable_on_user_path(installation):
    profile, commands = installation
    name = 'codex.exe' if os.name == 'nt' else 'codex'
    target = executable(profile / 'Development Tools' / name)
    commands[name] = str(target)
    assert codex_session.find_codex() == str(target)


@pytest.mark.skipif(os.name != 'nt', reason='Windows registration')
def test_registered_msix_does_not_need_version_or_drive(installation, monkeypatch):
    profile, _ = installation
    target = executable(profile / 'Apps' / 'OpenAI.Codex_TEST' / 'app' / 'resources' / 'codex.exe')
    monkeypatch.setattr(codex_session, '_msix_codex', lambda: iter([profile / 'missing.exe', target]))
    assert codex_session.find_codex() == str(target)


@pytest.mark.parametrize('source,layout,arch', [
    ('launcher', 'legacy', 'x64'), ('roaming', 'nested', 'x64'), ('env', 'hoisted', 'x64'),
    ('npmrc', 'nested', 'arm64'), ('node', 'hoisted', 'arm64')])
def test_npm_native_package_locations(installation, monkeypatch, source, layout, arch):
    profile, commands = installation
    prefix = profile / 'My Custom npm'
    if source == 'launcher':
        commands['codex.cmd'] = str(executable(prefix / 'codex.cmd'))
    elif source == 'node':
        commands['node.exe'] = str(executable(prefix / 'node.exe'))
    elif source == 'roaming':
        prefix = Path(os.environ['APPDATA']) / 'npm'
    elif source == 'env':
        monkeypatch.setenv('NPM_CONFIG_PREFIX', str(prefix))
    else:
        monkeypatch.setenv('QA_PROFILE', str(profile))
        (profile / '.npmrc').write_text('prefix="${QA_PROFILE}/My Custom npm"\n', encoding='utf-8')
    if arch == 'arm64':
        monkeypatch.setenv('PROCESSOR_ARCHITEW6432', 'ARM64')
    scoped = prefix / 'node_modules' / '@openai'
    package = {'legacy': scoped / 'codex', 'hoisted': scoped / ('codex-win32-' + arch),
               'nested': scoped / 'codex' / 'node_modules' / '@openai' / ('codex-win32-' + arch)}[layout]
    triple = ('aarch64' if arch == 'arm64' else 'x86_64') + '-pc-windows-msvc'
    target = executable(package / 'vendor' / triple / 'codex' / 'codex.exe')
    assert next(codex_session._npm_codex()) == target
    if os.name == 'nt':
        assert codex_session.find_codex() == str(target)


def test_without_any_installation_discovery_is_empty(installation):
    assert codex_session.find_codex() == ''
