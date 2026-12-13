"""Anonymous, redirect-checked HyP3 result transfers; API credentials never reach storage."""
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin
from urllib.request import Request, build_opener, HTTPRedirectHandler
from . import hyp3_api as api
from .research_files import unique_file, verify_file

class Cancelled(Exception):pass

class Control:
    def __init__(self):
        self.paused=False
        self.cancelled=False
        self.session_changed=False
    def check(self):
        while self.paused and not self.cancelled:time.sleep(.15)
        if self.cancelled:raise Cancelled('Download cancelled. Partial file retained.')

class ResultRedirect(HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        url=api.safe_result_url(urljoin(req.full_url,newurl))
        # Construct a new request with no inherited authentication headers.
        return Request(url,headers={'User-Agent':'SatelliteStudioPrototype/0.4.4'})

def latest_task(record,cookie):
    if record.get('api')!=api.API:raise ValueError('Result belongs to a different HyP3 service.')
    account=api.account(cookie)['user_id']
    if account!=record.get('account_id'):raise ValueError('Sign in to the account that owns this download.')
    job=api.get_job(cookie,record['job_id'])
    tasks=api.result_tasks([job],account)
    match=next((t for t in tasks if t['result_id']==record['result_id']),None)
    if not match:raise ValueError('Result unavailable: '+api.availability(job)['state'])
    return match

def transfer(record,cookie,control):
    control.check()
    task=latest_task(record,cookie);control.check()
    path=unique_file(record['destination'],record.get('provider_name',record['name']))
    path.touch(exist_ok=False)
    record.update(path=str(path),name=path.name,received=0,total=task['provider_size'],status='Downloading')
    # One metadata refresh on permission/expiration/removed responses; never resubmit processing.
    for attempt in range(2):
        control.check()
        try:
            req=Request(api.safe_result_url(task['catalog_url']),headers={'User-Agent':'SatelliteStudioPrototype/0.4.4'})
            with build_opener(ResultRedirect()).open(req,timeout=40) as response, path.open('wb') as stream:
                api.safe_result_url(response.url)
                content=response.headers.get('Content-Type','').lower()
                if 'text/html' in content:raise ValueError('Server returned a login/web page instead of a ZIP.')
                while True:
                    control.check();record['status']='Downloading'
                    chunk=response.read(1024*1024)
                    if not chunk:break
                    stream.write(chunk);record['received']+=len(chunk)
            break
        except HTTPError as exc:
            if attempt==0 and exc.code in (401,403,404,410):
                task=latest_task(record,cookie);record.update(received=0,total=task['provider_size']);continue
            reasons={401:'Authentication required',403:'Storage permission denied or link expired',404:'Result removed or expired',410:'Result expired'}
            raise ValueError(reasons.get(exc.code,f'Result server HTTP {exc.code}')+'. Refresh ASF status and retry.') from None
        except (URLError,TimeoutError,OSError):
            raise ValueError('Network transfer failed or timed out. Partial file retained; Retry starts a new verified download.') from None
    control.check();record['status']='Verifying'
    return verify_file(path,task['provider_size'],file_kind='zip',check=control.check)
