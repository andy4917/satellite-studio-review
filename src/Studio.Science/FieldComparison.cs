using System.Text.Json.Serialization;
using Studio.Raster;

namespace Studio.Science;

public enum SurveyPositive { Up, Down }
public enum DateAlignment { Observed, Field, Monthly, Yearly, Satellite }
public sealed record GaugeReading(DateOnly Date, double Millimetres);
public sealed record Gauge(string Id, int Row, int Column, GaugeReading[] Readings);
public sealed record ComparisonOptions(
    SurveyPositive SurveyPositive, double? IncidenceDegrees = null, bool AssumeZeroHorizontal = false,
    DateOnly? Start = null, DateOnly? End = null, int MinimumPairs = 3,
    [property: JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingDefault)] DateAlignment Alignment = DateAlignment.Observed,
    [property: JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)] int? MaximumGapDays = null,
    [property: JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)] DateOnly[]? Exclude = null,
    [property: JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)] string[]? Stations = null,
    [property: JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingDefault)] bool DetailedCsv = false);
public sealed record Interpolation(DateOnly Start, DateOnly End);
public sealed record ExcludedDate(DateOnly Date, string Reason);
public sealed record MatchedObservation(
    DateOnly Date, double MeasuredDownMm, double SatelliteDownMm, double ResidualMm,
    Interpolation? GroundInterval = null, Interpolation? SatelliteInterval = null);
public sealed record Comparison(
    string Id, int Row, int Column, NetworkStatus Network, string SourceComponent,
    double? IncidenceDegrees, string Assumption, int UnpairedReadings, MatchedObservation[] Pairs,
    double MeasuredMmPerYear, double SatelliteMmPerYear, double BiasMm, double MeanAbsoluteErrorMm, double RmseMm,
    double? Pearson = null, ExcludedDate[]? Skipped = null)
{
    public double MeasuredMinusSatelliteBiasMm => -BiasMm;
}

public static class FieldComparison
{
    public static Comparison Compare(RasterSeries series, Gauge gauge, ComparisonOptions options, CancellationToken token = default)
        => CompareCore(series, gauge, options, out int count, token) ?? throw new InvalidDataException(
            $"Only {count} usable comparisons. At least {options.MinimumPairs} required.");

    public static Comparison? CompareIfSupported(RasterSeries series, Gauge gauge, ComparisonOptions options,
        CancellationToken token = default) => CompareCore(series, gauge, options, out _, token);

    public static void ValidateOptions(string component, ComparisonOptions options)
    {
        if (options.MinimumPairs < 2 || options.Start > options.End || !Enum.IsDefined(options.SurveyPositive) ||
            !Enum.IsDefined(options.Alignment))
            throw new ArgumentException("Invalid period, alignment, minimum pair count or survey sign.");
        if (options.Alignment == DateAlignment.Observed ? options.MaximumGapDays.HasValue : options.MaximumGapDays is not > 0)
            throw new ArgumentException("For interpolation, set a positive maximum gap in days.");
        if (options.Stations is { } ids && (ids.Length == 0 || ids.Any(string.IsNullOrWhiteSpace) ||
            ids.Distinct(StringComparer.OrdinalIgnoreCase).Count() != ids.Length))
            throw new ArgumentException("Select each station once.");
        if (options.Exclude is { } dates && dates.Distinct().Count() != dates.Length)
            throw new ArgumentException("Exclude each date once.");
        _ = DownFactor(component, options);
    }

