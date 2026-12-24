"""GUNW processing for the isolated scientific worker."""

import json
import os
import shutil
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import h5py
import numpy as np

from prep_nisar import load_nisar


def _staged_inputs(root, request):
    frequency = "frequency" + request["frequency"]
    pol = request["polarization"]
    grid = f"science/LSAR/GUNW/grids/{frequency}/unwrappedInterferogram/{pol}"
    radar = "science/LSAR/GUNW/metadata/radarGrid"
    layers = {
        "ionosphere": [f"{grid}/ionospherePhaseScreen"],
        "troposphere": [
            f"{radar}/wetTroposphericPhaseScreen",
            f"{radar}/hydrostaticTroposphericPhaseScreen",
        ],
        "tides": [f"{radar}/slantRangeSolidEarthTidesPhase"],
    }
    required = []
    for name in request["corrections"]:
        if name not in layers:
            raise ValueError(f"Unknown correction: {name}")
        required.extend(layers[name])

    files = []
    for i, item in enumerate(request["inputs"]):
        source = root / "inputs_source" / f"pair_{i:05d}.h5"
        if Path(item["file"]) != source or source.resolve() != source:
            raise ValueError("Expected a private staged GUNW pair.")
        stat = source.stat()
        if (stat.st_size, stat.st_mtime_ns) != (item["size"], item["modified_ns"]):
            raise ValueError(f"Input changed since inspection: {source.name}")
        if required:
            with h5py.File(source) as h:
                for dataset in required:
                    if dataset not in h:
                        raise ValueError(f"Requested correction is missing: {dataset}")
                    units = h[dataset].attrs.get("units", "")
                    if isinstance(units, bytes):
                        units = units.decode()
                    if units not in ("radians", "radian", "rad"):
                        raise ValueError(f"Correction phase unit must be radians: {dataset}")
        files.append(str(source))
    return files


def _annotate(root, selected, dem_error):
    corrected = {"velocity.h5", "timeseries.h5", "timeseries_demErr.h5"}
    normalized = []
    for folder in (root, root / "uncorrected"):
        policy = ",".join(selected) if folder == root and selected else "uncorrected"
        for output in folder.glob("*.h5"):
            adjusted = dem_error and folder == root and output.name in corrected
            with h5py.File(output, "r+") as h:
                h.attrs["NISAR_CORRECTION_POLICY"] = policy
                h.attrs["NISAR_DEM_ERROR_CORRECTED"] = "yes" if adjusted else "no"
                value = h.attrs.get("NO_DATA_VALUE")
                if isinstance(value, bytes):
                    value = value.decode("utf-8")
                if isinstance(value, str) and value.strip().lower() == "none":
                    del h.attrs["NO_DATA_VALUE"]
                    normalized.append(
                        dict(
                            file=output.name,
                            attribute="NO_DATA_VALUE",
                            original=value,
                            action="remove absent-sentinel declaration; arrays unchanged",
                        )
                    )
    (root / "metadata-normalization.json").write_text(json.dumps(normalized, indent=2), encoding="utf-8")


def run(root, request):
    os.chdir(root)
    from science_input import validate_stack, write_validation

    west, south, east, north = request["aoi_wgs84"]
    if not request["resume"]:
        load_nisar(
            SimpleNamespace(
                input_files=_staged_inputs(root, request),
                dem_file=request["dem"],
                mask_file=None,
                out_dir=str(root),
                update_mode=True,
                frequency=request["frequency"],
                polarization=request["polarization"],
                subset_lon=[west, east],
                subset_lat=[south, north],
            )
        )

    from mintpy.cli.smallbaselineApp import main as sbas

    selected = request["corrections"]
    dem_error = request["dem_error"]
    final = request["end"]
    loaded = validate_stack(root, request["dates"])
    loaded.update(resumed=request["resume"], memoryGb=request["memory_gb"], area=request["aoi_wgs84"],
                  corrections=selected, demError=dem_error)
    if selected:
        from nisar_corrections import prepare, comparison

        report = prepare(root, selected, verify_only=final == "load_data")
        loaded.update(commonValidPixels=report["common_valid_pixels"], reference=report["reference_yx"])
    write_validation(root, loaded)
    if final == "load_data":
        return loaded
    settings = """mintpy.load.processor = nisar
mintpy.troposphericDelay.method = no
mintpy.topographicResidual = no
mintpy.deramp = no
mintpy.solidEarthTides = no
mintpy.ionosphericDelay.method = no
mintpy.plot = no
mintpy.compute.cluster = none
mintpy.save.kmz = no
"""
    settings += f"mintpy.compute.maxMemory = {request['memory_gb']}\n"
    if selected:
        row, col = report["reference_yx"]
        settings += f"mintpy.reference.yx = {row},{col}\n"
        raw = root / "uncorrected"
        raw_config = raw / "nisar.cfg"
        raw_config.write_text(settings, encoding="utf-8")
        sbas([str(raw_config), "--dir", str(raw), "--start", "modify_network", "--end", "velocity"])
        os.chdir(root)

    if final == "hdfeos5":
        settings += "mintpy.save.hdfEos5 = yes\n"
    if dem_error:
        dates = {
            item["metadata"][key][:10]
            for item in request["inputs"]
            for key in ("referenceZeroDopplerStartTime", "secondaryZeroDopplerStartTime")
        }
        if len(dates) < 6:
            raise ValueError("DEM residual estimation needs at least 6 acquisition dates.")
        settings = settings.replace("mintpy.topographicResidual = no", "mintpy.topographicResidual = yes")

    config = root / "nisar.cfg"
    config.write_text(settings, encoding="utf-8")
    args = [str(config), "--dir", str(root)]
    if dem_error:
        from nisar_corrections import check_dem_design

        sbas([*args, "--start", "modify_network", "--end", "deramp"])
        with h5py.File(root / "timeseries.h5") as h:
            epochs = [datetime.strptime(d.decode(), "%Y%m%d") for d in h["date"][()]]
            years = np.array([(d - epochs[0]).days / 365.25 for d in epochs])
            check_dem_design(years, h["bperp"][()].astype(float))
        sbas([*args, "--start", "correct_topography", "--end", "velocity"])
    else:
        sbas([*args, "--start", "modify_network", "--end", "velocity"])
    os.chdir(root)

    if dem_error:
        result = root / "timeseries_demErr.h5"
        if not result.is_file():
            raise ValueError("DEM residual output was not produced.")
        shutil.copy2(root / "timeseries.h5", root / "timeseries_before_dem_error.h5")
        shutil.copy2(result, root / "timeseries.h5")
    if selected:
        report["dem_error"] = bool(dem_error)
        comparison(root, report)
    _annotate(root, selected, dem_error)
    return loaded
