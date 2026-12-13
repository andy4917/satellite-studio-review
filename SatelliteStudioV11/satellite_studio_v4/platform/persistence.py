"""Ordered atomic snapshots; routine UI updates do not wait for disk writes."""
import json
import os
import uuid
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

_pool=ThreadPoolExecutor(max_workers=1,thread_name_prefix='project-save')
_lock=threading.Lock()
_versions={}
_pending=set()
_errors=[]

def write_json(path,data,*,deferred=False):
    path=Path(path).resolve()
    payload=json.dumps(data,indent=2,ensure_ascii=False,allow_nan=False)
    with _lock:
        revision=_versions.get(path,0)+1;_versions[path]=revision
    def write():
        with _lock:
            if _versions[path]!=revision:return
        temporary=path.with_name('.'+uuid.uuid4().hex+'.tmp')
        try:
            with temporary.open('x',encoding='utf-8') as stream:
                stream.write(payload);stream.flush();os.fsync(stream.fileno())
            os.replace(temporary,path)
        finally:temporary.unlink(missing_ok=True)
    future=_pool.submit(write)
    with _lock:_pending.add(future)
    def finished(f):
        with _lock:
            _pending.discard(f)
            if deferred and f.exception():_errors.append(f'{path}: {f.exception()}')
    future.add_done_callback(finished)
    if not deferred:future.result()
    return future

def pending():
    with _lock:return bool(_pending)

def take_errors():
    with _lock:
        result=list(_errors);_errors.clear();return result

def flush():
    """Explicit shutdown/test barrier; do not call from progress callbacks."""
    _pool.submit(lambda:None).result()
