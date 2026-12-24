using Studio.Raster;

namespace Studio.Regions;

public sealed record RegionCalendar(DateOnly Start, DateOnly End,
    RegionPeriod Period = RegionPeriod.Annual, RegionQuantity Quantity = RegionQuantity.Change,
    bool IncludePartial = true, int MaxGapDays = 0, int MinimumSamples = 3)
{
    public RegionInterval[] Intervals(DateOnly[] dates)
    {
        if (!Enum.IsDefined(Period) || !Enum.IsDefined(Quantity))
            throw new ArgumentException("Unknown temporal aggregation.");
        CalendarFeatures.CheckPeriod(dates, Start, End, MaxGapDays, MinimumSamples);
        return CalendarFeatures.Intervals(dates, new(Start, End, Period: Period, Network: Quantity,
            IncludePartial: IncludePartial));
    }

    internal void Evaluate(RasterSeries strip, RegionInterval interval, Span<double> values, CancellationToken token) =>
        CalendarFeatures.Evaluate(strip, interval, Quantity, Start, MaxGapDays, MinimumSamples, token, values);

    public string UnitName() => CalendarFeatures.IsRate(Quantity) ? "m/year" : "m";

    public double[] Surface(int count, RegionInterval interval, RegionScan scan, CancellationToken token)
    {
        int next = 0;
        var output = GC.AllocateUninitializedArray<double>(count);
        scan((strip, offset) =>
        {
            int cells = strip.Network.Length;
            if (next != offset || cells < 1 || cells > count - offset)
                throw new InvalidDataException("Invalid observation strip.");
            Evaluate(strip, interval, output.AsSpan(offset, cells), token);
            next += cells;
        });
        if (next != count) throw new InvalidDataException("Incomplete observation strip.");
        return output;
    }

    /// <summary>Input time samples are in millimetres, positive down. No extrapolation.</summary>
    public double? Station(DateOnly[] dates, double[] readings, RegionInterval interval, CancellationToken token)
    {
        if (dates.Length < 2 || dates.Length != readings.Length) return null;
        for (int i = 1; i < dates.Length; i++)
            if (dates[i] <= dates[i - 1]) throw new ArgumentException("Use distinct chronological station dates.");
        DateOnly first = Quantity == RegionQuantity.Cumulative ? Start :
            Quantity == RegionQuantity.Stored ? interval.End : interval.Start;
        if (Quantity != RegionQuantity.Ols && (first < dates[0] || interval.End > dates[^1])) return null;
        if (Quantity == RegionQuantity.Stored && Array.BinarySearch(dates, interval.End) < 0) return null;
        Span<double> result = stackalloc double[1];
        CalendarFeatures.Evaluate(dates, readings, interval, Quantity, Start, MaxGapDays, MinimumSamples, token, result);
        return double.IsFinite(result[0]) ? result[0] : null;
    }
}
