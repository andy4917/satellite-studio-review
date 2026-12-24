using Studio.Raster;

namespace Studio.Regions;

/// <summary>Euclidean minimum spanning forest and deterministic, greedy within-tree SSE cuts.</summary>
public static class Skater
{
    public const int MaximumK = 50;

    public static SkaterSweep Sweep(RasterSeries series, int[] sectors, SkaterOptions options,
        CancellationToken cancellationToken = default)
    {
        ArgumentNullException.ThrowIfNull(options);
        var budget = Validate(series, sectors, options.MaxK, options.MaxBytes, cancellationToken);
        if (!Enum.IsDefined(options.Adjacency))
            throw new ArgumentException("Select rook or queen adjacency.", nameof(options));
        var features = CalendarFeatures.Create(series.Dates, sectors, options, budget,
            visit => visit(series, 0), cancellationToken);
        return Calculate(series.Grid, RegionInput.Fingerprint(series, cancellationToken), sectors, options.MaxK,
            options.Adjacency, features, false, true, null, null, cancellationToken).Sweep;
    }

    /// <summary>Historical year-end feature selection and final calendar-year displacement objective.</summary>
    public static SkaterSweep AnnualSweep(RasterSeries series, int[] sectors, int startYear, int endYear,
        int maxK = 7, int[]? featureIndices = null, long maxBytes = 536870912,
        CancellationToken cancellationToken = default)
    {
        var budget = Validate(series, sectors, maxK, maxBytes, cancellationToken);
        var features = CalendarFeatures.Annual(series, startYear, endYear, featureIndices, budget, cancellationToken);
        return Calculate(series.Grid, RegionInput.Fingerprint(series, cancellationToken), sectors, maxK,
            Adjacency.Rook, features, true, true, null, null, cancellationToken).Sweep;
    }

    /// <summary>Compose the displayed partition and its actual SSE, including block overrides.</summary>
    public static SkaterSelection Select(SkaterSweep sweep, int k,
        IReadOnlyDictionary<int, int>? kByBlock = null, CancellationToken cancellationToken = default)
    {
        cancellationToken.ThrowIfCancellationRequested();
        ArgumentNullException.ThrowIfNull(sweep);
        SkaterLevel Level(int n)
        {
            if (n < sweep.KMin || n > sweep.KMax)
                throw new ArgumentOutOfRangeException(nameof(k), $"Choose k between {sweep.KMin} and {sweep.KMax}.");
            return sweep.Levels[n - sweep.KMin];
        }
        var standard = Level(k);
        var selected = new Dictionary<int, SkaterLevel>();
        var blocks = new SkaterBlock[standard.Blocks.Length];
        for (int b = 0; b < blocks.Length; b++)
        {
            int id = standard.Blocks[b].Block;
            var level = kByBlock is not null && kByBlock.TryGetValue(id, out int n) ? Level(n) : standard;
            selected.Add(id, level);
            var group = level.Blocks[b];
            blocks[b] = group with { GroupSizes = [.. group.GroupSizes], GroupSse = [.. group.GroupSse] };
        }
        if (kByBlock is not null && kByBlock.Keys.Any(id => !selected.ContainsKey(id)))
            throw new ArgumentException("A k override refers to a block outside the selected sectors.", nameof(kByBlock));
        var labels = new long[standard.Labels.Length];
        for (int i = 0; i < labels.Length; i++)
        {
            if ((i & 4095) == 0) cancellationToken.ThrowIfCancellationRequested();
            if (standard.Labels[i] > 0)
                labels[i] = selected[(int)(standard.Labels[i] / 1000)].Labels[i];
        }
        return new SkaterSelection(k, Total(blocks), blocks, labels, sweep.GridFingerprint, sweep.SseUnit);
    }

