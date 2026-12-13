"""Collect the installed dependencies' own notice files without modifying them."""
from pathlib import Path
import importlib.metadata as md
import json
ROOT=Path(__file__).resolve().parent

def main():
 out=ROOT/'third_party_licenses';out.mkdir(exist_ok=True)
 records=[]
 for dist in md.distributions():
  name=dist.metadata.get('Name','unknown');version=dist.version;files=[]
  for f in dist.files or []:
   if any(p in str(f).lower() for p in ('license','licence','copying','copyright','notice')) and not str(f).lower().endswith(('.py','.pyc','.pyd','.dll','.exe')):
    src=Path(dist.locate_file(f))
    if not src.is_file() or src.stat().st_size>2_000_000:continue
    dest=out/name/str(f).replace('..','parent').replace('\\','_').replace('/','_')
    dest.parent.mkdir(exist_ok=True);dest.write_bytes(src.read_bytes());files.append(dest.relative_to(out).as_posix())
  records.append(dict(name=name,version=version,declared_license=dist.metadata.get('License-Expression') or dist.metadata.get('License',''),files=files))
 (out/'index.json').write_text(json.dumps(records,ensure_ascii=False,indent=2),encoding='utf-8')
 print('Dependency notices:',len(records),'distributions',sum(len(r['files']) for r in records),'files')
if __name__=='__main__':main()
