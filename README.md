# Satellite Studio

**InSAR & Lunar Research · Prototype 0.5.2 · Windows x64**

[한국어](docs/README.ko.md) · [日本語](docs/README.ja.md) · [Quick start](docs/QUICKSTART.md) · [Release notes](docs/RELEASE-v0.5.2.md)

Satellite Studio connects satellite-data discovery, downloads, input checks, processing and result inspection in a project-based desktop workspace. The current prototype brings together **MintPy-based InSAR** and an independent **Lunar / ODE terrain and thermal** module.

The interface manages the workflow; the scientific inputs, processing engines, units and assumptions remain explicit. It is a research prototype, not a completed general-purpose multi-sensor platform.

## Research workflow

```text
Create or open a project
        ↓
Data Research  →  Search, select, process remotely where supported, download
        ↓
Data Input     →  Inspect files, select an area, check analysis readiness
        ↓
Analysis tools →  Run the selected engine and retain its settings and logs
        ↓
Results        →  Inspect maps, terrain, profiles and time series as applicable
        ↓
Research       →  Compare outputs, export measurements and retain project records
```

## Two independent workspaces

| | InSAR | Lunar / ODE |
|---|---|---|
| Data discovery | Official ASF Vertex browser, native ASF search and guided SBAS stack selection | Supported official PDS/MIT catalogs, with a separate official browser |
| Processing | User-initiated HyP3 interferogram requests; local MintPy workflow and tool interface | Supported LOLA/SLDEM2015 elevation and Diviner GHRM terrain/thermal workflows |
| Inspection | Input checks, AOI selection, MintPy validation and execution logs | Label/data pairing, structure, units, lunar coordinates and valid AOI pixels |
| Results | 2D maps, pixel time series, GPU DEM terrain and PNG/CSV/GeoTIFF exports | 2D/3D layers, profiles, area comparisons, measurements and research notes |

### InSAR

Search for acquisitions, inspect a compatible stack, define pair criteria and submit supported interferogram jobs through the connected ASF account. Account job history, remote processing status and local downloads are kept distinct.

Continue through **Check Data → Validate in MintPy → Start Analysis**. The desktop GUI remains separate from the external MintPy environment. The supplied screens show MintPy 1.6.4 with 70 connected tools; actual availability depends on the connected engine.

The viewer keeps original filenames and units visible, links compatible results to pixel time series, and provides a GPU terrain view. Where enabled, vertical motion is an **estimate under a zero-horizontal-motion assumption**, not a directly observed vertical displacement.

### Lunar / ODE

Create a separate Lunar project, search supported products, retain the numerical data and matching labels, then run terrain, thermal or combined analysis. Inspect numerical layers, terrain geometry, point values, profiles and region comparisons; retain settings and research notes with the project.

The supported product families are deliberately limited. Diviner GHRM products are **conditioned static maps**, not per-pixel observation time series. A product's coverage period must not be presented as a temperature animation.

## Appearance and source navigation

**Dark mode / White mode** applies to workspace controls, plots and 3D annotations. The project-start screen retains the navy appearance and the InSAR/Lunar background selected by the module.

The standalone **Visual Scripting** HTML explores UI, Analysis Engine, Spatial Analysis and the included MintPy source. It is a **read-only source explorer**: edges represent static imports and call candidates, not an executable node pipeline or a complete runtime trace.

## Scientific boundaries

| Distinction | How to read the result |
|---|---|
| File integrity vs. scientific validity | A complete download or a successful process exit does not validate an observation. |
| DEM height vs. displacement | Terrain elevation, LOS displacement and estimated vertical motion are different quantities. |
| Display scale vs. exported values | Height/motion exaggeration is for display; it is not a new physical measurement. |
| Grid spacing vs. resolving power | A smaller displayed pixel does not establish finer instrument resolution. |

Cloud synchronization, general cross-sensor fusion, raw thermal calibration and thermal-inertia inversion are not claimed as implemented. No field-validation accuracy or universal compatibility guarantee is claimed here.

## Distribution

**Documentation updated; 0.5.2 file upload is pending.** This documentation commit does not attach the installer, resource ZIP, offline HTML or screenshots. The old `SatelliteStudio-Full-Source.zip` remains a legacy archive and is not the new Prototype package.

See [Distribution status](docs/DISTRIBUTION.md) for the exact supplied filenames and SHA-256 values. No unavailable download buttons are shown.

## Documentation and provenance

[Quick start](docs/QUICKSTART.md) · [0.5.2 update](docs/RELEASE-v0.5.2.md) · [Distribution status](docs/DISTRIBUTION.md) · [Previous 0.1.0 README](docs/archive/README-0.1.0.md)

The feature descriptions follow the supplied 0.5.2 resource archive, its release documents and the author's application screenshots. Earlier release records retain their original scope; they are not relabeled as new 0.5.2 test results. Third-party source and license notices remain intact.
