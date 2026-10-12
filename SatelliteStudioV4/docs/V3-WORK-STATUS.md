# Satellite Studio V3 implementation record

Historical structure-release record. The later user-approved H2-2025 real-data
run and 2026-10-07 UI fixes supersede the pending statements below. See
`actual-data-validation.md` and `verification_v3/actual-data-status.json`.

Source: desktop SatelliteStudio-v2.0.zip / Resources. V2 source and its compiled
V1 baseline are retained. No old 0.6.6 code replaces these modules.

User-approved real-data period: 2025-01-01 through 2025-12-31, Landfill No. 2.
HyP3 credits: necessary use authorized, estimated amount must be presented
before submission. No jobs have been submitted by this work yet.

Scope: independent ASC/DESC MintPy pipelines, reference-grid spatial alignment,
actual-date temporal alignment, common reference date/area, E/U decomposition
under N=0, ASTER terrain integration, existing Spatial integration, reusable
SKATER and variable-radius plate planning. Existing shell and V2 features stay.
Data Input's result list is to be removed from that page and ASC/DESC inputs
visually separated. Outputs remain accessible through Results Viewer.

Authoritative requested design: references/V3-ReferenceGrid-Rev1-chat.txt.
Historical plate example: references/SatelliteStudio_SKATER_Plates_VariableRadius.html.
This HTML's stored data are a 2019–2025 reference, not new 2025 processing.

Latest instruction: finish the V3 software structure and deliver its four files
before starting real-data validation. Ask the user before that validation phase.
No satellite raster download, processing request or credit spend is part of this
release phase. Real-data validation: NOT_RUN.

Scientific core, source UI and deterministic synthetic tests are implemented.
Final package smoke-test results and source-preservation hashes accompany the
release. Never label an incomplete real-data run complete.

Deliverables after verification: executable, installer, full resources archive,
visual scripting HTML with UI/analysis engine/spatial clusters and all-clusters
view; user-facing desktop means OneDrive Desktop. No V2 overwrite.
