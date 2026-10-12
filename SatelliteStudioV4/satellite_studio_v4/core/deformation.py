"""Relative vertical estimates under the explicit zero-horizontal-motion assumption.

MintPy enu2los uses motion toward the sensor as positive and upward motion as
positive: dLOS = dUp*cos(incidence) when dEast = dNorth = 0.
These are display calculations; source files and analysis inputs are never changed.
"""
from pathlib import Path
import numpy as np
from . import terrain

FACTORS={'m':1.,'cm':.01,'mm':.001}


def eligibility(info,dataset):
    if (str(info.attrs.get('FILE_TYPE',''))!='timeseries' or dataset!='timeseries'
            or len(info.shapes[dataset])!=3):
        return 'Open a MintPy displacement time series. A velocity (m/year) is not a height change.'
    if str(info.attrs.get('UNIT','')).lower() not in FACTORS:
        return 'A displacement unit of m, cm or mm is required for the vertical estimate.'
    if len(info.dates)!=info.shapes[dataset][0]:
        return 'Acquisition dates are required to select the deformation reference.'
    return ''


def vertical_change(current,reference,incidence):
    current,reference,incidence=(np.asarray(a,dtype='float64') for a in (current,reference,incidence))
    if current.shape!=reference.shape or current.shape!=incidence.shape:
        raise ValueError('Displacement, reference and incidence grids must match.')
    good=np.isfinite(current)&np.isfinite(reference)&np.isfinite(incidence)&(incidence>=0)&(incidence<90)
    up=np.full(current.shape,np.nan,dtype='float64')
    up[good]=(current[good]-reference[good])/np.cos(np.deg2rad(incidence[good]))
    return up


def load_basis(info,dataset,base,reference):
    reason=eligibility(info,dataset)
    if reason:raise ValueError(reason)
    if reference not in range(len(info.dates)):raise ValueError('Select a valid reference acquisition date.')
    errors=[]
    for path in dict.fromkeys([base['dem'],*terrain.dem_candidates(info)]):
        if Path(path).suffix.lower() not in ('.h5','.he5','.hdf5'):continue
        try:
            geometry,_=terrain.matching_dem(info,dataset,path)
            if geometry.shapes.get('incidenceAngle')!=info.shapes[dataset][-2:]:
                raise ValueError('Missing aligned incidenceAngle dataset.')
            # MintPy geometry incidenceAngle has the documented degrees-from-vertical contract.
            if str(geometry.attrs.get('FILE_TYPE'))!='geometry':
                raise ValueError('Incidence angles must come from MintPy geometry metadata.')
            incidence=terrain.read_samples(geometry,'incidenceAngle',0,base['step'])
            return {'incidence':incidence,'reference_values':terrain.read_samples(info,dataset,reference,base['step']),
                    'geometry':str(path),'reference_index':reference}
        except (ValueError,OSError) as exc:errors.append(str(exc))
    raise ValueError('No aligned MintPy incidence angles for the vertical estimate. '+ '; '.join(errors[:2]))


def apply(base,info,dataset,basis,gain=1.):
    if not np.isfinite(gain) or gain<=0:raise ValueError('Display gain must be positive and finite.')
    factor=FACTORS[str(info.attrs['UNIT']).lower()]
    los=(base['values'].astype('float64')-basis['reference_values'])*factor
    up=vertical_change(base['values'].astype('float64')*factor,basis['reference_values'].astype('float64')*factor,basis['incidence'])
    xyz=base['xyz'].copy();xyz[:,:,2]+=up*gain
    return {**base,'base_xyz':base['xyz'],'xyz':xyz,'values':up,'delta_up':up,'los_change':los,
            'incidence':basis['incidence'],'unit':'m','dataset':'Estimated vertical change',
            'source_dataset':dataset,'deformed':True,'display_gain':float(gain),
            'reference_date':info.dates[basis['reference_index']],'current_date':info.dates[base['index']],
            'geometry':basis['geometry'],'assumption':'Horizontal motion = 0; upward positive',
            'height_interpretation':'Baseline DEM + estimated relative change. DEM epoch is not established by this calculation.'}


def physical_export(payload):
    """Export physical model coordinates regardless of visual displacement/height scale."""
    if not payload.get('deformed'):return payload
    xyz=payload['base_xyz'].copy();xyz[:,:,2]+=payload['delta_up']
    return {**payload,'xyz':xyz,'display_gain':1.,'export_note':'Unexaggerated vertical estimate; no horizontal motion assumed.'}
