# Satellite Studio V4

Updated on 2026-10-12 from the supplied V4 resources package. Distribution filenames retain v4.0; the included launcher and installer configuration identify internal version 4.0.6.

V4 combines satellite-data discovery, unified InSAR inputs, external MintPy processing, ASC/DESC East/Up decomposition, terrain inspection, SKATER zoning, variable-radius plate planning, Moran statistics and 2D/3D/time-series result viewing. Korean/English UI switching is included.

The private repository contains editable source, assets, documentation and build configuration, plus the original resources ZIP. Executables and installers are excluded from this update. The source manifest records 177 application Python files and 184 Python files overall.

Use Python 3.12 for the application and a separate Python 3.11 environment for MintPy. See the [main README](../README.md), [quick start](QUICKSTART.md), [V4 update](RELEASE-v4.md) and [distribution record](DISTRIBUTION.md).

Single-track LOS is not vertical displacement. Vertical estimation assumes zero horizontal motion; ASC/DESC East/Up decomposition assumes N=0. Spatial editing state is session-only; export required outputs. Historical validation documents retain their original scope and are not new accuracy claims for this upload.
