using Studio.Raster;

namespace Studio.Science;

public enum SurveyPositive { Up, Down }
public sealed record GaugeReading(DateOnly Date, double Millimetres);
public sealed record Gauge(string Id, int Row, int Column, GaugeReading[] Readings);
public sealed record ComparisonOptions(
    SurveyPositive SurveyPositive, double? IncidenceDegrees = null, bool AssumeZeroHorizontal = false,
    DateOnly? Start = null, DateOnly? End = null, int MinimumPairs = 3);
public sealed record MatchedObservation(
    DateOnly Date, double MeasuredDownMm, double SatelliteDownMm, double ResidualMm);
public sealed record Comparison(
    string Id, int Row, int Column, NetworkStatus Network, string SourceComponent,
    double? IncidenceDegrees, string Assumption, int UnpairedReadings, MatchedObservation[] Pairs,
    double MeasuredMmPerYear, double SatelliteMmPerYear, double BiasMm, double MeanAbsoluteErrorMm, double RmseMm);

/// <summary>Compare only real observations on shared days, relative to their first common measurement.</summary>
public static class FieldComparison
{
    public static Comparison Compare(RasterSeries series, Gauge gauge, ComparisonOptions options)
        => CompareCore(series, gauge, options, out int count) ?? throw new InvalidDataException(
            $"Only {count} usable common dates. At least {options.MinimumPairs} required.");

    public static Comparison? CompareIfSupported(RasterSeries series, Gauge gauge, ComparisonOptions options)
        => CompareCore(series, gauge, options, out _);

    public static void ValidateOptions(string component, ComparisonOptions options)
    {
        if (options.MinimumPairs < 2 || options.Start > options.End || !Enum.IsDefined(options.SurveyPositive))
            throw new ArgumentException("Invalid period, minimum pair count or survey sign.");
        _ = DownFactor(component, options);
    }

    private static Comparison? CompareCore(RasterSeries series, Gauge gauge, ComparisonOptions options, out int count)
    {
        Displacement.Validate(series);
        ArgumentException.ThrowIfNullOrWhiteSpace(gauge.Id);
        ValidateOptions(series.Component, options);
        if (gauge.Readings.Length == 0) throw new ArgumentException("The station has no readings.");
        int cell = Displacement.Cell(series.Grid, gauge.Row, gauge.Column);
        double downFactor = DownFactor(series.Component, options);
        var seen = new HashSet<DateOnly>();
        var pairs = new List<MatchedObservation>();
        var fieldTrend = new Trend();
        var satelliteTrend = new Trend();
        double originGround = 0, originSatellite = 0, sum = 0, absolute = 0, squared = 0;

        foreach (var reading in gauge.Readings.OrderBy(r => r.Date))
        {
            if (!double.IsFinite(reading.Millimetres) || !seen.Add(reading.Date))
                throw new ArgumentException("A station must have one finite reading per date.");
            if (reading.Date < options.Start || reading.Date > options.End) continue;
            int epoch = Array.BinarySearch(series.Dates, reading.Date);
            if (epoch < 0) continue;
            double measured = options.SurveyPositive == SurveyPositive.Down ? reading.Millimetres : -reading.Millimetres;
            double satellite = Displacement.At(series, epoch, cell) * downFactor;
            if (!double.IsFinite(satellite)) continue;
            if (pairs.Count == 0) (originGround, originSatellite) = (measured, satellite);
            measured -= originGround;
            satellite -= originSatellite;
            double error = satellite - measured;
            pairs.Add(new(reading.Date, measured, satellite, error));
            fieldTrend.Add(reading.Date, measured);
            satelliteTrend.Add(reading.Date, satellite);
            sum += error;
            absolute += Math.Abs(error);
            squared += error * error;
        }

        count = pairs.Count;
        if (count < options.MinimumPairs) return null;
        return new Comparison(gauge.Id, gauge.Row, gauge.Column, series.Network[cell],
            series.Component, options.IncidenceDegrees, series.Component == "los" ? "zero-horizontal-motion" : "vertical-input",
            gauge.Readings.Length - pairs.Count, pairs.ToArray(), fieldTrend.PerYear, satelliteTrend.PerYear,
            sum / pairs.Count, absolute / pairs.Count, Math.Sqrt(squared / pairs.Count));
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
