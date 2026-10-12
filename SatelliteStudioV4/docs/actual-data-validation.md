# Landfill 2 actual-data verification — 2026-10-07

This record supersedes the earlier structure-release `NOT_RUN` statements.
Machine-readable final checks are in `verification_v3/actual-data-status.json`.
Detailed evidence and helpers are in `validation/halfyear2025`.

## Actual inputs and scope

- User-requested period: 2025-07-01–2025-12-31. Available common coverage:
  **2025-09-09–2025-12-26**, not a complete six-month joint time series.
- Existing ASC: 28 pairs / 15 dates, 2025-07-24–2025-12-27. Reused unchanged.
- DESC032: user approved 15 next-two-date pairs / 9 dates / 15 HyP3 credits.
  All jobs completed. All 15 ZIPs passed length, SHA256 and ZIP/extraction CRC
  checks; approximately 3.23 GB downloaded. Raw originals are retained.
- Both independent MintPy 1.6.4 `load_data` through `velocity` runs exited 0.
  No coherence threshold was relaxed and no new scientific filter was added.
- ASC: EPSG:32652 / 20 m. DESC: native EPSG:32651 / 20 m; its study crop was
  selected by coordinate transformation, without pre-resampling its raster.
- ASTER GDEM V3 N37E126 elevation TIFF: real official download, not the NUM
  quality layer. EGM96 orthometric heights, 2000–2013 composite. No arbitrary
  vertical-datum offset was applied. Native ASTER detail is not improved by
  resampling onto the 20 m InSAR grid.

## Explicit reference and fusion choices

The user asked to continue with the landfill view. The reported assumption was
to reference each track to the **landfill common-valid-area LOS mean**. This is
an internal relative-change datum, **not evidence of stable ground and not an
absolute whole-landfill subsidence measurement**.

The pre-existing study rectangle is EPSG:32652
`[288300, 4160300, 290200, 4162880]`. It is a historical selected AOI, not a
surveyed or cadastral landfill boundary. ASC is the reference lattice. Output
is 129 × 95 cells at 20 m; 4,557 of 12,255 cells have common valid support at
all five output dates. Existing MintPy masks, strict bilinear support and the
original V3 footprint rule remain in force. Missing cells were not filled.

Dates: 2025-09-09 (common zero date), 2025-10-01, 2025-11-01, 2025-12-01 and
2025-12-26. These are monthly dates plus common-period endpoints, not an
assertion that both satellites observed on these dates. The original adjacent
acquisitions bracket each interpolation; all interpolations actually used
12-day brackets. DESC endpoints are direct observations; ASC is interpolated
at all output dates. No extrapolation was used.

The production solver assumes N=0 and solves East/Up from the two LOS look
vectors. An independent calendar-time/Rasterio/NumPy reconstruction agrees
within 3.74e-13 m. This is an implementation check, **not a physical accuracy
estimate**: two LOS observations do not provide redundant observations for
independent physical residual validation. Northward motion can alias into E/U.
The common reference frame is exactly zero; saved results reopen with matching
hashes and unchanged masks/units. Eleven source/configuration hashes are unchanged.

Across all saved dates and valid cells: E is −23.139 to +27.084 mm; U is
−28.114 to +19.497 mm. These are ranges of internal relative changes, not site
extrema of absolute uplift/subsidence.

## Terrain and UI verification

The actual E/U result was opened in the full V3 shell and passed to Results,
Spatial and SKATER. Its terrain is **ASTER + relative E/U**, not reconstructed
absolute 2025 terrain. Physical scale 1 and explanatory motion scale 100 were
checked against the saved arrays. Display magnification does not modify data.
Native VTK captures verify real rendered pixels separately from Qt screenshots.

Two display problems found during real-data QA were fixed without changing the
scientific engines:

1. 3D date selection/playback now synchronizes with the 2D selector, including
   when terrain preparation is pending. Tab changes retain the selected date
   instead of reverting/restarting a transition.
2. Valid samples that cannot form a valid triangle are shown as points at their
   original DEM+U coordinates. This dataset has 458 such samples. All 4,557 valid
   samples remain represented; invalid triangles and gaps are not invented.

The declared spatial-reference description is shown above the result tabs.
Regression tests cover date selection, reload/connection lifecycle and actual
Qt/VTK rendering of isolated points. The actual project/result reload, 2D values,
terrain heights and intermediate animation frames are checked separately.
Observed frame timing on this PC is not a guaranteed FPS on other computers.

## SKATER / plates — functional check only

The selected U support has 275 rook-connected components (including 160 single
cells). The historical example's k=3 is correctly rejected; joining these
pieces would require crossing missing data. No geographic sectors were invented.

For software verification only, k=277 (existing components plus two cuts) tests
the MST/SSE logic and conservation of every valid cell. The historical example
merge threshold 0.05 m merges those two cuts back to 275 components. An example
120 m radius covers every target cell's four corners using 369 candidate plates.
The largest group's timed solver did not prove minimum cardinality, so the
overall arrangement is **not claimed optimal or a field installation design**.
These example parameters are not proposed as scientific defaults.

## Delivery

OneDrive Desktop → `스튜디오 버전3` contains the updated executable, installer,
full resource ZIP and visual source atlas. The separate `실자료 검증` folder
contains ASC/DESC results, the standalone fusion bundle with embedded aligned
DEM, ASTER source, evidence, an overview and a prepared review project.

The full resource ZIP contains available code and validation helpers/reports,
not multi-GB satellite acquisitions. Original V2 and its compiled baseline are
preserved. The supplied V2 compiled extensions did not include their Python
source; this release does not claim to reconstruct it.
