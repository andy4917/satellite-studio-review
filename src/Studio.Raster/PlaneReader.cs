namespace Studio.Raster;

public sealed record PlaneInfo(RasterGrid Grid, string? Unit, string Sha256, string Dataset);

public static class PlaneReader
{
    public const int MaximumCells = 512 * 512;

    /// <summary>Read independent native windows inside a single file lease. NaN marks missing values.</summary>
    public static void Visit(string path, string dataset, Action<PlaneInfo, Func<RasterWindow, double[]>> consume,
        CancellationToken token = default, Func<int, string>? coordinateUnit = null, string? expectedSha256 = null)
    {
        ArgumentException.ThrowIfNullOrWhiteSpace(dataset);
        ArgumentNullException.ThrowIfNull(consume);
        string name = dataset.TrimStart('/');
        if (name.Split('/').Any(segment => segment is "" or "." or ".."))
            throw new ArgumentException("Supply an HDF5 plane name.", nameof(dataset));
        using var files = new SourceFiles(token);
        string source = files.Required(path);
        var fingerprint = files.Snapshot().Single();
        if (expectedSha256 is not null && !string.Equals(fingerprint.Sha256, expectedSha256, StringComparison.OrdinalIgnoreCase))
            throw new SourceChangedException(source);
        Hdf.WithFile(source, group =>
        {
            var data = Hdf.Required(group, name);
            int[] shape = Hdf.Dimensions(data, 2);
            var metadata = new RasterMetadata(group, data);
            var axes = RasterMetadata.CheckedAxes(metadata.Geometry(shape[0], shape[1]), coordinateUnit);
            var grid = new RasterGrid(axes.Height, axes.Width, axes.Epsg ??
                throw new InvalidDataException("The source plane needs an EPSG declaration."),
                axes.XFirst, axes.YFirst, axes.XStep, axes.YStep);
            var reader = new Hdf.TileReader(data);
            var missing = metadata.NoData();
            var budget = new ReadBudget(RasterLimits.DefaultBytes);
            budget.Reserve(MaximumCells, 16, "plane values").CheckChunk(data);
            if (metadata.Get("scale_factor") is { } scale && RasterMetadata.Number(scale, "scale_factor") != 1 ||
                metadata.Get("add_offset") is { } offset && RasterMetadata.Number(offset, "add_offset") != 0)
                throw new InvalidDataException("Convert the packed HDF5 layer to physical values before reading.");
            bool active = true;
            double[] Read(RasterWindow window)
            {
                ObjectDisposedException.ThrowIf(!active, reader);
                token.ThrowIfCancellationRequested();
                if (!window.Fits(grid.Height, grid.Width) || (long)window.Height * window.Width > MaximumCells)
                    throw new ArgumentOutOfRangeException(nameof(window));
                var values = reader.Read(window);
                for (int i = 0; i < values.Length; i++)
                    if (!double.IsFinite(values[i]) || missing.Contains(values[i])) values[i] = double.NaN;
                token.ThrowIfCancellationRequested();
                return values;
            }
            try { consume(new(grid, metadata.DeclaredUnit(), fingerprint.Sha256!, name), Read); }
            finally { active = false; }
            return true;
        });
        MintPyReader.VerifySources([fingerprint], token);
    }
}
