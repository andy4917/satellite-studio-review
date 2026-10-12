"""Discover viewable result files without scanning copied interferogram inputs."""
from pathlib import Path

RASTER_SUFFIXES = {'.h5', '.he5', '.hdf5', '.tif', '.tiff'}
DOCUMENT_SUFFIXES = {'.png','.jpg','.jpeg','.pdf','.csv','.txt','.log','.cfg','.json','.xml','.kml','.kmz'}


def result_products(root):
    """Bounded directory listing, never walk original interferogram trees."""
    root=Path(root)
    folders=[root]+[root/name for name in ('inputs','geo','pic','figures','plots','uncorrected')]
    return sorted({p.resolve() for folder in folders if folder.is_dir() for p in folder.iterdir()
        if p.is_file() and p.suffix.lower() in RASTER_SUFFIXES|DOCUMENT_SUFFIXES},
        key=lambda p:(p.suffix.lower() not in RASTER_SUFFIXES,p.name not in ('velocity.h5','timeseries_demErr.h5','timeseries.h5'),str(p)))


def discover_results(filename):
    file = Path(filename).resolve()
    root = file.parent
    if root.name in ('inputs', 'geo') and any((root.parent/name).exists()
                                              for name in ('studio.cfg', 'smallbaselineApp.cfg', 'velocity.h5', 'timeseries.h5')):
        root = root.parent
    files = {p for p in result_products(root) if p.suffix.lower() in RASTER_SUFFIXES}
    files.add(file)
    return root, sorted(files, key=lambda p: (p.name not in ('velocity.h5', 'timeseries_demErr.h5', 'timeseries.h5'), str(p)))
