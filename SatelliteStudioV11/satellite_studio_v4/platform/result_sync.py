"""Connect completed MintPy runs to project results and the viewer."""
from pathlib import Path

OUTPUT_SUFFIXES = {'.h5', '.he5', '.hdf5', '.tif', '.tiff', '.png', '.pdf', '.csv', '.kmz', '.kml'}
RASTER_SUFFIXES = {'.h5', '.he5', '.hdf5', '.tif', '.tiff'}
from ..core.result_files import final_timeseries, is_intermediate_series


def preferred(folder):
    """Final corrected series of this run first, then velocity. Never the raw series as a stand-in."""
    final = final_timeseries(folder)
    return tuple(([final.name] if final else []) + ['velocity.h5'])


def spatial_inputs(folder):
    """Select only files belonging to this run; alignment is checked by Spatial."""
    folder=Path(folder).resolve()
    source=next((folder/name for name in preferred(folder) if (folder/name).is_file()),None)
    def existing(name):
        path=folder/name
        return path if source and path.is_file() else None
    return dict(path=source,mask=existing('maskTempCoh.h5'),quality=existing('temporalCoherence.h5'))


def outputs(folder):
    """Only root-level outputs; inputs and intermediate source files are not results."""
    folder = Path(folder)
    if not folder.is_dir():
        return []
    return sorted((p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in OUTPUT_SUFFIXES),
                  key=lambda p: p.name.casefold())


def display_file(paths):
    rasters = [p for p in paths if p.suffix.lower() in RASTER_SUFFIXES]
    for name in (preferred(rasters[0].parent) if rasters else ()):
        match = next((p for p in rasters if p.name == name), None)
        if match:
            return match
    # Never fall back to an uncorrected or partially corrected series.
    return next((p for p in rasters if not is_intermediate_series(p)), None)


def completed_analysis_runs(project):
    for run in reversed(project.data['runs']):
        if (run.get('tool') != 'smallbaselineApp.py' or run.get('preflight')
                or run.get('state') != 'process_completed' or run.get('exit_code') != 0):
            continue
        try:
            folder = project.resolve(run['working_directory'])
        except (KeyError, ValueError, TypeError):
            continue
        files = outputs(folder)
        if files:
            yield run, folder, files


def sync_latest(project):
    """Backfill older completed projects and return their latest usable output folder."""
    latest = next(completed_analysis_runs(project), None)
    if latest is None:
        return None
    run, folder, files = latest
    project.register_results(files, run['id'])
    return folder, files
