using Studio.Raster;

namespace Studio.Regions;

/// <summary>Fixed representatives and supplementary station centres, solved independently per SKATER group.</summary>
public static class PlatePlanner
{
    private sealed record Group(int Block, long Label, int[] Cells, int[] Fixed, PlateRepresentative Representative);

    public static PlatePlan Plan(RasterSeries series, SkaterSelection selection, ProjectedMetricCrs crs,
        PlateOptions options, CancellationToken cancellationToken = default)
    {
        ArgumentNullException.ThrowIfNull(selection);
        ArgumentNullException.ThrowIfNull(crs);
        ArgumentNullException.ThrowIfNull(options);
        RegionInput.Validate(series, options.MaxBytes, cancellationToken);
        var layouts = new List<PlateLayout>();
        var sites = Solve(series.Grid, series.Window, series.Component, series.Dates,
            RegionInput.Fingerprint(series, cancellationToken), selection, crs, options,
            visitor => visitor(series, 0), layouts.Add, true, cancellationToken);
        return new PlatePlan(sites.Representatives, [.. layouts], sites.Unit, sites.PositiveDirection);
    }

    /// <summary>Consume each layout before the next solve. Do not retain borrowed masks.</summary>
    public static PlateSites Stream(RasterGrid grid, RasterWindow window, string component, DateOnly[] dates,
        string fingerprint, SkaterSelection selection, ProjectedMetricCrs crs, PlateOptions options, RegionScan scan,
        Action<PlateLayout> publish, CancellationToken cancellationToken) =>
        Solve(grid, window, component, dates, fingerprint, selection, crs, options, scan, publish, false, cancellationToken);

    private static PlateSites Solve(RasterGrid grid, RasterWindow window, string component, DateOnly[] dates,
        string fingerprint, SkaterSelection selection, ProjectedMetricCrs crs, PlateOptions options, RegionScan scan,
        Action<PlateLayout> publish, bool retain, CancellationToken cancellationToken)
    {
        int count = checked(grid.Width * grid.Height);
        Validate(grid, dates, fingerprint, selection, crs, options);
        int active = selection.Labels.Count(label => label > 0);
        var budget = new RegionBudget(options.MaxBytes)
            .Take(count, 17, "labels, representative values and fixed sites")
            .Take(active, 40, "group indices")
            .Take(options.RadiiMeters.Length, 64, "radius list");
        var radii = options.RadiiMeters.Distinct().Order().ToArray();
        budget = budget.Take(retain ? radii.Length : 1, 256L + 2L * count, "initial and verified coverage maps");

        var interval = new RegionInterval(options.Start, options.End);
        var values = GC.AllocateUninitializedArray<double>(count);
        int next = 0;
        scan((strip, offset) =>
        {
            int n = strip.Network.Length;
            if (offset != next || n < 1 || n > count - offset)
                throw new InvalidDataException("Unexpected placement input block.");
            next += n;
            var target = values.AsSpan(offset, n);
            CalendarFeatures.Evaluate(strip, interval, options.Quantity, options.ReferenceDate ?? options.Start,
                options.MaxGapDays, options.MinimumSamples, cancellationToken, target);
            for (int i = 0; i < n; i++)
            {
                if (selection.Labels[offset + i] != 0 && !RegionInput.Usable(strip, i))
                    throw new InvalidDataException("The selected groups include excluded cells.");
                target[i] = -target[i];
            }
        });
        if (next != count) throw new InvalidDataException("Incomplete placement input.");
        var groups = Groups(selection, options, values, ref budget, cancellationToken);
        budget = budget.Take(groups.Length, 192L * radii.Length, "per-group coverage summaries");
        bool[]? initial = null, covered = null;
        foreach (double radius in radii)
        {
            cancellationToken.ThrowIfCancellationRequested();
            if (initial == null || retain)
            {
                initial = new bool[count];
                covered = new bool[count];
            }
            else
            {
                Array.Clear(initial);
                Array.Clear(covered!);
            }
            publish(Layout(grid, window, options, radius, groups, initial, covered!, ref budget, cancellationToken));
        }
        string sign = component switch
        {
            "los" => "away-from-satellite",
            "east" => "west",
            "up" => "down",
            _ => throw new InvalidDataException("Unsupported motion component.")
        };
        return new PlateSites(groups.Select(group => group.Representative).ToArray(),
            CalendarFeatures.IsRate(options.Quantity) ? "m/year" : "m", sign);
    }

