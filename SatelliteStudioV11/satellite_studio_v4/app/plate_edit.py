"""Current-grid grouping and editable plate coverage; source values stay immutable.

Regionalization and equal-radius finite-candidate optimization use the reviewed
V3 implementation. Variable fixed radii use a verified greedy completion and
never carry an optimum claim.
"""
from __future__ import annotations

from dataclasses import replace
from uuid import uuid4

import numpy as np

from satellite_studio_v4.analysis.plates import (PlateGrid, PlateInputError, _check_cancel,
    _validate_labels, _coverage, skater_regions, merge_regions, plan_plates,
    last_year_los_features, year_end_feature_indices)


def run_spatial_job(connection, kind, arguments, cancel):
    """Pure calculation entry point in a fresh, disposable worker process.

    HiGHS and other native numerical libraries never share the GUI's heap or
    thread lifetime. Only arrays/dicts cross this pipe, never Qt objects.
    """
    from satellite_studio_v4.analysis.plates import Cancelled
    import traceback
    try:
        def progress(*values):connection.send(('progress',values))
        functions={'groups':group_regions,'plan':auto_plan,'coverage':evaluate_coverage}
        kwargs=dict(arguments,cancel=cancel)
        if kind in ('groups','plan'):kwargs['progress']=progress
        value=functions[kind](**kwargs)
        _check_cancel(cancel)
        connection.send(('result',value))
    except Cancelled:connection.send(('cancelled',None))
    except Exception:connection.send(('error',traceback.format_exc()))
    finally:connection.close()


def group_summaries(grid, labels, feature_indices=None, cancel=None, *, annual=None, annual_error=None):
    selected = grid.indices(feature_indices)
    annual = annual if annual is not None else last_year_los_features(grid)
    labels = _validate_labels(grid, labels, grid.support(selected) & annual["support"])
    summaries = []
    keys = sorted(set(zip(grid.sector_ids[labels > 0].tolist(), labels[labels > 0].tolist())))
    for sector, label in keys:
        _check_cancel(cancel)
        cells = (grid.sector_ids == sector) & (labels == label)
        values = grid.values[:, cells]
        finite = np.isfinite(values)
        counts = finite.sum(axis=1)
        means = np.divide(np.where(finite, values, 0.).sum(axis=1), counts,
                          out=np.full(len(grid.dates), np.nan), where=counts > 0)
        feature_values = annual["values"][:, cells]
        feature_means = feature_values.mean(axis=1, keepdims=True)
        annual_available = annual is not None and bool(np.all(annual['support'][cells]))
        annual_means = annual['values'][:, cells].mean(axis=1) if annual_available else None
        summaries.append({"sector": int(sector), "group": int(label), "cells": int(cells.sum()),
            "mean_m": float(np.mean(feature_values)),
            "mean_annual_los_m_per_year": float(annual_means.mean()) if annual_available else None,
            "annual_los_m": annual_means.tolist() if annual_available else None,
            "annual_years": annual['metadata']['years'] if annual is not None else [],
            "annual_unavailable_reason": None if annual_available else annual_error or "Missing annual boundary observations in this group",
            "sse_m2": float(np.square(feature_values - feature_means).sum()),
            "mean_timeseries_m": means, "observation_counts": counts,
            "dates": list(grid.dates), "mean_dates": [grid.dates[i] for i in selected]})
    return summaries


