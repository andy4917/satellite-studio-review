"""Reject an AOI only when every input unwrapped-phase raster has no samples."""
from pathlib import Path
from satellite_studio_v4.core.input_check.identify import pair_parts


def all_phase_windows_empty(report):
    if not report or not report.get('aoi'):
        return False
    phase = {str(Path(item['path']).resolve()) for item in report.get('rasters', [])
             if pair_parts(item.get('path', ''))}
    if not phase:
        return False
    empty = {str(Path(message['file']).resolve()) for message in report.get('messages', [])
             if message.get('code') == 'EMPTY_AREA_DATA' and message.get('file')}
    return phase.issubset(empty)


def block_empty_phase(report):
    if not all_phase_windows_empty(report):
        return False
    report['status'] = 'BLOCKED'
    report['area_check'] = 'Every unwrapped-phase input has no finite unmasked samples in the selected area.'
    if not any(m.get('code') == 'ALL_PHASE_WINDOWS_EMPTY' for m in report['messages']):
        report['messages'].append(dict(code='ALL_PHASE_WINDOWS_EMPTY', severity='ERROR',
            message=report['area_check'], file=report.get('root', ''),
            action='Choose an area covered by the unwrapped-phase inputs and run Check Data again.'))
    return True
