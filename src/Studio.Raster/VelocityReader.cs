using PureHDF;

namespace Studio.Raster;

/// <summary>Inspect precomputed MintPy velocity.h5 products without inventing a time axis,
/// a velocity uncertainty, a connectivity mask or an undeclared coordinate system.</summary>
public static class VelocityReader
{
    private sealed record Plane(IH5Dataset Data, HashSet<double> Missing)
    {
        public double[] Values(RasterWindow block) => Hdf.ReadTile(Data, block);
        public bool Present(double value) => double.IsFinite(value) && !Missing.Contains(value);
    }

    public static VelocityReport Read(VelocityInput input, CancellationToken token = default,
        Func<int, string>? coordinateUnit = null)
    {
        token.ThrowIfCancellationRequested();
        if (input.Row.HasValue != input.Column.HasValue || input.Row < 0 || input.Column < 0)
            throw new ArgumentException("Select one zero-based row and column together.");
        if ((input.CoherencePath is null) != (input.CoherenceThreshold is null) ||
            input.CoherenceThreshold is double threshold && (!double.IsFinite(threshold) || threshold is < 0 or > 1))
            throw new ArgumentException("Use a temporal coherence file and an explicit threshold in [0,1] together.");
        using var files = new SourceFiles(token);
        var report = Hdf.WithFile(files.Required(input.Path), file =>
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
            var rate = new Plane(data, metadata.NoData(displacement: true));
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
                {
                    var statistics = Measure(grid, input, rate, deviation, mask, coherence, scale, token);
                    return new VelocityReport(grid, unit, "mm/year", component, Components.PositiveDirection(component),
                        reference, start, end, statistics.Numeric, statistics.Zeros, statistics.NoData,
                        statistics.Filtered, statistics.Minimum, statistics.Maximum, statistics.Mean,
                        deviation != null, mask != null, input.CoherenceThreshold, statistics.Point, files.Snapshot());
                }));

            Plane Aligned(IH5Group owner, string name)
            {
                var extra = Hdf.Required(owner, name);
                var size = Hdf.Dimensions(extra, 2);
                var info = new RasterMetadata(owner, extra);
                if (!RasterMetadata.SameGrid(expected, info.Geometry(size[0], size[1])))
                    throw new InvalidDataException($"{name} 격자가 속도 지도와 다릅니다. 행·열, 원점, 간격, 좌표계 및 단위를 확인하세요.");
                if (name == "velocityStd" && (RateScale(info.DeclaredUnit()) != scale || info.Component() != component))
                    throw new InvalidDataException("Velocity and velocityStd must use the same unit and component.");
                budget.CheckChunk(extra);
                return new(extra, info.NoData(displacement: name == "velocityStd"));
            }

            VelocityReport Optional(string? path, string name, Func<Plane?, VelocityReport> visit) =>
                path is null ? visit(null) : Hdf.WithFile(files.Required(path), quality => visit(Aligned(quality, name)));
        });
        MintPyReader.VerifySources(report.Sources, token);
        return report;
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

    private static Statistics Measure(NativeGeometry grid, VelocityInput input, Plane rate, Plane? deviation,
        Plane? mask, Plane? coherence, double scale, CancellationToken token)
    {
        var result = new Statistics();
        var window = new RasterWindow(0, 0, grid.Height, grid.Width);
        foreach (var tile in new ReadBudget(RasterLimits.BlockBytes).Tiles(window, 64))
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
                    double flag = flags![i];
                    bool valid = mask.Present(flag);
                    if (valid && flag is not (0 or 1)) throw new InvalidDataException("Mask values must be 0 or 1.");
                    keep &= valid && flag == 1;
                }
                if (coherence != null)
                {
                    double value = weights![i];
                    if (coherence.Present(value))
                    {
                        if (value is < 0 or > 1) throw new InvalidDataException("Coherence must lie in [0,1].");
                        weight = value;
                    }
                    keep &= weight >= input.CoherenceThreshold;
                }
                RateSupport support;
                double? speed = null, std = null;
                if (!rate.Present(values[i]))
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
                    speed = values[i] * scale;
                    if (!double.IsFinite(speed.Value)) throw new InvalidDataException("Velocity out of range.");
                    if (deviation != null && deviation.Present(errors![i]))
                    {
                        std = errors[i] * scale;
                        if (!double.IsFinite(std.Value) || std < 0)
                            throw new InvalidDataException("Invalid velocity standard deviation.");
                    }
                    result.Add(speed.Value);
                }
                if (input.Row == tile.Row + i / tile.Width && input.Column == tile.Column + i % tile.Width)
                    result.Point = new(input.Row.Value, input.Column.Value, support, speed, std, weight);
            }
        }
        return result;
    }
}
