using Studio.Gis;
using Studio.Raster;

namespace Studio.Slope;

/// <summary>Local profiles from cumulative displacement observations at actual acquisition dates.</summary>
public static class SlopeAnalysis
{
    public const int MaxSelectedCells = 4096;
    public const int MaxSamples = 32768;
    public const int MaxDates = 4096;
    public const long MaxSourceBytes = 512L * 1024 * 1024;

    /// <summary>Two cells relative to the returned grid, ordered upper to lower.</summary>
    public static SlopeResult Pair(RasterSeries source, RasterCell a, RasterCell b, SlopeOptions? options = null,
        RasterSeries? east = null, CancellationToken token = default,
        (RasterGrid Grid, RasterWindow Window)? original = null)
    {
        token.ThrowIfCancellationRequested();
        options ??= new();
        var motion = new MotionSource(source, east, options);
        var grid = original?.Grid ?? source.Grid;
        if (original is { } geometry && (source.Grid.Height != 1 || source.Grid.Width != 2 ||
            geometry.Window.Height != grid.Height || geometry.Window.Width != grid.Width ||
            !geometry.Window.Fits(int.MaxValue, int.MaxValue)))
            throw new ArgumentException("A sparse pair requires two samples in endpoint order.", nameof(original));
        bool Inside(RasterCell p) => p.Row >= 0 && p.Row < grid.Height && p.Column >= 0 && p.Column < grid.Width;
        if (!Inside(a) || !Inside(b) || a == b)
            throw new ArgumentException("Choose two distinct cells inside the returned grid.");
        if (options.DistanceMeters.HasValue != options.HeightMeters.HasValue ||
            options.DistanceMeters is double d && (!double.IsFinite(d) || d <= 0) ||
            options.HeightMeters is double h && (!double.IsFinite(h) || h < 0))
            throw new ArgumentException("Supply both a positive distance and nonnegative height in metres.", nameof(options));
        return Analyze(source, east, options, motion, [a, b], 2, null, token, original);
    }

    /// <summary>One strip per transverse cell. Bounds are a half-open window relative to source.Grid.</summary>
    public static SlopeResult Range(RasterSeries source, RasterWindow bounds, SlopeDirection direction,
        SlopeOptions? options = null, RasterSeries? east = null, CancellationToken token = default)
    {
        token.ThrowIfCancellationRequested();
        ArgumentNullException.ThrowIfNull(bounds);
        options ??= new();
        var motion = new MotionSource(source, east, options);
        if (options.DistanceMeters.HasValue || options.HeightMeters.HasValue)
            throw new ArgumentException("A range uses native distances and the specified vertical-to-horizontal ratio.", nameof(options));
        if (bounds is not { Row: >= 0, Column: >= 0, Height: > 0, Width: > 0 } ||
            bounds.Row > source.Grid.Height - bounds.Height || bounds.Column > source.Grid.Width - bounds.Width)
            throw new ArgumentOutOfRangeException(nameof(bounds), "Select a nonempty window inside the returned grid.");
        if (!Enum.IsDefined(direction)) throw new ArgumentOutOfRangeException(nameof(direction));
        bool rows = direction is SlopeDirection.Rows or SlopeDirection.RowsReverse;
        bool reverse = direction is SlopeDirection.RowsReverse or SlopeDirection.ColumnsReverse;
        int along = rows ? bounds.Height : bounds.Width;
        if (along < 2)
            throw new ArgumentException("A section requires at least two cells in the chosen direction.", nameof(bounds));
        long count = (long)bounds.Width * bounds.Height;
        if (count > MaxSelectedCells || count * source.Dates.Length > MaxSamples)
            throw new ArgumentOutOfRangeException(nameof(bounds),
                $"Select at most {MaxSelectedCells} cells and {MaxSamples} cell-date observations.");

        var cells = new RasterCell[count];
        for (int i = 0; i < cells.Length; i++)
        {
            int strip = i / along;
            int step = reverse ? along - 1 - i % along : i % along;
            cells[i] = new(bounds.Row + (rows ? step : strip), bounds.Column + (rows ? strip : step));
        }
        return Analyze(source, east, options, motion, cells, along, direction, token);
    }