def group_regions(grid, default_k, overrides=None, feature_indices=None, *,
                  initial_labels=None, threshold_m=None, start_year=2019, end_year=2025,
                  cancel=None, progress=None):
    selected = grid.indices(year_end_feature_indices(grid, start_year, end_year)
                            if feature_indices is None else feature_indices)
    annual = last_year_los_features(grid, start_year, end_year)
    support = grid.support(selected) & annual["support"]
    if not support.any():
        raise PlateInputError("No valid cells have every selected observation.")
    sectors = sorted(np.unique(grid.sector_ids[support]).tolist())
    overrides = {int(key): int(value) for key, value in (overrides or {}).items() if int(value) > 0}
    sector_meta = []
    if initial_labels is None:
        labels = np.zeros(grid.shape, dtype=np.int64)
        offset = 0
        for index, sector in enumerate(sectors):
            _check_cancel(cancel)
            local = replace(grid, sector_ids=np.where(grid.sector_ids == sector, sector, 0))
            result = skater_regions(local, overrides.get(sector, default_k), selected,
                                    start_year=start_year, end_year=end_year, cancel=cancel)
            present = result["labels"] > 0
            labels[present] = result["labels"][present] + offset
            offset = int(labels.max())
            sector_meta.extend(result["metadata"]["sectors"])
            if progress:
                progress(index + 1, len(sectors), f"SKATER {sector}")
        algorithm = "SKATER-style Euclidean Kruskal MST / greedy SSE cuts"
    else:
        labels = _validate_labels(grid, initial_labels, support)
        algorithm = "supplied initial labels preserved"
    before = labels.copy()
    merged = None
    if threshold_m is not None:
        requested=float(threshold_m)
        if not np.isfinite(requested) or requested<0:raise PlateInputError('Merge threshold must be finite and nonnegative.')
        merged = merge_regions(grid, before, threshold_m=requested,
                               feature_indices=selected, start_year=start_year, end_year=end_year, cancel=cancel)
        labels = merged["labels"]
    _check_cancel(cancel)
    annual_error = None
    groups = group_summaries(grid, labels, selected, cancel, annual=annual, annual_error=annual_error)
    before_groups = group_summaries(grid, before, selected, cancel, annual=annual, annual_error=annual_error)
    sector_sse = {str(s): float(sum(g['sse_m2'] for g in before_groups if g['sector'] == s)) for s in sectors}
    return {"labels": labels, "before_labels": before, "support": support,
        "groups": groups, "before_groups": before_groups,
        "post_merge": merged,
        "metadata": {"algorithm": algorithm, "optimal_regionalization_claim": False,
            "default_groups_per_sector": default_k, "sector_overrides": overrides,
            "sectors": sector_meta, "feature_indices": selected.tolist(),
            "feature_dates": [grid.dates[i] for i in selected],
            "method_version": "last-year-sse-merge-20261030",
            "mean": "last calendar-year LOS increment per cell, then cell-weighted group mean",
            "annual_start_year": int(start_year), "annual_end_year": int(end_year),
            "annual_definition": annual['metadata'] if annual is not None else None,
            "annual_unavailable_reason": annual_error,
            "sse_total_m2": float(sum(sector_sse.values())), "sse_by_sector_m2": sector_sse,
            "sse_feature": "last-year annual displacement", "sse_unit": "(m/year)^2",
            "sse_aggregation": "sum of group SSE over all sectors; no averaging; before post-merge",
            "final_sse_total_m2": float(sum(g['sse_m2'] for g in groups)),
            "component": grid.source.get('component', 'unspecified'), "vertical_conversion": False,
            "unit": "m", "zero_fill": False, "adjacency": "rook within sectors",
            "source_fingerprint": grid.fingerprint(), "analysis_cells": int((labels > 0).sum()),
            "incomplete_feature_cells": int((grid.valid_mask & (grid.sector_ids > 0) & ~support).sum()),
            "threshold_m": threshold_m,"threshold_unit":"m/year","merge_comparison":"difference < threshold"}}


def _radius(value):
    value = float(value)
    if not np.isfinite(value) or value <= 0:
        raise PlateInputError("Plate radius must be positive and finite, in metres.")
    return value


def normalize_stations(grid, labels, stations):
    labels = _validate_labels(grid, labels)
    result, positions, identifiers = [], set(), set()
    for number, station in enumerate(stations, 1):
        item = dict(station)
        index = item.get("grid_index")
        if not isinstance(index, (int, np.integer)) or not 0 <= index < labels.size:
            raise PlateInputError("Plate position must be an original-grid integer index.")
        index = int(index)
        if labels.ravel()[index] <= 0:
            raise PlateInputError(f"Plate #{index} is outside the current labelled support.")
        if index in positions:
            raise PlateInputError("Only one plate may occupy a cell centre.")
        positions.add(index)
        identifier = str(item.get("id") or uuid4().hex)
        if identifier in identifiers:
            raise PlateInputError("Plate identifiers must be unique.")
        identifiers.add(identifier)
        source = item.get("source", "manual")
        if source == "fixed":
            source = "manual"
        if source not in ("manual", "auto"):
            raise PlateInputError("Plate source must be manual or auto.")
        xy = grid.centres([index])[0]
        item.update(id=identifier, name=str(item.get("name") or f"P{number}"),
            grid_index=index, radius_m=_radius(item["radius_m"]), source=source,
            sector=int(grid.sector_ids.ravel()[index]), group=int(labels.ravel()[index]),
            easting_m=float(xy[0]), northing_m=float(xy[1]))
        result.append(item)
    return result


