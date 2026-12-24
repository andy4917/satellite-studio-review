using PureHDF;

namespace Studio.Raster;

public sealed record VelocityInfo(NativeGeometry Grid, string SourceUnit, string Component,
    string PositiveDirection, RasterReference? DeclaredReference, DateOnly? Start, DateOnly? End,
    bool HasSourceStd, bool HasMask, double? CoherenceThreshold)
{
    /// <summary>An explicit caller declaration may supply a missing code but cannot replace a declared CRS.</summary>
    public RasterGrid Georeference(int? confirmedEpsg, Func<int, string> coordinateUnit)
    {
        ArgumentNullException.ThrowIfNull(coordinateUnit);
        if (Grid.Epsg.HasValue && confirmedEpsg.HasValue && confirmedEpsg != Grid.Epsg)
            throw new ArgumentException("Use the velocity raster's declared EPSG.");
        int code = Grid.Epsg ?? confirmedEpsg ?? throw new ArgumentException("Confirm the horizontal CRS first.");
        if (Grid.Epsg == null && (string.IsNullOrWhiteSpace(Grid.XUnit) || string.IsNullOrWhiteSpace(Grid.YUnit)))
            throw new InvalidDataException("A missing CRS requires declared axis units before it can be confirmed.");
        var g = RasterMetadata.CheckedAxes(Grid with { Epsg = code }, coordinateUnit);
        return new(g.Height, g.Width, code, g.XFirst, g.YFirst, g.XStep, g.YStep);
    }
}

/// <summary>Inspect precomputed MintPy velocity.h5 products without inventing a time axis,
/// a velocity uncertainty, a connectivity mask or an undeclared coordinate system.</summary>
public static class VelocityReader
{
    private sealed record Plane(IH5Dataset Data, PhysicalSamples Samples)
    {
        private readonly Hdf.TileReader _reader = new(Data);
        public double[] Values(RasterWindow block) => _reader.Read(block);
    }

    private sealed record Product(NativeGeometry Grid, string Unit, string Component, RasterReference? Reference,
        DateOnly? Start, DateOnly? End, double Scale, Plane Rate, Plane? Deviation, Plane? Mask, Plane? Coherence,
        SourceFingerprint[] Sources);

    public static VelocityReport Read(VelocityInput input, CancellationToken token = default,
        Func<int, string>? coordinateUnit = null) =>
        Open(input, token, coordinateUnit, product =>
        {
            var statistics = Measure(product, input, token);
            return new VelocityReport(product.Grid, product.Unit, "mm/year", product.Component,
                Components.PositiveDirection(product.Component), product.Reference, product.Start, product.End,
                statistics.Numeric, statistics.Zeros, statistics.NoData, statistics.Filtered, statistics.Minimum,
                statistics.Maximum, statistics.Mean, product.Deviation != null, product.Mask != null,
                input.CoherenceThreshold, statistics.Point, product.Sources);
        });

    public static VelocityTile[] ReadWindows(VelocityInput input, SourceFingerprint[] sources,
        RasterWindow[] windows, CancellationToken token = default,
        Func<int, string>? coordinateUnit = null)
    {
        RasterLimits.ValidatePreview(windows);
        var result = new VelocityTile[windows.Length];
        Visit(input, sources, (info, read) =>
        {
            if (windows.Any(w => !w.Fits(info.Grid.Height, info.Grid.Width)))
                throw new ArgumentException("속도 자료의 격자 안에서 영역을 선택하세요.");
            for (int i = 0; i < windows.Length; i++) result[i] = read(windows[i]);
        }, token, coordinateUnit);
        return result;
    }