    private static void Validate(RasterGrid grid, DateOnly[] dates, string fingerprint, SkaterSelection selection,
        ProjectedMetricCrs crs, PlateOptions options)
    {
        CalendarFeatures.CheckPeriod(dates, options.Start, options.End, options.MaxGapDays, options.MinimumSamples);
        if (options.ReferenceDate is { } reference && (options.Quantity != RegionQuantity.Cumulative ||
            reference < dates[0] || reference > options.Start))
            throw new ArgumentException("A cumulative reference must be observed or bracketed on or before the interval start.");
        if (crs.Epsg != grid.Epsg || !crs.IsProjected || crs.Epsg is 4326 or 4979 ||
            !double.IsFinite(crs.MetresPerUnit) || Math.Abs(crs.MetresPerUnit - 1) > 1e-12)
            throw new InvalidDataException("Choose a raster in a confirmed projected metre CRS matching the source EPSG.");
        if (!Enum.IsDefined(options.Target) || !Enum.IsDefined(options.Coverage) || !Enum.IsDefined(options.Quantity))
            throw new ArgumentException("Unknown representative, coverage mode or displacement quantity.", nameof(options));
        if (options.RadiiMeters is not { Length: > 0 } || options.RadiiMeters.Any(r => !double.IsFinite(r) || r <= 0))
            throw new ArgumentException("Supply one or more positive finite radii in metres.", nameof(options));
        if (options.MaxRelations < 1 || !double.IsFinite(options.TimeLimitSeconds) || options.TimeLimitSeconds <= 0)
            throw new ArgumentException("Choose a positive per-group relation bound and finite positive solver time limit.");
        if (selection.Labels.Length != (long)grid.Width * grid.Height ||
            !string.Equals(selection.GridFingerprint, fingerprint, StringComparison.Ordinal))
            throw new InvalidDataException("SKATER was calculated for different observations. Repeat grouping on the selected grid.");
    }

    private static Group[] Groups(SkaterSelection selection, PlateOptions options,
        double[] values, ref RegionBudget budget, CancellationToken token)
    {
        var byLabel = new SortedDictionary<long, List<int>>();
        foreach (var block in selection.Blocks)
        {
            if (block.Block <= 0 || block.K is < 1 or > 50 || block.GroupSizes.Length != block.K ||
                block.GroupSizes.Any(n => n <= 0) || block.GroupSizes.Sum(n => (long)n) != block.Cells)
                throw new InvalidDataException("Invalid SKATER block summary. Recalculate the partition.");
            budget = budget.Take(block.K, 512, "plate groups and representative summaries");
            for (int i = 1; i <= block.K; i++)
                if (!byLabel.TryAdd(block.Block * 1000L + i, []))
                    throw new InvalidDataException("Duplicate SKATER block. Recalculate the partition.");
        }
        if (byLabel.Count == 0)
            throw new InvalidDataException("Select at least one SKATER group before placing plates.");
        for (int cell = 0; cell < values.Length; cell++)
        {
            if ((cell & 1023) == 0) token.ThrowIfCancellationRequested();
            long label = selection.Labels[cell];
            if (label == 0) continue;
            if (!byLabel.TryGetValue(label, out var ids))
                throw new InvalidDataException("Group labels disagree with the SKATER support. Recalculate the partition.");
            ids.Add(cell);
        }
        foreach (var block in selection.Blocks)
            for (int i = 1; i <= block.K; i++)
                if (byLabel[block.Block * 1000L + i].Count != block.GroupSizes[i - 1])
                    throw new InvalidDataException("SKATER group size differs from the label grid. Recalculate the partition.");

        var fixedCells = new bool[values.Length];
        foreach (int cell in options.FixedCells ?? [])
        {
            if (cell < 0 || cell >= values.Length || selection.Labels[cell] == 0 || fixedCells[cell])
                throw new ArgumentException("Fixed cells must be distinct zero-based indices inside the labelled grid.");
            fixedCells[cell] = true;
        }
        var result = new List<Group>(byLabel.Count);
        foreach (var (label, cells) in byLabel)
        {
            token.ThrowIfCancellationRequested();
            int block = (int)(label / 1000);
            var representative = Representative(block, label, cells, values, options.Target);
            fixedCells[representative.Cell] = true;
            var sites = Enumerable.Range(0, cells.Count).Where(i => fixedCells[cells[i]]).ToArray();
            result.Add(new Group(block, label, [.. cells], sites, representative));
        }
        return [.. result];
    }

    private static PlateRepresentative Representative(int block, long label, List<int> cells,
        double[] values, RepresentativeTarget target)
    {
        var sample = cells.Select(i => values[i]).Where(double.IsFinite).ToArray();
        if (sample.Length == 0)
            throw new InvalidDataException(
                $"Group {label} has no valid representative. Choose a different period or revise the gap limit.");
        double mean = sample.Average(), center = mean;
        if (!double.IsFinite(mean))
            throw new InvalidDataException("The group mean overflowed. Check displacement scale and units.");
        if (target == RepresentativeTarget.Median)
        {
            Array.Sort(sample);
            int middle = sample.Length / 2;
            center = sample.Length % 2 == 1 ? sample[middle] : sample[middle - 1] / 2 + sample[middle] / 2;
        }
        int best = -1;
        foreach (int cell in cells)
        {
            double value = values[cell];
            if (double.IsFinite(value) && (best < 0 || Closer(value, values[best], center))) best = cell;
        }
        return new PlateRepresentative(block, label, best, mean, center, values[best]);
    }

