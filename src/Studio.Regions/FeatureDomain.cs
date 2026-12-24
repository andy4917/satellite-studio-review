using Studio.Raster;

namespace Studio.Regions;

/// <summary>Borrow each strip during its callback. Offsets are row-major indices in the attached grid.</summary>
public delegate void RegionScan(Action<RasterSeries, int> visit);

/// <summary>Restrict reads to whole rows while preserving the original cell indices.</summary>
public static class RegionRows
{
    public static RasterWindow? Cover<T>(T[] mask, int width) where T : struct, IEquatable<T>
    {
        if (width <= 0 || mask.Length % width != 0) throw new ArgumentException("Invalid selection width.");
        int first = mask.AsSpan().IndexOfAnyExcept(default(T));
        if (first < 0) return null;
        int top = first / width;
        int bottom = mask.AsSpan().LastIndexOfAnyExcept(default(T)) / width;
        return top == 0 && bottom + 1 == mask.Length / width ? null : new(top, 0, bottom - top + 1, width);
    }

    public static bool Excluded<T>(T[] mask, int start, int end) where T : struct, IEquatable<T> =>
        start >= 0 && end >= start && end <= mask.Length &&
        mask.AsSpan(start, end - start).IndexOfAnyExcept(default(T)) < 0;

    internal static void Read<T>(T[] mask, RegionScan scan, Action<RasterSeries, int> visit)
        where T : struct, IEquatable<T>
    {
        int next = 0;
        void RequireExcluded(int end)
        {
            if (!Excluded(mask, next, end))
                throw new InvalidDataException("Spatial scan omitted a selected cell or repeated a strip.");
        }

        scan((strip, offset) =>
        {
            RequireExcluded(offset);
            int size = strip.Network.Length;
            if (size < 1 || size > mask.Length - offset)
                throw new InvalidDataException("Unexpected spatial input block.");
            next = offset + size;
            visit(strip, offset);
        });
        RequireExcluded(mask.Length);
    }
}

/// <summary>Keep features only for selected cells on sparsely populated grids.</summary>
internal sealed record FeatureDomain(int[] Sectors, int Count, int[]? Index)
{
    internal delegate void Evaluate(RasterSeries strip, int i, Span<double> output);

    internal static FeatureDomain Create(int[] sectors, ref RegionBudget budget, CancellationToken token)
    {
        int n = sectors.Length, active = 0;
        for (int i = 0; i < n; i++)
        {
            if ((i & 8191) == 0) token.ThrowIfCancellationRequested();
            if (sectors[i] > 0) active++;
        }
        if (active == 0) throw new InvalidDataException("Select at least one valid block.");
        if (active * 2L >= n) return new(sectors, n, null);
        budget = budget.Take(n, sizeof(int), "sparse feature offsets");
        var index = new int[n];
        int next = 0;
        for (int i = 0; i < n; i++) index[i] = sectors[i] > 0 ? next++ : -1;
        return new(sectors, active, index);
    }

    internal double[][] Allocate(int planes, string description, ref RegionBudget budget)
    {
        budget = budget.Take(planes, 96L + sizeof(double) * (long)Count, description);
        var result = new double[planes][];
        for (int i = 0; i < planes; i++) result[i] = GC.AllocateUninitializedArray<double>(Count);
        return result;
    }

    internal void Read(RegionScan scan, double[][] network, Evaluate evaluate, CancellationToken token,
        double[][]? cuts = null, Evaluate? secondary = null)
    {
        double[]? scratch = null;
        RegionRows.Read(Sectors, scan, (strip, offset) =>
        {
            token.ThrowIfCancellationRequested();
            int size = strip.Network.Length;
            if (Index != null)
            {
                if (Index.AsSpan(offset, size).IndexOfAnyExcept(-1) == -1) return;
                if (scratch == null || scratch.Length < size) scratch = GC.AllocateUninitializedArray<double>(size);
            }
            void Fill(double[][] planes, Evaluate compute)
            {
                for (int i = 0; i < planes.Length; i++)
                {
                    if (Index == null)
                        compute(strip, i, planes[i].AsSpan(offset, size));
                    else
                    {
                        var temp = scratch.AsSpan(0, size);
                        compute(strip, i, temp);
                        for (int j = 0; j < size; j++)
                            if (Index[offset + j] >= 0) planes[i][Index[offset + j]] = temp[j];
                    }
                }
            }
            Fill(network, evaluate);
            if (cuts != null) Fill(cuts, secondary!);
        });
    }
}
