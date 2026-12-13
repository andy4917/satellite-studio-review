from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from satellite_studio_v4.core.failures import classify_failure, format_failure
from satellite_studio_v4.core import main_window


@pytest.mark.parametrize('message,expected', [
    ("ModuleNotFoundError: No module named 'osgeo'", 'engine'),
    ('ImportError: DLL load failed while importing _gdal', 'engine'),
    ('AssertionError: PROJ database missing', 'engine'),
    ('HTTPError: HTTP Error 503: Service Unavailable', 'network'),
    ('SSLError: certificate verify failed', 'network'),
    ('ConnectionError: connection refused', 'network'),
    ('PermissionError: [WinError 5] Access is denied', 'storage'),
    ('OSError: [Errno 28] No space left on device', 'storage'),
    ('작업 경로가 너무 깁니다. 짧은 폴더를 사용하세요.', 'storage'),
    ('저장 경로가 Windows 경로 길이 제한(260자)에 도달합니다.', 'storage'),
    ('ValueError: no pixel found with valid phase value in all datasets.', 'data'),
    ('RuntimeError: No pixel with average spatial coherence > 0.85 are found for automatic reference point selection!', 'data'),
    ('Exception: Zero interferogram left! Please adjust your setting and try again.', 'data'),
    ('IndexError: list index out of range', 'program'),
    ('ValueError: unexpected value', 'unknown'),
    ('RuntimeError: engine validation failed', 'unknown'),
    ('FileNotFoundError: unnamed file is missing', 'unknown'),
])
def test_failure_categories_require_specific_evidence(message, expected):
    failure = classify_failure(message, stage='데이터 체크')
    assert failure.category == expected
    assert failure.message == message
    assert failure.stage == '데이터 체크'


def test_unknown_cause_does_not_become_data_error_from_stage_name():
    failure = classify_failure('Process exited with code 1', stage='MintPy 데이터 검증')
    assert failure.category == 'unknown'


def test_latest_causal_line_wins_over_previous_warning():
    message = ('ValueError: no pixel found with valid phase value in all datasets.\n'
               'Traceback (most recent call last):\n'
               'ImportError: DLL load failed while importing _gdal')
    failure = classify_failure(message)
    assert failure.category == 'engine'
    assert failure.evidence == message.splitlines()[-1]


def test_formatted_error_retains_full_original_and_is_idempotent():
    original = 'Traceback (most recent call last):\n  File "engine.py", line 4\nIndexError: list index out of range'
    formatted = format_failure(original, stage='MintPy 검증')
    assert original in formatted
    assert '[오류 구분] 프로그램 처리 오류' in formatted
    assert '[발생 단계] MintPy 검증' in formatted
    assert '[다음 확인]' in formatted
    assert format_failure(formatted) == formatted


def test_error_dialog_and_log_preserve_diagnostics(monkeypatch):
    window = SimpleNamespace(append_log=Mock())
    warning = Mock()
    monkeypatch.setattr(main_window.QMessageBox, 'warning', warning)
    main_window.MainWindow.error(window, 'PermissionError: access is denied')
    message = warning.call_args.args[2]
    assert '파일 접근·저장 공간 오류' in message
    assert 'PermissionError: access is denied' in message
    assert message in window.append_log.call_args.args[0]


def test_failed_job_classifies_only_current_job_log():
    old = 'ImportError: DLL load failed\n'
    current = 'ValueError: unexpected value\n'
    window = SimpleNamespace(
        validation_pending=False, log=SimpleNamespace(toPlainText=lambda: old+current),
        _job_log_start=len(old), progress=Mock(), scan_status=Mock(),
        append_log=Mock(), refresh_buttons=Mock(), last_run=None,
    )
    main_window.MainWindow.finished(window, 1, False)
    assert '원인 미확정' in window.progress.setFormat.call_args.args[0]
    assert '엔진·실행 환경 오류' not in window.scan_status.setText.call_args.args[0]


def test_cancellation_is_not_reported_as_a_data_or_engine_failure():
    window = SimpleNamespace(validation_pending=False, progress=Mock(), scan_status=Mock(),
                             append_log=Mock(), refresh_buttons=Mock(), last_run=None)
    main_window.MainWindow.finished(window, 1, True)
    assert 'Stopped' in window.progress.setFormat.call_args.args[0]
    window.scan_status.setText.assert_not_called()
