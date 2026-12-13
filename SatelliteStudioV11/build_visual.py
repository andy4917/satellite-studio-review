"""Build a self-contained, read-only atlas of the exact V11 application source."""
from __future__ import annotations

import ast
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def classify(path: str) -> str:
    if path.startswith('satellite_studio_v4/app/') and (path.endswith('_qa.py') or Path(path).stem in {
            'qa', 'autosave', 'external_sync', 'save_as', 'project_shortcut'}):
        return 'support'
    if path.startswith('engine_bridge/'):
        return 'engine'
    parts = Path(path).parts
    return parts[1] if len(parts) > 1 and parts[0] == 'satellite_studio_v4' else 'app'


def parse(path: Path) -> dict:
    source = path.read_text(encoding='utf-8-sig')
    tree = ast.parse(source, filename=str(path))
    symbols = []
    for node in tree.body:
        if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            symbols.append({'name': node.name, 'line': node.lineno,
                            'kind': 'class' if isinstance(node, ast.ClassDef) else 'function'})
            if isinstance(node, ast.ClassDef):
                for child in node.body:
                    if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        symbols.append({'name': node.name + '.' + child.name,
                                        'line': child.lineno, 'kind': 'method'})
    imports = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imports.extend((alias.name, node.lineno) for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            parts = path.relative_to(ROOT).with_suffix('').parts
            package = list(parts[:-1])
            if node.level:
                package = package[:max(0, len(package) - node.level + 1)]
            prefix = '.'.join([*package, node.module] if node.level and node.module else package) if node.level else (node.module or '')
            imports.extend((prefix + ('.' if prefix else '') + alias.name, node.lineno) for alias in node.names)
            if prefix: imports.append((prefix, node.lineno))
    raw = path.read_bytes()
    return {'id': path.relative_to(ROOT).as_posix(), 'group': classify(path.relative_to(ROOT).as_posix()),
            'source': source, 'symbols': symbols, 'imports': imports,
            'sha256': hashlib.sha256(raw).hexdigest(), 'bytes': len(raw)}


def collect() -> dict:
    paths = [ROOT / 'launcher.py']
    for folder in ('satellite_studio_v4', 'engine_bridge'):
        paths.extend(sorted((ROOT / folder).rglob('*.py')))
    files = [parse(path) for path in paths]
    modules = {}
    for record in files:
        module = record['id'][:-3].replace('/', '.')
        if module.endswith('.__init__'): module = module[:-9]
        modules[module] = record['id']
    for record in files:
        deps = {}
        for name, line in record.pop('imports'):
            for candidate in (name, name.rpartition('.')[0]):
                destination = modules.get(candidate)
                if destination and destination != record['id']:
                    deps.setdefault(destination, set()).add(line)
        record['dependencies'] = [{'id': key, 'lines': sorted(value)} for key, value in sorted(deps.items())]
    native = []
    return {'schema': 'SatelliteStudioV11.SourceAtlas/1', 'files': files, 'native': native,
            'workflow': [
                {'label': '프로젝트·최근 작업물', 'file': 'satellite_studio_v4/app/window.py'},
                {'label': '입력 검사·궤도 확인', 'file': 'satellite_studio_v4/app/input_view.py'},
                {'label': 'MintPy 엔진 연결·해석', 'file': 'satellite_studio_v4/app/engine_install.py'},
                {'label': '시계열·지도 결과', 'file': 'satellite_studio_v4/app/results_ui.py'},
                {'label': '구역·SKATER·실측값 데이터', 'file': 'satellite_studio_v4/app/spatial_workflow.py'},
                {'label': 'Moran·공간통계', 'file': 'satellite_studio_v4/app/spatial_results.py'},
            ]}


HTML = r'''<!doctype html>
<html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Satellite Studio V11 · 비주얼 스크립팅</title>
<style>
:root{--bg:#181818;--side:#1f1f1f;--raised:#292929;--line:#383838;--ink:#ededed;--muted:#aaa;--blue:#85bff1;--green:#7bd5af;--amber:#dfba79;--violet:#bbabe9}*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:14px/1.45 "Segoe UI",sans-serif}button,input{font:inherit}button{border:1px solid var(--line);border-radius:6px;background:var(--raised);color:var(--ink);padding:7px 10px;cursor:pointer}button:hover,button.active{border-color:var(--blue);background:#2a3b47}button:focus-visible,input:focus-visible{outline:2px solid var(--blue)}header{display:flex;align-items:center;justify-content:space-between;gap:16px;padding:14px 20px;border-bottom:1px solid var(--line)}h1{font-size:18px;margin:0}small,.muted{color:var(--muted)}.layout{display:grid;grid-template-columns:225px minmax(420px,1fr) 440px;height:calc(100vh - 62px)}aside{background:var(--side);border-right:1px solid var(--line);display:flex;flex-direction:column;min-height:0}aside input{width:calc(100% - 20px);margin:10px;background:var(--bg);border:1px solid var(--line);border-radius:5px;padding:8px;color:var(--ink)}#files{overflow:auto;flex:1;padding:3px 8px 12px}.group-title{margin:14px 7px 5px;color:var(--muted);font-size:11px;letter-spacing:.7px}#files button{display:block;width:100%;text-align:left;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;background:transparent;border:0;padding:6px 8px;font-size:12px}#files button.active{background:#294052}.main{display:flex;flex-direction:column;min-width:0}.toolbar{display:flex;gap:5px;flex-wrap:wrap;padding:10px;border-bottom:1px solid var(--line)}.toolbar .grow{flex:1}#stage{position:relative;min-height:320px;flex:1;overflow:hidden;touch-action:none;background-color:#1b1b1b;background-image:radial-gradient(#343434 1px,transparent 1px);background-size:22px 22px;cursor:grab}#stage.dragging{cursor:grabbing}svg{width:100%;height:100%}.flow{display:flex;gap:7px;overflow:auto;padding:10px;border-top:1px solid var(--line)}.flow button{min-width:150px;text-align:left;font-size:11px}#hint{position:absolute;bottom:10px;left:10px;padding:6px 9px;background:#262626ee;border:1px solid var(--line);border-radius:6px;color:var(--muted);font-size:11px}.inspector{border-left:1px solid var(--line);display:flex;flex-direction:column;min-width:0;min-height:0}.info{padding:14px;border-bottom:1px solid var(--line)}h2{font-size:16px;overflow-wrap:anywhere;margin:0 0 6px}.tabs{display:flex;gap:5px;padding:8px}.view{overflow:auto;flex:1;border-top:1px solid var(--line)}pre{margin:0;padding:12px;font:12px/1.55 Consolas,monospace;tab-size:4;white-space:pre}.row{display:block;min-height:18px}.row:before{content:attr(data-line);display:inline-block;width:38px;text-align:right;padding-right:10px;margin-right:10px;color:#777;border-right:1px solid var(--line)}.row.focus{background:#294052}.list{padding:10px}.list button{display:block;width:100%;text-align:left;margin-bottom:5px}.pill{display:inline-block;border:1px solid var(--line);border-radius:5px;padding:3px 6px;margin:2px;color:var(--muted);font-size:11px}.node{cursor:pointer}.node:hover rect{stroke:white}.node.active rect{stroke:white;stroke-width:2}.node text{pointer-events:none}.intro{padding:18px;max-width:700px;line-height:1.65}.intro code{color:var(--blue)}@media(max-width:1100px){.layout{grid-template-columns:180px 1fr 340px}}@media(max-width:800px){.layout{display:flex;flex-direction:column;height:auto}aside{max-height:240px}.main{height:560px}.inspector{min-height:500px}}
</style></head><body>
<header><div><h1>Satellite Studio V11 · 비주얼 스크립팅</h1><small>실제 V11 소스 · 모듈 연결 · 함수 탐색</small></div><small id="stats"></small></header>
<div class="layout"><aside><input id="search" type="search" placeholder="파일 · 함수 · 코드 검색"><div id="files"></div></aside>
<section class="main"><div class="toolbar"><button data-group="app" class="active">V11 화면</button><button data-group="input">입력·결과</button><button data-group="analysis">공간분석</button><button data-group="platform">프로젝트·플랫폼</button><button data-group="core">InSAR 핵심</button><button data-group="engine">엔진 연결</button><button data-group="support">검수·보존</button><button data-group="all">전체</button><span class="grow"></span><button id="minus">−</button><button id="plus">＋</button><button id="fit">맞춤</button></div><div id="stage"><svg id="graph" role="img" aria-label="V11 소스 모듈 연결도"><g id="world"></g></svg><div id="hint">드래그 이동 · 휠 확대 · 노드 클릭 → 코드</div></div><div class="flow" id="flow"></div></section>
<section class="inspector"><div class="info"><h2 id="title">V11의 시작점</h2><div class="muted" id="meta">모듈을 선택하면 실제 소스가 열립니다.</div></div><div class="tabs"><button data-tab="code" class="active">소스</button><button data-tab="symbols">함수·클래스</button><button data-tab="links">연결</button><button id="save">선택 파일 저장</button></div><div class="view" id="detail"><div class="intro"><p>상단 흐름이나 왼쪽 파일 목록에서 시작하세요. 모듈을 누르면 해당 V11 코드와 정의 위치를 볼 수 있습니다.</p><p><b>연결선</b>은 Python 정적 import를 뜻하며 실행 순서를 뜻하지 않습니다. 상단 흐름은 실제 UI에서 사용자가 이동하는 경로를 보여줍니다.</p><p>전체 응용 코드는 하나의 <code>satellite_studio_v4</code> 패키지로 구성됩니다. 각 탭은 현재 V11의 기능별 소스입니다.</p><p>이 응용 코드에는 보호용 Nuitka 모듈이 없습니다. 외부 MintPy 엔진과 GIS·Qt 라이브러리는 별도 의존성입니다.</p><p>이 문서는 읽기 전용 소스 탐색기입니다. 블록을 연결해 새 프로그램을 실행하는 편집기는 아닙니다.</p></div></div></section></div>
<script type="application/json" id="data">__DATA__</script><script>
'use strict';
const D=JSON.parse(document.getElementById('data').textContent),$=x=>document.getElementById(x),NS='http://www.w3.org/2000/svg';
const groups={app:['V11 화면','#85bff1'],input:['입력·결과','#7bd5af'],analysis:['공간분석','#bbabe9'],platform:['프로젝트·플랫폼','#e29c9c'],core:['InSAR 핵심','#dfba79'],engine:['엔진 연결','#a9d3dd'],support:['검수·보존 코드','#999']};
const byId=new Map(D.files.map(f=>[f.id,f]));let current=null,tab='code',group='app',query='',scale=1,dx=0,dy=0,width=1100,height=700,drag=null;
const short=(s,n=29)=>s.length>n?s.slice(0,n-1)+'…':s;
const visible=()=>D.files.filter(f=>(group==='all'||f.group===group)&&(!query||(f.id+' '+f.source).toLowerCase().includes(query))).sort((a,b)=>Object.keys(groups).indexOf(a.group)-Object.keys(groups).indexOf(b.group)||a.id.localeCompare(b.id));
function svg(tag,attrs={}){const e=document.createElementNS(NS,tag);for(const [k,v]of Object.entries(attrs))e.setAttribute(k,v);return e}
function show(id,line=null){current=byId.get(id)||null;if(!current)return;renderFiles();renderGraph();renderDetail(line)}
function renderFiles(){const root=$('files');root.replaceChildren();let last='';for(const f of visible()){if(f.group!==last){last=f.group;const h=document.createElement('div');h.className='group-title';h.textContent=groups[f.group][0];root.append(h)}const b=document.createElement('button');b.textContent=f.id;b.title=f.id;b.className=current?.id===f.id?'active':'';b.onclick=()=>show(f.id);root.append(b)}}
function renderDetail(line=null){if(!current)return;$('title').textContent=current.id;$('meta').textContent=`${groups[current.group][0]} · ${current.bytes.toLocaleString()} bytes · SHA-256 ${current.sha256}`;document.querySelectorAll('[data-tab]').forEach(x=>x.classList.toggle('active',x.dataset.tab===tab));const box=$('detail');box.replaceChildren();if(tab==='code'){const p=document.createElement('pre');current.source.split('\n').forEach((s,i)=>{const r=document.createElement('span');r.className='row'+(line===i+1?' focus':'');r.dataset.line=i+1;r.textContent=s+'\n';p.append(r)});box.append(p);if(line){const target=p.querySelector('.focus');target?.scrollIntoView({block:'center'})}}else{const list=document.createElement('div');list.className='list';if(tab==='symbols'){for(const sym of current.symbols){const b=document.createElement('button');b.textContent=`${sym.kind} · ${sym.name} · ${sym.line}행`;b.onclick=()=>{tab='code';renderDetail(sym.line)};list.append(b)}}else{for(const dep of current.dependencies){const b=document.createElement('button');b.textContent=`${dep.id} · import ${dep.lines.join(', ')}행`;b.onclick=()=>show(dep.id);list.append(b)}if(!current.dependencies.length)list.textContent='이 패키지 내부의 정적 import 연결이 없습니다.'}box.append(list)}}
function transform(){$('world').setAttribute('transform',`translate(${dx},${dy}) scale(${scale})`);$('hint').textContent=`${Math.round(scale*100)}% · 드래그 이동 · 휠 확대 · 노드 클릭`}
function fit(){const r=$('stage').getBoundingClientRect();scale=Math.max(.8,Math.min(1,(r.width-30)/width,(r.height-30)/height));dx=(r.width-width*scale)/2;dy=height*scale>r.height?15:(r.height-height*scale)/2;transform()}
function renderGraph(){const world=$('world');world.replaceChildren();const list=visible();const columns=group==='all'?Object.keys(groups):[group];const count=Math.max(1,...columns.map(g=>list.filter(f=>f.group===g).length));width=columns.length*290+25;height=Math.max(430,count*55+100);const coords=new Map();for(let c=0;c<columns.length;c++){const key=columns[c],x=20+c*290;const title=svg('text',{x:x+8,y:33,fill:groups[key][1],'font-size':17});title.textContent=groups[key][0];world.append(title);list.filter(f=>f.group===key).forEach((f,i)=>{const y=58+i*55;coords.set(f.id,[x,y]);const n=svg('g',{'class':'node'+(current?.id===f.id?' active':'')});const rect=svg('rect',{x,y,width:265,height:44,rx:7,fill:'#292929',stroke:groups[key][1],'stroke-opacity':.7});const label=svg('text',{x:x+10,y:y+27,fill:'#ededed','font-size':12});label.textContent=short(f.id.replace(/^satellite_studio_v4\//,''),33);n.append(rect,label);n.addEventListener('click',()=>show(f.id));world.append(n)})}if(current){for(const dep of current.dependencies){if(!coords.has(current.id)||!coords.has(dep.id))continue;const [ax,ay]=coords.get(current.id),[bx,by]=coords.get(dep.id);const p=svg('path',{d:`M${ax+265} ${ay+22} Q${(ax+bx+265)/2} ${Math.min(ay,by)-25} ${bx} ${by+22}`,stroke:'#8cbad6','stroke-width':2,fill:'none','pointer-events':'none'});world.insertBefore(p,world.firstChild)}}fit()}
document.querySelectorAll('[data-group]').forEach(b=>b.onclick=()=>{group=b.dataset.group;document.querySelectorAll('[data-group]').forEach(x=>x.classList.toggle('active',x===b));renderFiles();renderGraph()});
document.querySelectorAll('[data-tab]').forEach(b=>b.onclick=()=>{tab=b.dataset.tab;renderDetail()});
$('search').oninput=e=>{query=e.target.value.trim().toLowerCase();renderFiles();renderGraph()};
$('save').onclick=()=>{if(!current)return;const url=URL.createObjectURL(new Blob([current.source],{type:'text/plain;charset=utf-8'}));const a=document.createElement('a');a.href=url;a.download=current.id.replaceAll('/','_');a.click();setTimeout(()=>URL.revokeObjectURL(url),1000)};
for(const step of D.workflow){const b=document.createElement('button');b.textContent=step.label;b.onclick=()=>show(step.file);$('flow').append(b)}
$('fit').onclick=fit;$('plus').onclick=()=>{scale=Math.min(3,scale*1.25);transform()};$('minus').onclick=()=>{scale=Math.max(.1,scale/1.25);transform()};
const stage=$('stage');stage.onpointerdown=e=>{if(e.target.closest('.node'))return;drag=[e.clientX,e.clientY];stage.setPointerCapture(e.pointerId);stage.classList.add('dragging')};stage.onpointermove=e=>{if(!drag)return;dx+=e.clientX-drag[0];dy+=e.clientY-drag[1];drag=[e.clientX,e.clientY];transform()};stage.onpointerup=()=>{drag=null;stage.classList.remove('dragging')};stage.onwheel=e=>{e.preventDefault();scale=Math.max(.1,Math.min(3,scale*(e.deltaY<0?1.12:.89)));transform()};
window.SourceAtlas={data:D,show,setGroup:g=>{group=g;renderFiles();renderGraph()},state:()=>({selected:current?.id,group,tab})};
$('stats').textContent=`${D.files.length} Python 파일 · ${D.files.reduce((n,f)=>n+f.symbols.length,0).toLocaleString()} 정의 · V11 단일 소스 · 앱 보호용 컴파일 제외`;
renderFiles();renderGraph();
</script></body></html>'''


def build(destination: Path) -> dict:
    data = collect()
    payload = json.dumps(data, ensure_ascii=False, separators=(',', ':')).replace('<', '\\u003c').replace('\u2028', '\\u2028').replace('\u2029', '\\u2029')
    destination.write_text(HTML.replace('__DATA__', payload), encoding='utf-8')
    return {'files': len(data['files']), 'symbols': sum(len(f['symbols']) for f in data['files']),
            'bytes': destination.stat().st_size,
            'first_party_native_replaced_by_source': [n['name'] for n in data['native']]}


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser();parser.add_argument('output', type=Path)
    print(json.dumps(build(parser.parse_args().output), ensure_ascii=False, indent=2))
