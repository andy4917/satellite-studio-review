"""Readable display names. Actual filenames and the paths used to open them stay intact."""
from pathlib import Path
import re

LABELS = {
    'velocity': 'Ground Motion Rate (Line of Sight)',
    'velocitystd': 'Motion Rate Uncertainty',
    'timeseries': 'Displacement Over Time',
    'timeseries_demerr': 'Displacement Over Time — Elevation Error Corrected',
    'timeseriesresidual': 'Remaining Time-Series Error',
    'timeseriesresidual_ramp': 'Remaining Error — Spatial Trend Removed',
    'avgphasevelocity': 'Average Phase-Based Motion Rate',
    'avgspatialcoh': 'Average Interferogram Coherence (Signal Quality)',
    'temporalcoherence': 'Time-Series Consistency (Temporal Coherence)',
    'masktempcoh': 'Reliable Time-Series Pixels',
    'maskconncomp': 'Connected Valid Pixels',
    'mask': 'Selected Valid Pixels',
    'demerr': 'Estimated Elevation Model Error',
    'geometrygeo': 'Terrain and Satellite Viewing Geometry',
    'geometryradar': 'Terrain and Viewing Geometry (Radar Grid)',
    'ifgramstack': 'Input Interferograms (Paired Satellite Observations)',
    'numinvifgram': 'Number of Observations Used per Pixel',
    'numtrinonzerointambiguity': 'Phase-Consistency Failures per Pixel',
    'rms_timeseriesresidual_ramp': 'Residual Error by Date',
    'network': 'Connections Between Observation Dates',
    'coherencematrix': 'Signal Quality Between Observation Dates',
    'coherencespatialavg': 'Average Signal Quality for Each Interferogram',
    'bperp': 'Satellite Orbit Separation',
    'reference_date': 'Selected Reference Date',
    'excludedate': 'Excluded Observation Dates',
}


def result_label(path):
    stem = Path(path).stem
    key = stem.lower()
    if key.startswith('geo_'):
        return 'Map Coordinates — ' + result_label(stem[4:] + Path(path).suffix)
    if key in LABELS:
        return LABELS[key]
    # Do not infer scientific meaning for unknown/user-generated outputs.
    readable = re.sub(r'(?<=[a-z])(?=[A-Z])', ' ', stem).replace('_', ' ').strip()
    kind = {'.h5': 'Data', '.he5': 'Data', '.tif': 'Map', '.tiff': 'Map',
            '.png': 'Figure', '.pdf': 'Report', '.txt': 'Text', '.csv': 'Table'}.get(Path(path).suffix.lower(), 'Result')
    return f'{kind}: {readable}'
