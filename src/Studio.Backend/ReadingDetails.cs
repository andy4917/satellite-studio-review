using Studio.Raster;
using Studio.Science;

namespace Studio.Backend;

public sealed record ReadingQuery(Guid ProjectId, Guid DatasetId, StudyPoint Point, Period Period,
    StudyReference? RelativeTo = null);
public enum DayRole { Selected, OutsidePeriod, Excluded, BetweenEndpoints }
public sealed record ObservationDay(DateOnly Date, DayRole Role, CellSupport Support, double? Millimetres, bool Used);
public sealed record ReadingDetails(Guid ProjectId, Guid DatasetId, StudyPoint Point, StudyPoint SourcePoint,
    double X, double Y, int Epsg, string Component, string PositiveDirection, bool IsExample,
    RasterReference? OriginalReference, StudyReference? RelativeTo, Period Period, NetworkStatus Network,
    CellSupport Support, double? Value, string Unit, double? FitRmseMm,
    int ObservedCount, int SelectedCount, int AvailableCount, int UsedCount,
    int? ElapsedDays, double? DaysPerYear, ObservationDay[] Observations);

public sealed partial class Studies
{
    public ReadingDetails Reading(ReadingQuery query, CancellationToken token)
    {
        var source = store.Find(query.ProjectId, query.DatasetId);
        return Explain(source, query, token);
    }

    internal static DayRole Role(bool inside, bool selected, bool endpoints) =>
        !inside ? DayRole.OutsidePeriod : selected ? DayRole.Selected :
            endpoints ? DayRole.BetweenEndpoints : DayRole.Excluded;

    internal static int UsedSamples(int available, double? result) => result.HasValue ? available : 0;

    internal static ReadingDetails Explain(Dataset source, ReadingQuery query, CancellationToken token)
    {
        var point = query.Point;
        var window = new RasterWindow(point.Row, point.Column, 1, 1);
        var period = query.Period;
        var included = Displacement.IncludedDates(source.Dates, period);
        var selected = included.ToHashSet();
        DateOnly start = period.Start ?? (period.Measure == Measure.Epoch ? included[0] : source.Dates[0]);
        DateOnly end = period.End ?? (period.Measure == Measure.Epoch ? included[0] : source.Dates[^1]);
        ReadingDetails? answer = null;
        VisitWithReference(source, query.RelativeTo, [window], (_, raw, basis) =>
        {
            var series = basis.Apply(raw, token);
            var preview = ObserveTile(source, period, raw, window, series, token).Expand();
            var reading = Displacement.Sample(series, 0, 0);
            var days = new ObservationDay[source.Dates.Length];
            DateOnly? first = null, last = null;
            int observed = 0, available = 0;
            for (int i = 0; i < days.Length; i++)
            {
                if ((i & 1023) == 0) token.ThrowIfCancellationRequested();
                DateOnly date = source.Dates[i];
                var role = Role(date >= start && date <= end, selected.Contains(date), period.Measure == Measure.Change);
                double? mm = reading.Millimetres[i];
                var support = DescribeCell(mm.HasValue, raw.Exclusions?[0] ?? QualityExclusion.None, raw.Network[0],
                    !ReferenceEquals(raw, series) && double.IsFinite(raw.ValuesMeters[i]), false);
                if (mm.HasValue) observed++;
                bool eligible = role == DayRole.Selected && mm.HasValue;
                if (eligible) available++;
                bool usedHere = eligible && preview.Values[0].HasValue;
                if (usedHere)
                {
                    first ??= date;
                    last = date;
                }
                days[i] = new(date, role, support, mm, usedHere);
            }
            if (available != preview.Samples[0]) throw new InvalidDataException("The acquisition counts disagree.");
            var native = SourceWindow(source);
            bool rate = period.Measure == Measure.Velocity;
            answer = new(query.ProjectId, query.DatasetId, point,
                new(native.Row + point.Row, native.Column + point.Column), reading.X, reading.Y, reading.Epsg,
                reading.Component, reading.PositiveDirection, preview.IsExample, source.Reference, query.RelativeTo,
                period, reading.Network, preview.Support[0], preview.Values[0], rate ? "mm/year" : "mm",
                preview.FitRmseMm?[0], observed, selected.Count, available, UsedSamples(available, preview.Values[0]),
                last?.DayNumber - first?.DayNumber,
                rate ? 365.25 : null, days);
        }, token, captureExclusions: true);
        return answer ?? throw new InvalidDataException("The selected point could not be read.");
    }
}
