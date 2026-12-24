using Studio.Raster;

namespace Studio.Regions;

public enum DistanceShape { Circle, Square }
public sealed record DistanceOptions(double[] RadiiMeters, DistanceShape Shape = DistanceShape.Circle,
    double? BandMeters = null, double Threshold = 0.5, int Permutations = 0, int Seed = 0,
    bool Restricted = false, long MaxBytes = RasterLimits.DefaultBytes);
public sealed record DistanceStep(double RadiusMeters, double InnerMeters, int Participants, int Isolated,
    long Pairs, double? Index, double? PValue, int? Exceedances, double? Mean, double? StandardDeviation);
public sealed record DistanceCurve(int Eligible, double? CrossingMeters, DistanceStep[] Steps);
public readonly record struct DistancePoint(double X, double Y, int Block, double Value);

/// <summary>Row-standardised Moran's I. Recompute the mean on non-islands at each tested radius.</summary>
public static class DistanceMoran
{
    private const double Tolerance = 1e-9;

    public static double[] Radii(DistanceOptions settings)
    {
        if (settings.RadiiMeters is not { Length: > 0 and <= 400 } ||
            settings.RadiiMeters.Any(d => !double.IsFinite(d) || d <= 0) ||
            settings.BandMeters is double b && (!double.IsFinite(b) || b <= 0) ||
            !Enum.IsDefined(settings.Shape) || !double.IsFinite(settings.Threshold) ||
            settings.Permutations < 0 || settings.MaxBytes is <= 0 or > RasterLimits.DefaultBytes)
            throw new ArgumentException("Use 1 to 400 positive finite radii, a positive band width and nonnegative draw count.");
        return settings.RadiiMeters.Distinct().Order().ToArray();
    }

    internal static bool Between(double distance, double inner, double outer) =>
        distance > 0 && (inner <= 0 || distance > inner + Tolerance) && distance <= outer + Tolerance;

    public static bool Included(double x, double y, DistanceShape shape, double inner, double radius) =>
        Between(shape == DistanceShape.Circle ? double.Hypot(x, y) : Math.Max(Math.Abs(x), Math.Abs(y)), inner, radius);

