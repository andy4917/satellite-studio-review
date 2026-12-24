using OSGeo.GDAL;
using Studio.Raster;

namespace Studio.Gis;

public static partial class GeoRaster
{
    /// <summary>Publish one new Float64 GeoTIFF. NaN is missing, and true zero remains valid.</summary>
    public static void Write(string path, RasterGrid grid, double[] values, string unit,
        string description, CancellationToken token = default) =>
        WriteFile(path, grid, values, unit, description, token);

    public static void WriteIntegers(string path, RasterGrid grid, int[] values, string description,
        CancellationToken token = default) => WriteFile(path, grid, values, "1", description, token);

    public static void WriteIntegers(string path, RasterGrid grid, long[] values, string description,
        CancellationToken token = default) => WriteFile(path, grid, values, "1", description, token);

    public static void WriteMask(string path, RasterGrid grid, bool[] values, string description,
        CancellationToken token = default) => WriteFile(path, grid, values, "1", description, token);

    private static void WriteFile(string path, RasterGrid grid, Array values, string unit,
        string description, CancellationToken token)
    {
        token.ThrowIfCancellationRequested();
        var target = TiffPath(path);
        ValidateGrid(grid);
        ArgumentNullException.ThrowIfNull(values);
        if ((long)grid.Width * grid.Height != values.Length)
            throw new ArgumentException("Supply one value for each cell in row-major order.", nameof(values));
        if (string.IsNullOrWhiteSpace(unit) || unit.Any(char.IsControl))
            throw new ArgumentException("Declare a physical unit or 1 for dimensionless values.", nameof(unit));
        if (string.IsNullOrWhiteSpace(description) || description.Any(char.IsControl))
            throw new ArgumentException("Describe the output band and its meaning.", nameof(description));
        RequireNewOutput(target);
        using var crs = GdalRuntime.Reference(grid.Epsg);
        var folder = Directory.CreateDirectory(Path.GetDirectoryName(target)!);
        var temporary = Path.Combine(folder.FullName, $".{Guid.NewGuid():N}.tif");
        using (File.Open(temporary, FileMode.CreateNew, FileAccess.Write, FileShare.None)) { }
        try
        {
            using var driver = Gdal.GetDriverByName("GTiff") ?? throw new IOException("GDAL GeoTIFF driver is unavailable.");
            using (var output = driver.Create(temporary, grid.Width, grid.Height, 1, DataType.GDT_Float64,
                       ["TILED=YES", "COMPRESS=DEFLATE", "PREDICTOR=3", "BIGTIFF=IF_SAFER"])
                   ?? throw new IOException("Cannot create the temporary GeoTIFF."))
            {
                Check(output.SetGeoTransform([grid.XFirst, grid.XStep, 0, grid.YFirst, 0, grid.YStep]));
                Check(output.SetSpatialRef(crs));
                using (var band = output.GetRasterBand(1))
                {
                    Check(band.SetNoDataValue(double.NaN));
                    Check(band.SetUnitType(unit));
                    band.SetDescription(description);
                    WriteTiles(band, grid, values, token);
                }
                Check(output.FlushCache());
                // Dispose owns the native dataset. Calling Close as well
                // releases the same GDAL handle twice in these bindings.
                Gdal.ErrorReset();
            }
            if (Gdal.GetLastErrorType() >= (int)CPLErr.CE_Failure)
                throw new IOException($"GDAL failed to finalize the GeoTIFF: {Gdal.GetLastErrorMsg()}");
            var saved = Inspect(temporary, token);
            if (saved.Grid != grid || saved.Unit != unit || saved.Description != description ||
                !saved.HasNoData || saved.NoDataValue is not null || saved.DataType != "Float64" ||
                File.Exists(temporary + ".aux.xml"))
                throw new IOException("The GeoTIFF did not preserve the source grid or band metadata.");
            using (var file = File.Open(temporary, FileMode.Open, FileAccess.Write, FileShare.None))
                file.Flush(flushToDisk: true);
            RequireNewOutput(target);
            token.ThrowIfCancellationRequested();
            // Same-volume rename is the only publication point, even for concurrent writers.
            File.Move(temporary, target, overwrite: false);
        }
        catch (ApplicationException ex)
        {
            throw new IOException("GDAL could not write the requested GeoTIFF.", ex);
        }
        finally
        {
            File.Delete(temporary);
            File.Delete(temporary + ".aux.xml");
        }
    }

    private static void RequireNewOutput(string path)
    {
        // GDAL can attach a previous export's sidecars by filename alone.
        // Never delete those files or let them change a new raster's values.
        if (Path.Exists(path) || Path.Exists(path + ".msk") || Path.Exists(path + ".aux.xml") ||
            Path.Exists(path + ".ovr"))
            throw new IOException("The output or its GDAL sidecars already exist. Choose a new file.");
    }

    private static void WriteTiles(Band band, RasterGrid grid, Array values, CancellationToken token)
    {
        const int tileSize = 256;
        var tile = new double[Math.Min(grid.Height, tileSize) * Math.Min(grid.Width, tileSize)];
        for (var row = 0; row < grid.Height;)
        {
            var height = Math.Min(tileSize, grid.Height - row);
            for (var col = 0; col < grid.Width;)
            {
                token.ThrowIfCancellationRequested();
                var width = Math.Min(tileSize, grid.Width - col);
                for (var y = 0; y < height; y++)
                {
                    int start = (row + y) * grid.Width + col;
                    int dest = y * width;
                    if (values is bool[] mask)
                    {
                        for (int x = 0; x < width; x++) tile[dest + x] = mask[start + x] ? 1 : 0;
                    }
                    else Array.Copy(values, start, tile, dest, width);
                }
                if (values is double[] && tile.AsSpan(0, height * width).ContainsAny(double.NegativeInfinity, double.PositiveInfinity))
                    throw new ArgumentException("Infinite pixels are not valid. Use NaN for missing data.", nameof(values));
                Check(band.WriteRaster(col, row, width, height, tile, width, height, 0, 0));
                col += width;
            }
            row += height;
        }
    }
}