    private static bool Closer(double value, double previous, double target)
    {
        if (value == previous || previous == target) return false;
        if (value == target) return true;
        // Compare against the midpoint. Subtracting two distances separately
        // can break exact median ties after converting a change to an annual rate.
        double midpoint = value / 2 + previous / 2;
        return value < previous ? target < midpoint : target > midpoint;
    }

    private static PlateLayout Layout(RasterGrid grid, RasterWindow window, PlateOptions options, double radius,
        Group[] groups, bool[] initial, bool[] covered, ref RegionBudget budget, CancellationToken token)
    {
        var stations = new List<PlateStation>();
        var reports = new List<PlateGroup>(groups.Length);
        foreach (var group in groups)
        {
            token.ThrowIfCancellationRequested();
            var scratch = budget.Take(group.Cells.Length, 272, "per-group coverage search");
            var matrix = CoverageMatrix.Build(grid, group.Cells, radius, options.Coverage,
                options.MaxRelations, scratch, token);
            var solver = new FiniteCover(matrix, group.Fixed, token);
            var solution = solver.Solve(options.TimeLimitSeconds);
            budget = budget.Take(solution.Stations.Length, 128, "selected plate stations");
            var report = Verify(grid, window, group, matrix, solution, radius, options.Coverage, initial, covered,
                stations, token);
            reports.Add(report);
        }
        int cells = reports.Sum(report => report.Cells);
        int count = covered.Count(value => value);
        if (count != cells) throw new InvalidOperationException("Coverage verification failed. No plan was accepted.");
        return new PlateLayout(radius, cells, initial.Count(value => value), count, count == cells,
            reports.All(report => report.MinimumProven), reports.Any(report => report.TimedOut),
            [.. reports], [.. stations], initial, covered);
    }

    private static PlateGroup Verify(RasterGrid grid, RasterWindow window, Group group, CoverageMatrix matrix,
        CoverSolution solution, double radius, CoverageMode mode, bool[] initial, bool[] covered,
        List<PlateStation> stations, CancellationToken token)
    {
        int count = solution.Stations.Length;
        if (solution.LowerBound < group.Fixed.Length || solution.LowerBound > count ||
            solution.MinimumProven != (solution.LowerBound == count) || (solution.TimedOut && solution.MinimumProven))
            throw new InvalidOperationException("Station bounds and solver status disagree. No plan was accepted.");
        var selected = new bool[matrix.Count];
        var required = new bool[matrix.Count];
        foreach (int site in group.Fixed) required[site] = true;
        foreach (int site in solution.Stations)
        {
            if (site < 0 || site >= matrix.Count || selected[site])
                throw new InvalidOperationException("Unexpected or duplicate station in the proposed cover.");
            selected[site] = true;
        }
        int verified = 0;
        for (int i = 0; i < matrix.Count; i++)
        {
            if ((i & 1023) == 0) token.ThrowIfCancellationRequested();
            int cell = group.Cells[i];
            int row = cell / grid.Width, column = cell % grid.Width;
            if (required[i] && !selected[i])
                throw new InvalidOperationException("A fixed station is missing from the proposed cover.");
            if (selected[i])
                stations.Add(new PlateStation(group.Block, group.Label, cell, window.Row + row,
                    window.Column + column, grid.XFirst + (column + .5) * grid.XStep,
                    grid.YFirst + (row + .5) * grid.YStep, group.Representative.Cell == cell, required[i]));
            foreach (int site in matrix.Row(i))
            {
                if (!selected[site]) continue;
                int candidate = group.Cells[site];
                if (!Within(grid, cell, candidate, radius, mode))
                    throw new InvalidOperationException("Station geometry differs from the coverage matrix.");
                covered[cell] = true;
                if (required[site])
                {
                    initial[cell] = true;
                    break;
                }
            }
            if (covered[cell]) verified++;
        }
        if (verified != group.Cells.Length)
            throw new InvalidOperationException($"Group {group.Label} has uncovered cells. No plan was accepted.");
        return new PlateGroup(group.Block, group.Label, group.Cells.Length, verified, group.Fixed.Length,
            solution.LowerBound, count, solution.MinimumProven, solution.TimedOut);
    }

    // Recheck individual corners independently of the sparse matrix's farthest-corner formula.
    private static bool Within(RasterGrid grid, int target, int site, double radius, CoverageMode mode)
    {
        int dr = target / grid.Width - site / grid.Width;
        int dc = target % grid.Width - site % grid.Width;
        double limit = radius + CoverageMatrix.ToleranceMeters;
        if (mode == CoverageMode.Center)
            return double.Hypot(dc * grid.XStep, dr * grid.YStep) <= limit;
        for (int y = -1; y <= 1; y += 2)
            for (int x = -1; x <= 1; x += 2)
                if (double.Hypot((dc + x * .5) * grid.XStep, (dr + y * .5) * grid.YStep) > limit)
                    return false;
        return true;
    }
}
