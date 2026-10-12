# V3 acquisition and real-data validation status

Status updated for the user's 2026-10-07 instruction: finish the V3 software first;
ask before starting real-data downloads, paid processing or annual result validation.
No Sentinel-1 raw scenes, HyP3 products or ASTER DEM rasters were downloaded by
this V3 task. No HyP3 jobs were submitted and no credits were spent.

## Implemented acquisition boundary

`studio_v3/acquisition.py` provides public ASF Sentinel-1 burst and NASA CMR ASTER
catalogue discovery, explicit compatible-stack grouping and a non-submitting pair
plan. ASC/DESC, track, full burst ID and polarization remain independent keys.
Pair topology, looks and temporal limits are caller selections. No quality or
baseline threshold is manufactured. Duplicate-date products require an explicit
product choice. Connected components are reported without silently dropping
isolated dates. Planning and searching never enqueue processing jobs.

Credit estimates come from the live official HyP3 `/costs` endpoint. An estimate
is associated with a hash of the full plan. It does not authorize a changed plan,
guarantee available account credit, or indicate that a submission occurred.
Before any future submission, display the estimate to the user and perform the
provider's authenticated validation. Do not purchase credits automatically.

Browser entry points are ASF Vertex and NASA Earthdata Search. The ASTER native
search returns protected official DEM and source-count URLs, not sample/simulated
elevation. Earthdata sign-in is required to download protected files. No credentials
are found, copied, decrypted, logged or persisted by the acquisition module.

## Search-only evidence retained before the pause

The user's requested acquisition interval is **2025-01-01 through 2025-12-31**.
The candidate search AOI came from an existing user-saved area file:

`C:/Users/ruchi/Documents/SatelliteStudio/Projects/analysis_20260910_104131_985918/selected_area.json`

- Original CRS: EPSG:32652.
- Original bounds: `[288300, 4160300, 290200, 4162880]`.
- Converted WGS84 search box: `[126.60227755688274, 37.56542087199923,
  126.6245186620328, 37.589090503360026]`.
- This is a historical user-selected rectangle, **not an independently verified
  legal/physical boundary of Landfill No. 2**. The latest V2 project used the larger
  full cropped raster with no AOI. Confirm the intended rectangle before resuming
  production acquisition.

The public ASF SLC-BURST query returned 46 VV products. A separate full Sentinel-1
SLC query returned the same 46 scene counts and track/date ranges, so the short
descending coverage was not caused by a 100-result UI cap or a burst-only filter.

| Direction | Relative track / burst | Count | Earliest | Latest |
|---|---|---:|---|---|
| ASCENDING | 127 / 127_270859_IW2 | 29 | 2025-01-01 | 2025-12-27 |
| DESCENDING | 32 / 032_067437_IW1 | 9 | 2025-09-09 | 2025-12-26 |
| DESCENDING | 134 / 134_286527_IW3 | 8 | 2025-04-13 | 2025-10-22 |

These are catalogue observations, not phase-coherent pixels, processed pairs,
validated full AOI coverage or finished SBAS stacks. Both directions were queried
without a platform-A-only filter; S1A and S1C appear in the responses. Do not merge
the two descending tracks into one inversion stack. The public response cannot
support a claim of common ASC/DESC observations over all twelve months. The common
time interval, actual observations, reference dates and any interpolation policy
must be reported explicitly by the later decomposition.

The raw metadata are retained under `validation/acquisition/`:

- `asf-bursts-2025.json`: authoritative burst query response and query parameters.
- `asf-slc-2025.json`: full-SLC cross-check query response and query parameters.
- `aster-cmr.json`: official ASTER catalogue record.
- `status.json`: machine-readable task status and file hashes.

NASA CMR returned `ASTGTMV003_N37E126`, concept `G1726750452-LPCLOUD`, in collection
`C1711961296-LPCLOUD`, with a reported total granule size of 12.8166 MB. The official
DEM URL is:

https://data.lpdaac.earthdatacloud.nasa.gov/lp-prod-protected/ASTGTM.003/ASTGTMV003_N37E126_dem.tif

A read-only unauthenticated access probe returned HTTP 401 at Earthdata Login.
The response was not saved as a TIFF. No account authentication was attempted.

ASTER GDEM V003 is a static multi-date composite on a 1 arc-second geographic grid
(approximately 30 m at the equator), WGS84 horizontal coordinates and EGM96
orthometric elevation in metres. It is not a native 20 m DEM and is not a measured
2025 reference terrain surface. Resampling it to a 20 m display grid adds no new
terrain observations. Do not add geoid height twice or treat it as ellipsoidal
height without a separately documented datum conversion.

## Verification completed

- Public catalogue API responses inspected; annual direction/track ranges recorded.
- Nine offline unit tests passed for direction/track separation, deterministic
  chronological topology, no input mutation, disconnected-network reporting,
  duplicate dates, result-limit visibility, wrong-direction responses, current
  credit-schema handling and ASTER metadata/link constraints.
- Unit tests use synthetic catalogue records only and submit no jobs.

## Not run; requires next user instruction

- Final AOI and descending-track choice.
- Account sign-in, existing-job reuse and authenticated HyP3 validation.
- Pair plan choice, displayed credit estimate and actual submission.
- ASC/DESC interferogram download and archive/file verification.
- ASTER raster download, numerical/nodata/datum/AOI validation.
- Independent MintPy inversions for the two tracks.
- Reference-grid registration, common-time decomposition and real annual outputs.
- End-to-end UI verification with those real outputs.

## Official references

- ASF search keywords: https://docs.asf.alaska.edu/api/keywords/
- ASF burst stack guidance: https://docs.asf.alaska.edu/asf_search/BestPractices/
- HyP3 Burst InSAR products: https://hyp3-docs.asf.alaska.edu/guides/burst_insar_product_guide/
- HyP3 costs: https://hyp3-docs.asf.alaska.edu/using/credits/
- ASTER GDEM V003 DOI: https://doi.org/10.5067/ASTER/ASTGTM.003
- ASTER GDEM V003 guide: https://www.earthdata.nasa.gov/s3fs-public/2025-04/ASTGTM_User_Guide_V3.pdf
- NASA CMR: https://cmr.earthdata.nasa.gov/search/site/docs/search/api.html