    public static DistanceCurve Grid(double[] values, RasterGrid grid, double dx, double dy,
        int[]? sectors, DistanceOptions settings, CancellationToken token)
    {
        var radii = Radii(settings);
        if (grid.Width <= 0 || grid.Height <= 0 || values.Length != (long)grid.Width * grid.Height ||
            sectors != null && sectors.Length != values.Length || !(dx > 0) || !(dy > 0) ||
            !double.IsFinite(dx * grid.Width) || !double.IsFinite(dy * grid.Height))
            throw new ArgumentException("Supply the native grid and metric cell dimensions.");
        var budget = new RegionBudget(settings.MaxBytes)
            .Take(values.Length, sectors == null ? 8 : 12, "spatial values and scope");
        int count = 0;
        double origin = 0, scale = 0;
        for (int i = 0; i < values.Length; i++)
        {
            if ((i & 8191) == 0) token.ThrowIfCancellationRequested();
            if (!double.IsFinite(values[i]) || sectors != null && sectors[i] <= 0) continue;
            if (count++ == 0) origin = values[i];
            scale = Math.Max(scale, Math.Abs(values[i] - origin));
        }
        if (count == 0) throw new InvalidDataException("No usable observations in the selected area.");
        if (!double.IsFinite(scale)) throw new InvalidDataException("Moran input range overflow.");
        scale = scale == 0 ? 1 : Math.ScaleB(1, Math.ILogB(scale));
        if (settings.Permutations > 0)
        {
            budget.Take(count, PointBytes, "Moran permutation workspace");
            var points = new DistancePoint[count];
            int next = 0;
            for (int i = 0; i < values.Length; i++)
            {
                if ((i & 8191) == 0) token.ThrowIfCancellationRequested();
                if (!double.IsFinite(values[i]) || sectors != null && sectors[i] <= 0) continue;
                points[next++] = new(i % grid.Width * dx, i / grid.Width * dy, sectors?[i] ?? 1, values[i]);
            }
            return PointCurve(points, settings, radii, false, budget, token);
        }

        budget = budget.Take(values.Length, 12, "spatial lag prefix sums");
        int reach = Reach(grid.Height, dy, radii[^1]);
        budget = budget.Take(reach + 1L, 8, "neighbourhood extents");
        int[]? support = null;
        if (4L * count < values.Length && 4L * count <= budget.Bytes) support = new int[count];
        var moments = new Moments();
        var steps = new DistanceStep[radii.Length];
        var sums = new double[values.Length];
        var valid = new int[values.Length];
        bool square = settings.Shape == DistanceShape.Square;
        int width = grid.Width;
        int inserted = 0;
        for (int row = 0, i = 0; row < grid.Height; row++)
        {
            int n = 0;
            double sum = 0;
            for (int column = 0; column < width; column++, i++)
            {
                if ((i & 8191) == 0) token.ThrowIfCancellationRequested();
                if (double.IsFinite(values[i]) && (sectors == null || sectors[i] > 0))
                {
                    if (support != null) support[inserted++] = i;
                    sum += (values[i] - origin) / scale;
                    n++;
                }
                valid[i] = n;
                sums[i] = sum;
                if (square && row > 0)
                {
                    valid[i] += valid[i - width];
                    sums[i] += sums[i - width];
                }
            }
        }

        var extent = new int[reach + 1];
        var hole = new int[reach + 1];
        for (int step = 0; step < radii.Length; step++)
        {
            token.ThrowIfCancellationRequested();
            double radius = radii[step], inner = Inner(settings, radius);
            int span = Reach(grid.Height, dy, radius);
            int innerSpan = Reach(grid.Height, dy, inner);
            for (int y = 0; y <= (square ? 0 : span); y++)
            {
                if ((y & 1023) == 0) token.ThrowIfCancellationRequested();
                extent[y] = Horizontal(y, radius);
                hole[y] = inner <= 0 ? y == 0 ? 0 : -1 : Horizontal(y, inner);
            }

            int Horizontal(int y, double limit)
            {
                if (square) return Reach(grid.Width, dx, limit);
                int low = -1, high = grid.Width;
                while (high - low > 1)
                {
                    int mid = low + (high - low) / 2;
                    if (double.Hypot(mid * dx, y * dy) <= limit + Tolerance) low = mid;
                    else high = mid;
                }
                return low;
            }

            moments = default;
            int candidates = support?.Length ?? values.Length;
            for (int i = 0; i < candidates; i++)
            {
                if ((i & 1023) == 0) token.ThrowIfCancellationRequested();
                int cell = support?[i] ?? i;
                if (support == null && (!double.IsFinite(values[cell]) || sectors != null && sectors[cell] <= 0))
                    continue;
                int row = cell / width, col = cell % width, degree = 0;
                double lag = 0;

                void Add(int line, int distance, int sign)
                {
                    if (line < 0 || distance < 0) return;
                    int last = line * width + col + Math.Min(distance, width - 1 - col);
                    degree += sign * valid[last];
                    lag += sign * sums[last];
                    if (col <= distance) return;
                    int before = line * width + col - distance - 1;
                    degree -= sign * valid[before];
                    lag -= sign * sums[before];
                }

                if (square)
                {
                    Add(row + Math.Min(grid.Height - 1 - row, span), extent[0], 1);
                    Add(row - span - 1, extent[0], -1);
                    Add(row + Math.Min(grid.Height - 1 - row, innerSpan), hole[0], -1);
                    Add(row - innerSpan - 1, hole[0], 1);
                }
                else
                {
                    int bottom = row + Math.Min(grid.Height - 1 - row, span);
                    for (int y = Math.Max(0, row - span); y <= bottom; y++)
                    {
                        if ((y & 8191) == 8191) token.ThrowIfCancellationRequested();
                        int delta = Math.Abs(y - row);
                        Add(y, extent[delta], 1);
                        Add(y, hole[delta], -1);
                    }
                }
                if (degree > 0) moments.Add(values[cell], (values[cell] - origin) / scale, lag / degree, degree);
            }
            steps[step] = moments.Result(count, radius, inner, origin, scale);
        }
        return Curve(steps, count, settings);
    }

    private static int Reach(int length, double spacing, double radius) => radius == 0 ? 0 :
        (int)Math.Min(length - 1, Math.Floor((radius + Tolerance) / spacing));

    private static double Inner(DistanceOptions options, double radius) =>
        options.BandMeters is double width ? Math.Max(0, radius - width) : 0;

    public static double? Crossing(DistanceStep[] rows, double threshold) =>
        rows.FirstOrDefault(row => row.Index < threshold)?.RadiusMeters;

    private static DistanceCurve Curve(DistanceStep[] rows, int count, DistanceOptions options) =>
        new(count, Crossing(rows, options.Threshold), rows);

