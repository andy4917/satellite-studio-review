"""Evidence-based inventory; recognizing a format does not enable its loader."""
from pathlib import Path
import re
import zipfile
import h5py
import rasterio
from .network import check_network

BURST = re.compile(r'S1_(\d{6})_(IW[123])_(\d{8})_(\d{8})_(VV|HH)_INT\d{2}_[0-9A-F]{4}$')
MULTI = re.compile(r'S1_(\d{3})_(\d{6}s1n\d{2}-\d{6}s2n\d{2}-\d{6}s3n\d{2})_IW_(\d{8})_(\d{8})_(VV|HH)_INT\d{2}_[0-9A-F]{4}$')
SCENE = re.compile(r'S1([ABCD]{2})_(\d{8})T\d{6}_(\d{8})T\d{6}_(VV|HH)[PRO]\d{3,4}_INT\d{2}_G_[uw][ec][123F]_[0-9A-F]{4}$')


def hyp3_name(stem):
    for pattern, kind, processor in [(BURST, 'HyP3 single-burst InSAR', 'ISCE2'), (MULTI, 'HyP3 multi-burst InSAR', 'ISCE2'), (SCENE, 'HyP3 full-scene InSAR', 'GAMMA')]:
        m = pattern.fullmatch(stem)
        if m:
            v=m.groups()
            if pattern is BURST: region, swath, d1, d2, pol=v; orbit='UNKNOWN'
            elif pattern is MULTI: orbit, region, d1, d2, pol=v; swath='IW'
            else: platform, d1, d2, pol=v; region='Scene footprint'; swath='IW'; orbit='UNKNOWN'
            return dict(format=kind, processor=processor, stage='Unwrapped interferogram', satellite='Sentinel-1',
                        dates=[d1,d2], region=region, swath=swath, polarization=pol, relative_orbit=orbit)
    return None


def pair_parts(path):
    """Recognize untouched and ASF/MintPy notebook-clipped phase filenames."""
    name = Path(path).name
    match = re.fullmatch(r'(.+)_unw_phase(_clip|_clipped)?\.tif', name)
    return (match[1], match[2] or '') if match else None


def companion_path(unw, suffix):
    stem, variant = pair_parts(unw)
    return Path(unw).with_name(stem + suffix + variant + '.tif')


def text_fields(path):
    if path.stat().st_size > 2_000_000: raise ValueError('Metadata exceeds 2 MB limit')
    result={}
    for line in path.read_text(encoding='utf-8-sig').splitlines():
        key,sep,value=line.partition(':')
        if sep: result[key.replace(' ','')]=value.strip()
    return result


def decode(value):
    return value.decode('utf-8',errors='replace') if isinstance(value,bytes) else str(value)


def inspect_hdf(path):
    record=dict(path=str(path), format='HDF5 (unclassified)', confidence='CONTAINER ONLY', stage='Unknown', evidence=[], analysis_support='Not determined')
    with h5py.File(path,'r') as f:
        filetype=decode(f.attrs.get('FILE_TYPE',''))
        record['evidence']=[f'FILE_TYPE={filetype}', 'Root datasets: '+', '.join(list(f.keys())[:40])]
        record['conditions']={key:decode(f.attrs[key]) for key in ['PROCESSOR','PLATFORM','ORBIT_DIRECTION','relative_orbit','POLARIZATION','beam_mode','beam_swath','X_STEP','Y_STEP','EPSG'] if key in f.attrs}
        if filetype=='ifgramStack' and all(k in f for k in ['date','unwrapPhase']):
            dates=f['date']; cube=f['unwrapPhase']
            if dates.ndim!=2 or dates.shape[1]!=2 or dates.shape[0]>100000 or cube.ndim!=3 or cube.shape[0]!=dates.shape[0]:
                raise ValueError('Interferogram date table and phase stack dimensions disagree or exceed inspection limits')
            pairs=[{'dates':[decode(x) for x in row],'path':f'{path} [pair {i}]'} for i,row in enumerate(dates[:])]
            record.update(format='MintPy interferogram stack', confidence='METADATA + DATASET STRUCTURE', stage='Prepared interferogram stack', network=check_network(pairs), pair_count=len(pairs))
            if 'dropIfgram' in f:
                if f['dropIfgram'].shape != (len(pairs),): raise ValueError('Invalid dropIfgram dimensions')
                keep=f['dropIfgram'][:].astype(bool)
                record['active_network']=check_network([p for p,k in zip(pairs,keep) if k])
                record['excluded_pair_count']=int((~keep).sum())
            record['analysis_support']='Use MintPy Tools for an existing stack; Data Input staging is not enabled for this format.'
        elif filetype in ('timeseries','velocity','geometry') and filetype in f:
            record.update(format='MintPy '+filetype, confidence='METADATA + DATASET STRUCTURE', stage='Analysis result' if filetype!='geometry' else 'Geometry', analysis_support='Open in Results Viewer; not a new interferogram input.')
            if 'date' in f and f['date'].ndim==1 and f['date'].shape[0]<=100000:
                record['acquisition_dates']=[decode(x) for x in f['date'][:]]
        elif filetype=='geometry' and any(k in f for k in ['height','latitude','incidenceAngle']):
            record.update(format='MintPy geometry',confidence='METADATA + DATASET STRUCTURE',stage='Geometry',analysis_support='Geometry companion file, not an interferogram network.')
    return record


