"""Run in the selected MintPy environment, never inside the frozen GUI.

The bundled prep_nisar is based on the recorded commit with local fixes for
LOS azimuth and optional ionosphere input. Environment/site-packages and
original observations remain unchanged. This runner does not install anything.
"""
import argparse,importlib.util,json,os,sys,shutil
from pathlib import Path
from types import SimpleNamespace

def dem_corrected(path, root, enabled):
    return bool(enabled and path.parent == root and
                path.name in {'velocity.h5', 'timeseries.h5', 'timeseries_demErr.h5'})


def has_finite_output(dataset, *, tile_cells=262144):
    """Scan time planes in bounded slices. A valid zero is sufficient."""
    import numpy as np

    if tile_cells <= 0:
        raise ValueError('tile_cells must be positive')
    if dataset.ndim not in (2, 3) or 0 in dataset.shape:
        return False
    height, width = dataset.shape[-2:]
    columns = min(width, tile_cells)
    rows = tile_cells // columns
    for plane in np.ndindex(dataset.shape[:-2]):
        for y in range(0, height, rows):
            for x in range(0, width, columns):
                window = plane + (slice(y, y + rows), slice(x, x + columns))
                if np.isfinite(dataset[window]).any():
                    return True
    return False


def main():
    parser=argparse.ArgumentParser();parser.add_argument('manifest');args=parser.parse_args()
    path=Path(args.manifest).resolve();request=json.loads(path.read_text(encoding='utf-8'))
    root=path.parent;os.chdir(root)
    import mintpy
    print('MintPy',mintpy.__version__,flush=True)
    print('Loader base 9e0d46b2593483ba89452102efd21c1575662190 + Studio 11 (LOS azimuth, optional ionosphere)',flush=True)
    links=root/'source_links';links.mkdir(exist_ok=True)
    for i,item in enumerate(request['inputs']):
        source=Path(item['file']);s=source.stat()
        if (s.st_size,s.st_mtime_ns)!=(item['size'],item['modified_ns']):raise ValueError('Input changed since inspection: '+source.name)
        # Dates are read from HDF5 metadata by the official loader. Short links
        # avoid Windows MAX_PATH failures for long project + NISAR product names.
        target=links/f'pair_{i:05d}.h5'
        if not target.exists():
            try:os.link(source,target)
            except OSError:shutil.copy2(source,target)
    spec=importlib.util.spec_from_file_location('official_nisar_loader',Path(__file__).with_name('prep_nisar.py'))
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    aoi=request.get('aoi_wgs84')
    options=SimpleNamespace(input_glob=str(links/'*.h5'),dem_file=request['dem'],mask_file=None,
        out_dir=str(root),update_mode=True,frequency=request.get('frequency','A'),polarization=request.get('polarization','HH'),
        subset_lon=[aoi[0],aoi[2]] if aoi else None,subset_lat=[aoi[1],aoi[3]] if aoi else None)
    selected=request.get('corrections',[])
    import h5py,numpy as np
    frequency='frequency'+request.get('frequency','A');pol=request.get('polarization','HH')
    paths={'ionosphere':[f'science/LSAR/GUNW/grids/{frequency}/unwrappedInterferogram/{pol}/ionospherePhaseScreen'],
           'troposphere':['science/LSAR/GUNW/metadata/radarGrid/'+v for v in ('wetTroposphericPhaseScreen','hydrostaticTroposphericPhaseScreen')],
           'tides':['science/LSAR/GUNW/metadata/radarGrid/slantRangeSolidEarthTidesPhase']}
    for name in selected:
        if name not in paths:raise ValueError('Unknown correction: '+name)
        for item in request['inputs']:
            with h5py.File(item['file']) as h:
                for dataset in paths[name]:
                    if dataset not in h:raise ValueError('Requested correction is missing: '+dataset)
                    units=h[dataset].attrs.get('units','')
                    if isinstance(units,bytes):units=units.decode()
                    if units not in ('radians','radian','rad'):raise ValueError('Correction phase unit must be radians: '+dataset)
    module.load_nisar(options)
    print('NISAR preparation completed',flush=True)
    if request.get('prepare_only'):return
    # Correction choices are explicit in the GUI and manifest. No silent default
    # phase-screen subtraction or assumption of a ground-vertical displacement.
    config=root/'nisar.cfg'
    settings='''mintpy.load.processor = nisar
mintpy.troposphericDelay.method = no
mintpy.topographicResidual = no
mintpy.deramp = no
mintpy.solidEarthTides = no
mintpy.ionosphericDelay.method = no
mintpy.plot = no
'''
    correction_report=None
    if selected:
        from nisar_corrections import prepare,comparison
        correction_report=prepare(root,selected)
        row,col=correction_report['reference_yx']
        settings+=f'mintpy.reference.yx = {row},{col}\n'
        raw=root/'uncorrected';raw_config=raw/'nisar.cfg';raw_config.write_text(settings,encoding='utf-8')
        from mintpy.cli.smallbaselineApp import main as sbas
        print('Calculating uncorrected comparison with identical reference',flush=True)
        sbas([str(raw_config),'--dir',str(raw),'--start','modify_network','--end','velocity'])
        os.chdir(root)
    if request.get('dem_error'):
        # The official solver additionally checks the temporal design matrix.
        dates={item['metadata'][key][:10] for item in request['inputs'] for key in ('referenceZeroDopplerStartTime','secondaryZeroDopplerStartTime')}
        if len(dates)<6:raise ValueError('DEM residual estimation needs at least 6 acquisition dates in this application')
        settings=settings.replace('mintpy.topographicResidual = no','mintpy.topographicResidual = yes')
    config.write_text(settings,encoding='utf-8')
    from mintpy.cli.smallbaselineApp import main as sbas
    if request.get('dem_error'):
        sbas([str(config),'--dir',str(root),'--start','modify_network','--end','deramp'])
        from datetime import datetime
        with h5py.File(root/'timeseries.h5') as h:
            dates=[datetime.strptime(d.decode(),'%Y%m%d') for d in h['date'][()]]
            t=np.array([(d-dates[0]).days/365.25 for d in dates]);b=h['bperp'][()].astype(float)
        from nisar_corrections import check_dem_design
        check_dem_design(t,b)
        sbas([str(config),'--dir',str(root),'--start','correct_topography','--end','velocity'])
    else:
        sbas([str(config),'--dir',str(root),'--start','modify_network','--end','velocity'])
    os.chdir(root)
    if request.get('dem_error'):
        result=root/'timeseries_demErr.h5'
        if not result.is_file():raise ValueError('DEM residual output was not produced')
        shutil.copy2(root/'timeseries.h5',root/'timeseries_before_dem_error.h5');shutil.copy2(result,root/'timeseries.h5')
    if correction_report:
        correction_report['dem_error']=bool(request.get('dem_error'))
        comparison(root,correction_report)
    for output in list(root.glob('*.h5'))+list((root/'uncorrected').glob('*.h5')):
        with h5py.File(output,'r+') as h:
            h.attrs['NISAR_CORRECTION_POLICY']='uncorrected' if output.parent.name=='uncorrected' else ','.join(selected) or 'uncorrected'
            h.attrs['NISAR_DEM_ERROR_CORRECTED']='yes' if dem_corrected(output,root,request.get('dem_error')) else 'no'
    for name,dataset in [('timeseries.h5','timeseries'),('velocity.h5','velocity')]:
        with h5py.File(root/name) as h:
            if dataset not in h or not has_finite_output(h[dataset]):raise ValueError('No finite output: '+name)
    # MintPy writes the literal string 'none' for an absent NoData sentinel in
    # some generated rasters. V1's strict Spatial reader requires a numeric
    # declaration or no declaration. Normalize only our NEW output metadata;
    # never change arrays, genuine zero values, source HDF5 files or real sentinels.
    normalized=[]
    for output in list(root.glob('*.h5'))+list((root/'uncorrected').glob('*.h5')):
        with h5py.File(output,'r+') as h:
            value=h.attrs.get('NO_DATA_VALUE')
            if isinstance(value,bytes):value=value.decode('utf-8')
            if isinstance(value,str) and value.strip().lower()=='none':
                del h.attrs['NO_DATA_VALUE']
                normalized.append(dict(file=output.name,attribute='NO_DATA_VALUE',original=value,action='remove absent-sentinel declaration; arrays unchanged'))
    (root/'metadata-normalization.json').write_text(json.dumps(normalized,indent=2),encoding='utf-8')
    print('Spatial metadata compatibility:',len(normalized),'absent-sentinel declarations normalized; arrays unchanged',flush=True)
    print('NISAR_RESULT='+str(root/'velocity.h5'),flush=True)
if __name__=='__main__':main()
