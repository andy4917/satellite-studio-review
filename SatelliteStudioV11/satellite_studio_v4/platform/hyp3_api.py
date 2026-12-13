"""Official HyP3 Basic API. Session credentials remain in memory only."""
import hashlib
import json
import math
import re
from datetime import datetime, timezone
from urllib.error import HTTPError
from urllib.parse import urlencode, urlparse, quote
from urllib.request import Request, build_opener, HTTPRedirectHandler
from . import asf_provider as asf

API = 'https://hyp3-api.asf.alaska.edu'

class Unauthorized(ValueError):
    """The provider explicitly returned HTTP 401 for this particular request."""

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None  # Never forward the login cookie to a redirect target.

def request(method, path, cookie='', body=None):
    if not path.startswith('/') or path.startswith('//'):
        raise ValueError('Invalid HyP3 API path')
    headers = {'Accept': 'application/json', 'User-Agent': 'SatelliteStudioPrototype/0.4.4'}
    if cookie:
        if any(c in cookie for c in '\r\n;'):raise ValueError('Invalid login session; sign in again.')
        headers['Cookie'] = 'asf-urs=' + cookie
    data = None if body is None else json.dumps(body).encode('utf-8')
    if data is not None:headers['Content-Type'] = 'application/json'
    req = Request(API+path, data=data, headers=headers, method=method)
    try:
        with build_opener(NoRedirect).open(req, timeout=60) as response:
            result = json.load(response)
    except HTTPError as exc:
        if exc.code == 401:
            raise Unauthorized('HyP3 session expired. Sign in through Search / Processing.') from None
        if exc.code == 403:
            raise ValueError('HyP3 denied this operation (HTTP 403). Check the account permissions.') from None
        raise ValueError(f'HyP3 API HTTP {exc.code}. Refresh status or try again later.') from None
    if not isinstance(result,dict):raise ValueError('HyP3 returned an invalid response.')
    return result

def account(cookie):
    if not cookie:raise ValueError('Sign in through Search / Processing first.')
    user=request('GET','/user',cookie)
    if not isinstance(user.get('user_id'),str) or not user['user_id']:raise ValueError('HyP3 did not identify the signed-in account.')
    return user

def fingerprint(job):
    parameters=dict(job['job_parameters'])
    parameters['granules']=sorted(parameters.get('granules',[]))
    return hashlib.sha256(json.dumps([job['job_type'],parameters],sort_keys=True).encode()).hexdigest()

def prepare_jobs(network, features, options=None):
    options=options or {};lookup={asf.identity(f):f for f in features};jobs=[];seen=set()
    for pair in network['pairs']:
        if pair['channel'] not in ('VV','HH'):
            raise ValueError('HyP3 InSAR supports VV or HH. Choose a co-polarized channel before submitting.')
        a,b=(lookup[pair[k]] for k in ('reference','secondary'))
        pa,pb=asf.properties(a),asf.properties(b)
        kind=pa.get('processingLevel')
        if kind!=pb.get('processingLevel') or kind not in ('SLC','BURST'):
            raise ValueError('A processing pair must contain two SLC scenes or two SLC bursts.')
        granules=[pa.get('sceneName'),pb.get('sceneName')]
        if not all(isinstance(g,str) and g for g in granules):raise ValueError('Missing ASF scene identifier.')
        job_type='INSAR_GAMMA' if kind=='SLC' else 'INSAR_ISCE_BURST'
        parameters={'granules':granules}
        looks=options.get('looks')
        allowed=('20x4','10x2') if kind=='SLC' else ('20x4','10x2','5x1')
        if looks:
            if looks not in allowed:raise ValueError('Selected looks are not supported for '+job_type)
            parameters['looks']=looks
        if options.get('include_geometry') and kind=='SLC':
            parameters.update(include_dem=True,include_inc_map=True,include_look_vectors=True)
        if options.get('apply_water_mask'):parameters['apply_water_mask']=True
        job=dict(job_type=job_type,job_parameters=parameters)
        key=fingerprint(job)
        if key not in seen:jobs.append(job);seen.add(key)
    if not jobs:raise ValueError('No pairs match the selected limits. Nothing was submitted.')
    return jobs

