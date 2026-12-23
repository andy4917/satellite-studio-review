using Studio.Raster;

namespace Studio.Science;

public sealed record LookAngle(double IncidenceDegrees, double AzimuthDegrees);
public sealed record DecompositionOptions(
    LookAngle Ascending, LookAngle Descending, int ReferenceRow, int ReferenceColumn,
    DateOnly ReferenceDate, bool AssumeZeroNorth, double MaximumCondition = 100, int Margin = 1);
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
        if (!options.AssumeZeroNorth)
            throw new ArgumentException("Two LOS tracks require an explicit north = 0 assumption.");
        if (ascending.Component != "los" || descending.Component != "los")
            throw new ArgumentException("Only original LOS observations can be decomposed.");
        var grid = ascending.Grid;
        if (grid != descending.Grid)
            throw new ArgumentException("The two grids must already be aligned. No implicit resampling.");
        int margin = options.Margin;
        if (margin < 0 || 2L * margin >= Math.Min(grid.Height, grid.Width))
            throw new ArgumentException("The margin leaves no overlapping interior.");
        if (!double.IsFinite(options.MaximumCondition) || options.MaximumCondition < 1)
            throw new ArgumentException("Invalid condition limit.");

        bool Inside(int row, int col) => row >= margin && row < grid.Height - margin &&
            col >= margin && col < grid.Width - margin;
        int reference = Displacement.Cell(grid, options.ReferenceRow, options.ReferenceColumn);
        if (!Inside(options.ReferenceRow, options.ReferenceColumn))
            throw new ArgumentException("The reference must be inside the retained footprint.");

        var dates = ascending.Dates.Intersect(descending.Dates).ToArray();
        if (dates.Length < 2) throw new InvalidDataException("Two or more common acquisitions are required.");
        int origin = Displacement.RequireDate(dates, options.ReferenceDate);
        var ia = Array.ConvertAll(dates, d => Displacement.RequireDate(ascending.Dates, d));
        var id = Array.ConvertAll(dates, d => Displacement.RequireDate(descending.Dates, d));
        var (a, b) = Look(options.Ascending);
        var (c, d) = Look(options.Descending);
        double det = a * d - b * c;
        // For a 2x2 matrix, sigma1 * sigma2 = |det|. Avoid subtracting near-equal singular values.
        double largest = .5 * (double.Hypot(a + d, b - c) + double.Hypot(a - d, b + c));
        double condition = largest * largest / Math.Abs(det);
        if (!double.IsFinite(condition) || condition > options.MaximumCondition || condition >= 1d / (2 * Math.ScaleB(1, -52)))
            throw new InvalidDataException("The LOS geometries are singular or exceed the requested condition limit.");

        int size = ascending.Network.Length;
        var east = new double[checked(size * dates.Length)];
        var up = new double[east.Length];
        Array.Fill(east, double.NaN);
        Array.Fill(up, double.NaN);
        int usable = 0;
        for (int t = 0; t < dates.Length; t++)
        {
            token.ThrowIfCancellationRequested();
            double ra = Displacement.At(ascending, ia[t], reference);
            double rd = Displacement.At(descending, id[t], reference);
            if (!double.IsFinite(ra) || !double.IsFinite(rd))
                throw new InvalidDataException("The reference cell must be valid on every common acquisition.");
            double a0 = Displacement.At(ascending, ia[origin], reference);
            double d0 = Displacement.At(descending, id[origin], reference);
            for (int i = 0; i < size; i++)
            {
                if ((i & 4095) == 0) token.ThrowIfCancellationRequested();
                if (!Inside(i / grid.Width, i % grid.Width)) continue;
                double x = Displacement.At(ascending, ia[t], i) - ra - (Displacement.At(ascending, ia[origin], i) - a0);
                double y = Displacement.At(descending, id[t], i) - rd - (Displacement.At(descending, id[origin], i) - d0);
                double e = (d * x - b * y) / det;
                double u = (a * y - c * x) / det;
                if (!double.IsFinite(e) || !double.IsFinite(u)) continue;
                east[t * size + i] = e;
                up[t * size + i] = u;
                usable++;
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

    private static (double East, double Up) Look(LookAngle look)
    {
        if (look.IncidenceDegrees is not (>= 0 and <= 90) ||
            look.AzimuthDegrees is not (>= -360 and <= 360))
            throw new ArgumentException("Angles must be finite and use degrees.");
        double inc = look.IncidenceDegrees * Math.PI / 180;
        double az = look.AzimuthDegrees * Math.PI / 180;
        return (-Math.Sin(inc) * Math.Sin(az), Math.Cos(inc));
    }
}
