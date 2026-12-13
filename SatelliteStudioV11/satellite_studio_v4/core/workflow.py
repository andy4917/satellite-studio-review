"""HyP3 input validation and isolated staging. Existing inputs are never edited."""
from __future__ import annotations
from pathlib import Path
import datetime
import json
import os
import shutil
import re
import rasterio


from .input_check.scanner import scan as scan_source, fingerprint
from .input_check.identify import pair_parts
from .area import apply_area, crop_raster

def scan(root, progress=None, cancelled=None, selection=None):
    return apply_area(scan_source(root, progress, cancelled), selection, cancelled)


def validate_reference_date(report, value, extra=''):
    if value is None:
        return
    if value not in ('auto', 'no') and value not in report.get('dates', []):
        raise ValueError('The reference date is not an acquisition date in the checked input data.')
    for line in extra.splitlines():
        key, sep, val = line.split('#', 1)[0].partition('=')
        if sep and key.strip() == 'mintpy.reference.date' and val.strip() != value:
            raise ValueError('Reference date conflicts with Advanced Settings. Set it in the Reference Date field only.')


def stage(report: dict, output_root: str, coherence: float, memory: float, extra: str, reference_date=None) -> dict:
    validate_reference_date(report, reference_date, extra)
    if report.get('status') != 'READY' or not report.get('analysis_support', '').startswith('ENABLED'):
        raise ValueError('Data Check must be READY before analysis. Open the check report for required actions.')
    current = scan(report['root'], selection=report.get('aoi'))
    if current['status'] != 'READY' or current['fingerprint'] != report.get('fingerprint') or current['pairs'] != report['pairs']:
        raise ValueError('Input data changed or no longer passes validation. Run Data Check again.')
    if 'rasters' in current and 'demFile' not in current.get('geometry', {}):
        raise ValueError('HyP3 DEM이 없습니다. 간섭쌍 중 하나 이상에 DEM을 포함해 내려받고 다시 검사하세요.')
    settings = {}
    for line in extra.splitlines():
        key, sep, value = line.split('#', 1)[0].partition('=')
        if sep: settings[key.strip()] = value.strip()
    # This HyP3 staging path can supply phase/correlation/geometry but no ionStack.
    # Reject early, before copying a large input tree or running a doomed inversion.
    if settings.get('mintpy.ionosphericDelay.method', '').lower() == 'split_spectrum':
        raise ValueError('HyP3 기본 입력에는 ionStack.h5가 없습니다. 전리층 보정을 끄거나 별도 전리층 자료를 갖춘 MintPy 작업을 사용하세요.')
    needs_components = (
        settings.get('mintpy.networkInversion.maskDataset') == 'connectComponent'
        or settings.get('mintpy.unwrapError.method') in ('bridging', 'phase_closure', 'bridging+phase_closure'))
    if needs_components and current.get('component_count', 0) != len(current['pairs']):
        raise ValueError('선택한 연결영역 마스크 또는 추가 언래핑 보정에는 모든 간섭쌍의 실제 conncomp 파일이 필요합니다. '
                         'HyP3 전체 장면 GAMMA 제품은 이 파일을 제공하지 않습니다. 설정을 검토하세요. 설정은 자동 변경하지 않습니다.')
    output = Path(output_root).resolve()
    source = Path(report['root']).resolve()
    if output == source or source in output.parents:
        raise ValueError('Choose an output folder outside the input folder.')
    run = output / datetime.datetime.now().strftime('analysis_%Y%m%d_%H%M%S_%f')
    mapping = {}
    checked_rasters = {item['path'] for item in report.get('rasters', [])}
    planned = []
    for i, unw in enumerate(report['pairs']):
        parent = Path(unw).parent
        dest = run/'inputs_source'/f'pair_{i:04d}'
        stem, variant = pair_parts(unw)
        for file in parent.iterdir():
            if not file.is_file() or not (file.name == stem+'.txt' or file.name.startswith(stem+'_')):
                continue
            # Never import stale MintPy sidecars from an earlier extent.
            if file.suffix.lower() not in ('.tif', '.txt'):
                continue
            target_name = file.name
            if file.suffix.lower() == '.tif':
                # Keep only the selected original/clip variant and normalize its
                # suffix in isolated working copies. Original files stay intact.
                if variant:
                    if not target_name.endswith(variant+'.tif'): continue
                    target_name = target_name[:-len(variant+'.tif')]+'.tif'
                elif target_name.endswith(('_clip.tif','_clipped.tif')):
                    continue
            if report.get('aoi') and file.suffix.lower()=='.tif':
                if checked_rasters and str(file) not in checked_rasters:
                    continue
            planned.append((file, dest/target_name))
    if os.name == 'nt':
        too_long = next((target for _, target in planned if len(str(target)) >= 260), None)
        if too_long is not None:
            raise OSError('저장 경로가 Windows 경로 길이 제한(260자)에 도달합니다. '
                          '출력 폴더를 더 짧은 경로로 선택한 뒤 다시 MintPy 검증을 실행하세요.\n'
                          f'예정된 파일 경로 ({len(str(too_long))}자): {too_long}')
    output.mkdir(parents=True, exist_ok=True)
    run.mkdir()
    # Copy, not hard links: MintPy prep may write sidecar files or update metadata.
    for file, target in planned:
        target.parent.mkdir(parents=True, exist_ok=True)
        if report.get('aoi') and file.suffix.lower() == '.tif':
            crop_raster(file, target, report['aoi'])
        else:
            shutil.copy2(file, target)
        mapping[str(file)] = target.as_posix()
    final_check = scan(str(run/'inputs_source'))
    if final_check['status'] != 'READY':
        raise ValueError('Copied inputs did not pass Data Check. Analysis was not started.')
    if report.get('aoi'):
        area = report['aoi']
        if final_check['width'] != area['width'] or final_check['height'] != area['height'] or any(abs(a-b)>max(final_check['grid']['resolution'])*1e-6 for a,b in zip(final_check['grid']['common_bounds'], area['bounds'])):
            raise ValueError('Cropped output does not match the saved area.')
        (run/'selected_area.json').write_text(json.dumps(area, indent=2), encoding='utf-8')
    (run/'prepared_data_check.json').write_text(json.dumps(final_check, indent=2), encoding='utf-8')
    data = (run/'inputs_source').as_posix()
    options = {
        'mintpy.load.processor': 'hyp3',
        'mintpy.load.unwFile': f'{data}/*/*_unw_phase.tif',
        'mintpy.load.corFile': f'{data}/*/*_corr.tif',
        # MintPy 1.6.4 indexes each loaded dataset list by interferogram index.
        # A partial optional label list crashes even when masking is disabled.
        'mintpy.load.connCompFile': f'{data}/*/*_conncomp.tif' if report.get('component_count', 0) == len(report['pairs']) else 'no',
        **{f'mintpy.load.{k}': mapping[v] for k, v in report['geometry'].items() if v in mapping},
        'mintpy.compute.maxMemory': str(memory), 'mintpy.compute.cluster': 'none',
        'mintpy.plot': 'no',
        'mintpy.troposphericDelay.method': 'no', 'mintpy.unwrapError.method': 'no',
    }
    if coherence is not None:
        options.update({'mintpy.network.coherenceBased':'yes', 'mintpy.network.minCoherence':str(coherence)})
    for line in extra.splitlines():
        clean = line.split('#', 1)[0].strip()
        if not clean:
            continue
        key, sep, val = clean.partition('=')
        key, val = key.strip(), val.strip()
        if not sep or not key.startswith('mintpy.') or key.startswith('mintpy.load.'):
            raise ValueError('Use mintpy.* = value for extra settings. Input path options cannot be changed here.')
        options[key] = val
    if reference_date is not None:
        options['mintpy.reference.date'] = reference_date
    config = run/'studio.cfg'
    config.write_text('\n'.join(f'{k} = {v}' for k, v in options.items())+'\n', encoding='utf-8')
    (run/'source_manifest.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    return {'cwd': str(run), 'config': str(config)}
