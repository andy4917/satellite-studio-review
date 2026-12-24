using PureHDF;

namespace Studio.Raster;

/// <summary>Reads geocoded MintPy displacements without writing to a source or opening a Python runtime.</summary>
public static class MintPyReader
{
    private delegate RasterSeries ReadBlock(RasterWindow window);

    public static RasterInfo Inspect(string path, string dataset = "timeseries",
        CancellationToken cancellationToken = default, Func<int, string>? coordinateUnit = null)
    {
        cancellationToken.ThrowIfCancellationRequested();
        ArgumentException.ThrowIfNullOrWhiteSpace(path);
        string name = DatasetName(dataset);
        return Hdf.WithFile(Path.GetFullPath(path), file => RasterMetadata.Inspect(
            file, name, new ReadBudget(new RasterReadOptions().MaxBytes), cancellationToken, coordinateUnit));
    }

    public static RasterSeries Read(string path, RasterReadOptions? options = null,
        CancellationToken cancellationToken = default)
    {
        return Open(path, options ?? new(), cancellationToken, (_, window, _, read) => read(window));
    }

    /// <summary>
    /// Visit consecutive spatial blocks with all acquisition dates. The visitor must
    /// consume a block before returning (ValuesMeters is reused by the next block)
    /// and defer publication until the scan returns.
    /// Every input is fingerprinted per scan, never once per tile.
    /// </summary>
    public static RasterScan Scan(string path, RasterReadOptions? options = null,
        Action<RasterSeries>? visit = null, CancellationToken cancellationToken = default)
        => Scan(path, options ?? new(), null, visit, cancellationToken);

    /// <summary>Consume an optional reference pixel before the first block, under the
    /// same leases and final fingerprint check. Its coordinates are relative to the scan.
    /// As with a block, copy needed values before returning from the callback.</summary>
    public static RasterScan Scan(string path, RasterReadOptions options,
        (int Row, int Column, Action<RasterSeries> Consume)? reference,
        Action<RasterSeries>? visit, CancellationToken cancellationToken)
    {
        return Open(path, options, cancellationToken, (info, window, chunk, read) =>
        {
            if (reference is { } point)
            {
                var pixel = new RasterWindow(point.Row, point.Column, 1, 1);
                if (!pixel.Fits(window.Height, window.Width))
                    throw new ArgumentOutOfRangeException(nameof(reference));
                point.Consume(read(pixel with { Row = window.Row + point.Row, Column = window.Column + point.Column }));
            }
            int capacity = new ReadBudget(options.MaxBytes).ScanCapacity(info.Dates.Length);
            SourceFingerprint[]? sources = null;
            foreach (var tile in ReadBudget.Tiles(window, capacity, chunk?.Rows ?? 1, chunk?.Columns ?? 1))
            {
                cancellationToken.ThrowIfCancellationRequested();
                var part = read(tile);
                sources ??= [.. part.Sources];
                visit?.Invoke(part);
            }
            return new RasterScan(info, Crop(info.Grid, window), window, sources!);
        }, scan: true);
    }

    /// <summary>Read selected windows under one set of source leases. Positions are relative
    /// to the requested area. The caller must wait for the final source check before publication.</summary>
    public static void VisitWindows(string path, RasterReadOptions options, IReadOnlyList<RasterWindow> requests,
        Action<int, RasterSeries> visit, CancellationToken token = default)
    {
        ArgumentNullException.ThrowIfNull(requests);
        ArgumentNullException.ThrowIfNull(visit);
        if (requests.Count == 0) throw new ArgumentException("Select at least one window.");
        Open(path, options, token, (_, area, _, read) =>
        {
            for (int i = 0; i < requests.Count; i++)
            {
                token.ThrowIfCancellationRequested();
                var request = requests[i];
                if (!request.Fits(area.Height, area.Width))
                    throw new ArgumentOutOfRangeException(nameof(requests), "Window outside the attached grid.");
                var block = request with { Row = area.Row + request.Row, Column = area.Column + request.Column };
                visit(i, read(block));
            }
            return requests.Count;
        });
    }

