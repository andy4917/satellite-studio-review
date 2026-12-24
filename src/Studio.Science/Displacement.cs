using Studio.Raster;

namespace Studio.Science;

public enum Measure { Epoch, Change, Velocity }

/// <summary>Dates are acquisition dates. Defaults span the checked input, inclusive.</summary>
public sealed record Period(
    Measure Measure, DateOnly? Start = null, DateOnly? End = null,
    int MinimumSamples = 3, DateOnly[]? Exclude = null);

public sealed record Coverage(int Connected, int Unknown, int Missing, int Disconnected, int NotApplicable);

public sealed record MapSummary(
    RasterGrid Grid, string Component, string PositiveDirection, Measure Measure, string Unit,
    DateOnly Start, DateOnly End, DateOnly[] Dates, int Valid, int Invalid,
    double Minimum, double Maximum, double Mean, Coverage Network);

/// <summary>Row-major. Missing pixels are NaN inside the engine and null on the wire.</summary>
public sealed record MapLayer(MapSummary Summary, double[] Values, int[] Samples, double[]? FitRmseMm);

public sealed record PixelSeries(
    int Row, int Column, double X, double Y, int Epsg, string Component, string PositiveDirection,
    NetworkStatus Network, DateOnly[] Dates, double?[] Millimetres);

public static class Displacement
{
    public static PixelSeries Sample(RasterSeries series, int row, int column)
    {
        Validate(series);
        int index = Cell(series.Grid, row, column);
        double?[] values = new double?[series.Dates.Length];
        for (int d = 0; d < values.Length; d++)
        {
            double mm = At(series, d, index) * 1000;
            values[d] = double.IsFinite(mm) ? mm : null;
        }

        var grid = series.Grid;
        return new PixelSeries(row, column, grid.XFirst + (column + .5) * grid.XStep,
            grid.YFirst + (row + .5) * grid.YStep, grid.Epsg, series.Component, series.PositiveDirection,
            series.Network[index], series.Dates, values);
    }

    public static MapLayer Calculate(RasterSeries series, Period period, CancellationToken token = default)
    {
        var layer = Observe(series, period, token);
        return new(layer.Summary ?? throw new InvalidDataException(
            "No cell has enough usable observations for the requested period."),
            layer.Values, layer.Samples, layer.FitRmseMm);
    }

    /// <summary>An empty preview has no extrema. Export still requires at least one observation.</summary>
    public static (MapSummary? Summary, double[] Values, int[] Samples, double[]? FitRmseMm) Observe(
        RasterSeries series, Period period, CancellationToken token = default)
    {
        Validate(series);
        var builder = new MapBuilder(series.Grid, series.Window, series.Dates, period);
        builder.Append(series, token);
        return builder.Finish();
    }

    public static DateOnly[] IncludedDates(DateOnly[] dates, Period period) =>
        Array.ConvertAll(SelectDates(dates, period), i => dates[i]);

    internal static int[] SelectDates(DateOnly[] dates, Period period)
    {
        if (!Enum.IsDefined(period.Measure)) throw new ArgumentException("Unknown measure.");
        var excluded = (period.Exclude ?? []).ToHashSet();
        if (period.Measure != Measure.Velocity && excluded.Count != 0)
            throw new ArgumentException("Date exclusions apply only to velocity.");
        if (period.Measure == Measure.Epoch)
        {
            if (period.Start.HasValue && period.End.HasValue && period.Start != period.End)
                throw new ArgumentException("An epoch needs one acquisition date.");
            return [RequireDate(dates, period.End ?? period.Start ?? dates[^1])];
        }

        int first = RequireDate(dates, period.Start ?? dates[0]);
        int last = RequireDate(dates, period.End ?? dates[^1]);
        if (last <= first) throw new ArgumentException("Start must precede end.");
        if (period.Measure == Measure.Change) return [first, last];
        if (excluded.Count != (period.Exclude?.Length ?? 0) ||
            excluded.Any(d => d < dates[first] || d > dates[last] || Array.BinarySearch(dates, d) < 0))
            throw new ArgumentException("Each exclusion must be a distinct acquisition within the requested period.");
        var indices = Enumerable.Range(first, last - first + 1).Where(i => !excluded.Contains(dates[i])).ToArray();
        if (period.MinimumSamples < 2 || period.MinimumSamples > indices.Length)
            throw new ArgumentException("Minimum samples must be at least two and fit the included acquisitions.");
        return indices;
    }

    internal static int RequireDate(DateOnly[] dates, DateOnly date)
    {
        int index = Array.BinarySearch(dates, date);
        if (index < 0) throw new ArgumentException($"Not an acquisition date: {date:yyyy-MM-dd}.");
        return index;
    }

    internal static int Cell(RasterGrid grid, int row, int column)
    {
        if ((uint)row >= grid.Height || (uint)column >= grid.Width)
            throw new ArgumentOutOfRangeException(nameof(row), "Cell outside the checked raster window.");
        return row * grid.Width + column;
    }

    internal static void Validate(RasterSeries series)
    {
        var grid = series.Grid;
        if (grid.Height < 1 || grid.Width < 1 || series.Dates.Length == 0 ||
            (long)grid.Height * grid.Width != series.Network.Length ||
            (series.Exclusions is { } exclusions && exclusions.Length != series.Network.Length) ||
            (long)series.Network.Length * series.Dates.Length != series.ValuesMeters.Length)
            throw new InvalidDataException("Inconsistent raster dimensions.");
        for (int i = 1; i < series.Dates.Length; i++)
            if (series.Dates[i] <= series.Dates[i - 1])
                throw new InvalidDataException("Acquisition dates must be unique and increasing.");
    }

    internal static double At(RasterSeries series, int epoch, int pixel) =>
        series.Network[pixel] is NetworkStatus.Disconnected or NetworkStatus.Missing
            ? double.NaN
            : series.ValuesMeters[epoch * series.Network.Length + pixel];
}

/// <summary>Centred ordinary least squares using actual elapsed days, without a design matrix per pixel.</summary>
internal struct Trend
{
    private int _first;
    private double _meanDay;
    private double _meanValue;
    private double _xx;
    private double _xy;
    public int Count { get; private set; }
    public readonly double PerYear => _xx > 0 ? 365.25 * _xy / _xx : double.NaN;
    public readonly double Predict(DateOnly date) =>
        _meanValue + (date.DayNumber - _first - _meanDay) * (_xy / _xx);

    public void Add(DateOnly date, double value)
    {
        if (Count == 0) _first = date.DayNumber;
        double day = date.DayNumber - _first;
        double delta = day - _meanDay;
        Count++;
        _meanDay += delta / Count;
        _meanValue += (value - _meanValue) / Count;
        _xx += delta * (day - _meanDay);
        _xy += delta * (value - _meanValue);
    }
}

internal struct SummaryBuilder
{
    public int Count { get; private set; }
    public double Min { get; private set; }
    public double Max { get; private set; }
    public double Mean { get; private set; }

    public void Add(double value)
    {
        Min = Count == 0 ? value : Math.Min(Min, value);
        Max = Count == 0 ? value : Math.Max(Max, value);
        Count++;
        Mean += (value - Mean) / Count;
    }
}
