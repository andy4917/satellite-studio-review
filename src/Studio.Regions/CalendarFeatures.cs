using Studio.Raster;

namespace Studio.Regions;

internal sealed record FeatureSet(
    double[][] Network, double[][] Cuts, RegionInterval[] Intervals, string SseUnit, RegionBudget Budget, int[]? FeatureIndex = null);

internal static class CalendarFeatures
{
    internal static FeatureSet Create(DateOnly[] dates, int[] sectors, SkaterOptions options, RegionBudget budget,
        RegionScan scan, CancellationToken token)
    {
        CheckPeriod(dates, options.Start, options.End, options.MaxGapDays, options.MinimumSamples);
        if (!Enum.IsDefined(options.Network) || !Enum.IsDefined(options.Cut) ||
            !Enum.IsDefined(options.Objective) || !Enum.IsDefined(options.Period))
            throw new ArgumentException("Unknown SKATER time aggregation or cut objective.", nameof(options));
        if (options.Network == RegionQuantity.Stored && options.Period != RegionPeriod.Observed)
            throw new ArgumentException("Stored year-end features require actual observations.", nameof(options));
        var intervals = Intervals(dates, options);
        int first = options.Objective == CutObjective.Last ? intervals.Length - 1 : 0;
        var cells = FeatureDomain.Create(sectors, ref budget, token);
        var network = cells.Allocate(intervals.Length, "SKATER network features", ref budget);
        var cuts = options.Cut == options.Network ? network[first..] :
            cells.Allocate(intervals.Length - first, "SKATER cut features", ref budget);
        cells.Read(scan, network, (strip, i, output) =>
        {
            var interval = intervals[i];
            Evaluate(strip, interval, options.Network, options.Start,
                options.MaxGapDays, options.MinimumSamples, token, output);
        }, token, options.Cut == options.Network ? null : cuts, (strip, i, output) =>
        {
            int j = i + first;
            var interval = intervals[j];
            if (options.Network == RegionQuantity.Stored && j > 0)
                interval = interval with { Start = intervals[j - 1].End };
            Evaluate(strip, interval, options.Cut, options.Start,
                options.MaxGapDays, options.MinimumSamples, token, output);
        });
        return new FeatureSet(network, cuts, intervals, IsRate(options.Cut) ? "(m/year)²" : "m²", budget, cells.Index);
    }

    internal static RegionInterval[] Intervals(DateOnly[] dates, SkaterOptions options)
    {
        var intervals = Windows(dates, options).ToArray();
        return intervals.Length != 0 ? intervals :
            throw new InvalidDataException("No complete interval fits the selected dates. Adjust the period or include partial intervals.");
    }

    // Historical plate calculations use stored observation values for the MST
    // and just the final January-to-January increment for all SSE comparisons.
    internal static FeatureSet Annual(RasterSeries series, int startYear, int endYear, int[]? featureIndices,
        RegionBudget budget, CancellationToken token)
    {
        if (startYear < 1 || endYear < startYear || endYear > 9998)
            throw new ArgumentOutOfRangeException(nameof(endYear), "Use ordered calendar years from 1 through 9998.");
        var final = new RegionInterval(new DateOnly(endYear, 1, 1), new DateOnly(endYear + 1, 1, 1));
        CheckPeriod(series, final.Start, final.End, 0, 2);
        int count = featureIndices?.Length ?? (endYear - startYear + 1);
        if (count == 0 || count > series.Dates.Length)
            throw new ArgumentException("Select one or more distinct observed feature dates.", nameof(featureIndices));
        budget = budget.Take(count + 1L, 128L + sizeof(double) * (long)series.Network.Length, "year-end features");
        int[] selected = featureIndices ?? Enumerable.Range(startYear, count).Select(year =>
        {
            int i = Array.BinarySearch(series.Dates, new DateOnly(year, 12, 31));
            if (i < 0) i = ~i - 1;
            if (i < 0 || series.Dates[i].Year != year)
                throw new InvalidDataException($"No observation in {year}. Select observed dates or change the year range.");
            return i;
        }).ToArray();
        if (selected.Any(i => i < 0 || i >= series.Dates.Length) || selected.Distinct().Count() != count)
            throw new ArgumentException("Feature indices must be distinct and inside the source series.", nameof(featureIndices));
        var intervals = selected.Select(i => new RegionInterval(series.Dates[i], series.Dates[i])).ToArray();
        var network = intervals.Select(i => Evaluate(series, i, RegionQuantity.Stored, i.Start, 0, 2, token)).ToArray();
        var cut = Evaluate(series, final, RegionQuantity.Change, final.Start, 0, 2, token);
        return new FeatureSet(network, [cut], intervals, "m²", budget);
    }

