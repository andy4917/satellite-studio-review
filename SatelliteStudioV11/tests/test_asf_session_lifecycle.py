"""ASF session transitions with isolated Qt widgets and synthetic credentials."""
from contextlib import closing
import sqlite3
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from PySide6.QtCore import QDateTime
from PySide6.QtNetwork import QNetworkCookie
from PySide6.QtWidgets import QApplication

from satellite_studio_v4.platform import data_research
from satellite_studio_v4.platform.asf_session import saved_session


@pytest.fixture
def research(monkeypatch):
    app = QApplication.instance() or QApplication([])
    panel = data_research.DataResearch()
    # No project or browser profile is bound. No requests are sent.
    monkeypatch.setattr(panel.hyp3, 'refresh', Mock())
    monkeypatch.setattr(panel.hyp3, 'try_pending', Mock())
    yield panel
    panel.shutdown()
    panel.close()
    panel.deleteLater()
    app.processEvents()


def cookie(value=b'fixture-a', *, domain='.asf.alaska.edu', path='/'):
    result = QNetworkCookie(b'asf-urs', value)
    result.setDomain(domain)
    result.setPath(path)
    return result


def test_account_verification_and_logout_are_separate_from_vertex_connection(research):
    research.load_finished(False)
    browser_status = research.connection.text()
    research.cookie_added(cookie())
    research.asf_account_verified('fixture-a', 'sample-user')
    assert 'sample-user' in research.account.text()
    assert research.connection.text() == browser_status
    research.hyp3.account_id = 'sample-user'
    research.cookie_removed(cookie())
    assert not research.hyp3.account_id and not research._asf_session_cookie
    assert 'sample-user' not in research.account.text()
    assert research.account.text() == research.hyp3.status.text()
    assert research.connection.text() == browser_status


def test_rejected_session_is_not_restored_by_qt_replay_and_new_login_works(research):
    research.cookie_added(cookie())
    research.asf_session_rejected('fixture-a')
    rejected_at = research.hyp3.generation
    research.cookie_added(cookie())
    research.restore_asf_session()
    assert not research._asf_session_cookie and research.hyp3.generation == rejected_at
    research.cookie_added(cookie(b'fixture-b'))
    research.asf_account_verified('fixture-b', 'second-user')
    research.cookie_removed(cookie())
    research.asf_session_rejected('fixture-a')
    research.asf_account_verified('fixture-a', 'stale-account')
    assert research._asf_session_cookie == 'fixture-b'
    assert 'second-user' in research.account.text()
    assert not research.session_recovery_blocked


def test_restore_result_cannot_resurrect_cookie_removed_during_restore(research, monkeypatch):
    success = []
    research.profile = SimpleNamespace(cookieStore=lambda: Mock(), persistentStoragePath=lambda: 'fixture')
    monkeypatch.setattr(data_research, 'background', lambda work, done, failed: success.append(done))
    research.restore_asf_session()
    assert research.session_restoring
    research.cookie_removed(cookie())
    success[0]('fixture-a')
    assert not research._asf_session_cookie and research.session_recovery_blocked


def test_browser_ignores_expired_malformed_or_out_of_scope_cookies(research):
    expired = cookie()
    expired.setExpirationDate(QDateTime.currentDateTimeUtc().addSecs(-10))
    for invalid in (expired, cookie(b'bad\xff'), cookie(b'bad;value'), cookie(path='/other'),
                    cookie(domain='unrelated.asf.alaska.edu')):
        research.cookie_added(invalid)
    assert not research._asf_session_cookie
    research.cookie_added(cookie(domain='hyp3-api.asf.alaska.edu'))
    assert research._asf_session_cookie


def test_saved_session_reads_only_eligible_cookie_from_requested_profile(tmp_path):
    primary = tmp_path / 'first'
    primary.mkdir()
    with closing(sqlite3.connect(primary / 'Cookies')) as db:
        db.execute('create table cookies (name,host_key,path,value,has_expires,expires_utc,encrypted_value)')
        for value, expiry, encrypted in [('expired', 0, b''), ('encrypted-copy', 10**17, b'opaque'),
                                         ('bad;data', 10**17, b''), ('fixture-a', 10**17, b'')]:
            db.execute('insert into cookies values(?,?,?,?,?,?,?)',
                       ('asf-urs', '.asf.alaska.edu', '/', value, 1, expiry, encrypted))
        db.commit()
    assert saved_session(primary) == 'fixture-a'
    assert saved_session(tmp_path / 'second') == ''
