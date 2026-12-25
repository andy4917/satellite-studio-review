# SatSonar · Read a point on the map

Review satellite measurements through time and compare them with field records. Start by asking which way one point moved, how far, and which observations support that conclusion. A movement map alone cannot establish structural safety.

## Start without a file

1. Open the simulated example in an empty workspace. No sign-in or separate analysis environment is needed. Rows and columns start at zero.
2. Select row 1, column 2. The observations on January 1, 13, 25 and February 6, 2024 are 0, +20, 0 and −50 mm.
3. Change over the period uses the last and first observations. **−50 mm** means movement away from the satellite over 36 days.
4. The annual rate uses all four dates. Scaling the fitted slope to 365.25 days gives **−517.44 mm/year**. This does not measure a complete year or forecast the next one. The root mean square residual of 17.54 mm describes the fit. Sensor accuracy is a separate property.
5. Switch to the table to check the same cell and its unit. Save the map and open that period in the history to check the result again.

Zero at the reference cell (row 0, column 0) is a measured value. Row 1, column 1 has both endpoints but only two observations. The default rate needs three. Cells with missing pairs or a disconnected observation network remain unavailable.

The `samples` column of `map.csv` and the `map-samples.tif` raster count selected dates with a value. At row 1, column 1 both dates contribute to the change. The default rate is blank, so zero dates contribute to a reported rate.

## Work with your own data

- Open a geocoded MintPy HDF5 time series with acquisition dates. A velocity product alone cannot provide displacement over a new interval.
- Check the component, spatial and time references, units and date range. Positive line of sight (LOS) means motion toward the satellite. A single LOS cannot separate vertical settlement from horizontal motion.
- Match locations, references and positive directions before comparing field data. Check the actual common dates. If interpolation is appropriate, set a maximum gap and keep estimated values separate from observations. Do not extend beyond the measured range.
- Start with the area you need on a large map. A mean in an overview can differ from an individual cell. Export limits depend on the measurement.
- For a former SKATER workflow, review spatial groups. Compare the dates, features, number of groups, adjacency, singletons and exclusions before expecting the same result.

## Protect your work

After a cancellation, check the date and settings of the last completed result. Reconnect a moved file only after verifying its contents. A map export includes coordinates and measurements. A project backup for another computer can also contain paths and processing settings.

## Offline tools

Open PowerShell in the extracted SatSonar folder. These commands do not start downloads or orders.

```powershell
.\engine\SatSonar.Engine.exe find SKATER en
.\engine\SatSonar.Engine.exe explain-example en
.\engine\SatSonar.Engine.exe guide ko
```

`find` locates related tasks and their prerequisites. Changing the language of `guide` applies to that request only. The example is synthetic and unsuitable for real site decisions.
