using Studio.Raster;

namespace Studio.Science;

public sealed record LookAngle(double IncidenceDegrees, double AzimuthDegrees);
public sealed record DecompositionOptions(
    LookAngle Ascending, LookAngle Descending, int ReferenceRow, int ReferenceColumn,
    DateOnly ReferenceDate, bool AssumeZeroNorth, double MaximumCondition = 100, int Margin = 1);
public sealed record DecompositionTrack(RasterGrid Grid, RasterWindow Window, string Component,
    DateOnly[] Dates, SourceFingerprint[] Sources, Action<long, Action<RasterSeries>> Scan);
public sealed record ComponentsResult(
    RasterSeries East, RasterSeries Up, double ConditionNumber, int ValidObservations);

/// <summary>
/// East/up solution on an already aligned grid. Dates must be observed by both tracks.
/// Geometry is supplied explicitly, with positive LOS toward the satellite.
/// </summary>
public static class Decomposition
{
    public static ComponentsResult Solve(RasterSeries ascending, RasterSeries descending,
        DecompositionOptions options, CancellationToken token = default)
    {
        Displacement.Validate(ascending);
        Displacement.Validate(descending);
        static DecompositionTrack Track(RasterSeries series) => new(series.Grid, series.Window,
            series.Component, series.Dates, series.Sources, (_, read) => read(series));
        return SolveScans(Track(ascending), Track(descending), options, token);
    }

    private static long PerCell(int commonDates) =>
        2 * (sizeof(double) * (commonDates + 2L) + sizeof(int)) + sizeof(byte);
    private static long Available(int commonDates) => RasterLimits.DefaultBytes - 3L * commonDates * sizeof(int);

    /// <summary>Reserve two component cubes, two map fits, shared support and date indices, plus a scan block.</summary>
    public static int MaximumCells(int commonDates) => commonDates < 2 ? 0 :
        (int)Math.Max(0, (Available(commonDates) - RasterLimits.BlockBytes) / PerCell(commonDates));

    public static ComponentsResult SolveScans(DecompositionTrack ascending, DecompositionTrack descending,
        DecompositionOptions options, CancellationToken token = default, Action? solving = null)
    {
        token.ThrowIfCancellationRequested();
        if (!options.AssumeZeroNorth)
            throw new ArgumentException("Two LOS tracks require an explicit north = 0 assumption.");
        if (ascending.Component != "los" || descending.Component != "los")
            throw new ArgumentException("Only original LOS observations can be decomposed.");
        var grid = ascending.Grid;
        bool Aligned(DecompositionTrack track) =>
            track.Grid == grid && track.Window.Width == grid.Width && track.Window.Height == grid.Height &&
            track.Window.Fits(int.MaxValue, int.MaxValue);
        if (!Aligned(ascending) || !Aligned(descending))
            throw new ArgumentException("The two grids must already be aligned. No implicit resampling.");
        int margin = options.Margin;
        if (margin < 0 || 2L * margin >= Math.Min(grid.Height, grid.Width))
            throw new ArgumentException("The margin leaves no overlapping interior.");
        if (!double.IsFinite(options.MaximumCondition) || options.MaximumCondition < 1)
            throw new ArgumentException("Invalid condition limit.");

        bool Inside(int row, int col) => row >= margin && row < grid.Height - margin &&
            col >= margin && col < grid.Width - margin;
        if (!Inside(options.ReferenceRow, options.ReferenceColumn))
            throw new ArgumentException("The reference must be inside the retained footprint.");

        var dates = ascending.Dates.Intersect(descending.Dates).ToArray();
        if (dates.Length < 2) throw new InvalidDataException("Two or more common acquisitions are required.");
        int origin = Displacement.RequireDate(dates, options.ReferenceDate);
        int maximum = MaximumCells(dates.Length);
        long cells = (long)grid.Height * grid.Width;
        if (cells > maximum) throw new MapCapacityException(cells, maximum);
        long budget = Available(dates.Length) - cells * PerCell(dates.Length);
        int reference = Displacement.Cell(grid, options.ReferenceRow, options.ReferenceColumn);
        var (a, b) = Look(options.Ascending);
        var (c, d) = Look(options.Descending);
        double det = a * d - b * c;
        // For a 2x2 matrix, sigma1 * sigma2 = |det|. Avoid subtracting near-equal singular values.
        double largest = .5 * (double.Hypot(a + d, b - c) + double.Hypot(a - d, b + c));
        double condition = largest * largest / Math.Abs(det);
        if (!double.IsFinite(condition) || condition > options.MaximumCondition || condition >= 1d / (2 * Math.ScaleB(1, -52)))
            throw new InvalidDataException("The LOS geometries are singular or exceed the requested condition limit.");

        int size = checked(grid.Width * grid.Height);
        var east = GC.AllocateUninitializedArray<double>(checked(size * dates.Length));
        var up = GC.AllocateUninitializedArray<double>(east.Length);
        ReadTrack(ascending, dates, east, size, budget, token);
        ReadTrack(descending, dates, up, size, budget, token);
        solving?.Invoke();
        int usable = 0;
        // The two LOS buffers become the output in place. Keep the original reference plane until the last pass.
        int first = origin * size;
        double a0 = east[first + reference], d0 = up[first + reference];
        for (int step = 0; step < dates.Length; step++)
        {
            token.ThrowIfCancellationRequested();
            int t = step == dates.Length - 1 ? origin : step < origin ? step : step + 1;
            int start = t * size;
            double ra = east[start + reference];
            double rd = up[start + reference];
            if (!double.IsFinite(ra) || !double.IsFinite(rd))
                throw new InvalidDataException("The reference cell must be valid on every common acquisition.");
            for (int i = 0; i < size; i++)
            {
                if ((i & 4095) == 0) token.ThrowIfCancellationRequested();
                int at = start + i;
                if (Inside(i / grid.Width, i % grid.Width))
                {
                    double x = east[at] - ra - (east[first + i] - a0);
                    double y = up[at] - rd - (up[first + i] - d0);
                    double e = (d * x - b * y) / det;
                    double u = (a * y - c * x) / det;
                    if (double.IsFinite(e) && double.IsFinite(u))
                    {
                        east[at] = e;
                        up[at] = u;
                        usable++;
                        continue;
                    }
                }
                east[at] = up[at] = double.NaN;
            }
        }
        var sources = ascending.Sources.Concat(descending.Sources).Distinct().ToArray();
        var support = Enumerable.Repeat(NetworkStatus.NotApplicable, size).ToArray();
        // The derived product is a new grid, whose origin is the retained window.
        // The two original source windows remain in the analysis report.
        var window = new RasterWindow(0, 0, grid.Height, grid.Width);
        var basis = new RasterReference(options.ReferenceDate, options.ReferenceRow, options.ReferenceColumn, null);
        RasterSeries Result(string component, double[] values) =>
            new(grid, dates, values, component, "m", support, sources, window, basis);
        return new(Result("east", east), Result("up", up), condition, usable);
    }

