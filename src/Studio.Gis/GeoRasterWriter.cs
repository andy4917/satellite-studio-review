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

    public static void Write(string path, RasterGrid grid, Func<RasterWindow, double[]> read,
        string unit, string description, CancellationToken token = default)
    {
        ArgumentNullException.ThrowIfNull(read);
        WriteBand(path, grid, unit, description, token, band =>
        {
            for (int y = 0; y < grid.Height;)
            {
                int h = Math.Min(256, grid.Height - y);
                for (int x = 0; x < grid.Width;)
                {
                    token.ThrowIfCancellationRequested();
                    int w = Math.Min(256, grid.Width - x);
                    var block = read(new(y, x, h, w));
                    if (block is null || block.Length != w * h ||
                        block.AsSpan().ContainsAny(double.NegativeInfinity, double.PositiveInfinity))
                        throw new InvalidDataException("Supply exactly one finite value or NaN per tile cell.");
                    Check(band.WriteRaster(x, y, w, h, block, w, h, 0, 0));
                    x += w;
                }
                y += h;
            }
        });
    }

    public sealed class RowWriter
    {
        private readonly Band _band;
        private readonly RasterGrid _grid;
        private readonly CancellationToken _token;
        private readonly double[]? _stripe;
        private readonly double[] _tile = new double[256 * 256];
        internal long Written { get; private set; }

        internal RowWriter(Band band, RasterGrid grid, CancellationToken token)
        {
            (_band, _grid, _token) = (band, grid, token);
            long size = Math.Min(grid.Height, 256) * (long)grid.Width;
            if (size <= 2 * 1024 * 1024) _stripe = new double[size];
        }

        public void Append(int offset, int height, int width, Array values)
        {
            _token.ThrowIfCancellationRequested();
            int col = offset % _grid.Width, row = offset / _grid.Width;
            if (offset != Written || height < 1 || width < 1 || col > _grid.Width - width ||
                row > _grid.Height - height || (height > 1 && width != _grid.Width) ||
                (long)height * width > values.Length)
                throw new InvalidDataException("Raster blocks must cover the output in order.");
            if (values is not (double[] or int[]))
                throw new ArgumentException("Expected a double or integer block.", nameof(values));
            int size = checked(height * width);
            if (values is double[] numbers && numbers.AsSpan(0, size)
                .ContainsAny(double.NegativeInfinity, double.PositiveInfinity))
                throw new InvalidDataException("Infinite raster value.");
            if (_stripe is not null)
            {
                int source = 0;
                while (source < size)
                {
                    int dest = (int)(Written % _stripe.Length);
                    int take = Math.Min(size - source, _stripe.Length - dest);
                    Array.Copy(values, source, _stripe, dest, take);
                    source += take;
                    Written += take;
                    int used = dest + take;
                    if (used == _stripe.Length || Written == (long)_grid.Width * _grid.Height)
                        WriteTiles(_band, _grid, _stripe, _token, (int)((Written - used) / _grid.Width),
                            used / _grid.Width, _tile);
                }
                return;
            }
            if (values is double[] doubles)
                Check(_band.WriteRaster(col, row, width, height, doubles, width, height, 0, 0));
            else
                Check(_band.WriteRaster(col, row, width, height, (int[])values, width, height, 0, 0));
            Written += (long)height * width;
        }
    }

    public static void WriteRows(string path, RasterGrid grid, string unit, string description,
        CancellationToken token, Action<RowWriter> write) =>
        WriteBand(path, grid, unit, description, token, band =>
        {
            var writer = new RowWriter(band, grid, token);
            write(writer);
            if (writer.Written != (long)grid.Width * grid.Height)
                throw new InvalidDataException("Raster scan ended before the last cell.");
        });

    private static void WriteFile(string path, RasterGrid grid, Array values, string unit,
        string description, CancellationToken token)
    {
        ArgumentNullException.ThrowIfNull(values);
        if ((long)grid.Width * grid.Height != values.Length)
            throw new ArgumentException("Supply one value for each cell in row-major order.", nameof(values));
        WriteBand(path, grid, unit, description, token, band => WriteTiles(band, grid, values, token));
    }

    private static void WriteBand(string path, RasterGrid grid, string unit, string description,
        CancellationToken token, Action<Band> write)
    {
        token.ThrowIfCancellationRequested();
        var target = TiffPath(path);
        ValidateGrid(grid);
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
                    write(band);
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

    private static void WriteTiles(Band band, RasterGrid grid, Array values, CancellationToken token,
        int originRow = 0, int? rows = null, double[]? reuse = null)
    {
        const int tileSize = 256;
        var tile = reuse ?? new double[Math.Min(grid.Height, tileSize) * Math.Min(grid.Width, tileSize)];
        int length = rows ?? grid.Height;
        for (var row = 0; row < length;)
        {
            var height = Math.Min(tileSize, length - row);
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
                Check(band.WriteRaster(col, originRow + row, width, height, tile, width, height, 0, 0));
                col += width;
            }
            row += height;
        }
    }
}
