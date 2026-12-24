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

    internal string Unit => CalendarFeatures.IsRate(Quantity) ? "m/year" : "m";
}

public enum RankDirection { Descending, Ascending }
public enum RankAggregate { Median, Mean }
public sealed record RankInterval(RegionInterval Period, int ValidCells, string ValuesFile, string RanksFile);
public sealed record RankDifference(int Block, int WithinCount, double? WithinMean, int AcrossCount, double? AcrossMean);
public sealed record RankResult(RankInterval[] Intervals, string Unit, double[] Summary, int[] Counts,
    RankDifference[] Differences);

/// <summary>Percentage of average 1-based rank within the valid cells of one block and one interval.</summary>
public static class SpatialRanks
{
    public static RankResult Calculate(RasterGrid grid, int[] sectors, long[]? labels, DateOnly[] dates,
        RegionCalendar calendar, RankDirection direction, RankAggregate summary, bool reverseSign,
        RegionScan scan, Action<string, double[], string> save, long maxBytes, CancellationToken token)
    {
        if (!Enum.IsDefined(direction) || !Enum.IsDefined(summary))
            throw new ArgumentException("Unknown rank direction or summary.");
        if (sectors.Length != (long)grid.Width * grid.Height || sectors.Any(b => b < 0) ||
            labels != null && labels.Length != sectors.Length)
            throw new InvalidDataException("Invalid regional rank grid.");

        var intervals = calendar.Intervals(dates);
        var budget = new RegionBudget(maxBytes).Take(sectors.Length, labels == null ? 16 : 24,
            "rank grid, counts, sectors and optional labels")
            .Take(intervals.Length, 256, "interval summaries");
        var domain = FeatureDomain.Create(sectors, ref budget, token);
        var planes = domain.Allocate(intervals.Length, "interval ranks", ref budget);
        domain.Read(scan, planes, (strip, i, output) => calendar.Evaluate(strip, intervals[i], output, token), token);

        var order = new int[sectors.Length];
        var surface = new double[sectors.Length];
        var fields = new RankInterval[intervals.Length];
        int Index(int cell) => domain.Index?[cell] ?? cell;
        for (int i = 0; i < intervals.Length; i++)
        {
            token.ThrowIfCancellationRequested();
            var values = planes[i];
            int n = 0;
            for (int cell = 0; cell < surface.Length; cell++)
            {
                if ((cell & 8191) == 0) token.ThrowIfCancellationRequested();
                surface[cell] = double.NaN;
                if (sectors[cell] == 0) continue;
                double v = values[Index(cell)];
                if (!double.IsFinite(v)) continue;
                surface[cell] = reverseSign ? -v : v;
                order[n++] = cell;
            }
            string prefix = FormattableString.Invariant($"interval-{i + 1:D4}");
            fields[i] = new(intervals[i], n, prefix + "-values.tif", prefix + "-ranks.tif");
            save(fields[i].ValuesFile, surface, calendar.Unit);
            Assign(order.AsSpan(0, n), surface, sectors, direction, token);
            for (int j = 0; j < n; j++) values[Index(order[j])] = surface[order[j]];
            save(fields[i].RanksFile, surface, "%");
        }
        var valid = order;
        if (fields.All(b => b.ValidCells == 0)) throw new InvalidDataException("No observed cells in the selected rank intervals.");
        var scratch = new double[intervals.Length];
        for (int cell = 0; cell < surface.Length; cell++)
        {
            if ((cell & 4095) == 0) token.ThrowIfCancellationRequested();
            valid[cell] = 0;
            if (sectors[cell] <= 0) { surface[cell] = double.NaN; continue; }
            int n = 0, offset = Index(cell);
            double sum = 0;
            foreach (var ranks in planes)
            {
                double value = ranks[offset];
                if (!double.IsFinite(value)) continue;
                sum += value;
                scratch[n++] = value;
            }
            valid[cell] = n;
            if (n == 0) { surface[cell] = double.NaN; continue; }
            if (summary == RankAggregate.Mean) surface[cell] = sum / n;
            else
            {
                Array.Sort(scratch, 0, n);
                surface[cell] = (scratch[(n - 1) / 2] + scratch[n / 2]) / 2;
            }
        }
        return new(fields, calendar.Unit, surface, valid,
            labels == null ? [] : CompareNeighbours(surface, grid.Width, sectors, labels, token));
    }

    private static void Assign(Span<int> order, double[] values, int[] sectors, RankDirection direction,
        CancellationToken token)
    {
        int comparisons = 0;
        try
        {
            order.Sort((i, j) =>
            {
                if ((comparisons++ & 16383) == 0) token.ThrowIfCancellationRequested();
                int block = sectors[i].CompareTo(sectors[j]);
                if (block != 0) return block;
                return direction == RankDirection.Descending
                    ? values[j].CompareTo(values[i]) : values[i].CompareTo(values[j]);
            });
        }
        catch (InvalidOperationException) when (token.IsCancellationRequested)
        {
            throw new OperationCanceledException(token);
        }

        for (int first = 0; first < order.Length;)
        {
            token.ThrowIfCancellationRequested();
            int end = first + 1;
            while (end < order.Length && sectors[order[first]] == sectors[order[end]]) end++;
            for (int i = first; i < end;)
            {
                int after = i + 1;
                while (after < end && values[order[after]] == values[order[i]]) after++;
                double rank = Percentage(i - first, after - i, end - first);
                while (i < after) values[order[i++]] = rank;
            }
            first = end;
        }
    }

    internal static double Percentage(int ahead, int ties, int count) =>
        (ahead + (ties + 1d) / 2) / count * 100;

    private static RankDifference[] CompareNeighbours(double[] summary, int width, int[] sectors, long[] labels,
        CancellationToken token)
    {
        var pairs = new Dictionary<int, (double Within, int Same, double Across, int Different)>();
        void Visit(int a, int b)
        {
            if (sectors[b] != sectors[a] || labels[b] <= 0 || !double.IsFinite(summary[b])) return;
            int block = sectors[a];
            var p = pairs.GetValueOrDefault(block);
            double difference = Math.Abs(summary[a] - summary[b]);
            if (labels[a] == labels[b]) { p.Within += difference; p.Same++; }
            else { p.Across += difference; p.Different++; }
            pairs[block] = p;
        }
        for (int i = 0; i < summary.Length; i++)
        {
            if ((i & 4095) == 0) token.ThrowIfCancellationRequested();
            if (sectors[i] <= 0 || labels[i] <= 0 || !double.IsFinite(summary[i])) continue;
            if (labels[i] / 1000 != sectors[i])
                throw new InvalidDataException("The SKATER labels belong to different blocks.");
            if (i % width + 1 < width) Visit(i, i + 1);
            if (i < summary.Length - width) Visit(i, i + width);
        }
        return pairs.OrderBy(item => item.Key).Select(item =>
        {
            var (_, p) = item;
            return new RankDifference(item.Key, p.Same, p.Same > 0 ? p.Within / p.Same : null,
                p.Different, p.Different > 0 ? p.Across / p.Different : null);
        }).ToArray();
    }
}