    private static Comparison? CompareCore(RasterSeries series, Gauge gauge, ComparisonOptions options,
        out int count, CancellationToken token)
    {
        Displacement.Validate(series);
        ArgumentException.ThrowIfNullOrWhiteSpace(gauge.Id);
        ValidateOptions(series.Component, options);
        if (gauge.Readings.Length == 0) throw new ArgumentException("The station has no readings.");
        int cell = Displacement.Cell(series.Grid, gauge.Row, gauge.Column);
        double downFactor = DownFactor(series.Component, options);
        var excluded = options.Exclude?.ToHashSet() ?? [];
        var readings = gauge.Readings.OrderBy(r => r.Date).ToArray();
        for (int i = 0; i < readings.Length; i++)
            if (!double.IsFinite(readings[i].Millimetres) || (i > 0 && readings[i - 1].Date == readings[i].Date))
                throw new ArgumentException("A station must have one finite reading per date.");
        var pairs = new List<MatchedObservation>();
        var skipped = new List<ExcludedDate>();
        bool Inside(DateOnly date) => !(date < options.Start || date > options.End);
        bool Use(DateOnly date) => Inside(date) && !excluded.Contains(date);
        var ground = readings.Where(r => Use(r.Date)).ToArray();
        var days = Array.ConvertAll(ground, r => r.Date);
        var indices = Enumerable.Range(0, series.Dates.Length).Where(i => Use(series.Dates[i])).ToArray();
        var acquisitions = Array.ConvertAll(indices, i => series.Dates[i]);
        int limit = options.MaximumGapDays ?? 0;
        var fieldTrend = new Trend();
        var satelliteTrend = new Trend();
        int matched = 0;
        double originGround = 0, originSatellite = 0, sum = 0, absolute = 0, squared = 0;
        double sx = 0, sy = 0, xx = 0, yy = 0, xy = 0;
        foreach (var date in Targets(options.Alignment, readings, series.Dates, options.Start, options.End))
        {
            token.ThrowIfCancellationRequested();
            if (!Inside(date)) { skipped.Add(new(date, "outside_period")); continue; }
            if (excluded.Contains(date)) { skipped.Add(new(date, "excluded_date")); continue; }
            if (TimeBracket.Find(days, date, limit) is not { } a)
            {
                skipped.Add(new(date, Missing(days, date, "field", limit)));
                continue;
            }
            if (TimeBracket.Find(acquisitions, date, limit) is not { } b)
            {
                skipped.Add(new(date, Missing(acquisitions, date, "satellite", limit)));
                continue;
            }
            double measured = a.Blend(ground[a.Left].Millimetres, ground[a.Right].Millimetres);
            if (options.SurveyPositive == SurveyPositive.Up) measured = -measured;
            double satellite = b.Blend(Displacement.At(series, indices[b.Left], cell),
                Displacement.At(series, indices[b.Right], cell)) * downFactor;
            if (!double.IsFinite(satellite))
            {
                skipped.Add(new(date, "missing_satellite_value"));
                continue;
            }
            if (!a.Interpolated) matched++;
            if (pairs.Count == 0) (originGround, originSatellite) = (measured, satellite);
            measured -= originGround;
            satellite -= originSatellite;
            double error = satellite - measured;
            pairs.Add(new(date, measured, satellite, error,
                a.Interpolated ? new(days[a.Left], days[a.Right]) : null,
                b.Interpolated ? new(acquisitions[b.Left], acquisitions[b.Right]) : null));
            fieldTrend.Add(date, measured);
            satelliteTrend.Add(date, satellite);
            double dx = measured - sx, dy = satellite - sy;
            sx += dx / pairs.Count;
            sy += dy / pairs.Count;
            xx += dx * (measured - sx);
            yy += dy * (satellite - sy);
            xy += dx * (satellite - sy);
            sum += error;
            absolute += Math.Abs(error);
            squared += error * error;
        }
        count = pairs.Count;
        if (count < options.MinimumPairs) return null;
        if (!double.IsFinite(squared + xx + yy) || !double.IsFinite(fieldTrend.PerYear) || !double.IsFinite(satelliteTrend.PerYear))
            throw new InvalidDataException("The comparison exceeds the supported numeric range.");
        double? pearson = xx <= 0 || yy <= 0 ? null : Math.Clamp(xy / Math.Sqrt(xx) / Math.Sqrt(yy), -1, 1);
        return new Comparison(gauge.Id, gauge.Row, gauge.Column, series.Network[cell],
            series.Component, options.IncidenceDegrees, series.Component == "los" ? "zero-horizontal-motion" : "vertical-input",
            gauge.Readings.Length - matched, pairs.ToArray(), fieldTrend.PerYear, satelliteTrend.PerYear,
            sum / count, absolute / count, Math.Sqrt(squared / count), pearson, [.. skipped]);
    }

    private static string Missing(DateOnly[] days, DateOnly target, string source, int limit) =>
        limit == 0 ? source + "_not_observed" :
        days.Length == 0 || target < days[0] || target > days[^1] ? source + "_outside_span" : source + "_gap_exceeded";

    private static IEnumerable<DateOnly> Targets(DateAlignment mode, GaugeReading[] field, DateOnly[] dates,
        DateOnly? from, DateOnly? to)
    {
        if (mode is DateAlignment.Observed or DateAlignment.Field)
        {
            foreach (var reading in field) yield return reading.Date;
            yield break;
        }
        if (mode == DateAlignment.Satellite)
        {
            foreach (var date in dates) yield return date;
            yield break;
        }
        var first = field[0].Date > dates[0] ? field[0].Date : dates[0];
        var last = field[^1].Date < dates[^1] ? field[^1].Date : dates[^1];
        if (from is { } lower && lower > first) first = lower;
        if (to is { } upper && upper < last) last = upper;
        int step = mode == DateAlignment.Monthly ? 1 : 12;
        int begin = (first.Year - 1) * 12 + (step == 1 ? first.Month - 1 : 0);
        int end = (last.Year - 1) * 12 + last.Month - 1;
        for (int n = begin; n <= end; n += step)
        {
            var target = new DateOnly(1 + n / 12, 1 + n % 12, 1);
            if (target >= first) yield return target;
        }
    }

    private static double DownFactor(string component, ComparisonOptions options)
    {
        if (component == "up")
        {
            if (options.AssumeZeroHorizontal || options.IncidenceDegrees.HasValue)
                throw new ArgumentException("Vertical observations cannot be converted again.");
            return -1000;
        }
        if (component != "los")
            throw new ArgumentException("An east component cannot be compared to vertical settlement.");
        if (!options.AssumeZeroHorizontal || options.IncidenceDegrees is not (> 0 and < 90))
            throw new ArgumentException("LOS requires explicit zero horizontal motion and incidence in degrees (0,90).");
        return -1000 / Math.Cos(options.IncidenceDegrees.Value * Math.PI / 180);
    }
}