    private static T Open<T>(string path, RasterReadOptions options, CancellationToken cancellationToken,
        Func<RasterInfo, RasterWindow, Hdf.SeriesChunk?, ReadBlock, T> process, bool scan = false)
    {
        cancellationToken.ThrowIfCancellationRequested();
        ArgumentException.ThrowIfNullOrWhiteSpace(path);
        var dataset = DatasetName(options.Dataset);
        ValidateOptions(options);
        using var files = new SourceFiles(cancellationToken);
        path = files.Required(path);
        var result = Hdf.WithFile(path, file =>
        {
            var budget = new ReadBudget(options.MaxBytes);
            var info = RasterMetadata.Inspect(file, dataset, budget, cancellationToken, options.CoordinateUnit);
            var native = info.Grid;
            var window = options.Window ?? new RasterWindow(0, 0, native.Height, native.Width);
            if (!window.Fits(native.Height, native.Width))
                throw new ArgumentOutOfRangeException(nameof(options), "Read window exceeds the native grid.");
            var data = Hdf.Required(file, dataset);
            var metadata = new RasterMetadata(file, data);
            var missing = metadata.NoData(displacement: true);
            var chunk = Hdf.SeriesChunk.Open(data, window, info.Dates.Length, budget, scan);
            if (chunk is not null)
                budget = budget.Reserve(chunk.ExtraBytes, 1, "displacement chunk cache");
            double[]? previous = null;
            return process(info, window, chunk, Read);

            RasterSeries Read(RasterWindow block)
            {
                int depth = info.Dates.Length;
                long cells = (long)block.Height * block.Width;
                if (cells > Array.MaxLength / depth)
                    throw new InvalidDataException("Raster exceeds the supported array size. Select a smaller block.");
                var workspace = budget.Reserve(depth, sizeof(int), "dates")
                    .Reserve(cells * depth, sizeof(double), "displacement samples")
                    .Reserve(cells, sizeof(byte) + sizeof(bool), "network status and quality mask");
                workspace.CheckChunk(data);
                QualityExclusion[]? exclusions = null;
                if (options.CaptureExclusions && (options.MaskPath is not null || options.CoherencePath is not null))
                {
                    workspace = workspace.Reserve(cells, sizeof(byte), "quality exclusions");
                    exclusions = new QualityExclusion[(int)cells];
                }
                var eligible = new bool[(int)cells];
                Array.Fill(eligible, true);
                if (options.MaskPath is { } maskPath)
                    ApplyQuality(files.Required(maskPath), "mask", null, info, block, eligible, exclusions,
                        workspace, cancellationToken);
                if (options.CoherencePath is { } qualityPath)
                    ApplyQuality(files.Required(qualityPath), "temporalCoherence", options.CoherenceThreshold,
                        info, block, eligible, exclusions, workspace, cancellationToken);

                var network = ObservationNetwork.Read(Path.GetDirectoryName(path)!, files, info,
                    metadata, block, workspace, cancellationToken);
                for (int cell = 0; cell < eligible.Length; cell++)
                    if (network[cell] is NetworkStatus.Missing or NetworkStatus.Disconnected)
                        eligible[cell] = false;

                // Only the synchronous scan leases its buffer. Read and ReadWindows return independent data.
                int length = checked((int)(cells * depth));
                var values = previous?.Length == length ? previous : GC.AllocateUninitializedArray<double>(length);
                ReadValues(data, info, block, eligible, missing, workspace, chunk, values, cancellationToken);
                if (scan) previous = values;
                return new RasterSeries(Crop(native, block), [.. info.Dates], values, info.Component, info.SourceUnit,
                    network, files.Snapshot(), block, info.Reference)
                { Exclusions = exclusions, NativeGrid = native };
            }
        });
        VerifySources(files.Snapshot(), cancellationToken);
        return result;
    }

    private static RasterGrid Crop(RasterGrid native, RasterWindow window) => native with
    {
        Height = window.Height,
        Width = window.Width,
        XFirst = native.XFirst + window.Column * native.XStep,
        YFirst = native.YFirst + window.Row * native.YStep
    };

    /// <summary>Reject modifications, removals and newly supplied observation evidence.</summary>
    public static void VerifySources(IEnumerable<SourceFingerprint> sources,
        CancellationToken cancellationToken = default)
    {
        cancellationToken.ThrowIfCancellationRequested();
        ArgumentNullException.ThrowIfNull(sources);
        foreach (var expected in sources)
        {
            if (expected is null || string.IsNullOrWhiteSpace(expected.Path) || !Path.IsPathFullyQualified(expected.Path) ||
                expected.Size < 0 || expected.Size.HasValue != (expected.Sha256 is not null) ||
                (expected.Sha256 is { } digest && (digest.Length != 64 || !digest.All(Uri.IsHexDigit))))
                throw new InvalidDataException("Invalid raster source fingerprint.");
            var actual = SourceFiles.Capture(expected.Path, cancellationToken);
            if (actual.Size != expected.Size ||
                !string.Equals(actual.Sha256, expected.Sha256, StringComparison.OrdinalIgnoreCase))
                throw new SourceChangedException(expected.Path);
        }
    }

    private static string DatasetName(string name)
    {
        ArgumentException.ThrowIfNullOrWhiteSpace(name);
        name = name.TrimStart('/');
        if (name.Split('/').Any(part => part is "" or "." or ".."))
            throw new ArgumentException("A dataset name inside the input file is required.", nameof(name));
        return name;
    }

