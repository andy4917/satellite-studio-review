"""Read metadata only; no implicit acceptance thresholds or transformations."""
from pathlib import Path
import math

def plain(value):
    if isinstance(value, bytes):
        return value.decode('utf-8', errors='replace')
    if hasattr(value, 'tolist'):
        return plain(value.tolist())
    if isinstance(value, dict):
        return {str(k):plain(v) for k,v in value.items()}
    if isinstance(value, (tuple, list)):
        return [plain(v) for v in value]
    if isinstance(value, float) and not math.isfinite(value):
        return str(value)
    return value if value is None or isinstance(value, (str, int, float, bool)) else str(value)

def inspect(path):
    path = Path(path).resolve()
    report = dict(path=str(path), format='Unknown', status='UNCLASSIFIED',
                  analysis_readiness='NOT_EVALUATED', evidence={}, warnings=[])
    if not path.exists():
        raise FileNotFoundError(path)
    if path.is_dir():
        report.update(format='Folder', status='REQUIRES_INSAR_CHECK')
        report['warnings'].append('A folder is not automatically an InSAR product. Open InSAR > Check Data for content detection, pair network, grids and AOI, then Validate in MintPy.')
        return report
    report['size_bytes'] = path.stat().st_size
    import h5py
    if h5py.is_hdf5(path):
        report['format'] = 'HDF5'
        datasets = []
        with h5py.File(path, 'r') as f:
            report['evidence']['attributes'] = plain(dict(f.attrs))
            def visit(name, obj):
                if isinstance(obj, h5py.Dataset):
                    datasets.append(dict(name=name, shape=list(obj.shape), dtype=str(obj.dtype), attributes=plain(dict(obj.attrs))))
            f.visititems(visit)
        report['evidence']['datasets'] = datasets
        report['status'] = 'METADATA_READ'
        report['warnings'].append('HDF5 is a container. Dataset names and recorded attributes are evidence; units, body and CRS are not inferred.')
        return report
    try:
        import rasterio
        with rasterio.open(path) as src:
            report.update(format=src.driver, status='METADATA_READ')
            report['evidence'] = plain(dict(width=src.width, height=src.height, bands=src.count,
                dtypes=src.dtypes, crs=src.crs.to_wkt() if src.crs else None, transform=list(src.transform),
                bounds=list(src.bounds), resolution=list(src.res), nodata=src.nodatavals,
                units=src.units, descriptions=src.descriptions, tags=src.tags(),
                band_tags={str(i):src.tags(i) for i in src.indexes}))
            if src.crs is None:
                report['warnings'].append('CRS is absent; no coordinate system was assigned.')
    except Exception as exc:
        report['warnings'].append(f'No supported raster metadata could be read: {type(exc).__name__}: {exc}')
    return report