    private struct Moments
    {
        private int _count;
        private long _links;
        private double _mean, _lag, _variance, _covariance, _sum, _correction;

        public void Add(double original, double value, double lag, int neighbours)
        {
            double sum = _sum + original;
            _correction += Math.Abs(_sum) >= Math.Abs(original)
                ? (_sum - sum) + original : (original - sum) + _sum;
            _sum = sum;
            double delta = value - _mean;
            _count++;
            _links += neighbours;
            _mean += delta / _count;
            _lag += (lag - _lag) / _count;
            _variance += delta * (value - _mean);
            _covariance += delta * (lag - _lag);
        }

        public readonly DistanceStep Result(int total, double radius, double lower, double origin, double scale)
        {
            if ((_links & 1) != 0) throw new InvalidDataException("Asymmetric neighbour relation.");
            double? index = _count >= 3 && _variance > 0 ? _covariance / _variance : null;
            if (index.HasValue && !double.IsFinite(index.Value))
                throw new InvalidDataException("Undefined Moran statistic.");
            double totalValue = _sum + _correction;
            double mean = double.IsFinite(totalValue) && _count > 0 ? totalValue / _count : _mean * scale + origin;
            return new(radius, lower, _count, total - _count, _links / 2, index, null, null,
                _count == 0 ? null : mean,
                _count == 0 ? null : Math.Sqrt(Math.Max(0, _variance / _count)) * scale);
        }
    }

    private const int PointBytes = 208;

    public static DistanceCurve Field(DistancePoint[] stations, DistanceOptions options, CancellationToken token)
    {
        if (options.Shape != DistanceShape.Circle)
            throw new ArgumentException("Use Euclidean distance for survey stations.");
        if (stations.Length == 0 || stations.Any(p => !double.IsFinite(p.X) || !double.IsFinite(p.Y) ||
            !double.IsFinite(p.Value) || p.Block <= 0))
            throw new ArgumentException("Select finite survey coordinates, observations and blocks.");
        return PointCurve(stations, options, Radii(options), true, new RegionBudget(options.MaxBytes), token);
    }

    private static DistanceCurve PointCurve(DistancePoint[] points, DistanceOptions options,
        double[] radii, bool sameBlock, RegionBudget budget, CancellationToken token)
    {
        var rng = new Sampling(options.Seed);
        int n = points.Length;
        budget = budget.Take(n, PointBytes, "Moran neighbours and sampling");
        var steps = new DistanceStep[radii.Length];
        var degree = new int[n];
        var sums = new double[n];
        var previous = new int[n];
        var heads = new Dictionary<(long X, long Y, int Block), int>(n);
        var scaled = new double[n];
        double origin = points[0].Value, scale = 0, magnitude = 0;
        for (int i = 0; i < n; i++)
        {
            var point = points[i];
            scaled[i] = point.Value - origin;
            scale = Math.Max(scale, Math.Abs(scaled[i]));
            magnitude = Math.Max(magnitude, Math.Max(Math.Abs(point.X), Math.Abs(point.Y)));
        }
        if (!double.IsFinite(scale)) throw new InvalidDataException("Moran input range overflow.");
        scale = scale == 0 ? 1 : Math.ScaleB(1, Math.ILogB(scale));
        for (int i = 0; i < n; i++) scaled[i] /= scale;

        for (int step = 0; step < radii.Length; step++)
        {
            token.ThrowIfCancellationRequested();
            double radius = radii[step], inner = Inner(options, radius);
            double side = Math.Max(radius + Tolerance, magnitude / (1L << 48));
            Array.Clear(degree);
            Array.Clear(sums);

            void Visit(int[]? edges)
            {
                heads.Clear();
                for (int i = 0; i < n; i++)
                {
                    token.ThrowIfCancellationRequested();
                    var p = points[i];
                    long x = (long)Math.Floor(p.X / side), y = (long)Math.Floor(p.Y / side);
                    int block = sameBlock ? p.Block : 0;
                    for (long a = x - 1; a <= x + 1; a++)
                        for (long b = y - 1; b <= y + 1; b++)
                        {
                            for (int j = heads.GetValueOrDefault((a, b, block), -1); j >= 0; j = previous[j])
                            {
                                if ((j & 4095) == 0) token.ThrowIfCancellationRequested();
                                var q = points[j];
                                if (!Included(p.X - q.X, p.Y - q.Y, options.Shape, inner, radius)) continue;
                                if (edges == null)
                                {
                                    sums[i] += scaled[j];
                                    sums[j] += scaled[i];
                                    degree[i]++;
                                    degree[j]++;
                                }
                                else
                                {
                                    edges[degree[i]++] = j;
                                    edges[degree[j]++] = i;
                                }
                            }
                        }
                    var key = (x, y, block);
                    previous[i] = heads.GetValueOrDefault(key, -1);
                    heads[key] = i;
                }
            }

            Visit(null);
            var moments = new Moments();
            for (int i = 0; i < n; i++)
                if (degree[i] != 0)
                    moments.Add(points[i].Value, scaled[i], sums[i] / degree[i], degree[i]);
            var result = moments.Result(n, radius, inner, origin, scale);
            if (options.Permutations > 0 && result.Index.HasValue)
            {
                budget.Take(result.Pairs, 8, "Moran permutation neighbour index");
                int[] edges = new int[checked((int)(2 * result.Pairs))];
                int cursor = 0;
                for (int i = 0; i < n; i++)
                {
                    int count = degree[i];
                    degree[i] = cursor;
                    cursor += count;
                }
                Visit(edges);
                result = Permute(result, degree, edges, points, scaled, options, ref rng, token);
            }
            steps[step] = result;
        }
        return Curve(steps, n, options);
    }