    private static void ReadTrack(DecompositionTrack track, DateOnly[] dates, double[] target, int cells,
        long budget, CancellationToken token)
    {
        int offset = 0;
        var grid = track.Grid;
        var indices = Array.ConvertAll(dates, day => Displacement.RequireDate(track.Dates, day));
        track.Scan(budget, strip =>
        {
            token.ThrowIfCancellationRequested();
            Displacement.Validate(strip);
            var w = strip.Window;
            int count = strip.Network.Length, column = offset % grid.Width;
            if (strip.Component != track.Component || !strip.Dates.AsSpan().SequenceEqual(track.Dates) ||
                !strip.Sources.AsSpan().SequenceEqual(track.Sources) ||
                w.Row != (long)track.Window.Row + offset / grid.Width || w.Column != (long)track.Window.Column + column ||
                w.Height != strip.Grid.Height || w.Width != strip.Grid.Width || w.Width > grid.Width - column ||
                w.Height > 1 && w.Width != grid.Width || count > cells - offset ||
                strip.Grid.Epsg != grid.Epsg || strip.Grid.XStep != grid.XStep || strip.Grid.YStep != grid.YStep ||
                !RasterGrid.SameOrigin(grid.XFirst, grid.XStep, track.Window.Column, column, strip.Grid.XFirst) ||
                !RasterGrid.SameOrigin(grid.YFirst, grid.YStep, track.Window.Row, offset / grid.Width, strip.Grid.YFirst))
                throw new InvalidDataException("Observation blocks must match the track and cover it in row-major order.");
            bool filtered = strip.Network.AsSpan().ContainsAny(NetworkStatus.Missing, NetworkStatus.Disconnected);
            for (int t = 0; t < dates.Length; t++)
            {
                token.ThrowIfCancellationRequested();
                int start = t * cells + offset;
                if (!filtered)
                    Array.Copy(strip.ValuesMeters, indices[t] * count, target, start, count);
                else
                    for (int i = 0; i < count; i++)
                        target[start + i] = Displacement.At(strip, indices[t], i);
            }
            offset += count;
        });
        if (offset != cells) throw new InvalidDataException("The scan ended before the last observation.");
    }

    public static (double East, double Up) Look(LookAngle look)
    {
        if (look.IncidenceDegrees is not (>= 0 and <= 90) ||
            look.AzimuthDegrees is not (>= -360 and <= 360))
            throw new ArgumentException("Angles must be finite and use degrees.");
        double inc = look.IncidenceDegrees * Math.PI / 180;
        double az = look.AzimuthDegrees * Math.PI / 180;
        return (-Math.Sin(inc) * Math.Sin(az), Math.Cos(inc));
    }
}
