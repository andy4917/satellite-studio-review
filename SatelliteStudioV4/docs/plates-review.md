# V3 SKATER and variable-radius plate review

Reviewed 2026-10-07. This is a code/method review and synthetic plus archived-reference regression record. No 2025 ASC/DESC field-validation result is claimed here.

## Reference actually supplied

`references/SatelliteStudio_SKATER_Plates_VariableRadius.html`, SHA-256 `1C4D2AF5D2A98A33F2BBE1768B3EEA5CE4D3EC19BB4D6E87C04E159966CC4282`.

The HTML contains three distinct stages, which must not be called one SKATER algorithm:

1. **Previously saved initial groups**: sector-wise `group_k3.csv` from `SKATER_GREEN_BOUNDARY_k1-k7.zip`. The HTML describes seven actual year-end relative LOS displacement observations from 2019–2025, Euclidean vector distances, 20 m rook adjacency, Kruskal MST and greedy SKATER-style cuts. It loads these labels; it does not recalculate them. The initial generator itself is not supplied by this HTML, so exact regeneration of its initial labels/objective is unverified.
2. **Adjacent post-merge**: select the lowest absolute scalar-mean difference among adjacent groups in the same sector; merge only for `difference < threshold - 1e-12 m`; update the mean by cell counts and repeat. Ties use original group IDs. Nonadjacent similar groups are flagged, never connected. The scalar is either one selected observation or an equal-weight mean of selected observations. An average is not an RMS distance, slope or annual increment. The old seven-year mean is explicitly provisional in the reference, not an approved default.
3. **Plate coverage**: candidate locations are centres of valid cells in the same final group. Every target must be covered by a circle from that group. In `cell` mode, one circle must contain all four cell corners; combined partial coverage by multiple circles does not count. In `center` mode only the centre is tested. One or more plates per nonempty group follows from full coverage. Radius is user specified. Fixed/manual plates constrain the optimization.

The old demonstration has 24 image-derived sectors / 3,706 selected cells inside a 149 × 181 source grid. Its green image is a historical boundary reference, not a surveyed slope/road boundary. Those masks, dates, 120 m radius, 0.05 m threshold and k=3 are **not imported as defaults into V3's current-data workflow**. The original HTML remains available only as an explicitly labelled historical viewer.

## Implemented V3 contracts

`studio_v3.plates.PlateGrid` accepts the current displacement cube, explicit boolean source mask, native affine transform, native CRS, exact observation labels, metre unit, optional user sector IDs, and provenance. No LOS-to-vertical conversion occurs here. Callers must identify E, U or LOS in provenance. Zero is a valid observation. Missing selected features are not interpolated or filled; exclusions are counted. Selecting fewer observations is an explicit user action. No source values, raster indices or source mask are modified.

Native entry point: `PlatesPanel.set_grid(values, valid_mask, transform, crs, dates, unit='m', sector_ids=None, initial_labels=None, source=None)`. `valid_mask` must be two-dimensional; pass a V3 fusion result's `support_mask`, not its three-dimensional per-date `valid` cube. Finite values in the chosen observations determine feature support. `.worker is not None` reports an active calculation. The parent must prevent application teardown while this worker runs; Stop cancels between steps and after the current bounded MILP solve.

The parent may send the selected E or U component. `save_grid` / `load_grid` provide a numeric NPZ interchange without pickle. It records dates, mask, transform, CRS, source provenance, optional sectors and optional initial group labels. A region without a supplied sector layer is explicitly treated as one analysis sector; no old green boundary is inferred. Source values and masks are copied read-only internally.

### Initial regionalization

`skater_regions` implements **SKATER-style Euclidean Kruskal MST / greedy SSE cuts**. Rook edges exist only between selected source cells in the same sector. Zero-distance edges are retained explicitly. For every cut, the tree edge with greatest reduction in within-region squared Euclidean deviation is removed; ties use source cell indices. No temporal feature standardization is automatic. The requested k is the total number of regions **per sector**, including disconnected components. If k is smaller than the existing number of disconnected components or larger than the number of cells, calculation is blocked with the reason; islands are not silently joined, removed or assigned a different k.