def add_station(grid, labels, stations, grid_index, radius_m):
    return normalize_stations(grid, labels, [*stations, {
        "id": uuid4().hex, "name": f"P-{int(grid_index)}", "grid_index": grid_index,
        "radius_m": _radius(radius_m), "source": "manual"}])


def remove_station(stations, identifier):
    if not any(s["id"] == identifier for s in stations):
        raise PlateInputError("Select an existing plate to remove.")
    return [dict(s) for s in stations if s["id"] != identifier]


def set_station_radius(stations, identifier, radius_m):
    radius_m = _radius(radius_m)
    if not any(s["id"] == identifier for s in stations):
        raise PlateInputError("Select an existing plate to edit.")
    # Editing an automatic station makes it a fixed manual constraint next run.
    return [dict(s, radius_m=radius_m, source="manual") if s["id"] == identifier
            else dict(s) for s in stations]


def _station_cover(grid, ids, stations, mode, cancel=None):
    if mode not in ("cell", "center"):
        raise PlateInputError("Choose cell or center coverage.")
    vertices = grid.cell_corners(ids) if mode == "cell" else grid.centres(ids)[:, None, :]
    covered = np.zeros(len(ids), bool)
    # Bounded temporary arrays, including when the user sets a very large radius.
    for station in stations:
        _check_cancel(cancel)
        xy = grid.centres([station["grid_index"]])[0]
        for start in range(0, len(ids), 8192):
            _check_cancel(cancel)
            end = start + 8192
            covered[start:end] |= np.linalg.norm(vertices[start:end] - xy, axis=2).max(axis=1) <= station["radius_m"] + 1e-9
    return covered


def evaluate_coverage(grid, labels, stations, coverage_mode, *, cancel=None):
    grid.metric_crs()
    labels = _validate_labels(grid, labels)
    stations = normalize_stations(grid, labels, stations)
    covered = np.zeros(grid.shape, bool)
    groups = []
    keys = sorted(set(zip(grid.sector_ids[labels > 0].tolist(), labels[labels > 0].tolist())))
    for sector, label in keys:
        _check_cancel(cancel)
        ids = np.flatnonzero((grid.sector_ids.ravel() == sector) & (labels.ravel() == label))
        members = [s for s in stations if (s["sector"], s["group"]) == (sector, label)]
        local = _station_cover(grid, ids, members, coverage_mode, cancel)
        covered.ravel()[ids] = local
        groups.append({"sector": int(sector), "group": int(label), "target_count": len(ids),
            "covered_count": int(local.sum()), "coverage_fraction": float(local.mean()),
            "plate_count": len(members), "minimum_proven": False,
            "status": "edited layout; coverage verified; minimum not proved"})
    return {"stations": stations, "groups": groups, "covered": covered,
        "metadata": {"schema": "SatelliteStudioV4.EditablePlates.1", "coverage_mode": coverage_mode,
            "crs": grid.metric_crs(), "source_crs": grid.crs,
            "source_fingerprint": grid.fingerprint(), "cross_group_coverage": False,
            "radius_metric": "Euclidean in declared projected metre CRS",
            "whole_cell_rule": "all four projected corners inside ONE circle; curved geographic-cell edges are not certified",
            "optimization_scope": "finite original cell centres only; no continuous-location optimum claimed",
            "scientific_interpretation": "user-selected geometric radius, not a measured physical representativeness range"}}


