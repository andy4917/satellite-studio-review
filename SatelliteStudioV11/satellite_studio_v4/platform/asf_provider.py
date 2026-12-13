"""Public ASF catalog/baseline adapter. No credentials or invented acceptance limits."""
import json
import math
import re
from datetime import datetime, timezone
from urllib.parse import urlencode, urlparse
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from itertools import combinations
from shapely import wkt
from shapely.geometry import shape, Point, box

API='https://api.daac.asf.alaska.edu/services/search/'

def area_wkt(text):
    text=text.strip()
    try:
        numbers=[float(s) for s in re.split(r'[,\s]+',text)]
        if len(numbers)==2:area=Point(*numbers)
        elif len(numbers)==4:
            left,bottom,right,top=numbers
            if left>=right or bottom>=top:raise ValueError('Use west, south, east, north in increasing order.')
            area=box(left,bottom,right,top)
        else:raise ValueError('Enter longitude, latitude; a bounding box; or WKT.')
    except ValueError:
        if not re.match(r'^(POINT|POLYGON|MULTIPOLYGON)\s*\(',text,re.I):
            raise ValueError('Area: enter lon, lat; west, south, east, north; or WKT.')
        area=wkt.loads(text)
    if area.is_empty or not area.is_valid or area.geom_type not in ('Point','Polygon','MultiPolygon'):
        raise ValueError('Provide a valid point or polygon area.')
    polygons = area.geoms if area.geom_type == 'MultiPolygon' else (area,) if area.geom_type == 'Polygon' else ()
    if any(len(polygon.interiors) for polygon in polygons):
        raise ValueError('ASF does not support polygon holes (interior exclusion areas). Use a hole-free area or split the search into separate hole-free areas.')
    left,bottom,right,top=area.bounds
    if not all(math.isfinite(x) for x in area.bounds) or left < -180 or right>180 or bottom < -90 or top>90:
        raise ValueError('Coordinates must be longitude/latitude in degrees.')
    if right-left>180:raise ValueError('Split antimeridian-spanning areas before searching.')
    return area.wkt

def request_json(endpoint,params):
    request=Request(API+endpoint+'?'+urlencode(params),headers={'User-Agent':'SatelliteStudioPrototype/0.3.1','Accept':'application/geo+json, application/json'})
    try:
        with urlopen(request,timeout=60) as response:data=json.load(response)
    except HTTPError as exc:
        detail=exc.read(3000).decode('utf-8','replace')
        raise ValueError(f'ASF request failed ({exc.code}): {detail}') from exc
    if data.get('type')!='FeatureCollection' or not isinstance(data.get('features'),list):
        raise ValueError('ASF returned no valid feature collection: '+str(data.get('error',data))[:1000])
    return data['features']

def properties(feature):return feature.get('properties') or {}
def identity(feature):return str(properties(feature).get('fileID') or properties(feature).get('sceneName') or '')
def channels(feature):return set(re.findall(r'HH|HV|VH|VV',str(properties(feature).get('polarization',''))))
def acquired(feature):return datetime.fromisoformat(properties(feature)['startTime'].replace('Z','+00:00'))

def _polarization_modes(product, selection):
    """Turn the UI's channel choice into ASF's exact product-polarization values."""
    if not selection:
        return ()
    for dual in ('VV+VH', 'HH+HV'):
        first, second = dual.split('+')
        if selection == dual:
            # A scene stores both channels together. ASF distributes bursts separately.
            return (first, second) if product == 'BURST' else (dual,)
        if selection in (first, second):
            return (selection, dual) if product == 'SLC' else (selection,)
    raise ValueError('Choose a supported Sentinel-1 polarization channel or pair.')

def search(filters):
    kind=filters['product']
    params=dict(dataset='SENTINEL-1' if kind=='SLC' else 'SLC-BURST',processingLevel=kind,
        intersectsWith=area_wkt(filters['area']),start=filters['start']+'T00:00:00Z',
        end=filters['end']+'T23:59:59Z',maxResults=filters['limit'],output='geojson')
    if filters['start']>filters['end']:raise ValueError('Start date must not be after end date.')
    for key in ('flightDirection','relativeOrbit'):
        if filters.get(key):params[key]=filters[key]
    modes = _polarization_modes(kind, filters.get('polarization'))
    if modes:
        params['polarization'] = ','.join(modes)
    features=request_json('param',params)
    # Reject an unexpected provider response instead of relabeling other products as SLC.
    if any(properties(f).get('processingLevel')!=kind for f in features):
        raise ValueError('ASF returned products outside the requested processing level. Refine the search.')
    return dict(features=features,filters=dict(filters),params=params,limited=len(features)>=filters['limit'])

