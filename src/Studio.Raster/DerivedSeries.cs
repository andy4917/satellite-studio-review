using System.Globalization;
using System.Runtime.InteropServices;
using PureHDF;
using PureHDF.Selections;

namespace Studio.Raster;

/// <summary>Write one east/up component of an aligned, zero-north decomposition.</summary>
public static class DerivedSeries
{
    /// <summary>
    /// The returned footprint becomes the native grid. REF_Y and REF_X must already be local to it.
    /// Only set projectedMetres after verifying both projected coordinate axes against the EPSG definition.
    /// </summary>
    public static void Write(string path, RasterSeries series, CancellationToken token = default,
        bool projectedMetres = false, int referenceAreaCells = 1)
    {
        token.ThrowIfCancellationRequested();
        ArgumentException.ThrowIfNullOrWhiteSpace(path);
        ArgumentNullException.ThrowIfNull(series);
        string target = Path.GetFullPath(path);
        if (File.Exists(target) || Directory.Exists(target))
            throw new IOException("The derived series requires a new output path.");
        var comparison = OperatingSystem.IsWindows() ? StringComparison.OrdinalIgnoreCase : StringComparison.Ordinal;
        if (series.Sources.Any(source => string.Equals(Path.GetFullPath(source.Path), target, comparison)))
            throw new IOException("A derived series cannot replace an input or its missing companion.");

        var file = Prepare(series, out var cube, referenceAreaCells, token);
        if (projectedMetres)
        {
            if (series.Grid.Epsg is 4326 or 4979)
                throw new InvalidDataException("Geographic coordinates cannot be labelled as projected metres.");
            file.Attributes!["X_UNIT"] = "m";
            file.Attributes["Y_UNIT"] = "m";
        }
        string temporary = Path.Combine(Path.GetDirectoryName(target)!, $".{Guid.NewGuid():N}.tmp");
        bool owned = false;
        try
        {
            using (var stream = new FileStream(temporary, FileMode.CreateNew, FileAccess.ReadWrite, FileShare.None))
            {
                owned = true;
                using (var writer = file.BeginWrite(stream, new H5WriteOptions(PreferCompactDatasetLayout: false)))
                {
                    foreach (var (day, tile, offset) in Tiles(series))
                    {
                        token.ThrowIfCancellationRequested();
                        var values = series.ValuesMeters.AsMemory(offset, tile.Height * tile.Width);
                        if (values.Span.ContainsAny(double.PositiveInfinity, double.NegativeInfinity))
                            throw new InvalidDataException("Use NaN for missing derived observations.");
                        var selection = new HyperslabSelection(3,
                            [(ulong)day, (ulong)tile.Row, (ulong)tile.Column],
                            [1, (ulong)tile.Height, (ulong)tile.Width]);
                        writer.Write(cube, values, fileSelection: selection);
                    }
                }
                if (stream.CanWrite) stream.Flush(flushToDisk: true);
            }
            token.ThrowIfCancellationRequested();
            Verify(temporary, series, projectedMetres, token);
            token.ThrowIfCancellationRequested();
            // The sibling move is the only publication point. It also refuses a racing writer.
            File.Move(temporary, target, overwrite: false);
            owned = false;
        }
        finally
        {
            if (owned) File.Delete(temporary);
        }
    }

