using System.Globalization;
using Studio.Science;

namespace Studio.Backend;

public sealed partial class Studies
{
    private static string[] WriteComparisonTables(JobContext context, FieldReport report)
    {
        string series = Path.Combine(context.Directory, "alignment.csv");
        string metrics = Path.Combine(context.Directory, "station-metrics.csv");
        string excluded = Path.Combine(context.Directory, "excluded.csv");
        using var table = CsvFile(series);
        using var summary = CsvFile(metrics);
        using var omitted = CsvFile(excluded);
        table.WriteLine("station,date,measured_down_mm,satellite_down_mm,measured_minus_satellite_mm,absolute_error_mm,field_from,field_to,satellite_from,satellite_to");
        summary.WriteLine("station,aligned_pairs,observed_pairs,measured_minus_satellite_bias_mm,satellite_minus_measured_bias_mm,mae_mm,rmse_mm,pearson_r,measured_mm_per_year,satellite_mm_per_year");
        omitted.WriteLine("station,date,reason");
        foreach (var station in report.Stations)
        {
            context.Token.ThrowIfCancellationRequested();
            string id = CsvText(station.Id);
            int observed = 0;
            foreach (var sample in station.Pairs)
            {
                context.Token.ThrowIfCancellationRequested();
                if (sample.GroundInterval is null && sample.SatelliteInterval is null) observed++;
                table.WriteLine(string.Create(CultureInfo.InvariantCulture,
                    $"{id},{sample.Date:yyyy-MM-dd},{sample.MeasuredDownMm:R},{sample.SatelliteDownMm:R},{-sample.ResidualMm:R},{Math.Abs(sample.ResidualMm):R},{sample.GroundInterval?.Start:yyyy-MM-dd},{sample.GroundInterval?.End:yyyy-MM-dd},{sample.SatelliteInterval?.Start:yyyy-MM-dd},{sample.SatelliteInterval?.End:yyyy-MM-dd}"));
            }
            summary.WriteLine(string.Create(CultureInfo.InvariantCulture,
                $"{id},{station.Pairs.Length},{observed},{station.MeasuredMinusSatelliteBiasMm:R},{station.BiasMm:R},{station.MeanAbsoluteErrorMm:R},{station.RmseMm:R},{station.Pearson:R},{station.MeasuredMmPerYear:R},{station.SatelliteMmPerYear:R}"));
            foreach (var skipped in station.Skipped ?? [])
                omitted.WriteLine(FormattableString.Invariant($"{id},{skipped.Date:yyyy-MM-dd},{skipped.Reason}"));
        }
        foreach (var station in report.Excluded)
            omitted.WriteLine($"{CsvText(station.Station)},,{station.Reason}");
        return [series, metrics, excluded];
    }
}
