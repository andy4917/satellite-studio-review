"""Exercise passive progress parsing without touching any installed engine."""
from pathlib import Path

from satellite_studio_v4.app.engine_progress import InstallLogTail


def append(path, data):
    with path.open('ab') as stream:
        stream.write(data if isinstance(data, bytes) else data.encode('utf-8'))


def row(name, percent, size='799.8 MB'):
    return f'{name} | {size} | ###### | {percent}% \x1b[A\x1b[A\r'


def drain(tail):
    result = tail.poll(final=True)
    for _ in range(10000):
        if not tail.pending:
            return result
        result.extend(tail.poll(final=True))
    raise AssertionError('Reader did not finish its bounded snapshot')


def test_current_conda_progress_is_coalesced_and_monotonic(tmp_path):
    log = tmp_path / 'install.log'
    log.write_text('', encoding='utf-8')
    tail = InstallLogTail(log)
    append(log, row('proj-data-1.25', 61) * 20 + row('proj-data-1.25', 62))
    assert tail.poll() == ['패키지 진행: proj-data-1.25 · 62% (799.8 MB)']
    append(log, row('proj-data-1.25', 61) + row('proj-data-1.25', 62))
    assert tail.poll() == []
    append(log, row('proj-data-1.25', 100))
    assert tail.poll() == ['패키지 진행: proj-data-1.25 · 100% (799.8 MB)']
    assert tail.poll() == []


def test_no_historical_attempts_and_handles_utf8_byte_splits(tmp_path):
    log = tmp_path / 'install.log'
    log.write_text(row('old-1.0', 100), encoding='utf-8')
    tail = InstallLogTail(log, start_offset=log.stat().st_size, max_bytes=1)
    append(log, row('한국어-data-1.25', 7))
    messages = drain(tail)
    assert messages == ['패키지 진행: 한국어-data-1.25 · 7% (799.8 MB)']
    assert '\ufffd' not in ''.join(messages)


def test_headers_surface_before_newline_and_done_only_once(tmp_path):
    log = tmp_path / 'install.log'
    log.write_bytes(b'Solving environment: \\ ')
    tail = InstallLogTail(log)
    assert tail.poll() == ['호환 패키지 조합 계산: 진행 중 · 이 단계는 퍼센트를 제공하지 않습니다.']
    append(log, '\b\b| \b\b/ ')
    assert tail.poll() == []
    append(log, '\b\bdone\nDownloading and Extracting Packages: ...working...\n')
    assert tail.poll() == ['호환 패키지 조합 계산: 완료', '패키지 다운로드 및 압축 해제: 진행 중']
    assert tail.poll() == []


def test_output_limit_preserves_queued_package_completions(tmp_path):
    log = tmp_path / 'install.log'
    log.write_text(''.join(row(f'package-{n}', 100) for n in range(100)), encoding='utf-8')
    tail = InstallLogTail(log, max_lines=5)
    all_lines = []
    while True:
        lines = tail.poll(final=True)
        assert len(lines) <= 5
        all_lines.extend(lines)
        if not tail.pending:
            break
    assert len(all_lines) == 100
    assert len(set(all_lines)) == 100
    assert all('100%' in line for line in all_lines)


def test_read_budget_capped_at_64k_and_drain_catches_up(tmp_path):
    log = tmp_path / 'install.log'
    log.write_bytes(b'ignored requirement noise\n' * 10000 + row('last-package', 81).encode())
    tail = InstallLogTail(log, max_bytes=1000000)
    before = log.read_bytes()
    assert tail.poll() == []
    assert tail.offset == 65536
    assert tail.pending
    assert drain(tail) == ['패키지 진행: last-package · 81% (799.8 MB)']
    assert log.read_bytes() == before


def test_frozen_final_drain_does_not_read_next_install(tmp_path):
    log = tmp_path / 'install.log'
    log.write_text(row('first-1.0', 100) + row('second-1.0', 100), encoding='utf-8')
    tail = InstallLogTail(log, max_bytes=20)
    lines = tail.poll(final=True)
    append(log, row('later-install-1.0', 100))
    while tail.pending:
        lines.extend(tail.poll(final=True))
    assert len(lines) == 2
    assert all('later-install' not in line for line in lines)


