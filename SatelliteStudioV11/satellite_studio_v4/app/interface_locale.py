"""Static translations for application-owned labels and formatted captions."""
import json
import re
from functools import lru_cache
from pathlib import Path

def locale_directory():
    import sys
    root = Path(sys._MEIPASS) if getattr(sys,'frozen',False) else Path(__file__).resolve().parents[2]
    return root/'assets/locale'

@lru_cache(maxsize=1)
def _catalog():
    data=json.loads((locale_directory()/'interface.json').read_text(encoding='utf8'))
    ko_en=data['ko_en']
    en_ja=data['en_ja']
    en_ko={e:k for k,e in ko_en.items() if e!=k and len(e)>2}
    patterns=[]
    for parts in data['templates']:
        if sum(len(t.strip()) for t in parts if t)<4 or not any(t is None for t in parts):continue
        regex=''.join(re.escape(t) if t is not None else '(.+?)' for t in parts)
        patterns.append((parts[0] or '',parts[-1] or '',re.compile(regex),parts))
    return ko_en,en_ko,en_ja,patterns

def catalog_text(value,code):
    ko_en,en_ko,en_ja,patterns=_catalog()
    key=value.strip()
    if not key:return None
    def lookup(k):
        if code=='ko':return en_ko.get(k)
        english=ko_en.get(k,k)
        return en_ja.get(english) if code=='ja' else ko_en.get(k)
    result=lookup(key)
    if result:return value.replace(key,result,1)
    if code=='ko' or not re.search('[가-힣]',value):return None
    for prefix,suffix,pattern,parts in patterns:
        if not value.startswith(prefix) or not value.endswith(suffix):continue
        match=pattern.fullmatch(value)
        if not match:continue
        fields=iter(match.groups())
        chunks=[]
        for part in parts:
            if part is None:chunks.append(next(fields))
            elif part.strip():chunks.append(part.replace(part.strip(),lookup(part.strip()) or part.strip(),1))
            else:chunks.append(part)
        return ''.join(chunks)
    return None
