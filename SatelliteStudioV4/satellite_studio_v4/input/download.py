"""Earthdata HTTP Basic redirect authentication. Passwords exist in memory only."""
from pathlib import Path
from urllib.parse import urlparse
from enum import IntEnum
from threading import Event
import os,uuid
import requests
from requests.auth import HTTPBasicAuth
from PySide6.QtCore import QThread,Signal

class Download(QThread):
    class DownloadState(IntEnum):
        DownloadInProgress=1
        DownloadCompleted=2
        DownloadCancelled=3
        DownloadInterrupted=4
    changed=Signal()
    def __init__(self,url,target,username,password,parent=None):
        super().__init__(parent);self.url=url;self.target=Path(target);self.auth=HTTPBasicAuth(username,password)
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
            def rebuild_auth(self,request,response):
                request.headers.pop('Authorization',None)
                if urlparse(request.url).hostname=='urs.earthdata.nasa.gov':auth(request)
        try:
            if self.stop.is_set():raise InterruptedError()
            self.target.parent.mkdir(parents=True,exist_ok=True)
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
            # Windows rename fails instead of replacing an existing source file.
            part.rename(self.target);self.result=self.DownloadState.DownloadCompleted
        except InterruptedError:self.result=self.DownloadState.DownloadCancelled;self.reason='취소됨'
        except Exception as e:
            self.result=self.DownloadState.DownloadInterrupted
            self.reason=('Earthdata 인증 실패 · 아이디/비밀번호/자료 권한을 확인하세요.' if isinstance(e,requests.HTTPError) and e.response.status_code in (401,403) else '다운로드 실패 · '+type(e).__name__)
        finally:
            self.auth=None;auth=None
            if part.exists():part.unlink()
            self.changed.emit()
