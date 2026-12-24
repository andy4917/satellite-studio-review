using Studio.Raster;

namespace Studio.Regions;

/// <summary>Read from a single source lease. Each strip is borrowed only for the duration of its callback.</summary>
public delegate void RegionScan(Action<RasterSeries, int> visit);

/// <summary>Keep features only for selected cells on sparsely populated grids.</summary>
internal sealed record FeatureDomain(int Cells, int Count, int[]? Index)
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
        if (active * 2L >= n) return new(n, n, null);
        budget = budget.Take(n, sizeof(int), "sparse feature offsets");
        var index = new int[n];
        int next = 0;
        for (int i = 0; i < n; i++) index[i] = sectors[i] > 0 ? next++ : -1;
        return new(n, active, index);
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
        int next = 0;
        double[]? scratch = null;
        scan((strip, offset) =>
        {
            token.ThrowIfCancellationRequested();
            int size = strip.Network.Length;
            if (offset != next || size <= 0 || size > Cells - offset)
                throw new InvalidDataException("Unexpected spatial input block.");
            next += size;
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
        if (next != Cells) throw new InvalidDataException("Incomplete spatial input scan.");
    }
}