    /// <summary>Evaluate independent per-block ranges while retaining only the requested partition.</summary>
    public static SkaterProfile Profile(RasterGrid grid, DateOnly[] dates, string fingerprint,
        int[] sectors, SkaterOptions options, int? k, IReadOnlyDictionary<int, int>? kByBlock,
        RegionScan scan, CancellationToken token)
    {
        ArgumentNullException.ThrowIfNull(options);
        var budget = Validate(checked(grid.Width * grid.Height), sectors, options.MaxK, options.MaxBytes);
        if (!Enum.IsDefined(options.Adjacency) || k < 1 || k > options.MaxK || k == null && kByBlock != null)
            throw new ArgumentException("Choose valid adjacency and a default k within the requested range.");
        var features = CalendarFeatures.Create(dates, sectors, options, budget, scan, token);
        return Calculate(grid, fingerprint, sectors, options.MaxK, options.Adjacency, features, false,
            false, k, kByBlock, token);
    }

    private static RegionBudget Validate(RasterSeries series, int[] sectors, int maxK,
        long maxBytes, CancellationToken token) =>
        Validate(RegionInput.Validate(series, maxBytes, token), sectors, maxK, maxBytes);

    private static RegionBudget Validate(int cells, int[] sectors, int maxK, long maxBytes)
    {
        ArgumentNullException.ThrowIfNull(sectors);
        if (sectors.Length != cells || sectors.Any(id => id < 0))
            throw new ArgumentException("Supply one nonnegative sector ID per raster cell. Use zero for exclusions.",
                nameof(sectors));
        if (maxK is < 1 or > MaximumK)
            throw new ArgumentOutOfRangeException(nameof(maxK), $"Maximum k must be between 1 and {MaximumK}.");
        return new RegionBudget(maxBytes).Take(cells, 8, "sectors and cell indices")
            .Take(sectors.Count(id => id > 0), 8, "selected cells");
    }