def auto_plan(grid, labels, radius_m, coverage_mode, stations=(), *, selected_sectors=None,
              time_limit_s=5., max_relations=5_000_000, cancel=None, progress=None):
    radius_m = _radius(radius_m)
    labels = _validate_labels(grid, labels)
    stations = normalize_stations(grid, labels, stations)
    all_sectors = set(grid.sector_ids[labels > 0].tolist())
    selected = all_sectors if selected_sectors is None else set(map(int, selected_sectors))
    if not selected or not selected <= all_sectors:
        raise PlateInputError("Select a sector with current groups for automatic placement.")
    kept = [s for s in stations if s["source"] == "manual" or s["sector"] not in selected]
    reports = {}
    keys = sorted(set(zip(grid.sector_ids[labels > 0].tolist(), labels[labels > 0].tolist())))
    scoped = [(s, g) for s, g in keys if s in selected]
    for number, (sector, label) in enumerate(scoped, 1):
        _check_cancel(cancel)
        group_mask = (grid.sector_ids == sector) & (labels == label)
        ids = np.flatnonzero(group_mask)
        fixed = [s for s in kept if (s["sector"], s["group"]) == (sector, label)]
        if all(abs(s["radius_m"] - radius_m) <= 1e-12 for s in fixed):
            native = plan_plates(grid, np.where(group_mask, labels, 0), radius_m=radius_m,
                coverage_mode=coverage_mode, fixed_ids=[s["grid_index"] for s in fixed],
                time_limit_s=time_limit_s, max_relations=max_relations, cancel=cancel)
            fixed_ids = {s["grid_index"] for s in fixed}
            for s in native["stations"]:
                if s["grid_index"] not in fixed_ids:
                    kept.append(dict(s, id=uuid4().hex, name=f"P-{s['grid_index']}", radius_m=radius_m))
            reports[sector, label] = native["groups"][0]
        else:
            fixed_cover = _station_cover(grid, ids, fixed, coverage_mode, cancel)
            chosen = []
            if not fixed_cover.all():
                matrix, _ = _coverage(grid, ids, radius_m, coverage_mode, max_relations, cancel)
                fixed_local = np.flatnonzero(np.isin(ids, [s["grid_index"] for s in fixed]))
                covered = fixed_cover.copy()
                while not covered.all():
                    _check_cancel(cancel)
                    gains = np.asarray(matrix.T @ (~covered).astype(float)).ravel()
                    gains[fixed_local] = 0
                    gains[chosen] = 0
                    best = int(np.argmax(gains))
                    if gains[best] <= 0:
                        raise PlateInputError("Fixed radii and remaining cell-centre candidates cannot cover every target.")
                    chosen.append(best)
                    covered[matrix.indices[matrix.indptr[best]:matrix.indptr[best + 1]]] = True
                for item in chosen[::-1]:
                    rest = [n for n in chosen if n != item]
                    covered = fixed_cover | (np.asarray(matrix[:, rest].sum(axis=1)).ravel() > 0)
                    if covered.all():
                        chosen.remove(item)
            for local in chosen:
                index = int(ids[local])
                kept.append({"grid_index": index, "radius_m": radius_m, "source": "auto",
                             "id": uuid4().hex, "name": f"P-{index}"})
            # Normalize now so subsequent groups can inspect sector/group fields.
            kept = normalize_stations(grid, labels, kept)
            reports[sector, label] = {"minimum_proven": False, "candidate_count": len(ids),
                "fixed_constrained": bool(fixed), "lower_bound": len(fixed),
                "upper_bound": len(fixed) + len(chosen),
                "status": "variable-radius fixed plates + verified greedy completion; minimum not proved"}
        if progress:
            progress(number, len(scoped), f"{sector} / {label}")
    result = evaluate_coverage(grid, labels, kept, coverage_mode, cancel=cancel)
    for report in result["groups"]:
        key = report["sector"], report["group"]
        if key in reports:
            report.update(reports[key])
            if report["covered_count"] != report["target_count"]:
                raise PlateInputError("Independent coverage verification failed after automatic placement.")
    result["metadata"].update(default_radius_m=radius_m, selected_sectors=sorted(selected),
        manual_plates_preserved=True, time_limit_s_per_group=time_limit_s,
        max_relations_per_group=max_relations)
    return result