    private static H5File Prepare(RasterSeries series, out H5Dataset<Memory<double>> cube, int referenceAreaCells,
        CancellationToken token)
    {
        var grid = series.Grid;
        var dates = series.Dates;
        long cells = (long)grid.Height * grid.Width;
        if (series.Component is not ("east" or "up"))
            throw new InvalidDataException("Expected a decomposed east or up component.");
        if (grid.Height < 1 || grid.Width < 1 || grid.Epsg <= 0 || grid.XStep == 0 || grid.YStep == 0 ||
            !double.IsFinite(grid.XFirst + grid.Width * grid.XStep) ||
            !double.IsFinite(grid.YFirst + grid.Height * grid.YStep) ||
            series.Window.Row < 0 || series.Window.Column < 0 ||
            series.Window.Width != grid.Width || series.Window.Height != grid.Height)
            throw new InvalidDataException("Invalid derived raster extent or transform.");
        if (dates.Length < 2 || cells != series.Network.Length || cells * dates.Length != series.ValuesMeters.Length)
            throw new InvalidDataException("Expected matching derived time planes, dates and support.");
        if (series.Network.AsSpan().ContainsAny(NetworkStatus.Missing, NetworkStatus.Disconnected))
            throw new InvalidDataException("Resolve observation-network exclusions before writing a derived component.");
        if (series.Reference is not { Date: { } day, OrbitDirection: null } reference ||
            referenceAreaCells <= 0 || referenceAreaCells > cells ||
            (referenceAreaCells == 1
                ? reference.Row is not int row || reference.Column is not int col ||
                    row < 0 || row >= grid.Height || col < 0 || col >= grid.Width
                : reference.Row is not null || reference.Column is not null))
            throw new InvalidDataException("Supply a reference date and either one valid pixel or an explicit common area.");
        var labels = new string[dates.Length];
        for (int i = 0; i < dates.Length; i++)
        {
            token.ThrowIfCancellationRequested();
            if (i > 0 && dates[i] <= dates[i - 1])
                throw new InvalidDataException("Acquisition dates must be unique and strictly increasing.");
            labels[i] = dates[i].ToString("yyyyMMdd", CultureInfo.InvariantCulture);
        }
        int origin = Array.BinarySearch(dates, day);
        if (origin < 0)
            throw new InvalidDataException("The common reference date must be an acquisition date.");

        cube = new H5Dataset<Memory<double>>(fileDims: [(ulong)dates.Length, (ulong)grid.Height, (ulong)grid.Width])
        {
            Attributes = new() { ["UNIT"] = "m" }
        };
        string epsg = grid.Epsg.ToString(CultureInfo.InvariantCulture);
        var result = new H5File
        {
            Attributes = new()
            {
                ["FILE_TYPE"] = "timeseries",
                ["UNIT"] = "m",
                ["COMPONENT"] = series.Component,
                ["V3_COMPONENT"] = series.Component,
                ["V3_COMPONENT_MODEL"] = "ASC/DESC E/U with N=0",
                ["V3_LOS_CONVERSION_REQUIRED"] = "no",
                ["EPSG"] = epsg,
                ["CRS"] = "EPSG:" + epsg,
                ["LENGTH"] = grid.Height,
                ["WIDTH"] = grid.Width,
                ["X_FIRST"] = grid.XFirst,
                ["Y_FIRST"] = grid.YFirst,
                ["X_STEP"] = grid.XStep,
                ["Y_STEP"] = grid.YStep,
                ["REF_DATE"] = labels[origin]
            },
            ["date"] = labels,
            ["timeseries"] = cube
        };
        if (referenceAreaCells == 1)
        {
            result.Attributes!["REF_Y"] = reference.Row!.Value;
            result.Attributes["REF_X"] = reference.Column!.Value;
        }
        else result.Attributes!["REFERENCE_AREA_CELLS"] = referenceAreaCells;
        return result;
    }

    // The source is date-major and the read budget yields contiguous row-major blocks.
    private static IEnumerable<(int Day, RasterWindow Tile, int Offset)> Tiles(RasterSeries series)
    {
        var budget = new ReadBudget(2 * 1024 * 1024);
        var window = new RasterWindow(0, 0, series.Grid.Height, series.Grid.Width);
        for (int day = 0; day < series.Dates.Length; day++)
            foreach (var tile in budget.Tiles(window, sizeof(double)))
                yield return (day, tile, day * series.Network.Length + tile.Row * window.Width + tile.Column);
    }

    private static void Verify(string path, RasterSeries series, bool projectedMetres, CancellationToken token)
    {
        Hdf.WithFile(path, file =>
        {
            var info = RasterMetadata.Inspect(file, "timeseries", new ReadBudget(new RasterReadOptions().MaxBytes), token);
            var data = Hdf.Required(file, "timeseries");
            string? axisUnit = projectedMetres ? "m" : null;
            if (info.Grid != series.Grid || info.Reference != series.Reference || info.Component != series.Component ||
                info.SourceUnit != "m" || !info.Dates.SequenceEqual(series.Dates) ||
                Hdf.Attribute(file, "V3_COMPONENT") != series.Component ||
                Hdf.Attribute(file, "V3_LOS_CONVERSION_REQUIRED") != "no" ||
                Hdf.Attribute(file, "X_UNIT") != axisUnit || Hdf.Attribute(file, "Y_UNIT") != axisUnit ||
                data.Type.Class != H5DataTypeClass.FloatingPoint || data.Type.Size != sizeof(double))
                throw new InvalidDataException("Derived series metadata failed read-back verification.");
            var reader = new Hdf.TileReader(data);
            foreach (var (day, tile, offset) in Tiles(series))
            {
                token.ThrowIfCancellationRequested();
                var actual = reader.Read(tile, day);
                var expected = series.ValuesMeters.AsSpan(offset, tile.Height * tile.Width);
                if (!MemoryMarshal.AsBytes(expected).SequenceEqual(MemoryMarshal.AsBytes(actual.AsSpan())))
                    throw new InvalidDataException("Derived observations failed read-back verification.");
            }
            return true;
        });
    }
}
