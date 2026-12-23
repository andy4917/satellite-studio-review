using Studio.Raster;

namespace Studio.Regions;

/// <summary>
/// On an axis-aligned native metric grid, covering is symmetric. The same
/// sparse row lists targets covered by a station and stations covering a target.
/// </summary>
internal sealed class CoverageMatrix
{
    internal const double ToleranceMeters = 1e-9;

    private readonly int[] _offsets;
    private readonly int[] _links;

    private CoverageMatrix(int[] offsets, int[] links)
    {
        _offsets = offsets;
        _links = links;
    }

    internal int Count => _offsets.Length - 1;
    internal ReadOnlySpan<int> Row(int index) =>
        _links.AsSpan(_offsets[index], _offsets[index + 1] - _offsets[index]);

    internal static CoverageMatrix Build(RasterGrid grid, int[] cells, double radius, CoverageMode mode,
        int relationLimit, RegionBudget budget, CancellationToken token)
    {
        double dx = Math.Abs(grid.XStep), dy = Math.Abs(grid.YStep);
        double limit = radius + ToleranceMeters;
        double extraX = mode == CoverageMode.Cell ? dx / 2 : 0;
        double extraY = mode == CoverageMode.Cell ? dy / 2 : 0;
        double minimum = double.Hypot(extraX, extraY);
        if (minimum > limit)
            throw new InvalidDataException(
                $"Radius {radius:G} m cannot cover a whole cell. Use at least {minimum:G} m or choose center coverage.");

        // Bucket widths exceed the maximum possible centre-to-centre distance.
        // Each candidate only searches its own bucket and the eight neighbours.
        int spanX = (int)Math.Min(grid.Width, Math.Floor(limit / dx) + 1);
        int spanY = (int)Math.Min(grid.Height, Math.Floor(limit / dy) + 1);
        var heads = new Dictionary<(int Row, int Column), int>(cells.Length);
        var next = new int[cells.Length];
        for (int i = cells.Length - 1; i >= 0; i--)
        {
            if ((i & 4095) == 0) token.ThrowIfCancellationRequested();
            int row = cells[i] / grid.Width, column = cells[i] % grid.Width;
            var bucket = (row / spanY, column / spanX);
            next[i] = heads.GetValueOrDefault(bucket, -1);
            heads[bucket] = i;
        }

        int count = 0;
        var offsets = new int[cells.Length + 1];
        void Visit(int[]? links, int[] positions)
        {
            for (int i = 0; i < cells.Length; i++)
            {
                token.ThrowIfCancellationRequested();
                int row = cells[i] / grid.Width, column = cells[i] % grid.Width;
                for (int br = row / spanY - 1; br <= row / spanY + 1; br++)
                    for (int bc = column / spanX - 1; bc <= column / spanX + 1; bc++)
                    {
                        if (!heads.TryGetValue((br, bc), out int index)) continue;
                        for (int j = index; j >= 0; j = next[j])
                        {
                            if ((j & 4095) == 0) token.ThrowIfCancellationRequested();
                            if (j < i) continue;
                            double x = Math.Abs(column - cells[j] % grid.Width) * dx + extraX;
                            double y = Math.Abs(row - cells[j] / grid.Width) * dy + extraY;
                            // The farthest corner is inside a single station circle
                            // exactly when both absolute offsets pass this test.
                            if (double.Hypot(x, y) > limit) continue;
                            if (links is null)
                            {
                                int added = i == j ? 1 : 2;
                                if (count > relationLimit - added)
                                    throw new InvalidDataException(
                                        $"Plate coverage exceeds {relationLimit} relations per group. Use a smaller radius or smaller groups.");
                                count += added;
                                positions[i + 1]++;
                                if (i != j) positions[j + 1]++;
                            }
                            else
                            {
                                links[positions[i]++] = j;
                                if (i != j) links[positions[j]++] = i;
                            }
                        }
                    }
            }
        }

        Visit(null, offsets);
        if (count > Array.MaxLength)
            throw new InvalidDataException("Coverage relation array is too large. Reduce radius or group size.");
        budget.Take(count, sizeof(int), "plate coverage relations");
        for (int i = 1; i < offsets.Length; i++) offsets[i] += offsets[i - 1];
        var links = new int[count];
        Visit(links, offsets[..^1]);
        return new CoverageMatrix(offsets, links);
    }
}
