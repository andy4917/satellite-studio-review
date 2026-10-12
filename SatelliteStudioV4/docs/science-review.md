# V3 ASC/DESC and terrain: scientific contract

Review date: 2026-10-07. This document describes the implemented numerical core,
not a claim that a 2025 landfill experiment has already completed. Real download
and end-to-end field-data verification are deferred by the user's later steering.

## Sources and corrections to the planning prompt

1. **LOS geometry and sign.** MintPy defines incidence from vertical, azimuth from
   north counterclockwise, and positive range displacement toward the satellite.
   Thus `LOS = -sin(i) sin(a) E + sin(i) cos(a) N + cos(i) U`. Heading is a separate
   clockwise orbital angle, not this LOS azimuth. The adapter only permits a
   heading fallback when explicitly selected with a known look direction.
   [MintPy geometry implementation](https://github.com/insarlab/MintPy/blob/main/src/mintpy/utils/utils0.py)
   and [official E/U implementation](https://github.com/insarlab/MintPy/blob/main/src/mintpy/asc_desc2horz_vert.py).
   The tests compare against the installed MintPy forward model. Two LOS views
   resolve E/U only under the explicit N=0 assumption. Unmodelled north motion
   can leak into both recovered components; the output is not a full 3-D solution.

2. **Native-grid crop.** A raster transform refers to pixel corners, with centre
   coordinates at `(column+0.5,row+0.5)`. Cropping changes the origin by integer
   row/column offsets while preserving cell size, rotation and sample values.
   A copied upper-left origin would misregister every downstream product.
   [GDAL geotransform tutorial](https://gdal.org/en/stable/tutorials/geotransforms_tut.html).

3. **Cumulative series and units.** MintPy `timeseries` values are cumulative
   displacement in metres, while `velocity` values are metres/year. Its geometry
   `incidenceAngle` and `azimuthAngle` datasets are degrees. Zero is a legitimate
   measurement or reference value; the adapter honors an explicit mask or NoData
   declaration, never treats every zero as missing. Angle unit attributes, when
   present, must agree with the declared MintPy schema. Geometry `height` may be
   ellipsoid or geoid referenced; horizontal CRS alone cannot identify the
   vertical datum. [MintPy data structure](https://mintpy.readthedocs.io/en/latest/api/data_structure/).

4. **ASTER is not contemporary surveyed terrain.** ASTER GDEM V3 combines scenes
   acquired during 2000–2013. Its geographic posting is one arc-second, and heights
   are referenced to EGM96. Resampling it to a 20 m InSAR grid adds no new terrain
   detail. It uses -9999 for void and 0 for sea-level water. Adding 2025 relative
   U to this older composite is a visualization of motion on the supplied DEM,
   not a reconstruction of measured absolute 2025 landfill elevations. No geoid
   conversion is performed silently. The NUM product is QA/source information,
   not an elevation map. [ASTER GDEM V3 user guide](https://lpdaac.usgs.gov/documents/434/ASTGTM_User_Guide_V3.pdf).

## Implemented choices, all exported as provenance

- ASC/DESC are independently processed MintPy cumulative series. When supplied,
  orbit metadata must match the assigned slot. No track is inferred from filename.
- The selected reference track retains its native samples. The other track is
  bilinearly aligned at those centres. All nonzero-weight stencil members must
  exist and be valid; there is no void renormalization, nearest fallback or
  extrapolation. Scalar azimuth interpolation across ±180 degrees is avoided:
  look-vector coefficients are interpolated consistently with the LOS values.
  These weighted coefficients are not renormalized, which would alter the model.
- ReferenceGrid Rev1's deliberate inner-crop policy is represented by the explicit
  `safe_margin_pixels` parameter (default 1). It insets **both original raster
  footprints**, checks complete target-cell corners and edge midpoints, and keeps
  the reference lattice. This is not erosion of every mask hole or an invented
  coherence threshold. The result records the margin, counts and native crop
  window. A deliberately supplied 0 disables this policy and is recorded.
- A rectangular AOI is interpreted in the reference CRS and retains complete
  native cells. A supplied AOI mask must be on the full reference grid. Irregular
  valid overlap remains masked inside the output bounding rectangle.
- Temporal interpolation uses actual calendar-day differences between immediately
  bracketing acquisitions. Missing immediate endpoints remain missing; the code
  does not jump over a missing observation. Source intraday times cannot be
  reconstructed from MintPy's daily date records. Temporal interpolation is a
  modelling assumption, not a new acquisition. Targets outside common support
  are rejected. `max_gap_days=None` explicitly means no additional gap cap;
  there is no hidden 12/24/36-day quality threshold.
  The explicitly selected common reference date is included in the output time
  axis if needed so that MintPy-compatible `REF_DATE` is present in `/date`;
  provenance records the requested axis and whether this date was added.
- A user-specified common reference area and its datum description are required.
  The same reference pixels must support both tracks at every requested/reference
  date, preventing a changing reference subset from creating apparent motion.
  The rest of the map uses **per-date validity**, not an all-dates intersection.
  Per-track reference-area LOS means are removed, followed by a common reference
  date. This assumes the chosen region supplies a comparable relative datum.
  It does not automatically identify stable ground. Spatially varying motion and
  geometry inside a reference area can affect the chosen datum; absolute motion
  cannot be recovered from relative LOS products without external constraints.
- E/U is solved at each pixel with N=0. Numerical rank uses the float64 machine
  precision criterion, not an invented scientific quality cutoff. The condition
  number is retained. A stricter condition limit is applied only when explicitly
  supplied. Two observations give no redundant residual test; a successful solve
  is not evidence of physically correct atmospheric correction or unwrapping.
- Cumulative E/U is output as cumulative data. Interval increments are differences
  of neighboring cumulative dates, with validity requiring both endpoints.
  They are never obtained by cumulatively summing an already cumulative series.
- Uncertainties from LOS inversion, resampling and temporal interpolation are not
  propagated in this implementation. No uncertainty map or confidence claim is
  fabricated. Spatial-analysis adapters must preserve the derived-component
  metadata and masks and must not apply a further LOS-to-vertical conversion.
  The source LOS reader rejects explicitly labelled V3 E/U products, preventing
  a derived component from being fed into a second ASC/DESC decomposition.

## Terrain contract

The DEM is aligned independently, in its declared vertical datum. Physical height
is `DEM + U(date)`; horizontal motion is E once with N=0. Geographic east is not
assumed equal to projected grid X: the numerical terrain function uses geodesic
east motion then a local metre projection. Latitude/longitude degrees are never
added to metre displacements. Height and displacement display exaggerations are
separate, explicit, and never written back into scientific E/U arrays. Invalid
vertices cannot make triangles bridging missing zones. An animation between
analysis dates is labelled display interpolation, not an additional observation.

## Tests and remaining verification

`tests_v3/test_multigeometry.py` tests sign, installed MintPy equivalence, known
E/U recovery, both reference-track choices, exact crop origin, full and shifted
footprint insets, bilinear plane reproduction, invalid stencils, original zeros,
no extrapolation, actual-day interpolation, explicit gap rejection, reference
requirements, orbit-slot mismatch, rank failure, per-date missingness, exports,
and applying terrain displacement once. These are synthetic deterministic tests.
  `tests_v3/test_terrain.py` additionally exercises the actual Qt/VTK viewer,
  background terrain preparation, smooth date transition and independent motion
  scaling without altering the numerical E/U arrays.
  `tests_v3/test_result_io.py` checks complete saved-result restoration, embedded
  or explicitly recorded external DEM handling, corruption hashes, inconsistent
  component metadata and cumulative/increment mismatch rejection. Restoring E/U
  does not require the original ASC/DESC inputs and never substitutes missing
  analysis datasets. Hashes provide integrity checking, not authenticity.
The original V2 sources and frozen baseline are not changed by this core.

Not yet verified: actual 2025 ASC/DESC acquisition geometry and downloaded
interferograms; unwrapping and atmospheric residuals; user-approved stable datum;
ASTER real AOI coverage and local accuracy; physical E/U agreement with external
survey/GNSS; complete packaged GUI workflows. Download/credit estimates must be
shown before any future authorized HyP3 submission.