    private static DistanceStep Permute(DistanceStep result, int[] ends, int[] edges,
        DistancePoint[] points, double[] values, DistanceOptions options, ref Sampling rng, CancellationToken token)
    {
        var indices = new int[result.Participants];
        double mean = 0;
        int n = 0;
        int Start(int i) => i == 0 ? 0 : ends[i - 1];
        for (int i = 0; i < values.Length; i++)
        {
            if (ends[i] == Start(i)) continue;
            indices[n++] = i;
            mean += (values[i] - mean) / n;
        }
        if (options.Restricted)
            Array.Sort(indices, (i, j) => points[i].Block != points[j].Block ?
                points[i].Block.CompareTo(points[j].Block) : i.CompareTo(j));
        var centered = new double[values.Length];
        var shuffled = new double[values.Length];
        double denominator = 0;
        foreach (int i in indices)
        {
            centered[i] = values[i] - mean;
            denominator += centered[i] * centered[i];
        }

        double Statistic(double[] v)
        {
            double numerator = 0;
            foreach (int i in indices)
            {
                double lag = 0;
                int first = Start(i);
                for (int j = first; j < ends[i]; j++)
                {
                    if ((j & 8191) == 0) token.ThrowIfCancellationRequested();
                    lag += v[edges[j]];
                }
                numerator += v[i] * (lag / (ends[i] - first));
            }
            return numerator / denominator;
        }

        double observed = Statistic(centered);
        if (!double.IsFinite(observed)) throw new InvalidDataException("Undefined permutation statistic.");
        int exceedances = 0;
        for (int pass = 0; pass < options.Permutations; pass++)
        {
            token.ThrowIfCancellationRequested();
            Array.Copy(centered, shuffled, centered.Length);
            for (int i = 0; i < n;)
            {
                int end = n;
                if (options.Restricted)
                {
                    end = i + 1;
                    while (end < n && points[indices[end]].Block == points[indices[i]].Block) end++;
                }
                for (int k = end - 1; k > i; k--)
                {
                    int a = indices[k], b = indices[i + rng.Next(k + 1 - i)];
                    (shuffled[a], shuffled[b]) = (shuffled[b], shuffled[a]);
                }
                i = end;
            }
            if (Statistic(shuffled) >= observed - 1e-12) exceedances++;
        }
        return result with
        {
            Index = observed,
            Exceedances = exceedances,
            PValue = (exceedances + 1d) / (options.Permutations + 1d)
        };
    }

    // SplitMix64 keeps seeded Fisher-Yates draws repeatable across runtime versions.
    private struct Sampling(int seed)
    {
        private ulong _state = unchecked((ulong)(long)seed);

        public int Next(int bound)
        {
            ulong range = (uint)bound;
            ulong limit = unchecked(0UL - range) % range;
            while (true)
            {
                var z = unchecked(_state += 0x9e3779b97f4a7c15UL);
                z = unchecked((z ^ (z >> 30)) * 0xbf58476d1ce4e5b9UL);
                z = unchecked((z ^ (z >> 27)) * 0x94d049bb133111ebUL);
                z ^= z >> 31;
                if (z >= limit) return (int)(z % range);
            }
        }
    }
}
