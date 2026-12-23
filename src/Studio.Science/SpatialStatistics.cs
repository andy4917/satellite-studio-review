using Studio.Raster;

namespace Studio.Science;

public enum Adjacency { Rook, Queen }
public enum Weights { Binary, RowStandardised }
public sealed record MoranResult(
    double Index, double NullExpectation, int Cells, int Isolated, long DirectedLinks,
    double TotalWeight, Adjacency Neighbours, Weights Weights, string Unit);

/// <summary>Global Moran's I on the native lattice. Islands remain in n with a zero spatial lag.</summary>
public static class SpatialStatistics
{
    public static MoranResult Moran(MapLayer layer, Adjacency neighbours, Weights weights,
        CancellationToken token = default)
    {
        if (!Enum.IsDefined(neighbours) || !Enum.IsDefined(weights))
            throw new ArgumentException("Unknown neighbourhood or weight convention.");
        var grid = layer.Summary.Grid;
        var values = layer.Values;
        if (values.Length != (long)grid.Width * grid.Height)
            throw new InvalidDataException("Map dimensions do not match the values.");
        var stats = new SummaryBuilder();
        foreach (double value in values)
            if (double.IsFinite(value)) stats.Add(value);
        if (stats.Count < 3 || stats.Min == stats.Max)
            throw new InvalidDataException("Moran's I requires three or more usable cells and nonconstant values.");

        double numerator = 0, denominator = 0, total = 0;
        long directed = 0;
        int islands = 0;
        for (int i = 0; i < values.Length; i++)
        {
            if ((i & 1023) == 0) token.ThrowIfCancellationRequested();
            if (!double.IsFinite(values[i])) continue;
            double centre = values[i] - stats.Mean;
            denominator += centre * centre;
            int row = i / grid.Width, column = i % grid.Width;
            int degree = 0;
            double lag = 0;
            for (int dy = -1; dy <= 1; dy++)
                for (int dx = -1; dx <= 1; dx++)
                {
                    if ((dx == 0 && dy == 0) || (neighbours == Adjacency.Rook && dx != 0 && dy != 0)) continue;
                    if ((uint)(row + dy) >= grid.Height || (uint)(column + dx) >= grid.Width) continue;
                    double other = values[(row + dy) * grid.Width + column + dx];
                    if (!double.IsFinite(other)) continue;
                    lag += other - stats.Mean;
                    degree++;
                }

            if (degree == 0) { islands++; continue; }
            directed += degree;
            double scale = weights == Weights.RowStandardised ? 1d / degree : 1;
            total += degree * scale;
            numerator += centre * lag * scale;
        }

        if (total == 0) throw new InvalidDataException("No adjacent valid cells.");
        double index = stats.Count / total * numerator / denominator;
        if (!double.IsFinite(index)) throw new InvalidDataException("Moran's I is numerically undefined.");
        return new(index, -1d / (stats.Count - 1), stats.Count, islands, directed, total,
            neighbours, weights, layer.Summary.Unit);
    }
}
