"""Identify supplied data first, then apply format-specific read-only checks.
Execution support is reported independently from format recognition.
"""
from pathlib import Path
import re
import math
from .models import GridSpec, issue
from .grids import inspect_grids
from .network import check_network
from .identify import inventory, hyp3_name, pair_parts, companion_path

PRODUCT = re.compile(r'S1_(\d{6})_(IW[123])_(\d{8})_(\d{8})_(VV|HH)_INT\d{2}_[0-9A-F]{4}$')
REQUIRED = ('UTCtime', 'Azimuthlooks', 'Rangelooks', 'Earthradiusatnadir',
            'Spacecraftheight', 'Slantrangenear', 'Heading', 'Baseline', 'Unwrappingtype')


def fingerprint(paths):
    return {str(p): [Path(p).stat().st_size, Path(p).stat().st_mtime_ns] for p in sorted(set(paths))}


def scan(root, progress=None, cancelled=None):
    if not str(root).strip():
        raise ValueError('Select an input folder first.')
    base = Path(root).resolve()
    if not base.exists():
        raise ValueError('The input path does not exist.')
    detected = inventory(base, cancelled, progress)
    files = sorted(p for p in base.rglob('*.tif') if pair_parts(p)) if base.is_dir() else ([base] if pair_parts(base) else [])
    messages, groups, geometry, checked, grids = [], {}, {}, [], []
    archives = list(base.rglob('*.zip')) if base.is_dir() else ([base] if base.suffix.lower() == '.zip' else [])
    if not files:
        messages.append(issue('NO_SUPPORTED_PAIRS', 'No extracted interferogram pairs were found. See Detected Data for the actual data type.', base,
                              action='Extract the downloaded HyP3 InSAR products into a dedicated folder and check again. RTC, raw SLC and existing MintPy results are not accepted by this analysis workflow.'))
    if archives:
        messages.append(issue('ARCHIVES_NOT_CHECKED', f'{len(archives)} ZIP archives were not inspected.', base,
                              'WARNING', 'Extract archives into a separate input folder if they belong to this analysis.'))
    parents = set()
    for index, unw in enumerate(files):
        if cancelled and cancelled():
            raise ValueError('Data Check cancelled. No input files were changed.')
        if progress:
            progress(index + 1, len(files), unw.name)
        if unw.parent in parents:
            messages.append(issue('MULTIPLE_PAIRS_PER_FOLDER', 'Each pair must be in a separate folder.', unw))
        parents.add(unw.parent)
        stem = pair_parts(unw)[0]
        match = PRODUCT.fullmatch(stem)
        identified = hyp3_name(stem)
        pair = {'path': str(unw), 'dates': [], 'evidence': {}}
        metadata = unw.with_name(stem + '.txt')
        fields = {}
        if metadata.is_file():
            checked.append(metadata)
            try:
                if metadata.stat().st_size > 2_000_000:
                    raise ValueError('Metadata exceeds the 2 MB text-file limit.')
                for line in metadata.read_text(encoding='utf-8-sig').splitlines():
                    key, sep, value = line.partition(':')
                    if sep:
                        fields[key.replace(' ', '')] = value.strip()
                for key in REQUIRED:
                    if not fields.get(key):
                        messages.append(issue('MISSING_METADATA', f'MintPy HyP3 loader requires {key}.', metadata))
                    elif key != 'Unwrappingtype' and not math.isfinite(float(fields[key])):
                        raise ValueError(f'Non-finite {key}')
            except (OSError, UnicodeError, ValueError) as exc:
                messages.append(issue('INVALID_METADATA', str(exc), metadata))
        else:
            messages.append(issue('MISSING_FILE', 'Pair metadata text file is missing.', metadata))
        if match:
            burst, swath, date1, date2, pol = match.groups()
            pair['dates'] = [date1, date2]
            direction = fields.get('ReferencePassDirection', 'UNKNOWN').upper()
            second_direction = fields.get('SecondaryPassDirection', 'UNKNOWN').upper()
            if direction not in ('ASCENDING', 'DESCENDING') or second_direction != direction:
                messages.append(issue('ORBIT_DIRECTION', 'Both acquisition pass directions must be known and agree.', metadata))
            for key, date in [('ReferenceGranule', date1), ('SecondaryGranule', date2)]:
                expected = rf'S1_{burst}_{swath}_{date}T\d{{6}}_{pol}_.+-BURST'
                if not re.fullmatch(expected, fields.get(key, '')):
                    messages.append(issue('GRANULE_IDENTITY', f'{key} does not confirm the filename burst, swath, date and polarization.', metadata))
            identity = f'{burst} / {swath} / {pol} / {direction}'
            pair['evidence'] = {'product': stem, 'metadata': str(metadata), 'burst_id': burst,
                                'swath': swath, 'polarization': pol, 'direction': direction,
                                'relative_orbit': 'UNKNOWN (not inferred from absolute orbit)',
                                'reference_granule': fields.get('ReferenceGranule'),
                                'secondary_granule': fields.get('SecondaryGranule')}
        elif identified:
            pair['dates'] = identified['dates']
            direction = fields.get('ReferencePassDirection', 'UNKNOWN').upper()
            second_direction = fields.get('SecondaryPassDirection', 'UNKNOWN').upper()
            if direction not in ('ASCENDING', 'DESCENDING') or direction != second_direction:
                messages.append(issue('ORBIT_DIRECTION', 'Both acquisition pass directions must be known and agree.', metadata))
            orbit_values = []
            for prefix, date in zip(('Reference', 'Secondary'), pair['dates']):
                granule = fields.get(prefix+'Granule', '')
                if date not in granule:
                    messages.append(issue('GRANULE_DATE', f'{prefix} granule does not confirm the product acquisition date.', metadata))
                absolute = fields.get(prefix+'OrbitNumber', '')
                platform = granule[:3]
                if platform in ('S1A','S1B','S1C','S1D') and absolute.isdigit():
                    orbit = int(absolute)
                    offset = {'S1A':73, 'S1B':202, 'S1D':42}.get(platform, 172 if orbit <= 8018 else 99)
                    orbit_values.append(str((orbit-offset)%175+1))
            expected_orbit = identified['relative_orbit']
            if expected_orbit != 'UNKNOWN': orbit_values.append(str(int(expected_orbit)))
            if len(set(orbit_values)) > 1:
                messages.append(issue('RELATIVE_ORBIT', 'Reference, secondary or product relative orbits disagree.', metadata))
            relative_orbit = orbit_values[0] if orbit_values else 'UNKNOWN'
            if relative_orbit == 'UNKNOWN':
                messages.append(issue('UNKNOWN_ORBIT', 'Relative orbit could not be verified for this observation.', metadata, 'WARNING', 'Provide orbit metadata; compatibility is not fully determined.'))
            pair['evidence'] = {**identified, 'direction': direction, 'relative_orbit': relative_orbit,
                                'metadata': str(metadata), 'reference_granule': fields.get('ReferenceGranule'),
                                'secondary_granule': fields.get('SecondaryGranule')}
            identity = f"{identified['format']} / {identified['region']} / orbit {relative_orbit} / {identified['polarization']} / {direction}"
        else:
            identity = 'UNRESOLVED INTERFEROGRAM'
            messages.append(issue('UNSUPPORTED_PRODUCT', 'Interferogram-like raster detected, but its producer and observation identity could not be verified.', unw,
                                  action='Review Detected Data and supply the original product metadata. The data is not assumed to be a burst.'))
        pair['evidence']['format'] = identified['format'] if identified else 'Unresolved interferogram'
        pair['evidence']['processor'] = identified['processor'] if identified else 'UNKNOWN'
        pair['evidence']['range_looks'] = fields.get('Rangelooks', 'UNKNOWN')
        pair['evidence']['azimuth_looks'] = fields.get('Azimuthlooks', 'UNKNOWN')
        pair['evidence']['unwrapping_method'] = fields.get('Unwrappingtype', 'UNKNOWN')
        groups.setdefault(identity, []).append(pair)
        required_paths = [unw, companion_path(unw, '_corr')]
        # GAMMA products do not provide connected-component labels. Never invent
        # them or warn that a standard full-scene product is incomplete.
        components = companion_path(unw, '_conncomp')
        if components.is_file(): required_paths.append(components)
        # Geometry may accompany any one pair, as in the official MintPy guide.
        # Prefer the first available file, independently for each geometry role.
        for key, suffix in [('demFile', '_dem.tif'), ('incAngleFile', '_lv_theta.tif'), ('azAngleFile', '_lv_phi.tif')]:
            path = companion_path(unw, suffix[:-4])
            if path.exists():
                geometry.setdefault(key, str(path))
                required_paths.append(path)
        for path in required_paths:
            if not path.is_file():
                messages.append(issue('MISSING_FILE', 'Required raster is missing.', path))
                continue
            checked.append(path)
            try:
                grid = GridSpec.read(path)
                if grid.band_count != 1 or any(dtype.startswith('complex') for dtype in grid.dtypes):
                    raise ValueError('Expected a single-band real-valued raster.')
                grids.append(grid)
            except Exception as exc:
                messages.append(issue('UNREADABLE_RASTER', str(exc), path))
    if files and 'demFile' not in geometry:
        messages.append(issue('MISSING_DEM', 'No accompanying DEM was found. Include a DEM in at least one HyP3 product.', base))
    component_count = sum(companion_path(p, '_conncomp').is_file() for p in files)
    if files and 0 < component_count < len(files):
        messages.append(issue('OPTIONAL_COMPONENTS',
            f'Connected-component labels supplied for {component_count}/{len(files)} pairs. Full-scene GAMMA products normally omit these labels.', base,
            'WARNING', 'Inversion without component masking is supported. Component masking and label-based unwrapping correction require real labels; none are generated.'))
    summaries = []
    for identity, pairs in groups.items():
        conditions = {}
        for key in ('format','processor','burst_id','region','swath','polarization','direction','relative_orbit','range_looks','azimuth_looks','unwrapping_method'):
            values = sorted({str(p['evidence'].get(key, 'UNKNOWN')) for p in pairs})
            if values == ['UNKNOWN'] and key in ('region','burst_id'): continue
            conditions[key] = {'values': values, 'status': 'UNKNOWN' if any('UNKNOWN' in v for v in values) else 'MATCH' if len(values)==1 else 'MIXED'}
            if len(values)>1:
                messages.append(issue('MIXED_CONDITIONS', f'{key.replace("_", " ")} differs in {identity}: {", ".join(values)}', base,
                                      action='Separate incompatible processing conditions or regenerate consistent products.'))
        summaries.append({'identity': identity, 'pair_count': len(pairs), 'evidence': pairs[0]['evidence'],
                          'conditions': conditions, 'network': check_network(pairs)})
    if len(groups) > 1:
        messages.append(issue('MIXED_OBSERVATIONS', f'{len(groups)} observation groups detected. They will not be merged.', base,
                              action='Place one burst/swath/polarization/pass-direction group in its own input folder and check it again.'))
    for group in summaries:
        if group['network']['status'] != 'PASS':
            messages.append(issue('INVALID_NETWORK', f"Date network failed for {group['identity']}. See Network details.", base,
                                  action='Resolve duplicate, invalid or disconnected acquisition pairs before analysis.'))
    spatial = inspect_grids(grids)
    status = 'BLOCKED' if any(m['severity'] == 'ERROR' for m in messages) or spatial['status'] == 'BLOCKED' else (
        'READY' if spatial['status'] == 'EXACT_MATCH' else 'PREPROCESSING REQUIRED')
    dates = sorted({date for group in summaries for date in group['network']['dates']})
    analysis_support = 'ENABLED: extracted HyP3 full-scene / burst staging' if files and all(hyp3_name(pair_parts(p)[0]) for p in files) else 'NOT ENABLED for this input format in Data Input; recognition and checking do not imply execution support.'
    compatibility = 'PASS' if status == 'READY' else status
    if any(m['code'] == 'UNKNOWN_ORBIT' for m in messages) and compatibility == 'PASS': compatibility = 'UNDETERMINED'
    if not files:
        networks = [r for r in detected if r.get('network')]
        summaries = [{'identity': r['path'], 'pair_count': r['pair_count'], 'evidence': r.get('conditions', {}),
                      'network': r['network'], 'active_network': r.get('active_network'), 'conditions': {}} for r in networks]
        dates = sorted({d for r in networks for d in r['network']['dates']})
        compatibility = 'NOT CHECKED: no extracted interferograms; see detected stack networks when present.'
        if any(r['confidence'] == 'FAILED' for r in detected): status = 'BLOCKED'
        elif detected: status = 'RECOGNIZED / NOT RUNNABLE' if any(r['confidence'] not in ('CONTAINER ONLY','FAILED','NAME ONLY') for r in detected) else 'UNDETERMINED'
        messages = [m for m in messages if m['code'] != 'NO_SUPPORTED_PAIRS'] if detected else messages
        for r in networks:
            if r['network']['status'] != 'PASS' or (r.get('active_network') and r['active_network']['status'] != 'PASS'):
                status = 'BLOCKED'
                compatibility = 'NETWORK BLOCKED'
                messages.append(issue('STACK_NETWORK', 'The stored or active interferogram network fails connectivity/date checks.', r['path'], action='Review Date Network, including excluded pairs.'))
        spatial = {'status': 'NOT CHECKED', 'reason': 'This format has no extracted-pair grid adapter. Matching grids or scientific compatibility are not assumed.'}
    elif not analysis_support.startswith('ENABLED') and status == 'READY':
        status = 'RECOGNIZED / NOT RUNNABLE'
    if files and base.is_file() and status in ('READY','PREPROCESSING REQUIRED'):
        status = 'REVIEW REQUIRED'
        messages.append(issue('SELECT_PAIR_FOLDER', 'An individual interferogram was identified. Select its containing dataset folder to check the full network before analysis.', base, 'WARNING', 'Select the dataset folder, then run Data Check again.'))
    # Never silently ignore a different dataset or an unreadable file beside the selected pairs.
    other = [r for r in detected if not pair_parts(r['path']) and r.get('role') != 'auxiliary']
    if files and other:
        messages.append(issue('ADDITIONAL_DATA', f'{len(other)} additional data files or archives were detected outside the pair checks.', base, 'WARNING', 'Review Detected Data. Use a dedicated input folder to establish whether every supplied product belongs to this analysis.'))
        if status == 'READY': status = 'REVIEW REQUIRED'
    # MintPy verifies its loader and processing steps. Spatial incompatibilities
    # must remain blocking because its loader can stack equal-sized rasters with
    # different georeferencing without reporting an error.
    if files:
        incompatible_codes = {'MIXED_OBSERVATIONS', 'MIXED_CONDITIONS', 'RELATIVE_ORBIT'}
        for message in messages:
            if message['code'] in incompatible_codes:
                message['basis'] = 'Incompatible observation or processing metadata'
            else:
                message['severity'] = 'WARNING'
                message['basis'] = 'Studio observation; not a MintPy execution verdict'
        incompatible = any(message['severity'] == 'ERROR' for message in messages)
        if incompatible or spatial['status'] not in ('EXACT_MATCH', 'CROP_ONLY'):
            status = 'BLOCKED'
        elif spatial['status'] == 'CROP_ONLY':
            status = 'PREPROCESSING REQUIRED'
        else:
            status = 'READY'
        compatibility = 'NOT TESTED IN MINTPY'
        analysis_support = 'ENABLED: HyP3 working-copy validation with the installed MintPy loader'
        if base.is_file():
            # A single selected file is a valid one-pair input, not a claim that
            # its containing acquisition series was completely inventoried.
            messages.append(issue('SINGLE_PAIR_SCOPE', 'Only the selected pair will be tested.', base, 'WARNING'))
        spatial['reason'] += ' Working rasters must share one spatial grid before MintPy validation.'
    return {'schema_version': 3, 'engine_validation': 'NOT RUN', 'detected_data': detected, 'compatibility': compatibility, 'analysis_support': analysis_support, 'root': str(base), 'status': status, 'groups': summaries,
            'messages': messages, 'grid': spatial, 'rasters': [g.to_dict() for g in grids],
            'verification_scope': 'Read-only metadata, raster headers and first/last pixel reads. Not a full corruption, phase-quality or scientific-validity check. ZIP member names are inventoried; payloads are not checked. No cropping or resampling is performed.',
            'pairs': [str(p) for p in files], 'geometry': geometry, 'dates': dates, 'component_count': component_count,
            'count': len(files) if files else sum(g['pair_count'] for g in summaries), 'bytes': sum(p.stat().st_size for parent in parents for p in parent.rglob('*') if p.is_file()),
            'width': spatial.get('width', 0), 'height': spatial.get('height', 0),
            'fingerprint': fingerprint(checked)}
