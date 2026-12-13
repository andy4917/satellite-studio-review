"""Earthdata HTTP Basic redirect authentication. Passwords exist in memory only."""
from pathlib import Path
from urllib.parse import urlparse
from enum import IntEnum
from threading import Event
import uuid
import requests
from requests.auth import HTTPBasicAuth
from PySide6.QtCore import QThread,Signal


class UnsafeDownloadURL(ValueError):
    """The next request would leave the supported HTTPS transport boundary."""

class InvalidProduct(ValueError):
    """The local file is incomplete or is a different product."""


def check_product(path, expected_size=None, expected_kind=None):
    import h5py
    from .products import product_type

    if expected_size is not None and path.stat().st_size != expected_size:
        raise InvalidProduct('파일 크기가 ASF 카탈로그와 다릅니다.')
    try:
        with h5py.File(path, 'r') as h:
            kind = product_type(h)
    except (OSError, ValueError, KeyError) as exc:
        if isinstance(exc, OSError) and exc.errno is not None:
            raise
        raise InvalidProduct('NISAR HDF5 제품 구조를 읽을 수 없습니다.') from exc
    if expected_kind and kind != expected_kind:
        raise InvalidProduct(f'요청한 {expected_kind}와 다운로드한 {kind}가 다릅니다.')


def _https_download_host(url):
    """Validate transport before any request, including every redirect hop.

    Data URLs can redirect to HTTPS distribution/cloud hosts. Do not guess a
    cloud hostname allowlist; the catalog's initial URL is checked by the
    caller. Credentials are restricted separately to the exact Earthdata host.
    """
    try:
        parsed = urlparse(url)
        if (parsed.scheme != 'https' or not parsed.hostname or
                parsed.username is not None or parsed.password is not None or
                parsed.port not in (None, 443)):
            raise ValueError()
        return parsed.hostname.lower()
    except (ValueError, TypeError) as exc:
        raise UnsafeDownloadURL('Only HTTPS URLs without userinfo on port 443 are allowed.') from exc


class Download(QThread):
    class DownloadState(IntEnum):
        DownloadInProgress=1
        DownloadCompleted=2
        DownloadCancelled=3
        DownloadInterrupted=4
    changed=Signal()
    def __init__(self,url,target,username,password,parent=None,*,expected_size=None,expected_kind=None):
        super().__init__(parent);self.url=url;self.target=Path(target);self.auth=HTTPBasicAuth(username,password)
        self.expected_size = expected_size
        self.expected_kind = expected_kind
        self.saved_path = self.target
        self.stop=Event();self.paused=Event();self.received=0;self.total=0;self.result=self.DownloadState.DownloadInProgress;self.reason=''
    def state(self):return self.result
    def isFinished(self):return self.result!=self.DownloadState.DownloadInProgress
    def isPaused(self):return self.paused.is_set()
    def receivedBytes(self):return self.received
    def totalBytes(self):return self.total
    def interruptReasonString(self):return self.reason
    def pause(self):self.paused.set();self.changed.emit()
    def resume(self):self.paused.clear();self.changed.emit()
    def cancel(self):self.stop.set();self.paused.clear()
    def run(self):
        auth=self.auth;part=self.target.with_name(self.target.name+'.'+uuid.uuid4().hex+'.part')
        class Session(requests.Session):
            def send(self,request,**kwargs):
                # requests calls send again for redirects. Checking here also
                # covers the initial URL before an adapter opens a connection.
                _https_download_host(request.url)
                return super().send(request,**kwargs)
            def rebuild_auth(self,request,response):
                request.headers.pop('Authorization',None)
                host=_https_download_host(request.url)
                if host=='urs.earthdata.nasa.gov':auth(request)
        try:
            if self.stop.is_set():raise InterruptedError()
            self.target.parent.mkdir(parents=True,exist_ok=True)
            retry_number = 0
            while self.saved_path.is_file():
                try:
                    check_product(self.saved_path, self.expected_size, self.expected_kind)
                except InvalidProduct:
                    # Preserve an older or damaged local file, including products from earlier releases.
                    # Keep the official filename in a separate folder for a verified replacement.
                    retry_number += 1
                    self.saved_path = self.target.parent / f'retry-{retry_number}' / self.target.name
                else:
                    if self.stop.is_set():raise InterruptedError()
                    self.received = self.total = self.saved_path.stat().st_size
                    self.result = self.DownloadState.DownloadCompleted
                    return
            with Session() as session:
                # Avoid implicitly reading unrelated credentials from a user's .netrc.
                session.trust_env=False
                with session.get(self.url,stream=True,timeout=(30,60)) as response:
                    response.raise_for_status();self.total=int(response.headers.get('Content-Length',0))
                    blocks=response.iter_content(1024*1024);first=next(blocks,b'')
                    if not first.startswith(b'\x89HDF\r\n\x1a\n'):raise ValueError('HDF5를 받지 못했습니다. Earthdata 로그인/자료 이용 권한을 확인하세요.')
                    with part.open('xb') as f:
                        f.write(first);self.received=len(first);self.changed.emit()
                        for block in blocks:
                            while self.paused.is_set() and not self.stop.wait(.2):pass
                            if self.stop.is_set():raise InterruptedError()
                            f.write(block);self.received+=len(block);self.changed.emit()
            if self.stop.is_set():raise InterruptedError()
            if self.total and self.received!=self.total:raise ValueError('다운로드 크기가 일치하지 않습니다. 다시 다운로드하세요.')
            check_product(part, self.expected_size, self.expected_kind)
            if self.stop.is_set():raise InterruptedError()
            self.saved_path.parent.mkdir(parents=True, exist_ok=True)
            # Windows rename refuses to overwrite a concurrent download.
            part.rename(self.saved_path);self.result=self.DownloadState.DownloadCompleted
        except InterruptedError:self.result=self.DownloadState.DownloadCancelled;self.reason='취소됨'
        except Exception as e:
            self.result=self.DownloadState.DownloadInterrupted
            self.reason=(str(e) if isinstance(e, InvalidProduct) else '안전하지 않은 다운로드 주소 또는 리다이렉트를 차단했습니다. HTTPS 기본 포트만 허용합니다.' if isinstance(e,UnsafeDownloadURL) else
                         'Earthdata 인증 실패 · 아이디/비밀번호/자료 권한을 확인하세요.' if isinstance(e,requests.HTTPError) and e.response.status_code in (401,403) else '다운로드 실패 · '+type(e).__name__)
        finally:
            self.auth=None;auth=None
            if part.exists():part.unlink()
            self.changed.emit()
