"""Explicit grid regionalization, adjacent post-merge and finite plate coverage.

No sensor processing or LOS-to-vertical conversion is performed here. Calendar
boundaries for the annual merge statistic are explicitly interpolated between
actual observations, without extrapolation or replacing missing samples.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable
import hashlib
import json
import math
import time
from datetime import date
import re

import numpy as np


class PlateInputError(ValueError):
    """Input/settings cannot support the explicitly requested calculation."""


class Cancelled(RuntimeError):
    pass


def _check_cancel(cancel):
    if cancel is not None and cancel.is_set():
        raise Cancelled("Plate analysis cancelled; source data were not changed.")


@dataclass
class PlateGrid:
    """Original raster, with features in (date/feature, row, column) order.

    transform is the affine (a,b,c,d,e,f), pixel corner -> projected metres.
    sector_ids are user-defined integer IDs; 0 is outside the requested sectors.
    If omitted, the explicitly provided mask is one analysis sector.
    """

    values: np.ndarray
    valid_mask: np.ndarray
    transform: tuple
    crs: str
    dates: tuple[str, ...]
    unit: str
    sector_ids: np.ndarray | None = None
    source: dict = field(default_factory=dict)
    distance_crs: str | None = None

    def __post_init__(self):
        from pyproj import CRS

        self.values = np.asarray(self.values, dtype=np.float64).copy()
        if self.values.ndim == 2:
            self.values = self.values[None, ...]
        if self.values.ndim != 3 or not all(self.values.shape):
            raise PlateInputError("Values must be a nonempty feature/date × row × column array.")
        mask = np.asarray(self.valid_mask)
        if mask.shape != self.values.shape[1:] or not np.isin(mask, [0, 1]).all():
            raise PlateInputError("An explicit boolean/0–1 source mask matching the raster is required.")
        self.valid_mask = mask.astype(bool).copy()
        if self.unit != "m":
            raise PlateInputError("Plate merge input must be displacement in metres; no implicit unit/LOS conversion.")
        self.dates = tuple(str(v) for v in self.dates)
        if len(self.dates) != len(self.values) or len(set(self.dates)) != len(self.dates):
            raise PlateInputError("Provide one unique date/feature label for every input layer.")
        self.transform = tuple(float(v) for v in self.transform)
        if len(self.transform) != 6 or not np.isfinite(self.transform).all():
            raise PlateInputError("Provide six finite affine coefficients (a,b,c,d,e,f).")
        a, b, _, d, e, _ = self.transform
        if abs(a * e - b * d) == 0:
            raise PlateInputError("Raster transform is singular.")
        try:
            crs = CRS.from_user_input(self.crs)
        except Exception as exc:
            raise PlateInputError("A declared projected metre CRS is required.") from exc
        self.crs = crs.to_string()
        if self.distance_crs is not None:
            self.metric_crs()  # Check an explicitly supplied metric CRS now.
        if self.sector_ids is None:
            self.sector_ids = self.valid_mask.astype(np.int64)
        else:
            sectors = np.asarray(self.sector_ids)
            if sectors.shape != self.valid_mask.shape or not np.isfinite(sectors).all() or (sectors < 0).any() or not np.equal(sectors, np.floor(sectors)).all():
                raise PlateInputError("Sector IDs must be nonnegative integers on the identical grid; 0 means excluded.")
            self.sector_ids = sectors.astype(np.int64).copy()
        self.source = dict(self.source)
        for array in (self.values, self.valid_mask, self.sector_ids):
            array.setflags(write=False)

    @property
    def shape(self):
        return self.valid_mask.shape

    def support(self, feature_indices=None):
        selected = self.indices(feature_indices)
        # A Euclidean feature distance/mean is undefined if a selected feature is
        # missing. Report that exclusion; never invent a value for that feature.
        return self.valid_mask & (self.sector_ids > 0) & np.all(np.isfinite(self.values[selected]), axis=0)

    def indices(self, indices=None):
        if indices is None:
            return np.arange(len(self.values))
        raw = np.asarray(indices)
        if raw.ndim != 1 or not len(raw) or not np.issubdtype(raw.dtype, np.integer):
            raise PlateInputError("Select at least one integer feature/date index.")
        if len(np.unique(raw)) != len(raw) or (raw < 0).any() or (raw >= len(self.values)).any():
            raise PlateInputError("Feature/date selection is duplicated or outside the input.")
        return raw.astype(int)

    def metric_crs(self):
        from pyproj import CRS
        try:
            candidate = CRS.from_user_input(self.distance_crs or self.crs)
        except Exception as exc:
            raise PlateInputError("Provide a valid projected metre analysis CRS.") from exc
        if not candidate.is_projected or len(candidate.axis_info) < 2 or any(
            not math.isclose(axis.unit_conversion_factor, 1., abs_tol=1e-12, rel_tol=0)
            for axis in candidate.axis_info[:2]
        ):
            raise PlateInputError("Radius requires an explicit projected metre analysis CRS. Coordinates may be projected without resampling the original raster.")
        return candidate.to_string()

    def _project_xy(self, xy):
        from pyproj import Transformer, CRS
        target = self.metric_crs()
        if CRS.from_user_input(self.crs) == CRS.from_user_input(target):
            return xy
        transformer = Transformer.from_crs(self.crs, target, always_xy=True)
        x, y = transformer.transform(xy[..., 0], xy[..., 1])
        result = np.stack((x, y), axis=-1)
        if not np.isfinite(result).all():
            raise PlateInputError("Coordinates cannot be projected into the selected metric analysis CRS.")
        return result

    def centres(self, flat_ids, *, projected=True):
        rows, cols = np.unravel_index(np.asarray(flat_ids, dtype=int), self.shape)
        a, b, c, d, e, f = self.transform
        xy = np.column_stack((a*(cols+.5)+b*(rows+.5)+c, d*(cols+.5)+e*(rows+.5)+f))
        return self._project_xy(xy) if projected else xy

    def corners(self):
        a, b, _, d, e, _ = self.transform
        return np.array([(sx*a/2+sy*b/2, sx*d/2+sy*e/2) for sx in (-1, 1) for sy in (-1, 1)])

    def cell_corners(self, flat_ids):
        native = self.centres(flat_ids, projected=False)[:, None, :]+self.corners()[None, :, :]
        return self._project_xy(native)

    def fingerprint(self):
        h = hashlib.sha256()
        for array in (self.values, self.valid_mask, self.sector_ids):
            h.update(str(array.shape).encode()); h.update(array.tobytes())
        h.update(json.dumps([self.transform, self.crs, self.dates, self.unit]).encode())
        return h.hexdigest()


def _edges(support, sectors):
    """Undirected rook edges, within explicit sectors, no bridges over masks."""
    h, w = support.shape
    ids = np.arange(h*w).reshape(h, w)
    horizontal = support[:, :-1] & support[:, 1:] & (sectors[:, :-1] == sectors[:, 1:])
    vertical = support[:-1] & support[1:] & (sectors[:-1] == sectors[1:])
    return np.concatenate((np.column_stack((ids[:, :-1][horizontal], ids[:, 1:][horizontal])),
                           np.column_stack((ids[:-1][vertical], ids[1:][vertical])))).astype(int)


def _partition(nodes, tree):
    adjacency = {i: [] for i in nodes}
    for u, v in tree:
        adjacency[u].append(v); adjacency[v].append(u)
    components = []
    seen = set()
    for node in sorted(nodes):
        if node in seen:
            continue
        stack = [node]; seen.add(node); component = []
        while stack:
            u = stack.pop(); component.append(u)
            for v in adjacency[u]:
                if v not in seen:
                    seen.add(v); stack.append(v)
        components.append(sorted(component))
    return components, adjacency


def skater_regions(grid: PlateGrid, n_clusters: int, feature_indices=None, *, start_year=2019, end_year=2025, cancel=None, progress=None):
    """Euclidean Kruskal MST followed by deterministic greedy SSE cuts.

    The declared implementation is SKATER-style, not an assertion of identical
    labels to PySAL's default Manhattan/absolute-distance objective. k is the
    requested TOTAL number of regions per sector, including disconnected parts.
    """
    if not isinstance(n_clusters, (int, np.integer)) or n_clusters < 1:
        raise PlateInputError("Choose a positive integer number of groups per sector.")
    selected = grid.indices(feature_indices)
    annual = last_year_los_features(grid, start_year, end_year)
    support = grid.support(selected) & annual["support"]
    objective = annual["representative"].reshape(-1, 1)
    if not support.any():
        raise PlateInputError("No source-mask cells have all explicitly selected features.")
    features = grid.values[selected].reshape(len(selected), -1).T
    edges = _edges(support, grid.sector_ids)
    sectors = grid.sector_ids.ravel()
    labels = np.zeros(grid.shape, dtype=np.int64)
    next_label = 1; reports = []
    sector_list = np.unique(sectors[support.ravel()])
    for index, sector in enumerate(sector_list):
        _check_cancel(cancel)
        nodes = np.flatnonzero(support.ravel() & (sectors == sector)).tolist()
        if n_clusters > len(nodes):
            raise PlateInputError(f"Sector {sector}: requested {n_clusters} groups for {len(nodes)} cells.")
        sector_edges = edges[sectors[edges[:, 0]] == sector]
        costs = np.linalg.norm(features[sector_edges[:, 0]]-features[sector_edges[:, 1]], axis=1)
        if not np.isfinite(costs).all():
            raise PlateInputError("Feature distances overflow; check displacement units/input values.")
        # Explicit Kruskal keeps zero-distance edges, including truly constant
        # neighbours; sparse zero conventions must not turn them into islands.
        parent = {v: v for v in nodes}
        def root(v):
            while parent[v] != v:
                parent[v] = parent[parent[v]]; v = parent[v]
            return v
        tree = set()
        order = np.lexsort((sector_edges[:, 1], sector_edges[:, 0], costs))
        for j in order:
            u, v = map(int, sector_edges[j]); ru, rv = root(u), root(v)
            if ru != rv:
                parent[rv] = ru; tree.add((min(u, v), max(u, v)))
        components, adjacency = _partition(nodes, tree)
        initial_components = len(components)
        if initial_components > n_clusters:
            raise PlateInputError(f"Sector {sector} has {initial_components} disconnected parts; k={n_clusters} cannot connect them without inventing edges.")
        cuts = []
        while len(components) < n_clusters:
            _check_cancel(cancel)
            best = None
            for component in components:
                if len(component) < 2:
                    continue
                # Root each current tree once. Subtree count and feature sum
                # provide the exact SSE improvement for every candidate cut.
                start = component[0]; parents = {start: -1}; traversal = [start]
                for u in traversal:
                    for v in sorted(adjacency[u]):
                        if v != parents[u]:
                            parents[v] = u; traversal.append(v)
                count = {u: 1 for u in component}
                sums = {u: objective[u].copy() for u in component}
                total = np.sum(objective[component], axis=0); n = len(component)
                for u in reversed(traversal):
                    p = parents[u]
                    if p == -1:
                        continue
                    left_n = count[u]; right_n = n-left_n
                    diff = sums[u]/left_n-(total-sums[u])/right_n
                    gain = float(left_n*right_n/n*np.dot(diff, diff))
                    edge = (min(u, p), max(u, p))
                    choice = (-gain, edge)
                    if best is None or choice < best:
                        best = choice
                    count[p] += count[u]; sums[p] += sums[u]
            if best is None or not np.isfinite(best[0]):
                raise PlateInputError("Cannot determine a finite spanning-tree cut.")
            tree.remove(best[1]); cuts.append({"edge": list(best[1]), "sse_reduction_m2": -best[0]})
            components, adjacency = _partition(nodes, tree)
        for component in components:
            labels.ravel()[component] = next_label; next_label += 1
        reports.append({"sector": int(sector), "cells": len(nodes), "connected_components": initial_components,
                        "groups": len(components), "cuts": cuts})
        if progress:
            progress(index+1, len(sector_list), f"Regionalized sector {sector}")
    return {"labels": labels, "support": support, "metadata": {
        "algorithm": "SKATER-style Euclidean Kruskal MST / greedy SSE cuts", "optimal_regionalization_claim": False,
        "adjacency": "rook, within sectors, masked cells excluded", "groups_per_sector": int(n_clusters),
        "feature_dates": [grid.dates[i] for i in selected], "feature_scaling": "none; original metres",
        "sse_feature": "last-year annual displacement", "sse_unit": "(m/year)^2",
        "annual_definition": annual["metadata"],
        "source_mask_cells": int(grid.valid_mask.sum()), "outside_sector_cells": int((grid.valid_mask & (grid.sector_ids == 0)).sum()),
        "incomplete_feature_cells": int((grid.valid_mask & (grid.sector_ids > 0) & ~support).sum()),
        "analysis_cells": int(support.sum()), "source_fingerprint": grid.fingerprint(), "sectors": reports}}


def _validate_labels(grid, labels, support=None):
    raw = np.asarray(labels)
    if raw.shape != grid.shape or not np.isfinite(raw).all() or (raw < 0).any() or not np.equal(raw, np.floor(raw)).all():
        raise PlateInputError("Region labels must be nonnegative integers on the input grid; 0 is excluded.")
    result = raw.astype(np.int64)
    allowed = grid.valid_mask & (grid.sector_ids > 0) if support is None else support
    if ((result > 0) & ~allowed).any():
        raise PlateInputError("Region labels include masked, missing-feature or out-of-sector cells.")
    if not (result > 0).any():
        raise PlateInputError("No labelled cells are available.")
    # Label identities include sector IDs; matching numeric labels in different
    # sectors are valid and must never permit cross-sector merging/coverage.
    return result


def _calendar_observations(grid):
    """Actual daily observation labels, sorted without reordering source data."""
    days = []
    for label in grid.dates:
        text = str(label).strip()
        if re.fullmatch(r"\d{8}", text):
            text = f"{text[:4]}-{text[4:6]}-{text[6:]}"
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
            raise PlateInputError("Annual LOS analysis requires actual YYYY-MM-DD or YYYYMMDD observation dates; feature/year labels are insufficient.")
        try:
            days.append(date.fromisoformat(text))
        except ValueError as exc:
            raise PlateInputError(f"Invalid observation date: {label}.") from exc
    ordinal = np.array([day.toordinal() for day in days], dtype=np.int64)
    if len(np.unique(ordinal)) != len(ordinal):
        raise PlateInputError("Observation dates must be unique calendar days, including differently formatted dates.")
    return days, np.argsort(ordinal, kind="stable"), ordinal


def _analysis_years(start_year, end_year):
    if any(isinstance(v, (bool, np.bool_)) or not isinstance(v, (int, np.integer)) for v in (start_year, end_year)):
        raise PlateInputError("Analysis start/end years must be integers.")
    if not 1 <= start_year <= end_year <= 9998:
        raise PlateInputError("Choose an ordered year range between 1 and 9998; the following January 1 is required.")
    return list(range(int(start_year), int(end_year)+1))


def year_end_feature_indices(grid: PlateGrid, start_year=2019, end_year=2025):
    """Last actual observation in each requested year, for cumulative MST distances.

    These cumulative LOS features are distinct from the annual increments used
    in the later merge. December 31 values are not invented for initial SKATER.
    """
    years = _analysis_years(start_year, end_year)
    days, order, _ = _calendar_observations(grid)
    result = []
    for year in years:
        indices = [int(i) for i in order if days[i].year == year]
        if not indices:
            raise PlateInputError(f"No actual LOS observation exists in {year}; an annual SKATER feature cannot be fabricated.")
        result.append(indices[-1])
    return np.asarray(result, dtype=int)


def annual_los_features(grid: PlateGrid, start_year=2019, end_year=2025):
    """Calendar-year LOS differences from bracketed January 1 boundaries.

    A boundary exactly on an observation uses that sample. Otherwise the two
    immediately neighbouring actual dates are linearly interpolated. A missing
    bracketing value remains missing; no search past a data gap is performed.
    Returned arrays are derived copies and the original raster is unchanged.
    """
    years = _analysis_years(start_year, end_year)
    days, order, ordinal = _calendar_observations(grid)
    sorted_days = ordinal[order]
    boundaries = [date(year, 1, 1) for year in range(years[0], years[-1]+2)]
    values = []; samples = []
    for boundary in boundaries:
        target = boundary.toordinal()
        if target < sorted_days[0] or target > sorted_days[-1]:
            raise PlateInputError(f"Cannot form annual LOS boundary {boundary.isoformat()}: actual observations do not bracket it. Load the full dated time series; year-end features alone cannot supply calendar-year changes. Extrapolation is disabled.")
        position = int(np.searchsorted(sorted_days, target))
        if sorted_days[position] == target:
            indices = [int(order[position])]; weights = [1.]
            value = grid.values[indices[0]].copy()
        else:
            left, right = int(order[position-1]), int(order[position])
            weight = float((target-ordinal[left])/(ordinal[right]-ordinal[left]))
            indices = [left, right]; weights = [1.-weight, weight]
            with np.errstate(invalid="ignore", over="ignore"):
                value = grid.values[left]*(1.-weight)+grid.values[right]*weight
        values.append(value)
        samples.append({"date": boundary.isoformat(), "source_indices": indices,
                        "source_dates": [grid.dates[i] for i in indices], "weights": weights,
                        "interpolated": len(indices) == 2})
    with np.errstate(invalid="ignore", over="ignore"):
        annual = np.diff(np.asarray(values), axis=0)
        representative = annual.mean(axis=0)
    support = grid.valid_mask & (grid.sector_ids > 0) & np.all(np.isfinite(annual), axis=0) & np.isfinite(representative)
    return {"values": annual, "representative": representative, "support": support,
            "metadata": {"start_year": years[0], "end_year": years[-1], "years": years,
                         "boundary_dates": [v.isoformat() for v in boundaries], "boundary_samples": samples,
                         "annual_definition": "LOS(next January 1) - LOS(January 1)",
                         "boundary_method": "linear interpolation between immediately bracketing actual observations",
                         "mean": "equal-weight calendar-year increments per cell; equal-weight cells per group",
                         "annual_unit": "m", "representative_unit": "m/year",
                         "component": grid.source.get("component", "unspecified displacement"),
                         "los_to_vertical_conversion": False, "extrapolation": False, "zero_fill": False,
                         "incomplete_boundary_cells": int((grid.valid_mask & (grid.sector_ids > 0) & ~support).sum())}}


def last_year_los_features(grid: PlateGrid, start_year=2019, end_year=2025):
    """Last calendar year only; year-end is the following January 1 boundary.

    The start year defines the MST history, not an averaging window for SSE.
    Reuse the exact/bracketed boundary calculation, never extrapolate.
    """
    _analysis_years(start_year, end_year)
    result = annual_los_features(grid, end_year, end_year)
    result['metadata'].update(
        statistic='last-year annual displacement',
        analysis_start_year=int(start_year), analysis_end_year=int(end_year),
        mean='last calendar-year increment per cell; cell-weighted group mean',
        method_version='last-year-sse-merge-20261030')
    return result


def merge_regions(grid: PlateGrid, initial_labels, *, threshold_m: float = .025,
                  feature_indices=None, start_year=2019, end_year=2025, cancel=None):
    """Closest adjacent last-year annual LOS difference, strict < m/year threshold.

    Initial SKATER labels are not recalculated here; both SSE and merge use the last year.
    feature_indices is retained only as initial-feature provenance: annual
    boundaries always use the complete supplied actual observation time series.
    """
    if not np.isfinite(threshold_m) or threshold_m < 0:
        raise PlateInputError("Provide a finite nonnegative mean annual LOS merge threshold in m/year.")
    _check_cancel(cancel)
    selected = grid.indices(feature_indices) if feature_indices is not None else year_end_feature_indices(grid, start_year, end_year)
    annual = last_year_los_features(grid, start_year, end_year)
    labels = _validate_labels(grid, initial_labels)
    missing = (labels > 0) & ~annual["support"]
    if missing.any():
        raise PlateInputError(f"{int(missing.sum())} labelled cells lack finite observations at a required annual boundary. Annual LOS merging cannot fill these gaps or silently change the initial groups.")
    features = annual["values"].reshape(len(annual["metadata"]["years"]), -1).T
    edges = _edges(labels > 0, grid.sector_ids)
    result = np.zeros(grid.shape, dtype=np.int64)
    groups = []; steps = []; warnings = []; new_label = 1
    eps_m = 1e-12  # m/year numerical guard, consistent with the report calculation.
    for sector in np.unique(grid.sector_ids[labels > 0]):
        _check_cancel(cancel)
        chosen = (labels > 0) & (grid.sector_ids == sector)
        states = {}
        for label in np.unique(labels[chosen]):
            ids = np.flatnonzero(chosen.ravel() & (labels.ravel() == label))
            # Imported labels are checked for topology rather than reclassified.
            own_edges = [tuple(map(int, e)) for e in edges if labels.ravel()[e[0]] == label and labels.ravel()[e[1]] == label and grid.sector_ids.ravel()[e[0]] == sector]
            if len(_partition(ids.tolist(), own_edges)[0]) != 1:
                raise PlateInputError(f"Sector {sector}, group {label} is not rook-connected; review the supplied grouping.")
            states[(int(label),)] = {"cells": ids, "mean": features[ids].mean(axis=0)}
        pairs = set()
        for u, v in edges:
            if grid.sector_ids.ravel()[u] == sector and labels.ravel()[u] != labels.ravel()[v]:
                pairs.add(tuple(sorted((int(labels.ravel()[u]), int(labels.ravel()[v])))))
        def adjacent(a, b):
            return any(tuple(sorted((u, v))) in pairs for u in a for v in b)
        while True:
            _check_cancel(cancel)
            keys = sorted(states); candidates = []
            for i, a in enumerate(keys):
                for b in keys[i+1:]:
                    difference = abs(float(states[a]["mean"].mean()-states[b]["mean"].mean()))
                    if adjacent(a, b) and difference < threshold_m-eps_m:
                        candidates.append((difference, a, b))
            if not candidates:
                break
            difference, a, b = min(candidates)
            sa, sb = states.pop(a), states.pop(b)
            n_a, n_b = len(sa["cells"]), len(sb["cells"])
            joined = tuple(sorted(a+b))
            states[joined] = {"cells": np.sort(np.concatenate((sa["cells"], sb["cells"]))),
                              "mean": (n_a*sa["mean"]+n_b*sb["mean"])/(n_a+n_b)}
            steps.append({"sector": int(sector), "left": list(a), "right": list(b),
                          "difference_m": difference, "difference_m_per_year": difference,
                          "merged": list(joined), "cell_counts_before": [n_a, n_b],
                          "merged_mean_annual_los_m_per_year": float(states[joined]["mean"].mean())})
        keys = sorted(states)
        for i, a in enumerate(keys):
            for b in keys[i+1:]:
                delta = abs(float(states[a]["mean"].mean()-states[b]["mean"].mean()))
                if delta < threshold_m-eps_m:
                    warnings.append({"sector": int(sector), "left": list(a), "right": list(b),
                                     "difference_m": delta, "difference_m_per_year": delta,
                                     "reason": "Similar mean annual LOS but groups are not adjacent"})
        for key in keys:
            group = states[key]; result.ravel()[group["cells"]] = new_label
            groups.append({"sector": int(sector), "label": new_label, "initial_labels": list(key),
                           "cells": len(group["cells"]), "mean_vector_m": group["mean"].tolist(),
                           "annual_los_m": group["mean"].tolist(),
                           "merge_mean_m": float(group["mean"].mean()),
                           "mean_annual_los_m_per_year": float(group["mean"].mean())})
            new_label += 1
    return {"labels": result, "groups": groups, "steps": steps, "review_required": warnings,
            "metadata": dict(annual["metadata"], algorithm="adjacent minimum last-year-annual-LOS-difference post-merge",
                         threshold_m=float(threshold_m), threshold_m_per_year=float(threshold_m),
                         comparison="difference < threshold - 1e-12 m/year",
                         numerical_guard_m_per_year=eps_m,
                         initial_feature_dates=[grid.dates[i] for i in selected],
                         feature_dates=[grid.dates[i] for i in selected],
                         source_fingerprint=grid.fingerprint())}


def _coverage(grid, flat_ids, radius_m, mode, max_relations, cancel):
    from scipy.spatial import cKDTree
    from scipy.sparse import csc_matrix

    if not np.isfinite(radius_m) or radius_m <= 0 or mode not in ("cell", "center"):
        raise PlateInputError("Choose a positive finite radius and 'cell' or 'center' coverage.")
    from pyproj import CRS
    metric_crs = grid.metric_crs()
    native_metric = CRS.from_user_input(grid.crs) == CRS.from_user_input(metric_crs)
    if mode == "cell" and native_metric and radius_m+1e-9 < np.max(np.linalg.norm(grid.corners(), axis=1)):
        raise PlateInputError("Radius is smaller than the centre-to-farthest-corner distance; whole-cell coverage is impossible.")
    xy = grid.centres(flat_ids)
    vertices = grid.cell_corners(flat_ids) if mode == "cell" else xy[:, None, :]
    # After a nonlinear projection a transformed centre need not be exactly
    # inside the convex hull of the transformed corners. This conservative
    # search padding cannot omit a valid four-corner candidate on that basis.
    search_padding = 0. if native_metric or mode == "center" else float(np.linalg.norm(vertices-xy[:, None, :], axis=2).max())
    tree = cKDTree(xy); rows = []; cols = []; n = len(flat_ids)
    for j, station in enumerate(xy):
        _check_cancel(cancel)
        possible = np.array(tree.query_ball_point(station, radius_m+search_padding+1e-9), dtype=int)
        # All four corners must lie within ONE circle, not a union of circles.
        distance = np.linalg.norm(vertices[possible]-station, axis=2).max(axis=1)
        covered = possible[distance <= radius_m+1e-9]
        if len(rows)+len(covered) > max_relations:
            raise PlateInputError(f"Coverage exceeds the declared {max_relations:,}-relation memory guard. No candidates were discarded; use smaller explicit groups or a higher guard.")
        rows.extend(covered.tolist()); cols.extend([j]*len(covered))
    return csc_matrix((np.ones(len(rows)), (rows, cols)), shape=(n, n)), xy


def plan_plates(grid: PlateGrid, labels, *, radius_m: float, coverage_mode: str,
                fixed_ids=(), time_limit_s: float = 5., max_relations: int = 5_000_000,
                cancel=None, progress: Callable | None = None):
    """Finite equal-cost set cover, one problem per sector/label.

    Centres of eligible cells are the only installation candidates. A geometric
    radius is user specified, not inferred as a measurement correlation range.
    A time-limited feasible solution is never called a proven minimum.
    """
    from scipy.optimize import milp, Bounds, LinearConstraint

    if not np.isfinite(time_limit_s) or time_limit_s <= 0:
        raise PlateInputError("Solver time limit must be a positive number of seconds per group.")
    if not isinstance(max_relations, (int, np.integer)) or max_relations < 1:
        raise PlateInputError("Coverage relation memory guard must be a positive integer.")
    labels = _validate_labels(grid, labels)
    fixed = np.asarray(tuple(fixed_ids))
    if fixed.size and (not np.issubdtype(fixed.dtype, np.integer) or (fixed < 0).any() or (fixed >= labels.size).any() or len(np.unique(fixed)) != len(fixed)):
        raise PlateInputError("Fixed plate IDs must be distinct valid source-grid indices.")
    fixed = fixed.astype(int)
    if fixed.size and (labels.ravel()[fixed] == 0).any():
        raise PlateInputError("A fixed station is outside the current labelled support.")
    keys = sorted(set(zip(grid.sector_ids[labels > 0].tolist(), labels[labels > 0].tolist())))
    reports = []; stations = []; covered_grid = np.zeros(grid.shape, dtype=bool)
    for group_i, (sector, label) in enumerate(keys):
        _check_cancel(cancel); started = time.perf_counter()
        ids = np.flatnonzero((labels.ravel() == label) & (grid.sector_ids.ravel() == sector))
        coverage, xy = _coverage(grid, ids, radius_m, coverage_mode, max_relations, cancel)
        csr = coverage.tocsr(); n = len(ids)
        if (np.diff(csr.indptr) == 0).any():
            raise PlateInputError(f"Sector {sector}, group {label}: some targets have no covering candidate.")
        fixed_local = np.flatnonzero(np.isin(ids, fixed)); chosen = fixed_local.tolist()
        covered = np.zeros(n, dtype=bool)
        for j in chosen:
            covered[coverage.indices[coverage.indptr[j]:coverage.indptr[j+1]]] = True
        # Deterministic feasible incumbent remains available if the exact solver
        # ends before finding any solution. This alone is not an optimum proof.
        while not covered.all():
            _check_cancel(cancel)
            gains = np.asarray(coverage.T @ (~covered).astype(float)).ravel()
            j = int(np.argmax(gains))
            if gains[j] <= 0:
                raise PlateInputError("Could not build a complete finite-candidate cover.")
            chosen.append(j); covered[coverage.indices[coverage.indptr[j]:coverage.indptr[j+1]]] = True
        for j in chosen[::-1]:
            if j in fixed_local:
                continue
            rest = [v for v in chosen if v != j]
            if rest and np.all(np.asarray(coverage[:, rest].sum(axis=1)).ravel() > 0):
                chosen.remove(j)
        lower = max(len(fixed_local), 1)
        fixed_cover = bool(len(fixed_local) and np.all(np.asarray(coverage[:, fixed_local].sum(axis=1)).ravel() > 0))
        optimal = len(chosen) == 1 or fixed_cover
        status = "proven minimum on finite candidates" if optimal else "feasible; minimum not proved"
        solver_message = "single station/fixed-cover proof" if optimal else ""
        if not optimal:
            bounds_lower = np.zeros(n); bounds_lower[fixed_local] = 1
            answer = milp(np.ones(n), integrality=np.ones(n), bounds=Bounds(bounds_lower, np.ones(n)),
                          constraints=LinearConstraint(coverage, np.ones(n), np.full(n, np.inf)),
                          options={"time_limit": float(time_limit_s), "mip_rel_gap": 0.})
            _check_cancel(cancel)
            solver_message = str(answer.message)
            if answer.x is not None:
                proposed = np.flatnonzero(answer.x > .5)
                if np.isfinite(answer.x).all() and np.max(np.abs(answer.x-np.round(answer.x))) <= 1e-6 and np.all(np.isin(fixed_local, proposed)) and len(proposed) and np.all(np.asarray(coverage[:, proposed].sum(axis=1)).ravel() > 0):
                    if len(proposed) < len(chosen):
                        chosen = proposed.tolist()
            bound = getattr(answer, "mip_dual_bound", None)
            if bound is not None and np.isfinite(bound):
                lower = max(lower, int(math.ceil(float(bound)-1e-7)))
            if lower > len(chosen):
                raise PlateInputError("Solver bound conflicts with independently verified cover; no optimality claim saved.")
            optimal = lower == len(chosen)
            if optimal:
                status = "proven minimum on finite candidates"
        if optimal:
            lower = len(chosen)
        chosen = sorted(chosen, key=lambda v: int(ids[v]))
        actual_covered = np.asarray(coverage[:, chosen].sum(axis=1)).ravel() > 0
        if not actual_covered.all() or not np.all(np.isin(fixed_local, chosen)):
            raise PlateInputError("Independent coverage verification failed.")
        covered_grid.ravel()[ids] = actual_covered
        for j in chosen:
            stations.append({"sector": int(sector), "group": int(label), "grid_index": int(ids[j]),
                             "easting_m": float(xy[j, 0]), "northing_m": float(xy[j, 1]),
                             "source": "fixed" if j in fixed_local else "auto"})
        reports.append({"sector": int(sector), "group": int(label), "target_count": n, "candidate_count": n,
                        "covered_count": int(actual_covered.sum()), "plate_count": len(chosen),
                        "lower_bound": lower, "upper_bound": len(chosen), "minimum_proven": optimal,
                        "fixed_constrained": bool(len(fixed_local)), "status": status,
                        "solver_message": solver_message, "elapsed_s": time.perf_counter()-started})
        if progress:
            progress(group_i+1, len(keys), f"Covered sector {sector}, group {label}")
    return {"stations": stations, "groups": reports, "covered": covered_grid,
            "metadata": {"schema": "SatelliteStudioV3.Plates.1", "source": grid.source,
                         "source_fingerprint": grid.fingerprint(), "crs": grid.metric_crs(), "source_crs": grid.crs, "transform": grid.transform,
                         "radius_m": float(radius_m), "radius_metric": "Euclidean in declared projected metre CRS",
                         "coverage_mode": coverage_mode, "cross_group_coverage": False,
                         "candidate_rule": "centres of current labelled valid cells, within same sector and group",
                         "whole_cell_rule": "all four projected cell corners inside ONE station circle; for a nonlinear CRS transform this tests the corner polygon, not curved edges",
                         "time_limit_s_per_group": float(time_limit_s), "max_relations_per_group": int(max_relations),
                         "optimization_scope": "finite candidates and fixed sites only; no continuous-location or field design optimum claimed",
                         "scientific_interpretation": "geometric planning; radius is not an inferred physical representativeness range"}}


def save_grid(path, grid: PlateGrid, initial_labels=None):
    """Portable current-data interchange; numeric arrays only, no pickle."""
    meta = {"transform": grid.transform, "crs": grid.crs, "dates": grid.dates, "unit": grid.unit, "source": grid.source, "distance_crs": grid.distance_crs}
    content = {"values": grid.values, "valid_mask": grid.valid_mask, "sector_ids": grid.sector_ids,
               "metadata": np.array(json.dumps(meta, ensure_ascii=False))}
    if initial_labels is not None:
        content["initial_labels"] = _validate_labels(grid, initial_labels)
    np.savez_compressed(path, **content)


def load_grid(path):
    with np.load(path, allow_pickle=False) as data:
        meta = json.loads(str(data["metadata"]))
        grid = PlateGrid(data["values"], data["valid_mask"], tuple(meta["transform"]), meta["crs"],
                         tuple(meta["dates"]), meta["unit"], data["sector_ids"] if "sector_ids" in data else None,
                         meta.get("source", {}), meta.get("distance_crs"))
        labels = _validate_labels(grid, data["initial_labels"]) if "initial_labels" in data else None
    return grid, labels


def export_plan(path, result):
    """Write labels/coverage separately in NPZ and traceable plain JSON report."""
    def clean(value):
        if isinstance(value, np.ndarray):
            return value.tolist()
        if isinstance(value, np.generic):
            return value.item()
        if isinstance(value, dict):
            return {k: clean(v) for k, v in value.items()}
        if isinstance(value, (tuple, list)):
            return [clean(v) for v in value]
        return value
    Path(path).write_text(json.dumps(clean(result), ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