PySAL documents SKATER as spanning-tree pruning. Its `spopt` defaults use Manhattan distance and distance-to-centre aggregation, with configurable dissimilarity/reduction/centre and island handling. Therefore this declared Euclidean/SSE variant is not advertised as numerically identical to PySAL defaults or as globally optimal regionalization. Users can also supply existing connected SKATER labels, retaining them exactly before the optional post-merge. [Official PySAL SKATER tutorial](https://pysal.org/spopt/notebooks/skater.html), [official implementation](https://pysal.org/spopt/_modules/spopt/region/skater.html).

### Post-merge

The reference's adjacency rule, weighted update, strict threshold and tie rule are reproduced. The user enters the threshold; no 0.05 m default is imposed. The same chosen observations define the merge scalar unless existing labels are supplied. A multi-date scalar mean can hide opposite temporal patterns; the UI states this and records exact selected labels. `review_required` records final nonadjacent pairs below the threshold. Group-average displacement is not a risk or significance classification.

### Radius, CRS and geometry

Radius is Euclidean distance in an explicitly declared projected **metre** analysis CRS. A projected metre native grid can use its CRS. For a geographic or feet-based reference grid, users must enter an appropriate metric analysis CRS. Only coordinates of original centres/corners are transformed; no displacement raster is resampled and source indices/values stay unchanged. `always_xy=True` prevents silent latitude/longitude order swaps. Choice of projection and local distortion still need review; metre units alone do not certify local accuracy. [Official pyproj Transformer documentation](https://pyproj4.github.io/pyproj/stable/api/transformer.html).

For an affine cell already in that metric CRS, testing all four corners is equivalent to containing the entire parallelogram cell, because a circle is convex. Rotation and unequal cell dimensions are supported. For a nonlinear geographic-to-projected transformation, the test explicitly concerns the **four projected corners and their polygon**; it does not prove containment of curved transformed cell edges. The UI therefore says “All four cell corners,” and metadata retains this limitation. Search padding prevents a transformed-centre approximation from omitting a valid four-corner candidate.

The illustrative 20 m square requires at least `sqrt(10² + 10²)` metres radius for even its own centre to cover its corners. This is a geometric feasibility condition, not a data-quality threshold. The code uses the actual affine geometry, never a hard-coded 20 m size. Coverage uses a declared 1e-9 m floating-point distance tolerance inherited from the reference.

### Finite candidate cover and honest optimality

The optimization is `min Σ_j x_j`, subject to `Σ_{j covering i} x_j >= 1` for every target and `x_j ∈ {0,1}`; fixed sites have `x_j=1`. Problems are independent by sector and final group. The implementation supplies SciPy HiGHS MILP with zero relative-gap target and a user-visible time budget. A deterministic greedy feasible cover is independently retained if the solver times out before returning a better incumbent. Coverage and fixed sites are checked before accepting an answer. A minimum is claimed only when feasible station count matches an integer lower bound, or a trivial one-station/fixed-cover proof applies. A timed-out feasible incumbent is labelled **minimum not proved**. This is a minimum on the finite valid-centre candidate set under current fixed-site constraints, not a continuous-location optimum or field installation recommendation. [Official SciPy MILP documentation and result status/bounds](https://docs.scipy.org/doc/scipy/reference/generated/scipy.optimize.milp.html).

The per-group coverage relation guard (default 5,000,000) is a computational memory guard. Exceeding it blocks with a message; it never drops candidates, decimates data or changes the radius. The Python API exposes it explicitly. Changing solver time or this guard changes computational effort, not the science definitions.

## Verification

`tests_v3/test_plates.py` covers:

- All **192** supplied archived post-merge cases (8 metrics × 24 sectors), matching group compositions and nonadjacent-review flags.
- Genuine zero values and zero-distance MST edges; exact step segmentation; disconnected masks and independent sectors.
- Explicit missing-feature counts and user-selected observation support.
- Strict 0.05 m threshold equality, cell-count-weighted means, disconnected-label rejection.
- Centre versus four-corner coverage, rotated affine cells and too-small-radius geometry.
- Independent exhaustive finite set-cover oracle on small cases, including fixed-site constraints.
- No cross-sector cover, no silent candidate removal at memory limits, no fabricated optimum after solver timeout.
- Geographic source values/fingerprint retained while coordinates use an explicit projected metric CRS.
- NPZ/report round trips and unchanged source fingerprints.

`tests_v3/test_plates_view.py` exercises the native panel, real background grouping/coverage, disabled conflicting controls, rejection of input replacement while busy, EPSG:4326 input with explicit EPSG:32652 planning coordinates, preserved input values and save-button state. The panel was rendered and inspected locally. This is synthetic UI regression, not the deferred 2025 ASC/DESC/ASTER end-to-end validation.

## Still requires user/data confirmation

Current year-specific sector boundaries, final feature-date selection, initial k, post-merge metric/threshold, representative radius and field constructability have not been scientifically inferred by V3. They remain explicit user choices. Historical results must not be relabelled as 2025 E/U products. Actual sensor/field representativeness of a circle cannot be proven from geometric coverage alone.
