"""HyP3 input validation and isolated staging. Existing inputs are never edited."""
from __future__ import annotations
from pathlib import Path
import datetime
import json
import shutil
import re
import rasterio


from .input_check.scanner import scan as scan_source, fingerprint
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
    output = Path(output_root).resolve()
    source = Path(report['root']).resolve()
    if output == source or source in output.parents:
        raise ValueError('Choose an output folder outside the input folder.')
    output.mkdir(parents=True, exist_ok=True)
    run = output / datetime.datetime.now().strftime('analysis_%Y%m%d_%H%M%S_%f')
    run.mkdir()
    mapping = {}
    # Copy, not hard links: MintPy prep may write sidecar files or update metadata.
    for i, unw in enumerate(report['pairs']):
        parent = Path(unw).parent
        dest = run/'inputs_source'/f'pair_{i:04d}'
        dest.mkdir(parents=True)
        stem = Path(unw).name.removesuffix('_unw_phase.tif')
        for file in parent.iterdir():
            if not file.is_file() or not (file.name == stem+'.txt' or file.name.startswith(stem+'_')):
                continue
            # Never import stale MintPy sidecars from an earlier extent.
            if file.suffix.lower() not in ('.tif', '.txt'):
                continue
            if report.get('aoi') and file.suffix.lower()=='.tif':
                if str(file) not in {item['path'] for item in report['rasters']}:
                    continue
                crop_raster(file, dest/file.name, report['aoi'])
            else:
                shutil.copy2(file, dest/file.name)
            mapping[str(file)] = (dest/file.name).as_posix()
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
        'mintpy.load.connCompFile': f'{data}/*/*_conncomp.tif',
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