    private static void ValidateOptions(RasterReadOptions options)
    {
        if (options.MaxBytes <= 0)
            throw new ArgumentOutOfRangeException(nameof(options), "The raster memory limit must be positive.");
        if (options.Window is { } window &&
            (window.Row < 0 || window.Column < 0 || window.Height <= 0 || window.Width <= 0))
            throw new ArgumentOutOfRangeException(nameof(options), "Use a nonempty zero-based read window.");
        if (options.MaskPath is not null) ArgumentException.ThrowIfNullOrWhiteSpace(options.MaskPath);
        if (options.CoherencePath is not null) ArgumentException.ThrowIfNullOrWhiteSpace(options.CoherencePath);
        if ((options.CoherencePath is null) != (options.CoherenceThreshold is null) ||
            (options.CoherenceThreshold is double t && (!double.IsFinite(t) || t is < 0 or > 1)))
            throw new ArgumentException("Supply a coherence path and an explicit threshold in [0, 1] together.",
                nameof(options));
    }

    private static void ApplyQuality(string path, string name, double? threshold, RasterInfo info,
        RasterWindow window, bool[] eligible, QualityExclusion[]? exclusions, ReadBudget workspace, CancellationToken token)
    {
        Hdf.WithFile(path, file =>
        {
            var data = Hdf.Required(file, name);
            var shape = Hdf.Dimensions(data, 2);
            var metadata = new RasterMetadata(file, data);
            metadata.RequireAligned(shape[0], shape[1], info, name);
            workspace.CheckChunk(data);
            var missing = metadata.NoData();
            int offset = 0;
            foreach (var tile in workspace.Tiles(window, 16))
            {
                token.ThrowIfCancellationRequested();
                foreach (double value in Hdf.ReadTile(data, tile))
                {
                    bool valid = double.IsFinite(value) && !missing.Contains(value);
                    if (valid && (threshold.HasValue ? value is < 0 or > 1 : value is not (0 or 1)))
                        throw new InvalidDataException($"Invalid {name} value: {value}.");
                    bool keep = valid && value >= (threshold ?? 1);
                    if (!keep && eligible[offset] && exclusions is not null)
                        exclusions[offset] = threshold.HasValue ? QualityExclusion.Coherence : QualityExclusion.Mask;
                    eligible[offset++] &= keep;
                }
            }
            return offset;
        });
    }

    private static void ReadValues(IH5Dataset data, RasterInfo info, RasterWindow window,
        bool[] eligible, HashSet<double> missing, ReadBudget workspace, Hdf.SeriesChunk? chunk,
        double[] values, CancellationToken token)
    {
        double scale = info.SourceUnit switch { "mm" => .001, "cm" => .01, _ => 1.0 };
        int depth = info.Dates.Length;
        int capacity = Math.Min(workspace.Capacity(16), values.Length);
        bool all = !eligible.AsSpan().Contains(false);
        if (!all)
        {
            // Every cell still belongs to the output, including wholly masked chunks.
            for (int start = 0; start < values.Length;)
            {
                token.ThrowIfCancellationRequested();
                int n = Math.Min(capacity, values.Length - start);
                values.AsSpan(start, n).Fill(double.NaN);
                start += n;
            }
            if (!eligible.AsSpan().Contains(true)) return;
        }

        // Keeping a selection inside one spatial chunk lets PureHDF copy all
        // intersecting planes together instead of seeking at every row boundary.
        int planes = Math.Min(capacity, Math.Min(chunk?.Days ?? 1, depth));
        var regions = chunk is { } shape
            ? ReadBudget.ChunkTiles(window, capacity / planes, shape.Rows, shape.Columns)
            : workspace.Tiles(window, 16);
        var buffer = new Hdf.SeriesBuffer(data, capacity, chunk);
        foreach (var tile in regions)
        {
            token.ThrowIfCancellationRequested();
            int start = (tile.Row - window.Row) * window.Width + (tile.Column - window.Column);
            if (!all && !HasEligible(eligible, start, window.Width, tile)) continue;
            int size = tile.Width * tile.Height;
            for (int first = 0; first < depth;)
            {
                token.ThrowIfCancellationRequested();
                int days = ReadBudget.Extent(first, depth - first, capacity / size, planes);
                var samples = buffer.Read(tile, first, days);
                int source = 0;
                for (int day = first; day < first + days; day++)
                    for (int row = 0; row < tile.Height; row++)
                    {
                        int cell = start + row * window.Width;
                        int target = day * eligible.Length + cell;
                        for (int x = 0; x < tile.Width; x++)
                        {
                            double raw = samples[source++];
                            bool keep = eligible[cell + x] && double.IsFinite(raw) && !missing.Contains(raw);
                            values[target + x] = keep ? raw * scale : double.NaN;
                        }
                    }
                first += days;
            }
        }
    }

    private static bool HasEligible(bool[] eligible, int start, int stride, RasterWindow tile)
    {
        for (int row = 0; row < tile.Height; row++)
            if (eligible.AsSpan(start + row * stride, tile.Width).Contains(true)) return true;
        return false;
    }
}