    /// <summary>Read native rate tiles under one verified lease. Publish only after Visit returns.</summary>
    public static void Visit(VelocityInput input, SourceFingerprint[] sources,
        Action<VelocityInfo, Func<RasterWindow, VelocityTile>> consume, CancellationToken token = default,
        Func<int, string>? coordinateUnit = null)
    {
        ArgumentNullException.ThrowIfNull(consume);
        ArgumentNullException.ThrowIfNull(sources);
        if (sources.Length is < 1 or > 3 || sources.Any(s => s is null))
            throw new ArgumentException("먼저 읽은 속도 자료와 품질 파일의 지문을 지정하세요.");
        Open(input, token, coordinateUnit, product =>
        {
            // Use only selected input paths. Receipts never supply additional files to open.
            if (!product.Sources.SequenceEqual(sources)) throw new SourceChangedException(input.Path);
            var info = new VelocityInfo(product.Grid, product.Unit, product.Component,
                Components.PositiveDirection(product.Component), product.Reference, product.Start, product.End,
                product.Deviation != null, product.Mask != null, input.CoherenceThreshold);
            bool active = true;
            VelocityTile ReadTile(RasterWindow window)
            {
                ObjectDisposedException.ThrowIf(!active, product);
                token.ThrowIfCancellationRequested();
                RasterLimits.ValidatePreview([window]);
                if (!window.Fits(product.Grid.Height, product.Grid.Width))
                    throw new ArgumentException("속도 자료의 격자 안에서 영역을 선택하세요.");
                int count = checked(window.Height * window.Width);
                var tile = new VelocityTile(window, new double?[count], new RateSupport[count],
                    product.Deviation is null ? null : new double?[count],
                    product.Coherence is null ? null : new double?[count]);
                Measure(product, input, token, tile);
                return tile;
            }
            try { consume(info, ReadTile); }
            finally { active = false; }
            return true;
        });
    }

    private static T Open<T>(VelocityInput input, CancellationToken token,
        Func<int, string>? coordinateUnit, Func<Product, T> consume)
    {
        token.ThrowIfCancellationRequested();
        if (input.Row.HasValue != input.Column.HasValue || input.Row < 0 || input.Column < 0)
            throw new ArgumentException("Select one zero-based row and column together.");
        if ((input.CoherencePath is null) != (input.CoherenceThreshold is null) ||
            input.CoherenceThreshold is double threshold && (!double.IsFinite(threshold) || threshold is < 0 or > 1))
            throw new ArgumentException("Use a temporal coherence file and an explicit threshold in [0,1] together.");
        using var files = new SourceFiles(token);
        var result = Hdf.WithFile(files.Required(input.Path), file =>
        {
            var data = Hdf.Required(file, "velocity");
            var shape = Hdf.Dimensions(data, 2);
            var metadata = new RasterMetadata(file, data);
            if (!string.Equals(metadata.Get("FILE_TYPE"), "velocity", StringComparison.OrdinalIgnoreCase))
                throw new InvalidDataException("Expected a MintPy velocity product.");
            var grid = metadata.Geometry(shape[0], shape[1]);
            var expected = RasterMetadata.CheckedAxes(grid, coordinateUnit);
            if (input.Row >= grid.Height || input.Column >= grid.Width)
                throw new ArgumentOutOfRangeException(nameof(input), "Select a point inside the native rate map.");
            string unit = metadata.DeclaredUnit() ?? throw new InvalidDataException("Missing velocity unit.");
            double scale = RateScale(unit);
            var budget = new ReadBudget(RasterLimits.DefaultBytes);
            budget.CheckChunk(data);
            var rate = new Plane(data, metadata.Samples(displacement: true));
            string component = metadata.Component();
            var deviation = file.LinkExists("velocityStd") ? Aligned(file, "velocityStd") : null;
            DateOnly? Date(string name) => metadata.Get(name) is { Length: > 0 } date
                ? RasterMetadata.ParseDate(date) : null;
            var start = Date("START_DATE");
            var end = Date("END_DATE");
            if (start >= end) throw new InvalidDataException("Invalid velocity date range.");
            var reference = metadata.Reference(grid.Height, grid.Width);
            return Optional(input.MaskPath, "mask", mask =>
                Optional(input.CoherencePath, "temporalCoherence", coherence =>
                    consume(new(grid, unit, component, reference, start, end, scale, rate,
                        deviation, mask, coherence, files.Snapshot()))));

            Plane Aligned(IH5Group owner, string name)
            {
                var extra = Hdf.Required(owner, name);
                var size = Hdf.Dimensions(extra, 2);
                var info = new RasterMetadata(owner, extra);
                if (!RasterMetadata.SameGrid(expected, info.Geometry(size[0], size[1])))
                    throw RasterInputException.GridMismatch(name);
                if (name == "velocityStd" && (RateScale(info.DeclaredUnit()) != scale || info.Component() != component))
                    throw new InvalidDataException("Velocity and velocityStd must use the same unit and component.");
                budget.CheckChunk(extra);
                return new(extra, info.Samples(displacement: name == "velocityStd", categorical: name == "mask"));
            }

            T Optional(string? path, string name, Func<Plane?, T> visit) =>
                path is null ? visit(null) : Hdf.WithFile(files.Required(path), quality => visit(Aligned(quality, name)));
        });
        MintPyReader.VerifySources(files.Snapshot(), token);
        return result;
    }