    internal static bool IsRate(RegionQuantity quantity) => quantity is RegionQuantity.Rate or RegionQuantity.Ols;

    internal static void CheckPeriod(RasterSeries series, DateOnly start, DateOnly end, int gap, int minimum) =>
        CheckPeriod(series.Dates, start, end, gap, minimum);

    internal static void CheckPeriod(DateOnly[] dates, DateOnly start, DateOnly end, int gap, int minimum)
    {
        if (dates.Length < 2)
            throw new InvalidDataException("At least two observation dates are required.");
        if (start >= end)
            throw new ArgumentException("Choose a start date before the end date.");
        if (start < dates[0] || end > dates[^1])
            throw new InvalidDataException("The selected period extends beyond the observations. Extrapolation is disabled.");
        if (gap < 0 || minimum < 2)
            throw new ArgumentException("Use a nonnegative interpolation gap and at least two regression samples.");
    }

    private static IEnumerable<RegionInterval> Windows(DateOnly[] dates, SkaterOptions p)
    {
        if (p.Period == RegionPeriod.Total)
        {
            yield return new RegionInterval(p.Start, p.End);
            yield break;
        }
        if (p.Period == RegionPeriod.Observed)
        {
            DateOnly? previous = null;
            foreach (var date in dates)
            {
                if (date < p.Start || date > p.End) continue;
                if (p.Network == RegionQuantity.Stored && date == p.End && date.DayOfYear == 1) break;
                if (previous is { } last)
                {
                    if (p.Network != RegionQuantity.Stored) yield return new RegionInterval(last, date);
                    else if (last.Year != date.Year) yield return new RegionInterval(p.Start, last);
                }
                previous = date;
            }
            if (p.Network == RegionQuantity.Stored && previous.HasValue)
                yield return new RegionInterval(p.Start, previous.Value);
            yield break;
        }
        var first = p.Start;
        int months = p.Period switch
        {
            RegionPeriod.Annual => 12,
            RegionPeriod.Quarterly => 3,
            RegionPeriod.Monthly => 1,
            _ => 0
        };
        var cursor = months == 0
            ? first.AddDays(-((int)first.DayOfWeek + 6) % 7)
            : new DateOnly(first.Year, first.Month - (first.Month - 1) % months, 1);
        bool partial = p.IncludePartial && p.Period is (RegionPeriod.Annual or RegionPeriod.Monthly)
            && p.Network is (RegionQuantity.Change or RegionQuantity.Cumulative);
        while (cursor < p.End)
        {
            bool beyond = months == 0 ? DateOnly.MaxValue.DayNumber - cursor.DayNumber < 7
                : cursor.Year == 9999 && cursor.Month + months > 12;
            var next = beyond ? DateOnly.MaxValue : months == 0 ? cursor.AddDays(7) : cursor.AddMonths(months);
            if (partial || (!beyond && cursor >= first && next <= p.End))
                yield return new RegionInterval(cursor < first ? first : cursor, next > p.End ? p.End : next);
            cursor = next;
        }
    }

    internal static double[] Evaluate(RasterSeries series, RegionInterval interval, RegionQuantity quantity,
        DateOnly reference, int maxGap, int minimum, CancellationToken token)
    {
        var values = new double[series.Network.Length];
        Evaluate(series, interval, quantity, reference, maxGap, minimum, token, values);
        return values;
    }

    internal static void Evaluate(RasterSeries series, RegionInterval interval, RegionQuantity quantity,
        DateOnly reference, int maxGap, int minimum, CancellationToken token, Span<double> values) =>
        Evaluate(series.Dates, series.ValuesMeters, interval, quantity, reference, maxGap, minimum, token,
            values, series);