def inventory(base, cancelled=None, progress=None):
    records=[]
    paths=sorted(base.rglob('*')) if base.is_dir() else [base]
    for i,path in enumerate(paths):
        if cancelled and cancelled(): raise ValueError('Data Check cancelled. No input files were changed.')
        if progress and i%100==0: progress(i+1,len(paths),'Identifying data formats')
        if not path.is_file(): continue
        lower=path.name.lower()
        try:
            if pair_parts(path):
                stem=pair_parts(path)[0]
                identity=hyp3_name(stem)
                meta=path.with_name(stem+'.txt')
                fields=text_fields(meta) if meta.exists() else {}
                evidence=[f'Product filename: {stem}']
                if fields: evidence.append('Metadata fields: '+', '.join(sorted(fields)))
                record=dict(path=str(path),format=identity['format'] if identity else 'Unwrapped-phase raster (producer unverified)',
                            confidence='NAME + METADATA' if identity and fields.get('ReferenceGranule') and fields.get('SecondaryGranule') else 'NAME ONLY',
                            stage='Unwrapped interferogram',evidence=evidence,analysis_support='See pair, observation and grid checks below.')
                if identity: record.update(identity)
                records.append(record)
            elif path.suffix.lower() in ('.h5','.he5','.hdf5'):
                records.append(inspect_hdf(path))
            elif path.suffix.lower()=='.zip':
                with zipfile.ZipFile(path) as z:
                    names=z.namelist()
                    kinds=set()
                    for name in names:
                        token=Path(name).name
                        if pair_parts(token):
                            identity=hyp3_name(pair_parts(token)[0]);kinds.add(identity['format'] if identity else 'Unwrapped interferogram candidate')
                        if '.SAFE/' in name and '_SLC_' in name: kinds.add('Sentinel-1 SLC SAFE candidate')
                        if '.SAFE/' in name and '_GRD' in name: kinds.add('Sentinel-1 GRD SAFE candidate')
                        if 'RTC' in token: kinds.add('RTC candidate')
                    records.append(dict(path=str(path),format='ZIP archive',confidence='MEMBER NAMES ONLY',stage='Packaged download',
                        evidence=[f'{len(names)} archive members',*sorted(kinds)],analysis_support='Extract first. Member payloads and CRC have not been verified.'))
            elif lower=='manifest.safe':
                if path.stat().st_size>2_000_000: raise ValueError('SAFE manifest exceeds inspection limit')
                content=path.read_text(encoding='utf-8-sig')
                # Do not resolve XML entities or infer type from the enclosing folder alone.
                m=re.search(r'<(?:\w+:)?productType\b[^>]*>\s*(SLC|GRD)\s*</',content)
                records.append(dict(path=str(path),format=('SAR '+m[1]+' SAFE') if m else 'SAFE product (type unresolved)',
                    confidence='MANIFEST' if m else 'CONTAINER ONLY',stage='Single acquisition',evidence=['manifest.safe productType: '+(m[1] if m else 'UNKNOWN')],
                    analysis_support='SLC requires interferogram preprocessing. GRD amplitude data is not unwrapped phase.'))
            elif path.suffix.lower() in ('.tif','.tiff') and not any(lower.endswith(s) for s in tuple('_'+role+variant+'.tif' for role in ('corr','conncomp','dem','lv_theta','lv_phi','wrapped_phase') for variant in ('','_clip','_clipped'))):
                with rasterio.open(path) as ds:
                    tags=ds.tags()
                    companion=None
                    for suffix in tuple('_'+role+variant+'.tif' for role in ('lat_rdr','lon_rdr','los_rdr','water_mask','wrapped_phase_rdr','amp','inc_map','inc_map_ell','los_disp','vert_disp') for variant in ('','_clip','_clipped')):
                        if lower.endswith(suffix):
                            prefix=path.name[:-len(suffix)]
                            if hyp3_name(prefix) and any(path.with_name(prefix+'_unw_phase'+v+'.tif').is_file() for v in ('','_clip','_clipped')) and path.with_name(prefix+'.txt').is_file(): companion=suffix[1:-4]
                    rtc=any('RTC' in str(v).upper() for k,v in tags.items() if k.upper() in ('PRODUCT_TYPE','PRODUCT','TITLE'))
                    records.append(dict(path=str(path),format='HyP3 auxiliary raster: '+companion if companion else 'RTC backscatter' if rtc else 'Raster (scientific type unresolved)', role='auxiliary' if companion else 'unclassified',
                        confidence='RASTER METADATA' if rtc else 'CONTAINER ONLY',stage='Backscatter' if rtc else 'Unknown',
                        evidence=[f'{ds.driver}, {ds.count} bands, {ds.width} x {ds.height}',f'CRS: {ds.crs}', *[f'{k}: {v}' for k,v in tags.items()][:20]],
                        analysis_support='Not verified as an unwrapped interferogram. Review product metadata.'))
        except Exception as exc:
            records.append(dict(path=str(path),format='Unreadable / unresolved',confidence='FAILED',stage='Unknown',evidence=[str(exc)],analysis_support='Repair or replace the file before use.'))
    return records
