from pathlib import Path
import sys,json,hashlib
import numpy as np
import h5py
R=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(R))
from satellite_studio_v4.analysis.plates import PlateGrid,last_year_los_features,year_end_feature_indices,plan_plates,skater_regions
from satellite_studio_v4.app.plate_edit import group_regions
import argparse
parser=argparse.ArgumentParser(description='Verify last-year SSE/merge against an independently computed presentation reference JSON.')
parser.add_argument('--timeseries',type=Path,required=True)
parser.add_argument('--reference',type=Path,required=True)
parser.add_argument('--output',type=Path,required=True)
args=parser.parse_args()
args.output.parent.mkdir(parents=True,exist_ok=True)
ref=json.loads(args.reference.read_text('utf8'))
source=args.timeseries
digest=hashlib.sha256(source.read_bytes()).hexdigest()
with h5py.File(source,'r') as f:
 values=f['timeseries'][:].astype(float);dates=tuple(d.decode() for d in f['date'][:]);attrs=dict(f.attrs)
sectors=np.zeros(values.shape[1:],int)
for j,b in enumerate(ref['blocks'],1):
 for c in b['cells']:sectors.ravel()[c[0]]=j
g=PlateGrid(values,sectors>0,(float(attrs['X_STEP']),0,float(attrs['X_FIRST']),0,float(attrs['Y_STEP']),float(attrs['Y_FIRST'])),'EPSG:32652',dates,'m',sectors,{'component':'LOS'})
a=last_year_los_features(g)
# Independent boundary interpolation using numpy.interp at every source cell.
days=np.array([np.datetime64(d[:4]+'-'+d[4:6]+'-'+d[6:]).astype(int) for d in dates])
targets=[np.datetime64('2025-01-01').astype(int),np.datetime64('2026-01-01').astype(int)]
ids=np.flatnonzero(g.valid_mask)
ind=np.array([np.diff(np.interp(targets,days,values.reshape(len(dates),-1)[:,i]))[0] for i in ids])
np.testing.assert_allclose(a['representative'].ravel()[ids],ind,atol=1e-12,rtol=0)
out={'source':str(source),'source_sha256':digest,'observations':len(dates),'cells':len(ids),'boundary_metadata':a['metadata'],'sse':[],'placements':{},'sectors':[]}
for k in range(1,8):
 r=group_regions(g,k,threshold_m=.025 if k==3 else None)
 expected=next(x['sse_m2'] for x in ref['sse'] if x['k']==k)
 np.testing.assert_allclose(r['metadata']['sse_total_m2'],expected,atol=1e-10,rtol=0)
 out['sse'].append({'k':k,'sse_m2_per_year2':r['metadata']['sse_total_m2']})
 if k==3: final=r
 print('SSE verified k=',k,flush=True)
for j,b in enumerate(ref['blocks'],1):
 mask=sectors==j
 for key,expected in [('before_labels',b['initial_groups']),('labels',b['groups'])]:
  actual={frozenset(np.flatnonzero(mask&(final[key]==v))) for v in np.unique(final[key][mask])}
  assert actual=={frozenset(x['cells']) for x in expected},(b['id'],key)
 out['sectors'].append({'sector':b['id'],'groups':len(b['groups'])})
out.update(initial_groups=len(final['before_groups']),final_groups=len(final['groups']),sse_reduction_percent=100*(out['sse'][0]['sse_m2_per_year2']-out['sse'][2]['sse_m2_per_year2'])/out['sse'][0]['sse_m2_per_year2'])
for radius in [120,100,140]:
 plan=plan_plates(g,final['labels'],radius_m=radius,coverage_mode='cell',time_limit_s=60)
 assert len(plan['stations'])==ref['placements'][str(radius)]['count']
 assert all(x['minimum_proven'] for x in plan['groups'])
 # Independent four-corner geometry audit of every cell.
 for x in plan['groups']:
  own=np.flatnonzero((final['labels']==x['group'])&(sectors==x['sector']))
  stations=[s for s in plan['stations'] if s['sector']==x['sector'] and s['group']==x['group']]
  xy=np.array([[s['easting_m'],s['northing_m']] for s in stations])
  d=np.linalg.norm(g.cell_corners(own)[:,None,:,:]-xy[None,:,None,:],axis=3).max(axis=2)
  assert (d.min(axis=1)<=radius+1e-9).all()
 counts={b['id']:sum(s['sector']==j for s in plan['stations']) for j,b in enumerate(ref['blocks'],1)}
 expected_counts={b['id']:sum(x['placements'][str(radius)]['count'] for x in b['groups']) for b in ref['blocks']}
 assert counts==expected_counts
 out['placements'][str(radius)]={'count':len(plan['stations']),'all_minima_proven':True,'full_corner_coverage':True,'counts_by_sector':counts}
 print('Placement verified radius=',radius,'count=',len(plan['stations']),flush=True)
 assert hashlib.sha256(source.read_bytes()).hexdigest()==digest
 args.output.write_text(json.dumps(out,ensure_ascii=False,indent=2),encoding='utf8')
# Small PPT example: independently enumerate every MST edge removal.
e=ref['example'];idx=[c['id'] for c in e['cells']];vals={i:a['representative'].ravel()[i] for i in idx}
tree=[(v['a'],v['b']) for v in e['mst']]
def sse(groups):return sum(sum((vals[i]-np.mean([vals[j] for j in group]))**2 for i in group) for group in groups)
def components(edges):
 remaining=set(idx);groups=[]
 while remaining:
  todo=[min(remaining)];group=set(todo)
  while todo:
   u=todo.pop()
   for x,y in edges:
    v=y if x==u else x if y==u else None
    if v is not None and v not in group:group.add(v);todo.append(v)
  remaining-=group;groups.append(group)
 return groups
out['example']={'before_sse_cm2_per_year2':sse([idx])*10000,'cuts':[]}
for cut in e['cuts']:
 choices=sorted((sse(components([x for x in tree if x!=edge])),edge) for edge in tree)
 best,edge=choices[0];assert set(edge)==set(cut['edge'])
 np.testing.assert_allclose(best,cut['after_sse_m2'],atol=1e-12)
 out['example']['cuts'].append({'edge':edge,'after_sse_cm2_per_year2':best*10000,'all_candidates':[{'edge':ed,'sse_cm2_per_year2':v*10000} for v,ed in choices]})
 tree.remove(edge)
out['passed']=True
args.output.write_text(json.dumps(out,ensure_ascii=False,indent=2),encoding='utf8')
print('PASS independent boundaries, k=1..7 SSE, every initial/final partition, three radii, PPT example, source unchanged',flush=True)
