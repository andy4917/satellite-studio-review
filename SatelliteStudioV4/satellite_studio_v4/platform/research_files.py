"""Download accounting and safe extraction; never declares MintPy readiness."""
from pathlib import Path, PurePosixPath
import hashlib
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

def verify_file(path, expected=-1, md5=None, file_kind=None):
    path=Path(path)
    size=path.stat().st_size
    if expected>=0 and size!=expected:raise ValueError(f'Incomplete download: {size} / {expected} bytes')
    if not size:raise ValueError('Downloaded file is empty')
    digest=hashlib.sha256();provider_digest=hashlib.md5(usedforsecurity=False)
    with path.open('rb') as stream:
        header=stream.read(512);stream.seek(0)
        if file_kind and (b'<html' in header.lower() or b'<!doctype html' in header.lower()):
            raise ValueError('The server returned a web/login page, not product data. Sign in via Search / Processing, then Retry.')
        for chunk in iter(lambda:stream.read(4*1024*1024),b''):digest.update(chunk);provider_digest.update(chunk)
    if md5 and provider_digest.hexdigest().lower()!=md5.lower():raise ValueError('ASF checksum mismatch. Retry this product.')
    if file_kind=='tiff' and header[:4] not in (b'II*\x00',b'MM\x00*',b'II+\x00',b'MM\x00+'):
        raise ValueError('Server response is not a TIFF burst. Sign in or retry the product.')
    if file_kind=='xml':
        import xml.etree.ElementTree as ET
        if ET.parse(path).getroot().tag.lower().endswith('html'):raise ValueError('Server returned an HTML page instead of burst XML.')
    if path.suffix.lower()=='.zip':
        with zipfile.ZipFile(path) as archive:
            bad=archive.testzip()
            if bad:raise ValueError('ZIP integrity check failed: '+bad)
    return dict(size=size,sha256=digest.hexdigest())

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
