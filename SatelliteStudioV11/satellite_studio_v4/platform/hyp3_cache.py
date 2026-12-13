"""PC-local account metadata cache, independent of project submission journals."""
import hashlib
import json
import os
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit
from . import hyp3_api as api

def public_metadata(value):
    if isinstance(value,dict):return {k:public_metadata(v) for k,v in value.items() if k not in ('cookie','token')}
    if isinstance(value,list):return [public_metadata(v) for v in value]
    if isinstance(value,str) and value.startswith(('https://','http://')):
        p=urlsplit(value);return urlunsplit((p.scheme,p.netloc,p.path,'',''))
    return value

def cache_path(account):
    key=hashlib.sha256((api.API+'\n'+account).encode()).hexdigest()
    return Path(os.environ.get('LOCALAPPDATA',str(Path.home())))/'SatelliteStudioPrototype/hyp3-accounts'/f'{key}.json'

def save(account,jobs,updated,*,full_sync=None):
    path=cache_path(account);path.parent.mkdir(parents=True,exist_ok=True)
    from .persistence import write_json
    write_json(path,dict(api=api.API,account=account,updated=updated,full_sync=full_sync,jobs=public_metadata(jobs)))

def load(account):
    try:
        data=json.loads(cache_path(account).read_text(encoding='utf-8'))
        if data['api']==api.API and data['account']==account and isinstance(data['jobs'],list):return data
    except (OSError,ValueError,KeyError,TypeError):pass
    return dict(jobs=[],updated='Never')

def erased_jobs(account):
    try:
        data=json.loads(cache_path(account).with_suffix('.erased.json').read_text(encoding='utf-8'))
        if data['api']==api.API and data['account']==account and isinstance(data['job_ids'],list):
            return {value for value in data['job_ids'] if isinstance(value,str)}
    except (OSError,ValueError,KeyError,TypeError):pass
    return set()

def save_erased_jobs(account,job_ids):
    path=cache_path(account).with_suffix('.erased.json');path.parent.mkdir(parents=True,exist_ok=True)
    temp=path.with_suffix('.tmp')
    temp.write_text(json.dumps(dict(api=api.API,account=account,job_ids=sorted(job_ids)),indent=2),encoding='utf-8')
    temp.replace(path)