def preflight(cookie, jobs):
    user=account(cookie)
    costs=request('GET','/costs')
    # Obtain current provider defaults for parameters that affect credit costs.
    schema=request('GET','/openapi.json')
    alternatives=schema['paths']['/jobs']['post']['requestBody']['content']['application/json']['schema']['properties']['jobs']['items']['oneOf']
    defaults={j['properties']['job_type']['enum'][0]:j['properties']['job_parameters']['properties'] for j in alternatives}
    total=0
    for job in jobs:
        definition=costs[job['job_type']]
        cost=definition.get('cost')
        if cost is None:
            cost=definition['cost_table']
            for parameter in definition['cost_parameters']:
                value=job['job_parameters'].get(parameter,defaults[job['job_type']][parameter].get('default'))
                if value is None:raise ValueError('Provider cost requires a processing parameter: '+parameter)
                cost=cost[str(value)]
        if not math.isfinite(float(cost)) or cost<0:raise ValueError('Provider returned an invalid processing cost.')
        total+=cost
    remaining=user.get('remaining_credits')
    if remaining is None or not math.isfinite(float(remaining)):raise ValueError('HyP3 did not report available credits.')
    if total>remaining:raise ValueError(f'HyP3 requires {total:g} credits; {remaining:g} remain. Reduce the number of pairs or request credits in Vertex.')
    # Validate every batch before creating any external processing jobs.
    for i in range(0,len(jobs),200):request('POST','/jobs',cookie,dict(jobs=jobs[i:i+200],validate_only=True))
    return dict(user=user,cost=total)

def submit(cookie,jobs):
    result=request('POST','/jobs',cookie,dict(jobs=jobs))
    values=result.get('jobs')
    if not isinstance(values,list):raise ValueError('Submission response has no job list. Check Vertex before trying again.')
    return values

def find_by_name(cookie,name):
    path='/jobs?'+urlencode({'name':name});jobs=[];visited=set()
    while path:
        if path in visited:raise ValueError('HyP3 returned a repeated pagination link.')
        visited.add(path);result=request('GET',path,cookie);jobs.extend(result.get('jobs',[]))
        next_url=result.get('next')
        if next_url:
            if not next_url.startswith(API+'/jobs?'):raise ValueError('Unexpected HyP3 pagination URL.')
            path=next_url[len(API):]
        else:path=None
    return jobs

INSAR_TYPES = frozenset({'INSAR_GAMMA','INSAR_ISCE_BURST','INSAR_ISCE_MULTI_BURST'})
# Exact distribution published in ASF's official download guide, checked 2026-09-29.
# https://hyp3-docs.asf.alaska.edu/using/downloading/#response-json
RESULT_CDN = frozenset({'d3gm2hf49xd6jj.cloudfront.net'})

def account_jobs(cookie, *, name=None, start=None, progress=None):
    """Read all matching pages, including new submissions since a prior sync."""
    filters = {k: v for k, v in (('name', name), ('start', start)) if v is not None}
    path='/jobs'+('?' + urlencode(filters) if filters else '');visited=set();jobs={}
    while path:
        if path in visited:raise ValueError('HyP3 returned a repeated pagination link.')
        visited.add(path);data=request('GET',path,cookie)
        if not isinstance(data.get('jobs'),list):raise ValueError('HyP3 returned an invalid job list. Previous results were retained.')
        for job in data['jobs']:
            if not isinstance(job,dict) or not isinstance(job.get('job_id'),str) or not job['job_id']:
                raise ValueError('HyP3 returned an invalid job record. Previous results were retained.')
            if job.get('job_type') in INSAR_TYPES:jobs[job['job_id']]=job
        if progress is not None:
            progress(len(visited), len(jobs))
        next_url=data.get('next')
        if next_url:
            if not isinstance(next_url,str) or not next_url.startswith(API+'/jobs?') or '#' in next_url:
                raise ValueError('Unexpected HyP3 pagination URL.')
            path=next_url[len(API):]
        else:path=None
    return list(jobs.values())