    private static int RateScale(string? unit) => unit switch
    {
        "m/year" or "m/yr" => 1000,
        "cm/year" or "cm/yr" => 10,
        "mm/year" or "mm/yr" => 1,
        _ => throw new InvalidDataException("An explicit displacement per year unit is required.")
    };

    private sealed class Statistics
    {
        public long Numeric, Zeros, NoData, Filtered;
        public double? Minimum, Maximum, Mean;
        public VelocityPoint? Point;

        public void Add(double value)
        {
            Numeric++;
            if (value == 0) Zeros++;
            Minimum = Minimum is double min ? Math.Min(min, value) : value;
            Maximum = Maximum is double max ? Math.Max(max, value) : value;
            Mean = Mean is double mean ? mean + (value - mean) / Numeric : value;
            if (!double.IsFinite(Mean.Value)) throw new InvalidDataException("Velocity mean out of range.");
        }
    }

    private static Statistics Measure(Product product, VelocityInput input, CancellationToken token, VelocityTile? output = null)
    {
        var result = new Statistics();
        var window = output?.Window ?? new RasterWindow(0, 0, product.Grid.Height, product.Grid.Width);
        var rate = product.Rate;
        var deviation = product.Deviation;
        var mask = product.Mask;
        var coherence = product.Coherence;
        // Preview windows are already bounded. Return each one in its native row-major
        // order, while keeping whole-file summaries on the streaming path.
        IEnumerable<RasterWindow> blocks = output is null
            ? new ReadBudget(RasterLimits.BlockBytes).Tiles(window, 64) : [window];
        foreach (var tile in blocks)
        {
            token.ThrowIfCancellationRequested();
            var values = rate.Values(tile);
            var flags = mask?.Values(tile);
            var weights = coherence?.Values(tile);
            var errors = deviation?.Values(tile);
            for (int i = 0; i < values.Length; i++)
            {
                if ((i & 4095) == 0) token.ThrowIfCancellationRequested();
                bool keep = true;
                double? weight = null;
                if (mask != null)
                {
                    double flag = mask.Samples.Decode(flags![i]);
                    bool valid = double.IsFinite(flag);
                    if (valid && flag is not (0 or 1)) throw new InvalidDataException("Mask values must be 0 or 1.");
                    keep &= valid && flag == 1;
                }
                if (coherence != null)
                {
                    double value = coherence.Samples.Decode(weights![i]);
                    if (double.IsFinite(value))
                    {
                        if (value is < 0 or > 1) throw new InvalidDataException("Coherence must lie in [0,1].");
                        weight = value;
                    }
                    keep &= weight >= input.CoherenceThreshold;
                }
                RateSupport support;
                double? speed = null, std = null;
                double measured = rate.Samples.Decode(values[i]);
                if (!double.IsFinite(measured))
                {
                    support = RateSupport.NoData;
                    result.NoData++;
                }
                else if (!keep)
                {
                    support = RateSupport.Filtered;
                    result.Filtered++;
                }
                else
                {
                    support = RateSupport.Numeric;
                    speed = measured * product.Scale;
                    if (!double.IsFinite(speed.Value)) throw new InvalidDataException("Velocity out of range.");
                    double error = deviation?.Samples.Decode(errors![i]) ?? double.NaN;
                    if (double.IsFinite(error))
                    {
                        std = error * product.Scale;
                        if (!double.IsFinite(std.Value) || std < 0)
                            throw new InvalidDataException("Invalid velocity standard deviation.");
                    }
                    if (output is null) result.Add(speed.Value);
                }
                if (output is not null)
                {
                    output.Values[i] = speed;
                    output.Support[i] = support;
                    if (output.SourceStd is { } spread) spread[i] = std;
                    if (output.TemporalCoherence is { } quality) quality[i] = weight;
                }
                else if (input.Row == tile.Row + i / tile.Width && input.Column == tile.Column + i % tile.Width)
                    result.Point = new(input.Row.Value, input.Column.Value, support, speed, std, weight);
            }
        }
        return result;
    }
}
