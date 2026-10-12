"""Apply native GUNW phase screens to a NEW MintPy input stack only.

All screens use radians. NISAR's SET cube uses reference-minus-secondary
ground motion and therefore has the opposite sign from ref*conj(sec) IFG
ground-motion phase: ADD SET, SUBTRACT ionosphere and wet/dry troposphere.
Confirmed against ISCE3 solid_earth_tides.py and independent PySolid values.
The pinned official loader performs DEM-aware cube interpolation.
No screen is manufactured and no original observation is ever opened writable.
"""
from pathlib import Path
import json, shutil
import h5py
import numpy as np

STACKS={'ionosphere':'ionStack.h5','troposphere':'tropoStack.h5','tides':'setStack.h5'}
SIGNS={'ionosphere':-1,'troposphere':-1,'tides':1}

def check_dem_design(t,b):
    t=np.asarray(t,dtype=float);b=np.asarray(b,dtype=float)
    design=np.column_stack([np.ones_like(t),t,t*t,b]);norms=np.linalg.norm(design,axis=0)
    if len(t)<6 or not np.isfinite(design).all() or np.any(norms==0) or np.linalg.matrix_rank(design)<4 or np.linalg.cond(design/np.where(norms==0,1,norms))>1e6:
        raise ValueError('DEM residual is not identifiable independently of the temporal deformation model; add observations with different baselines')
    return design

def prepare(root, selected):
    root=Path(root);selected=list(selected)
    if len(set(selected))!=len(selected) or set(selected)-set(STACKS):
        raise ValueError('Unknown or duplicate GUNW correction')
    source=root/'inputs/ifgramStack.h5'
    with h5py.File(source) as h:
        if 'NISAR_CORRECTIONS' in h.attrs:raise ValueError('Corrections already applied; start a new run')
        phase=h['unwrapPhase'][()].astype('f8');dates=h['date'][()];attrs=dict(h.attrs)
        eligible=np.all(np.isfinite(phase)&(h['connectComponent'][()]>0),axis=0)
        coherence=h['coherence'][()]
    screens={};records=[]
    for name in selected:
        path=root/'inputs'/STACKS[name]
        if not path.is_file():raise ValueError(f'{name}: requested native correction layer is missing')
        with h5py.File(path) as h:
            if not np.array_equal(h['date'][()],dates):raise ValueError(f'{name}: date pairs differ')
            for key in ('EPSG','X_FIRST','Y_FIRST','X_STEP','Y_STEP','WIDTH','LENGTH','WAVELENGTH'):
                if str(h.attrs[key])!=str(attrs[key]):raise ValueError(f'{name}: grid/metadata mismatch: {key}')
            screen=h['unwrapPhase'][()].astype('f8')
            if screen.shape!=phase.shape:raise ValueError(f'{name}: grid shape differs')
            screens[name]=screen
            eligible &= np.all(np.isfinite(screen),axis=0)
    if not eligible.any():raise ValueError('No common valid pixels across requested correction layers')
    corrected=phase.copy()
    for name,screen in screens.items():
        corrected+=SIGNS[name]*screen
        v=screen[:,eligible];records.append(dict(name=name,units='radians',operation='add' if SIGNS[name]>0 else 'subtract',min=float(v.min()),max=float(v.max()),rms=float(np.sqrt(np.mean(v*v)))))
    # Explicit common reference: the same cell and observation network are used
    # for the paired raw/corrected comparison. Do not infer geodetic stability.
    quality=np.nanmean(coherence,axis=0);quality[~eligible]=-np.inf
    row,col=np.unravel_index(np.argmax(quality),quality.shape)
    original=root/'inputs/ifgramStack.original.h5';shutil.copy2(source,original)
    corrected[:,~eligible]=np.nan
    with h5py.File(source,'r+') as h:
        h['unwrapPhase'][...]=corrected.astype('f4')
        for name in ('connectComponent','coherence'):
            values=h[name][()];values[:,~eligible]=0;h[name][...]=values
        h.attrs['NISAR_CORRECTIONS']=','.join(selected)
    raw=root/'uncorrected';raw.mkdir();shutil.copytree(root/'inputs',raw/'inputs')
    shutil.copy2(original,raw/'inputs/ifgramStack.h5')
    with h5py.File(raw/'inputs/ifgramStack.h5','r+') as h:
        values=phase.copy();values[:,~eligible]=np.nan;h['unwrapPhase'][...]=values.astype('f4')
        for name in ('connectComponent','coherence'):
            values=h[name][()];values[:,~eligible]=0;h[name][...]=values
    report=dict(selected=selected,screens=records,common_valid_pixels=int(eligible.sum()),
        reference_yx=[int(row),int(col)],reference_selection='maximum mean coherence on common valid support; not independently known stable',
        formula='corrected phase = original phase - ionosphere - (wet + hydrostatic troposphere) + NISAR solid Earth tides screen; selected terms only',
        sign_source='https://github.com/isce-framework/isce3/blob/develop/python/packages/nisar/workflows/solid_earth_tides.py; ref*conj(sec) interferogram in cxx/isce3/signal/Crossmul.cpp',
        source='https://nisar-docs.asf.alaska.edu/gunw/',original_preserved=str(original),state='prepared')
    (root/'corrections.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
    return report

def comparison(root, report):
    from osgeo import gdal,osr
    root=Path(root)
    with h5py.File(root/'velocity.h5') as c,h5py.File(root/'uncorrected/velocity.h5') as u:
        a=c['velocity'][()];b=u['velocity'][()];attrs=dict(c.attrs)
        if a.shape!=b.shape:raise ValueError('Comparison grids differ')
        for key in ('REF_Y','REF_X','REF_DATE','START_DATE','END_DATE'):
            if str(c.attrs.get(key))!=str(u.attrs.get(key)):raise ValueError('Comparison reference or period differs: '+key)
    with h5py.File(root/'maskTempCoh.h5') as c,h5py.File(root/'uncorrected/maskTempCoh.h5') as u:
        valid=c['mask'][()].astype(bool)&u['mask'][()].astype(bool)&np.isfinite(a)&np.isfinite(b)
    if not valid.any():raise ValueError('No common valid output pixels for comparison')
    delta=np.where(valid,a-b,np.nan).astype('f4')
    f=gdal.GetDriverByName('GTiff').Create(str(root/'correction_velocity_change.tif'),a.shape[1],a.shape[0],1,gdal.GDT_Float32)
    crs=osr.SpatialReference();crs.ImportFromEPSG(int(attrs['EPSG']));f.SetProjection(crs.ExportToWkt())
    f.SetGeoTransform((float(attrs['X_FIRST']),float(attrs['X_STEP']),0,float(attrs['Y_FIRST']),0,float(attrs['Y_STEP'])))
    band=f.GetRasterBand(1);band.SetNoDataValue(float('nan'));band.SetUnitType('m/year');band.WriteArray(delta)
    f.SetMetadataItem('description','Corrected minus uncorrected LOS velocity; same reference, dates and grid; NOT accuracy against ground truth');f.FlushCache();f=None
    report.update(state='completed',comparison=dict(valid_pixels=int(valid.sum()),mean_change_m_per_year=float(delta[valid].mean()),rms_change_m_per_year=float(np.sqrt(np.mean(delta[valid]**2))),ground_truth_accuracy=False))
    (root/'corrections.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