def stack(seed,filters):
    ref=properties(seed).get('sceneName')
    if not ref:raise ValueError('The selected result has no ASF scene identifier.')
    modes = _polarization_modes(properties(seed).get('processingLevel'), filters.get('polarization'))
    features=request_json('baseline',dict(reference=ref,output='geojson'))
    area=wkt.loads(area_wkt(filters['area']));reference=properties(seed)
    accepted=[];observations=[];seen=set()
    keys=('processingLevel','pathNumber','flightDirection','beamModeType')
    for feature in features:
        p=properties(feature);reason=''
        try:
            ident=identity(feature)
            if not ident:raise ValueError('Missing product ID')
            if ident in seen:raise ValueError('Duplicate product ID')
            seen.add(ident)
            if not filters['start']<=acquired(feature).date().isoformat()<=filters['end']:raise ValueError('Outside selected date range')
            for key in keys:
                if reference.get(key) is None or p.get(key)!=reference[key]:raise ValueError('Different or unknown '+key)
            if reference['processingLevel']=='BURST':
                full=reference.get('burst',{}).get('fullBurstID')
                if not full or p.get('burst',{}).get('fullBurstID')!=full:raise ValueError('Different or unknown full burst ID')
            if not channels(seed).intersection(channels(feature)):raise ValueError('No shared polarization channel')
            if modes and p.get('polarization') not in modes:raise ValueError('Outside selected polarization filter')
            if not area.intersects(shape(feature['geometry'])):raise ValueError('Outside selected search area')
            if not math.isfinite(float(p['perpendicularBaseline'])) or not math.isfinite(float(p['temporalBaseline'])):
                raise ValueError('Nonfinite ASF baseline')
        except (ValueError,KeyError,TypeError) as exc:reason=str(exc)
        if reason:observations.append(dict(id=identity(feature),reason=reason))
        else:accepted.append(feature)
    return dict(reference=ref,features=sorted(accepted,key=acquired),observations=observations,provider_count=len(features),filters=dict(filters))

def pair_network(features,max_days,max_metres,channel,overlap=False):
    if not all(math.isfinite(float(v)) and float(v)>0 for v in (max_days,max_metres)):
        raise ValueError('Enter positive temporal (days) and perpendicular (m) limits.')
    if channel not in ('VV','VH','HH','HV'):raise ValueError('Choose the polarization channel to pair.')
    selected=[f for f in features if channel in channels(f)]
    selected.sort(key=acquired);pairs=[];adj={identity(f):set() for f in selected}
    for i,a in enumerate(selected):
        pa=properties(a)
        for b in selected[i+1:]:
            pb=properties(b)
            days=abs(float(pa['temporalBaseline'])-float(pb['temporalBaseline']))
            if days>max_days:continue
            if acquired(a).date()==acquired(b).date():continue
            metres=abs(float(pa['perpendicularBaseline'])-float(pb['perpendicularBaseline']))
            if not math.isfinite(days) or not math.isfinite(metres):raise ValueError('Nonfinite provider baseline; reload the stack.')
            if metres>max_metres:continue
            common=shape(a['geometry']).intersection(shape(b['geometry']))
            has_overlap=not common.is_empty and common.area>0
            if overlap and not has_overlap:continue
            aid,bid=identity(a),identity(b);adj[aid].add(bid);adj[bid].add(aid)
            pairs.append(dict(reference=aid,secondary=bid,days=days,metres=metres,overlap=has_overlap,channel=channel))
    remaining=set(adj);components=[]
    while remaining:
        queue=[next(iter(remaining))];component=set()
        while queue:
            node=queue.pop()
            if node in component:continue
            component.add(node);queue.extend(adj[node]-component)
        remaining-=component;components.append(sorted(component))
    used={p[k] for p in pairs for k in ('reference','secondary')}
    return dict(pairs=pairs,components=components,isolated=sorted(k for k,v in adj.items() if not v),
        unused_channel=[identity(f) for f in features if channel not in channels(f)],
        products=[f for f in selected if identity(f) in used],
        criteria=dict(max_days=max_days,max_metres=max_metres,channel=channel,require_overlap=overlap))

def safe_download_url(url):
    parsed=urlparse(url);host=parsed.hostname or ''
    if parsed.scheme!='https' or parsed.username or parsed.password or not (host=='asf.alaska.edu' or host.endswith('.asf.alaska.edu')):
        raise ValueError('Download URL is not an HTTPS ASF product URL.')
    return url

def downloads(features):
    tasks=[];seen=set()
    for feature in features:
        p=properties(feature);kind=p.get('processingLevel')
        if kind not in ('SLC','BURST'):raise ValueError('Only SLC / burst source downloads are supported here.')
        for i,url in enumerate([p.get('url'),*(p.get('additionalUrls') or [])]):
            if not url or url in seen:continue
            safe_download_url(url);seen.add(url)
            name=p.get('fileName') or identity(feature)+('.zip' if kind=='SLC' else '.tiff')
            if i:name=identity(feature)+'.xml' if urlparse(url).path.endswith('.xml') else identity(feature)+'_'+str(i)+'.dat'
            tasks.append(dict(catalog_url=url,name=name,product_id=identity(feature),
                md5=p.get('md5sum') if i==0 and isinstance(p.get('md5sum'),str) else None,
                file_kind='zip' if kind=='SLC' and i==0 else ('tiff' if i==0 else 'xml')))
    return tasks
