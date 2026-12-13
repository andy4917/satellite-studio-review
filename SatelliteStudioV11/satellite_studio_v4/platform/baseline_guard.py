"""Block the observed MintPy least-squares failure, without quality thresholds."""
import math
from pathlib import Path
import h5py
import numpy as np
from satellite_studio_v4.core.input_check.identify import pair_parts

def metadata_errors(report):
    errors = []
    for unw in (report or {}).get('pairs', []):
        path = Path(unw).with_name(pair_parts(unw)[0]+'.txt')
        try:
            fields = dict((k.replace(' ', ''), v.strip()) for line in path.read_text(encoding='utf-8-sig').splitlines()
                          for k, sep, v in [line.partition(':')] if sep)
            value = float(fields['Baseline'])
            if not math.isfinite(value):
                raise ValueError('Baseline is not a finite number')
        except (OSError, UnicodeError, ValueError, KeyError) as exc:
            errors.append(dict(file=str(path), message=f'Baseline unavailable for MintPy inversion: {exc}'))
    return errors

def stack_errors(folder):
    path = Path(folder)
    if not path.is_file():path=path/'inputs/ifgramStack.h5'
    if not path.is_file():
        return []
    with h5py.File(path, 'r') as stream:
        if 'bperp' not in stream:
            return [dict(file=str(path),message='Loaded stack has no perpendicular baseline dataset (bperp).')]
        values = stream['bperp'][:]
        kept = stream['dropIfgram'][:] if 'dropIfgram' in stream else np.ones(values.shape, dtype=bool)
        dates = stream['date'][:] if 'date' in stream else None
        errors = []
        for i in np.flatnonzero(~np.isfinite(values) & kept):
            pair = ' / '.join(x.decode() for x in dates[i]) if dates is not None else str(i)
            errors.append(dict(file=str(path),message=f'{pair}: bperp is {values[i]}; MintPy baseline least squares cannot run.'))
        return errors

def message(errors):
    return ('ANALYSIS BLOCKED — invalid baseline metadata\n'+
            '\n'.join(e['message']+'\n'+e['file'] for e in errors[:3])+
            (f'\n{len(errors)} affected products.' if len(errors)>3 else '')+
            '\nObtain corrected product metadata from the provider, then Check Data and Validate again. '
            'Values are not replaced and pairs are not silently removed.')
