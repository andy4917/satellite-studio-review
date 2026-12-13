"""Download accounting and safe extraction; never declares MintPy readiness."""
from pathlib import Path, PurePosixPath
import hashlib
import json
import os
import re
import shutil
import stat
import zipfile

def unique_file(folder, name):
    folder=Path(folder).resolve();folder.mkdir(parents=True,exist_ok=True)
    name=re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', Path(name.replace('\\','/')).name).strip(' .') or 'download'
    if name.split('.')[0].upper() in {'CON','PRN','AUX','NUL',*[f'{p}{i}' for p in ('COM','LPT') for i in range(1,10)]}:name='_'+name
    path=folder/name;i=1
    while path.exists():path=folder/f'{Path(name).stem}_{i}{Path(name).suffix}';i+=1
    return path

def read_download_journal(path):
    def invalid_number(_):
        raise ValueError('다운로드 기록에 유효하지 않은 숫자가 있습니다.')
    try:
        records=json.loads(path.read_text(encoding='utf-8-sig'),parse_constant=invalid_number)
    except FileNotFoundError:
        return []
    if not isinstance(records,list):
        raise ValueError('다운로드 기록 목록 형식이 잘못되었습니다.')
    ids=set()
    for row in records:
        if (not isinstance(row,dict)
                or any(not isinstance(row.get(key),str) or not row[key] for key in ('id','name','status','path'))
                or row['id'] in ids
                or any(key in row and type(row[key]) is not int for key in ('received','total'))
                or not isinstance(row.get('error',''),str)
                or any(row.get(key) is not None and not isinstance(row[key],str)
                       for key in ('extracted','destination','sha256','catalog_url','result_id','search_aoi'))
                or not isinstance(row.get('previous_attempts',[]),list)):
            raise ValueError('다운로드 기록에 잘못된 항목 또는 중복 ID가 있습니다.')
        ids.add(row['id'])
    return records


def extracted_source(record):
    """A previously extracted product can survive deletion of its verified ZIP."""
    if (record.get('status') not in ('Extracted','Missing') or not record.get('sha256')
            or not record.get('extracted')):
        return None
    folder=Path(record['extracted'])
    try:
        if folder.is_dir() and next(folder.iterdir(),None) is not None:
            return folder
    except OSError:
        return None
    return None


def verify_file(path, expected=-1, md5=None, file_kind=None, *, check=None):
    path=Path(path)
    info=path.stat()
    size=info.st_size
    if expected>=0 and size!=expected:raise ValueError(f'Incomplete download: {size} / {expected} bytes')
    if not size:raise ValueError('Downloaded file is empty')
    digest = hashlib.sha256()
    provider_digest = hashlib.md5(usedforsecurity=False) if md5 else None
    with path.open('rb') as stream:
        header=stream.read(512);stream.seek(0)
        if file_kind and (b'<html' in header.lower() or b'<!doctype html' in header.lower()):
            raise ValueError('The server returned a web/login page, not product data. Sign in via Search / Processing, then Retry.')
        for chunk in iter(lambda:stream.read(4*1024*1024),b''):
            if check:check()
            digest.update(chunk)
            if provider_digest is not None:
                provider_digest.update(chunk)
    if provider_digest is not None and provider_digest.hexdigest().lower()!=md5.lower():raise ValueError('ASF checksum mismatch. Retry this product.')
    if file_kind=='tiff' and header[:4] not in (b'II*\x00',b'MM\x00*',b'II+\x00',b'MM\x00+'):
        raise ValueError('Server response is not a TIFF burst. Sign in or retry the product.')
    if file_kind=='xml':
        import xml.etree.ElementTree as ET
        if ET.parse(path).getroot().tag.lower().endswith('html'):raise ValueError('Server returned an HTML page instead of burst XML.')
    if path.suffix.lower()=='.zip':
        with zipfile.ZipFile(path) as archive:
            for entry in archive.infolist():
                if check:check()
                try:
                    with archive.open(entry) as member:
                        while member.read(1024*1024):
                            if check:check()
                except zipfile.BadZipFile as exc:
                    raise ValueError('ZIP integrity check failed: '+entry.filename) from exc
    if check:check()
    if path.stat().st_mtime_ns!=info.st_mtime_ns:raise ValueError('File changed during verification. Retry this product.')
    return dict(size=size,sha256=digest.hexdigest(),verified_mtime_ns=info.st_mtime_ns)

def extract_products(paths, destination):
    """New directory per archive, exclusive outputs, no path escape or source mutation."""
    destination=Path(destination).resolve();destination.mkdir(parents=True,exist_ok=True)
    outputs=[]
    for source in map(Path,paths):
        if source.suffix.lower()!='.zip':continue
        folder=unique_file(destination,source.stem)
        temporary=unique_file(destination,source.stem+'.extracting')
        temporary.mkdir()
        try:
            with zipfile.ZipFile(source) as archive:
                names=set()
                for entry in archive.infolist():
                    name=entry.filename.replace('\\','/')
                    parts=PurePosixPath(name).parts
                    if not parts or name.startswith('/') or any(p in ('..','.') or ':' in p or p.endswith((' ','.')) for p in parts):
                        raise ValueError('Unsafe archive path: '+name)
                    if stat.S_ISLNK(entry.external_attr>>16):raise ValueError('Archive symlinks are not supported')
                    target=temporary.joinpath(*parts).resolve()
                    if not target.is_relative_to(temporary):raise ValueError('Archive path leaves extraction folder')
                    if str(target).casefold() in names:raise ValueError('Duplicate archive entry: '+name)
                    names.add(str(target).casefold())
                for entry in archive.infolist():
                    target=temporary.joinpath(*PurePosixPath(entry.filename.replace('\\','/')).parts)
                    if entry.is_dir():target.mkdir(parents=True,exist_ok=True);continue
                    target.parent.mkdir(parents=True,exist_ok=True)
                    with archive.open(entry) as src, target.open('xb') as dst:shutil.copyfileobj(src,dst,1024*1024)
            temporary.rename(folder)
            outputs.append(str(folder))
        except Exception:
            # Retain the partial folder for diagnosis; it is never sent to Data Input.
            raise
    if not outputs:raise ValueError('No completed ZIP products selected. Choose ZIP products or an already extracted input folder.')
    return outputs