    private static SlopeResult Analyze(RasterSeries source, RasterSeries? east, SlopeOptions options,
        MotionSource motion, RasterCell[] cells, int along, SlopeDirection? direction, CancellationToken token,
        (RasterGrid Grid, RasterWindow Window)? original = null)
    {
        if (!double.IsFinite(options.VerticalOverHorizontal) || options.VerticalOverHorizontal < 0)
            throw new ArgumentOutOfRangeException(nameof(options), "Specify a finite nonnegative vertical-to-horizontal ratio.");
        var grid = original?.Grid ?? source.Grid;
        var window = original?.Window ?? source.Window;
        var reference = cells.Select((cell, i) => motion.At(original is null ? cell : new RasterCell(0, i))).ToArray();
        if (direction is null ? !reference.All(p => p.HasReference) : !reference.Any(p => p.HasReference))
            throw new ArgumentException(direction is null
                ? "Both endpoints need valid observations on the reference date."
                : "No selected cell has a valid observation on the reference date.");
        bool? byRows = direction is null ? null : direction is SlopeDirection.Rows or SlopeDirection.RowsReverse;
        var local = LocalFrame.Project(grid, cells, along, byRows, east is not null, token);
        var strips = new SlopeStrip[cells.Length / along];
        for (int s = 0; s < strips.Length; s++)
        {
            token.ThrowIfCancellationRequested();
            int first = s * along, last = first + along - 1;
            double mapDistance = local.Positions[last].X - local.Positions[first].X;
            double distance = options.DistanceMeters ?? mapDistance;
            double height = options.HeightMeters ?? distance * options.VerticalOverHorizontal;
            if (!double.IsFinite(height)) throw new ArgumentOutOfRangeException(nameof(options), "Initial height is too large.");
            var nodes = new SlopeNode[along];
            for (int i = 0; i < along; i++)
            {
                int j = first + i;
                var cell = cells[j];
                var native = new RasterCell(window.Row + cell.Row, window.Column + cell.Column);
                double fraction = (local.Positions[j].X - local.Positions[first].X) / mapDistance;
                var baseline = new SlopeVector(fraction * distance, direction is null ? 0 : local.Positions[j].Y, (1 - fraction) * height);
                int index = reference[j].CellIndex;
                nodes[i] = new(cell, native, source.Network[index], east?.Network[index], reference[j].IncidenceDegrees, baseline);
            }

            double initial = double.Hypot(distance, nodes[^1].Baseline.TransverseMeters - nodes[0].Baseline.TransverseMeters);
            double angle = Angle(height, initial);
            var epochs = new SlopeEpoch[source.Dates.Length];
            for (int epoch = 0; epoch < epochs.Length; epoch++)
            {
                token.ThrowIfCancellationRequested();
                var samples = new SlopeSample?[along];
                for (int i = 0; i < along; i++)
                    samples[i] = motion.Sample(reference[first + i], epoch, local.EastAxes[first + i], nodes[i].Baseline);
                var metrics = samples[0] is { } a && samples[^1] is { } b ? Measure(a, b, height, angle) : null;
                epochs[epoch] = new(source.Dates[epoch], samples, metrics);
            }
            strips[s] = new(s, mapDistance, local.Widths?[s], initial, height, angle, nodes, epochs);
        }
        token.ThrowIfCancellationRequested();
        return new(grid, window, source.Reference, source.Component, source.SourceUnit,
            source.PositiveDirection, east?.SourceUnit, motion.ReferenceDate, direction, options.DistanceMeters.HasValue, local.Frame, strips);
    }

    private static double Angle(double height, double horizontal) => Math.Atan2(height, horizontal) * (180 / Math.PI);

    private static SlopeMetrics Measure(SlopeSample a, SlopeSample b, double initialHeight, double initialAngle)
    {
        double horizontal = double.Hypot(b.Position.AlongMeters - a.Position.AlongMeters,
            b.Position.TransverseMeters - a.Position.TransverseMeters);
        double change = a.Displacement.UpMeters - b.Displacement.UpMeters;
        double height = initialHeight + change;
        double angle = Angle(height, horizontal);
        double length = double.Hypot(horizontal, height);
        double? ratio = Math.Abs(height) > 1e-12 ? horizontal / height : null;
        double? grade = horizontal > 1e-12 ? height / horizontal * 100 : null;
        if (!double.IsFinite(length) || ratio.HasValue && !double.IsFinite(ratio.Value) ||
            grade.HasValue && !double.IsFinite(grade.Value))
            throw new InvalidDataException("The calculated profile exceeds the finite metric range.");
        return new(horizontal, height, change, angle, angle - initialAngle, length, ratio, grade);
    }
}
