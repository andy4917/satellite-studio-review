# Quick start — Prototype 0.5.2

[Overview](../README.md) · [한국어](README.ko.md) · [Distribution](DISTRIBUTION.md)

## Install and create a project

Use the supplied `SatelliteStudioPrototypeSetup.exe` once it is attached to the private release. The installer source targets `%LOCALAPPDATA%\Programs\SatelliteStudioPrototype` with its own application identity; it does not replace Satellite Studio Next. The installer has not been run as part of this repository documentation update.

Launch Satellite Studio Prototype. On the start screen, choose **InSAR** or **Lunar / ODE**, enter a project name and location, then choose **Create Project**. Recent projects and **Open…** provide access to existing work. Use the project selector or Projects menu to switch workspaces.

## InSAR: discovery to results

1. Open **Data Research** and use **Connect / Sign In** for the official ASF/Earthdata session. Use the embedded Vertex browser or **Guided SBAS Search** to choose an area, acquisition dates and supported product filters.
2. Select a reference acquisition and inspect **Find SBAS Stack** results. Raw SLC/Burst downloads are source products, not already prepared MintPy interferogram stacks. To request supported cloud processing, specify pair criteria and use the processing controls. HyP3 submissions use the connected account's processing credits.
3. In **InSAR Jobs**, inspect remote processing and output availability. Select ready jobs explicitly before downloading. In **Downloads**, inspect local transfers, use **Refresh Local Files** for full local checks, and extract selected completed ZIPs.
4. Forward the extracted folder to **Data Input**. Run **Check Data**, select the AOI when required, then **Validate in MintPy**. Inspect errors and required metadata rather than replacing missing scientific values with guesses.
5. Connect a compatible external MintPy Python executable through **Engine & Help**. Once data and engine requirements are met, choose **Start Analysis**. Review the execution log and result list.
6. In **Results Viewer**, select the result file/dataset and inspect **2D Map**, **Pixel Time Series**, **3D Terrain · GPU** and **Metadata**. Use the available PNG, time-series CSV and GeoTIFF export controls.

A successful server job or completed ZIP transfer does not by itself establish that a full time-series stack is ready. Keep server status, local integrity and analysis readiness separate.

## Lunar / ODE: supported terrain and thermal products

1. Create a **Lunar / ODE** project and open **Data Research → Native Search**. Select a supported LOLA, SLDEM2015 or Diviner family and enter/draw the lunar AOI.
2. Select catalog products and download the data together with their matching labels. Displayed product size is the full file size, not a promised server-side AOI cutout.
3. In **Data Input**, register local files when needed and run **Data Check**. Unsupported products, incomplete labels, missing units or unsuitable coordinate metadata do not become ready from filename matching alone.
4. In **Lunar Tools**, choose elevation and/or thermal inputs and the appropriate Terrain, Thermal or Terrain + Thermal workflow. Save settings, review the plan, then run.
5. Open **Results & Research** to inspect layers, points, profiles, multiple areas, 3D terrain and research notes. Save the project to retain its records.

The 0.4.0 product guide in the supplied resource archive defines the exact supported formats and limitations. GHRM is a static map product; rock abundance is a fraction, not a temperature in Kelvin.

## Source explorer and appearance

Download `SatelliteStudioPrototype-VisualScripting.html` and open the local file in a browser. Browse files, classes and functions; use Graph/Layers, search, pan, zoom and the source panel. No runtime node execution is provided.

The application header and the offline HTML each offer **Dark mode / White mode**. Changing display appearance is not a reprocessing step.

## Before interpreting a figure

Check the result file, units, reference date, reference point, coordinate system and processing history. In the InSAR terrain view, distinguish DEM geometry from LOS data and any separately labeled vertical estimate. Record display exaggeration when using a screenshot; use numerical exports for quantitative work.