def test_missing_truncated_and_replaced_log_are_safe(tmp_path):
    log = tmp_path / 'install.log'
    tail = InstallLogTail(log)
    assert tail.poll() == []
    assert tail.error
    log.write_text(row('first', 100) + 'padding\n' * 20, encoding='utf-8')
    assert tail.poll() == ['패키지 진행: first · 100% (799.8 MB)']
    assert tail.error is None
    log.write_text(row('first', 10), encoding='utf-8')
    assert tail.poll() == ['패키지 진행: first · 10% (799.8 MB)']
    replacement = tmp_path / 'replacement.log'
    replacement.write_text(row('replacement', 30), encoding='utf-8')
    replacement.replace(log)
    assert tail.poll() == ['패키지 진행: replacement · 30% (799.8 MB)']


def test_final_drain_stops_on_replacement(tmp_path):
    log = tmp_path / 'install.log'
    log.write_text(row('first', 100) * 100, encoding='utf-8')
    tail = InstallLogTail(log, max_bytes=20)
    tail.poll(final=True)
    replacement = tmp_path / 'replacement.log'
    replacement.write_text(row('replacement', 30), encoding='utf-8')
    replacement.replace(log)
    assert tail.poll(final=True) == []
    assert not tail.pending


def test_pip_and_validation_messages_skip_requirement_noise(tmp_path):
    log = tmp_path / 'install.log'
    log.write_text('\n'.join([
        'Requirement already satisfied: numpy in C:/python (1.26.4)',
        'Downloading mintpy-1.6.4-py3-none-any.whl.metadata (5 kB)',
        'Downloading mintpy-1.6.4-py3-none-any.whl (1.8 MB)',
        'Using cached colorama-0.4.6-py2.py3-none-any.whl (25 kB)',
        'Installing collected packages: colorama, mintpy',
        'Successfully installed colorama-0.4.6 mintpy-1.6.4',
        '{"python":"3.11.18", "mintpy":"1.6.4", "gdal":"3120300", "checks":["EPSG transform"]}',
        'No broken requirements found.',
    ]), encoding='utf-8')
    lines = drain(InstallLogTail(log, language='en'))
    assert len(lines) == 6
    assert lines[0] == 'pip download: mintpy-1.6.4-py3-none-any.whl (1.8 MB)'
    assert lines[1] == 'pip cached package: colorama-0.4.6-py2.py3-none-any.whl (25 kB)'
    assert lines[-1] == 'Package dependency validation passed'
    assert not any('metadata' in line or 'Requirement already' in line for line in lines)


def test_malformed_percent_and_long_spinner_are_bounded(tmp_path):
    log = tmp_path / 'install.log'
    log.write_text(row('bad-percent', 101) + 'Solving environment: ' + '\b\b/ ' * 30000, encoding='utf-8')
    tail = InstallLogTail(log)
    lines = drain(tail)
    assert len(lines) == 1
    assert '조합 계산' in lines[0]
    assert len(tail._buffer) <= 8192


def test_final_error_is_visible_without_newline(tmp_path):
    log = tmp_path / 'install.log'
    log.write_text('ERROR: network unavailable', encoding='utf-8')
    tail = InstallLogTail(log)
    assert tail.poll() == []
    assert tail.poll(final=True) == ['설치 로그: ERROR: network unavailable']


def test_final_success_and_failure_include_elapsed_without_fake_percent(tmp_path):
    for status, expected in (
        ('complete', '엔진 설치 및 최종 검증 완료 · 총 25분 29초'),
        ('failed', '엔진 설치 실패 · 총 25분 29초'),
    ):
        log = tmp_path / f'{status}.log'
        log.write_text(f'Installation {status}; total duration 1529.6s', encoding='utf-8')
        tail = InstallLogTail(log, max_bytes=7)
        assert drain(tail) == [expected]
        assert tail.poll(final=True) == []
        assert not tail.pending
        assert '%' not in expected


def test_no_installer_process_or_configuration_api_is_used():
    import ast
    import satellite_studio_v4.app.engine_progress as module

    tree = ast.parse(Path(module.__file__).read_text(encoding='utf-8'))
    imports = {item.name.split('.')[0] for node in ast.walk(tree)
               if isinstance(node, (ast.Import, ast.ImportFrom))
               for item in (node.names if isinstance(node, ast.Import) else [])}
    assert not imports & {'subprocess', 'urllib', 'requests', 'multiprocessing'}