    private static SkaterProfile Calculate(RasterGrid grid, string fingerprint, int[] sectors, int maxK,
        Adjacency adjacency, FeatureSet features, bool annual, bool keepLevels, int? defaultK,
        IReadOnlyDictionary<int, int>? overrides, CancellationToken token)
    {
        var budget = features.Budget;
        var blocks = new SortedDictionary<int, List<int>>();
        var positions = new int[sectors.Length];
        Array.Fill(positions, -1);
        int valid = 0;
        for (int cell = 0; cell < sectors.Length; cell++)
        {
            if ((cell & 1023) == 0) token.ThrowIfCancellationRequested();
            int block = sectors[cell];
            if (block == 0) continue;
            if (!blocks.TryGetValue(block, out var nodes))
            {
                budget = budget.Take(1, 256, "sector index");
                blocks.Add(block, nodes = []);
            }
            int offset = features.FeatureIndex?[cell] ?? cell;
            if (!Finite(features.Network, offset) || !Finite(features.Cuts, offset)) continue;
            positions[cell] = nodes.Count;
            nodes.Add(cell);
            valid++;
        }
        if (blocks.Count == 0)
            throw new InvalidDataException("Select at least one positive sector before running SKATER.");
        int commonMax = Math.Min(maxK, blocks.Values.Min(nodes => nodes.Count));
        if (commonMax == 0) throw new InvalidDataException("A block has no valid cells for the selected features.");
        if (overrides != null && overrides.Any(p => !blocks.ContainsKey(p.Key) || p.Value < 1 || p.Value > maxK))
            throw new ArgumentException("Choose valid blocks and k overrides up to the requested maximum.");

        long retained = keepLevels ? commonMax + 1L : defaultK.HasValue ? 1 : 0;
        if (retained > 0) budget = budget.Take(sectors.Length, retained * sizeof(long), "selected SKATER labels");
        budget = budget
            .Take(blocks.Count, (commonMax + 1L) * (192L + commonMax * 16L) + maxK * 8L, "SKATER summaries");
        if (defaultK != null)
            budget = budget.Take(blocks.Count, maxK * (128L + 8L * (features.Network.Length + features.Cuts.Length)),
                "selected group means");
        budget.Take(blocks.Values.Max(nodes => nodes.Count), 224, "adjacency and spanning forest");
        var labels = new long[commonMax][];
        var summaries = new SkaterBlock[commonMax][];
        for (int k = 0; k < commonMax; k++)
        {
            token.ThrowIfCancellationRequested();
            labels[k] = keepLevels ? new long[sectors.Length] : [];
            summaries[k] = new SkaterBlock[blocks.Count];
        }
        long[]? selected = defaultK.HasValue ? new long[sectors.Length] : null;
        List<SkaterBlock> chosen = [];
        List<SkaterRange> ranges = [];
        List<SkaterMeans> means = [];
        int minK = 1, index = 0;
        foreach (var (block, nodes) in blocks)
        {
            token.ThrowIfCancellationRequested();
            var forest = new SkaterForest(nodes, adjacency, features.FeatureIndex);
            int components = forest.Build(grid.Width, block, sectors, positions, features.Network, token);
            minK = Math.Max(minK, components);
            int upper = keepLevels ? commonMax : Math.Min(maxK, nodes.Count);
            if (components > upper)
                throw new InvalidDataException($"Block {block} has {components} disconnected parts but maximum k is {upper}.");
            int? desired = overrides != null && overrides.TryGetValue(block, out int supplied) ? supplied : defaultK;
            if (desired < components || desired > upper)
                throw new ArgumentException($"Choose k from {components} through {upper} in block {block}.");
            var scores = new double[upper - components + 1];
            for (int k = components; k <= upper; k++)
            {
                token.ThrowIfCancellationRequested();
                var output = keepLevels ? labels[k - 1] : k == desired ? selected : null;
                var result = forest.Partition(block, k, components, output, features.Cuts, k < upper, annual, token);
                scores[k - components] = result.Sse;
                if (k <= commonMax) summaries[k - 1][index] = result;
                if (k != desired) continue;
                chosen.Add(result);
                AddMeans(means, result, selected!, nodes, features, token);
            }
            ranges.Add(new(block, components, upper, scores));
            index++;
        }
        var levels = new SkaterLevel[Math.Max(0, commonMax - minK + 1)];
        for (int k = minK; k <= commonMax; k++)
        {
            var summary = summaries[k - 1];
            levels[k - minK] = new SkaterLevel(k, Total(summary), summary, labels[k - 1]);
        }
        var sweep = new SkaterSweep(minK, commonMax, valid, features.Intervals, levels, fingerprint, features.SseUnit);
        var partition = defaultK is int count ? new SkaterSelection(count, Total([.. chosen]),
            [.. chosen], selected!, fingerprint, features.SseUnit) : null;
        return new SkaterProfile(sweep, [.. ranges], partition, [.. means]);
    }

    private static void AddMeans(List<SkaterMeans> means, SkaterBlock block, long[] labels, List<int> nodes,
        FeatureSet features, CancellationToken token)
    {
        int start = means.Count;
        for (int g = 1; g <= block.K; g++)
            means.Add(new(block.Block * 1000L + g, new double[features.Network.Length], new double[features.Cuts.Length]));
        int[] counts = new int[block.K];
        foreach (int cell in nodes)
        {
            token.ThrowIfCancellationRequested();
            int group = (int)(labels[cell] % 1000) - 1;
            var entry = means[start + group];
            int offset = features.FeatureIndex?[cell] ?? cell;
            int n = ++counts[group];
            for (int j = 0; j < entry.Network.Length; j++)
                entry.Network[j] += (features.Network[j][offset] - entry.Network[j]) / n;
            for (int j = 0; j < entry.Cuts.Length; j++)
                entry.Cuts[j] += (features.Cuts[j][offset] - entry.Cuts[j]) / n;
        }
    }

    private static bool Finite(double[][] features, int cell)
    {
        foreach (var feature in features)
            if (!double.IsFinite(feature[cell])) return false;
        return true;
    }

    private static double Total(SkaterBlock[] blocks)
    {
        double sse = blocks.Sum(b => b.Sse);
        return double.IsFinite(sse) ? sse :
            throw new InvalidDataException("Total SSE overflowed. Check displacement units and magnitudes.");
    }
}
