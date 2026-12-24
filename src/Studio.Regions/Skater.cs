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
        var features = CalendarFeatures.Create(series, options, budget, cancellationToken);
        return Calculate(series, sectors, options.MaxK, options.Adjacency, features, false, cancellationToken);
    }

    /// <summary>Historical year-end feature selection and final calendar-year displacement objective.</summary>
    public static SkaterSweep AnnualSweep(RasterSeries series, int[] sectors, int startYear, int endYear,
        int maxK = 7, int[]? featureIndices = null, long maxBytes = 536870912,
        CancellationToken cancellationToken = default)
    {
        var budget = Validate(series, sectors, maxK, maxBytes, cancellationToken);
        var features = CalendarFeatures.Annual(series, startYear, endYear, featureIndices, budget, cancellationToken);
        return Calculate(series, sectors, maxK, Adjacency.Rook, features, true, cancellationToken);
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

    private static RegionBudget Validate(RasterSeries series, int[] sectors, int maxK,
        long maxBytes, CancellationToken token)
    {
        int cells = RegionInput.Validate(series, maxBytes, token);
        ArgumentNullException.ThrowIfNull(sectors);
        if (sectors.Length != cells || sectors.Any(id => id < 0))
            throw new ArgumentException("Supply one nonnegative sector ID per raster cell. Use zero for exclusions.",
                nameof(sectors));
        if (maxK is < 1 or > MaximumK)
            throw new ArgumentOutOfRangeException(nameof(maxK), $"Maximum k must be between 1 and {MaximumK}.");
        return new RegionBudget(maxBytes).Take(cells, 16, "valid cell indices");
    }

    private static SkaterSweep Calculate(RasterSeries series, int[] sectors, int maxK, Adjacency adjacency,
        FeatureSet features, bool annual, CancellationToken token)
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
            if (!Finite(features.Network, cell) || !Finite(features.Cuts, cell)) continue;
            positions[cell] = nodes.Count;
            nodes.Add(cell);
            valid++;
        }
        if (blocks.Count == 0)
            throw new InvalidDataException("Select at least one positive sector before running SKATER.");
        foreach (var (block, nodes) in blocks)
        {
            if (nodes.Count == 0)
                throw new InvalidDataException(
                    $"Block {block} has no valid cells for all required features. Check the period, missing samples and gap limit.");
            maxK = Math.Min(maxK, nodes.Count);
        }

        // Only one block's graph exists at a time. Reserve one extra partition
        // for the selected labels assembled after the sweep.
        budget = budget.Take(sectors.Length, (maxK + 1L) * sizeof(long), "SKATER label levels")
            .Take(blocks.Count, (maxK + 1L) * (192L + maxK * 16L), "SKATER summaries");
        budget.Take(blocks.Values.Max(nodes => nodes.Count), 224, "adjacency and spanning forest");
        var labels = new long[maxK][];
        var summaries = new SkaterBlock[maxK][];
        for (int k = 0; k < maxK; k++)
        {
            token.ThrowIfCancellationRequested();
            labels[k] = new long[sectors.Length];
            summaries[k] = new SkaterBlock[blocks.Count];
        }
        int minK = 1, index = 0;
        foreach (var (block, nodes) in blocks)
        {
            token.ThrowIfCancellationRequested();
            var forest = new SkaterForest(nodes, adjacency);
            int components = forest.Build(series.Grid.Width, block, sectors, positions, features.Network, token);
            minK = Math.Max(minK, components);
            if (minK > maxK)
                throw new InvalidDataException(
                    $"Block {block} has {components} disconnected parts, but common k is at most {maxK}. " +
                    "Increase maximum k or revise sectors and missing observations.");
            for (int k = components; k <= maxK; k++)
            {
                token.ThrowIfCancellationRequested();
                summaries[k - 1][index] = forest.Partition(block, k, components, labels[k - 1],
                    features.Cuts, k < maxK, annual, token);
            }
            index++;
        }
        var levels = new SkaterLevel[maxK - minK + 1];
        for (int k = minK; k <= maxK; k++)
        {
            var summary = summaries[k - 1];
            levels[k - minK] = new SkaterLevel(k, Total(summary), summary, labels[k - 1]);
        }
        return new SkaterSweep(minK, maxK, valid, features.Intervals, levels,
            RegionInput.Fingerprint(series, token), features.SseUnit);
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
