using PureHDF.Selections;

namespace Studio.Raster;

public sealed record PlaneInfo(RasterGrid Grid, string? Unit, string Sha256, string Dataset);

/// <summary>Each new call invalidates earlier slices. Gather concatenates windows in request order.</summary>
public readonly record struct PlaneWindows(Func<RasterWindow, Memory<double>> Read,
    Func<ReadOnlyMemory<RasterWindow>, Memory<double>>? Gather = null, int BlockRows = 1, int BlockColumns = 1);

public static class PlaneReader
{
    public const int MaximumCells = 512 * 512;

    /// <summary>Read independent native windows inside a single file lease. NaN marks missing values.</summary>
    public static void Visit(string path, string dataset, Action<PlaneInfo, Func<RasterWindow, double[]>> consume,
        CancellationToken token = default, Func<int, string>? coordinateUnit = null, string? expectedSha256 = null)
    {
        ArgumentNullException.ThrowIfNull(consume);
        VisitCore(path, dataset, consume, null, token, coordinateUnit, expectedSha256, 0);
    }

    /// <summary>Each returned slice is valid until the next read or the end of this visit.</summary>
    public static void VisitBuffered(string path, string dataset, int capacity, Action<PlaneInfo, PlaneWindows> consume,
        CancellationToken token = default, Func<int, string>? coordinateUnit = null, string? expectedSha256 = null)
    {
        ArgumentNullException.ThrowIfNull(consume);
        if (capacity is < 1 or > MaximumCells) throw new ArgumentOutOfRangeException(nameof(capacity));
        VisitCore(path, dataset, null, consume, token, coordinateUnit, expectedSha256, capacity);
    }

    private static void VisitCore(string path, string dataset,
        Action<PlaneInfo, Func<RasterWindow, double[]>>? independent, Action<PlaneInfo, PlaneWindows>? buffered,
        CancellationToken token, Func<int, string>? coordinateUnit, string? expectedSha256, int capacity)
    {
        ArgumentException.ThrowIfNullOrWhiteSpace(dataset);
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
            Hdf.SeriesBuffer? scratch = null;
            var samples = metadata.Samples(displacement: name is "velocity" or "velocityStd",
                categorical: name is "mask" or "numInvIfgram" or "connectComponent");
            var budget = new ReadBudget(RasterLimits.DefaultBytes);
            long chunk = budget.Reserve(MaximumCells, 16, "plane values").CheckChunk(data);
            bool active = true;
            int Cells(RasterWindow window, int left)
            {
                ObjectDisposedException.ThrowIf(!active, reader);
                token.ThrowIfCancellationRequested();
                if (!window.Fits(grid.Height, grid.Width) || (long)window.Height * window.Width > left)
                    throw new ArgumentOutOfRangeException(nameof(window));
                return window.Height * window.Width;
            }
            Hdf.SeriesBuffer Storage(int count)
            {
                if (scratch is null || count > scratch.Capacity)
                    scratch = new Hdf.SeriesBuffer(data, scratch is null ? count : capacity, null, reader.Access);
                return scratch;
            }
            double[] Decode(double[] values, int count)
            {
                for (int i = 0; i < count; i++)
                    values[i] = samples.Decode(values[i]);
                token.ThrowIfCancellationRequested();
                return values;
            }
            double[] Read(RasterWindow window)
            {
                int count = Cells(window, capacity == 0 ? MaximumCells : capacity);
                return Decode(capacity == 0 ? reader.Read(window) : Storage(count).ReadPlane(window), count);
            }
            Memory<double> Gather(ReadOnlyMemory<RasterWindow> windows)
            {
                if (windows.IsEmpty) throw new ArgumentOutOfRangeException(nameof(windows));
                int count = 0;
                foreach (var w in windows.Span) count += Cells(w, capacity - count);
                IEnumerable<Step> Rows(ulong[] _)
                {
                    for (int i = 0; i < windows.Length; i++)
                    {
                        var w = windows.Span[i];
                        for (int j = 0; j < w.Height; j++)
                        {
                            token.ThrowIfCancellationRequested();
                            yield return new Step([(ulong)(w.Row + j), (ulong)w.Column], (ulong)w.Width);
                        }
                    }
                }
                var selection = new DelegateSelection((ulong)count, Rows);
                return Decode(Storage(count).ReadPlane(selection, count), count).AsMemory(0, count);
            }
            var info = new PlaneInfo(grid, metadata.DeclaredUnit(), fingerprint.Sha256!, name);
            try
            {
                if (independent is not null) independent(info, Read);
                else
                {
                    var rows = chunk == 0 ? 1 : checked((int)data.Layout.Chunks[0]);
                    var cols = chunk == 0 ? grid.Width : checked((int)data.Layout.Chunks[1]);
                    buffered!(info, new PlaneWindows(w => Read(w).AsMemory(0, w.Height * w.Width), Gather, rows, cols));
                }
            }
            finally { active = false; }
            return true;
        });
        MintPyReader.VerifySources([fingerprint], token);
    }
}
