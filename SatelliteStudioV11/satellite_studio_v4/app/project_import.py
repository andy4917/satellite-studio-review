"""Copy external projects into the V11 library without touching their originals."""
from __future__ import annotations
from datetime import datetime, timezone
from pathlib import Path
import json
import os
import re
import shutil
import uuid

from .library import default_project_root


def _is_link(path):
    return path.is_symlink() or (hasattr(path, 'is_junction') and path.is_junction())


def _within(path, parent):
    try: path.resolve().relative_to(parent.resolve()); return True
    except (OSError, ValueError): return False


def _read_project(path, content=None):
    try: data = json.loads(content.decode('utf-8-sig') if content is not None else path.read_text(encoding='utf-8-sig'))
    except (OSError, ValueError) as exc: raise ValueError('프로젝트 메타데이터를 읽을 수 없습니다.') from exc
    if not isinstance(data, dict) or data.get('schema_version') != 1:
        raise ValueError('지원하는 schema_version=1 프로젝트가 아닙니다.')
    for key in ('id', 'name'):
        if not isinstance(data.get(key), str) or not data[key].strip(): raise ValueError(f'프로젝트 {key}가 없습니다.')
    for key in ('datasets', 'runs', 'results'):
        if not isinstance(data.get(key), list): raise ValueError(f'프로젝트 {key} 목록이 올바르지 않습니다.')
    if not isinstance(data.get('insar_settings'), dict): raise ValueError('프로젝트 insar_settings가 올바르지 않습니다.')
    if data.get('module', 'insar') not in ('insar', 'moran', 'nisar'):
        raise ValueError('지원하지 않는 프로젝트 종류입니다.')
    return data


def _inventory(source):
    """Reject all links (including junctions), without following them outside source."""
    folders = []; files = []
    def failed(error): raise error
    for directory, children, filenames in os.walk(source, followlinks=False, onerror=failed):
        children.sort(); filenames.sort()
        current = Path(directory)
        if _is_link(current) or not _within(current, source): raise ValueError('링크/정션 프로젝트 폴더는 가져올 수 없습니다.')
        folders.append(current.relative_to(source))
        for name in children + filenames:
            candidate = current / name
            if _is_link(candidate) or not _within(candidate, source):
                raise ValueError(f'프로젝트 안의 링크/정션은 자동 복사하지 않습니다: {candidate.relative_to(source)}')
        for name in filenames:
            path = current / name; stat = path.stat()
            files.append((path.relative_to(source), stat.st_size, stat.st_mtime_ns))
    return folders, files


def _rewrite_text(value, source, target):
    # Match the complete root path, not similarly named sibling folders.
    variants = {str(source), source.as_posix(), str(source).replace('/', '\\')}
    for old in sorted(variants, key=len, reverse=True):
        new = target.as_posix() if '/' in old and '\\' not in old else str(target)
        expression = re.compile(re.escape(old) + r'(?=$|[\\/\s\"\'\],;])', re.IGNORECASE)
        value = expression.sub(lambda _match: new, value)
    return value


def _rewrite_json(value, source, target):
    if isinstance(value, str): return _rewrite_text(value, source, target)
    if isinstance(value, list): return [_rewrite_json(item, source, target) for item in value]
    if isinstance(value, dict):
        return {_rewrite_text(key, source, target): _rewrite_json(item, source, target) for key, item in value.items()}
    return value


def _relocate_file(path, source, target):
    if path.suffix.lower() not in ('.json', '.ini', '.cfg'): return
    original = path.read_bytes()
    if original.startswith((b'\xff\xfe', b'\xfe\xff')): encoding = 'utf-16'
    else: encoding = 'utf-8-sig' if original.startswith(b'\xef\xbb\xbf') else 'utf-8'
    try: text = original.decode(encoding)
    except UnicodeDecodeError:
        encoding = 'cp949'
        try: text = original.decode(encoding)
        except UnicodeDecodeError: return  # Non-text auxiliary file: preserve bytes.
    if path.suffix.lower() == '.json':
        try:
            data = json.loads(text)
            updated = _rewrite_json(data, source, target)
            if updated == data: return
            text = json.dumps(updated, ensure_ascii=False, indent=2)
        except ValueError: return  # Preserve unrelated non-JSON auxiliary files.
    else:
        updated = _rewrite_text(text, source, target)
        if updated == text: return
        text = updated
    path.write_text(text, encoding=encoding, newline='')


def _target_name(root, stem):
    stem = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', stem).strip(' .') or 'Imported project'
    # Keep imported paths reasonable even if a metadata title is extremely long.
    stem = stem[:100].rstrip(' .')
    candidate = root / stem; number = 2
    while candidate.exists(): candidate = root / f'{stem} ({number})'; number += 1
    return candidate