def active_job_updates(cookie,jobs):
    """Batch named active jobs; retain completed transitions in the returned batch."""
    from concurrent.futures import ThreadPoolExecutor
    groups={}
    for job in jobs:groups.setdefault(job.get('name'),[]).append(job)
    requests=[]
    for name,group in groups.items():
        if name and len(group)>4:requests.append(('batch',name))
        else:requests.extend(('job',job['job_id']) for job in group)
    def fetch(request):
        kind,value=request
        return account_jobs(cookie,name=value) if kind=='batch' else [get_job(cookie,value)]
    with ThreadPoolExecutor(max_workers=4) as pool:
        return [job for batch in pool.map(fetch,requests) for job in batch]

def get_job(cookie,job_id):
    job=request('GET','/jobs/'+quote(job_id,safe=''),cookie)
    if job.get('job_id')!=job_id:raise ValueError('HyP3 returned a different job identifier.')
    return job

def safe_result_url(url):
    try:
        p=urlparse(url);host=p.hostname or ''
        asf_host=host=='asf.alaska.edu' or host.endswith('.asf.alaska.edu')
        s3_host=bool(re.fullmatch(r'hyp3-[a-z0-9-]+\.s3(?:[.-][a-z0-9-]+)?\.amazonaws\.com',host))
        # Legacy regional path-style bucket links; never accept arbitrary S3 buckets.
        path_s3=bool(re.fullmatch(r's3(?:[.-][a-z0-9-]+)?\.amazonaws\.com',host) and re.match(r'^/hyp3-[a-z0-9-]+/',p.path))
        if (p.scheme=='https' and not p.username and not p.password and p.port in (None,443)
                and not p.fragment and not any(c in url for c in '\r\n\t\\')
                and (asf_host or s3_host or path_s3 or host in RESULT_CDN)):
            return url  # Preserve the entire signed query byte-for-byte.
    except (ValueError,TypeError):host='invalid'
    raise ValueError('Blocked result host: '+host)

def availability(job):
    """One predicate for UI, selection and queue; reject files individually."""
    result=dict(state='No result',files=[],rejected=[])
    if job.get('status_code')!='SUCCEEDED':return result
    expires=job.get('expiration_time')
    if expires:
        try:
            if datetime.fromisoformat(expires.replace('Z','+00:00'))<=datetime.now(timezone.utc):
                result['state']='Expired';return result
        except (ValueError,TypeError):result['state']='Invalid expiration';return result
    for f in job.get('files') or []:
        if not isinstance(f,dict) or not str(f.get('filename','')).lower().endswith('.zip'):continue
        try:
            safe_result_url(f.get('url',''))
            if int(f.get('size',-1))<0:raise ValueError('Missing result size')
            result['files'].append(f)
        except (ValueError,TypeError) as exc:result['rejected'].append(str(exc))
    result['state']=('Ready (some files blocked)' if result['rejected'] else 'Ready') if result['files'] else ('Blocked / invalid result' if result['rejected'] else 'No result')
    return result

def ready(job):return bool(availability(job)['files'])

def result_tasks(jobs,account_id=''):
    tasks=[];seen=set()
    for job in jobs:
        for f in availability(job)['files']:
            identity=[API,account_id,job['job_id'],f.get('s3',{}).get('key') or f['filename']]
            key=hashlib.sha256(json.dumps(identity).encode()).hexdigest()
            if key in seen:continue
            seen.add(key)
            tasks.append(dict(source='hyp3',catalog_url=f['url'],name=f['filename'],job_id=job['job_id'],
                              api=API,account_id=account_id,result_id=key,provider_name=f['filename'],
                              provider_size=int(f['size']),file_kind='zip'))
    return tasks