    internal static void Evaluate(DateOnly[] dates, double[] source, RegionInterval interval,
        RegionQuantity quantity, DateOnly reference, int maxGap, int minimum, CancellationToken token,
        Span<double> values, RasterSeries? series = null)
    {
        if (quantity == RegionQuantity.Ols)
        {
            Regression(dates, source, interval, minimum, token, values, series);
            return;
        }
        DateOnly start = quantity == RegionQuantity.Cumulative ? reference : interval.Start;
        var end = Bracket.Find(dates, interval.End, maxGap);
        if (quantity == RegionQuantity.Stored && !end.Exact)
            throw new InvalidDataException("Stored displacement requires an exact acquisition date.");
        var begin = quantity == RegionQuantity.Stored ? end : Bracket.Find(dates, start, maxGap);
        int days = interval.End.DayNumber - start.DayNumber;
        if (quantity == RegionQuantity.Rate && days <= 0)
            throw new InvalidDataException("An average velocity requires a nonzero time interval.");
        for (int cell = 0; cell < values.Length; cell++)
        {
            if ((cell & 1023) == 0) token.ThrowIfCancellationRequested();
            if (series != null && !RegionInput.Usable(series, cell))
            {
                values[cell] = double.NaN;
                continue;
            }
            double a = quantity == RegionQuantity.Stored ? 0 : begin.Value(source, values.Length, cell);
            double b = end.Value(source, values.Length, cell);
            double value = b - a;
            if (quantity == RegionQuantity.Rate) value *= 365.25 / days;
            if (double.IsInfinity(value))
                throw new InvalidDataException("Displacement calculation overflowed. Check the input values and units.");
            values[cell] = value;
        }
    }

    private readonly record struct Bracket(int Left, int Right, double Weight)
    {
        internal bool Exact => Left >= 0 && Left == Right;

        internal static Bracket Find(DateOnly[] days, DateOnly target, int maxGap)
        {
            int right = Array.BinarySearch(days, target);
            if (right >= 0) return new Bracket(right, right, 0);
            right = ~right;
            if (right == 0 || right == days.Length)
                throw new InvalidDataException("Observation dates do not bracket the chosen boundary. Extrapolation is disabled.");
            int length = days[right].DayNumber - days[right - 1].DayNumber;
            if (maxGap > 0 && length > maxGap) return new Bracket(-1, -1, 0);
            return new Bracket(right - 1, right, (target.DayNumber - days[right - 1].DayNumber) / (double)length);
        }

        internal double Value(double[] source, int width, int cell)
        {
            if (Left < 0) return double.NaN;
            double a = source[Left * width + cell];
            double b = source[Right * width + cell];
            if (!double.IsFinite(a) || !double.IsFinite(b)) return double.NaN;
            return Exact ? a : (1 - Weight) * a + Weight * b;
        }
    }

    private static void Regression(DateOnly[] dates, double[] source, RegionInterval interval,
        int minimum, CancellationToken token, Span<double> values, RasterSeries? series)
    {
        int start = Array.BinarySearch(dates, interval.Start);
        if (start < 0) start = ~start;
        for (int cell = 0; cell < values.Length; cell++)
        {
            if ((cell & 1023) == 0) token.ThrowIfCancellationRequested();
            values[cell] = double.NaN;
            if (series != null && !RegionInput.Usable(series, cell)) continue;
            int count = 0;
            double xMean = 0, yMean = 0, xx = 0, xy = 0;
            for (int i = start; i < dates.Length && dates[i] <= interval.End; i++)
            {
                double y = source[i * values.Length + cell];
                if (!double.IsFinite(y)) continue;
                double x = dates[i].DayNumber - interval.Start.DayNumber;
                double dx = x - xMean;
                count++;
                xMean += dx / count;
                yMean += (y - yMean) / count;
                xx += dx * (x - xMean);
                xy += dx * (y - yMean);
            }
            if (count < minimum || xx <= 0) continue;
            values[cell] = xy / xx * 365.25;
            if (!double.IsFinite(values[cell]))
                throw new InvalidDataException("Regression overflowed. Check input displacements and units.");
        }
    }
}