def _staging_directory(parent, prefix='.importing-'):
    """Reserve a short sibling name without reusing another copy's directory."""
    if prefix not in ('.importing-', '.studio-sync-'):
        raise ValueError('Invalid project staging prefix.')
    parent = Path(parent).resolve()
    for _ in range(128):
        candidate = parent / (prefix + uuid.uuid4().hex[:8])
        try:
            candidate.mkdir()  # Exclusive: collisions never share or erase files.
        except FileExistsError:
            continue
        return candidate
    raise FileExistsError('Could not reserve a unique project staging directory.')


def import_project(source_project_path, root=None) -> Path:
    """Return copied project.json only after a complete, successful staged import.

    All scientific binary files retain their exact bytes. Embedded HDF5 paths
    remain provenance of the original processing; JSON/CFG/INI working paths are
    relocated. Source modifications during copying abort instead of publishing a
    potentially inconsistent project.
    """
    supplied = Path(source_project_path).expanduser()
    if _is_link(supplied): raise ValueError('링크/정션을 프로젝트 원본으로 지정할 수 없습니다.')
    source_manifest = supplied / 'project.json' if supplied.is_dir() else supplied
    if source_manifest.name.lower() != 'project.json' or not source_manifest.is_file():
        raise ValueError('프로젝트 폴더 또는 project.json을 선택하세요.')
    if _is_link(source_manifest): raise ValueError('링크된 project.json은 가져올 수 없습니다.')
    source_manifest = source_manifest.resolve(); source = source_manifest.parent
    root = Path(root).expanduser() if root is not None else default_project_root()
    if _is_link(root): raise ValueError('V11 저장 위치는 링크/정션일 수 없습니다.')
    root = root.resolve()
    if _within(root, source) or _within(source, root):
        raise ValueError('원본과 V11 저장 위치는 서로 같은 폴더이거나 포함 관계일 수 없습니다.')
    original_manifest = source_manifest.read_bytes()
    data = _read_project(source_manifest, original_manifest)
    folders, files = _inventory(source)
    root.mkdir(parents=True, exist_ok=True)
    if _is_link(root): raise ValueError('V11 저장 위치는 링크/정션일 수 없습니다.')
    target = _target_name(root, source.name)
    staging = _staging_directory(root)
    if staging.parent.resolve() != root or not staging.name.startswith('.importing-'):
        raise ValueError('잘못된 임시 가져오기 경로입니다.')
    try:
        for relative in folders:
            destination = staging / relative
            if not _within(destination, staging): raise ValueError('가져오기 경로가 임시 폴더를 벗어났습니다.')
            destination.mkdir(parents=True, exist_ok=True)
        for relative, size, modified in files:
            src = source / relative; dst = staging / relative
            if _is_link(src) or not _within(src, source): raise ValueError('복사 중 원본 경로가 변경되었습니다.')
            shutil.copy2(src, dst)
        if _inventory(source) != (folders, files) or source_manifest.read_bytes() != original_manifest:
            raise ValueError('복사 중 원본 프로젝트가 변경되었습니다. 원본 해석을 마친 뒤 다시 가져오세요.')
        # The final path is selected before relocation; if another process claims
        # it meanwhile, fail safely rather than producing stale relocated paths.
        for relative, _, _ in files:
            _relocate_file(staging / relative, source, target)
        relocated = _rewrite_json(data, source, target)
        relocated['id'] = str(uuid.uuid4())
        relocated['application_version'] = '4.0.0'
        relocated['updated'] = datetime.now(timezone.utc).isoformat()
        if not isinstance(relocated.get('v4'), dict): relocated['v4'] = {}
        relocated['v4']['migrated_from'] = dict(project_path=str(source_manifest), project_id=data['id'],
            application_version=data.get('application_version', ''), copied_at=relocated['updated'],
            strategy='copy; JSON/CFG/INI internal paths relocated; scientific binary files unchanged')
        (staging / 'project.json').write_text(json.dumps(relocated, ensure_ascii=False, indent=2), encoding='utf-8')
        if target.exists() or target.parent.resolve() != root or not _within(target, root):
            raise ValueError('가져오기 대상 폴더가 변경되었습니다. 새로고침 후 다시 가져오세요.')
        staging.rename(target)
        return target / 'project.json'
    except Exception:
        # Verify the resolved absolute recursive-delete target immediately before
        # cleanup. Never remove the source or an arbitrary derived directory.
        resolved = staging.resolve()
        if staging.exists() and not _is_link(staging) and resolved.parent == root and resolved.name.startswith('.importing-'):
            shutil.rmtree(resolved)
        raise
