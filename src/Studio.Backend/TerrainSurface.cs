using Studio.Gis;
using Studio.Raster;

namespace Studio.Backend;

/// <summary>Display-only mesh. Sample native cell centres and preserve measured heights and offsets.</summary>
internal sealed class TerrainSurface
{
    internal const int ExportVertices = 1_000_000;
    internal const int PreviewVertices = RasterLimits.PreviewCells;
    internal const int VerticesPerPart = 32768;
    private readonly RasterGrid _grid;
    private readonly RasterWindow _area;
    private readonly int _stride, _rows, _cols;
    private readonly bool[]? _gaps;
    internal readonly double[] Heights;
    internal readonly double[]? Motion, East;

    internal TerrainSurface(RasterGrid grid, RasterWindow area, int budget, bool hasMotion, bool east)
    {
        if (!area.Fits(grid.Height, grid.Width) || budget is < 1 or > ExportVertices)
            throw new ArgumentException("Choose a positive sample budget and a window inside the target grid.");
        _grid = grid;
        _area = area;
        _stride = Stride(area.Height, area.Width, budget);
        _rows = (area.Height - 1) / _stride + 1;
        _cols = (area.Width - 1) / _stride + 1;
        int size = checked(_rows * _cols);
        _gaps = _stride == 1 ? null : new bool[size];
        Heights = Empty(size);
        if (hasMotion) Motion = Empty(size);
        if (east) East = Empty(size);

        static double[] Empty(int count)
        {
            double[] a = new double[count];
            Array.Fill(a, double.NaN);
            return a;
        }
    }

    internal static int Stride(int height, int width, int budget)
    {
        int low = 1, high = Math.Max(height, width);
        while (low < high)
        {
            int step = low + (high - low) / 2;
            if ((1L + (height - 1) / step) * (1L + (width - 1) / step) <= budget) high = step;
            else low = step + 1;
        }
        return low;
    }

    internal static bool Supported(int a, int b, int c, bool gap) => !gap && a >= 0 && b >= 0 && c >= 0;

    internal static (double East, double Height) Adjust(TerrainDisplay display, string? component,
        double height, double value, double horizontal)
    {
        double dx = 0, dz = 0;
        if (display.Movement == TerrainMovement.SignedLift) dz = value;
        if (display.Movement == TerrainMovement.Components)
        {
            if (component == "east") dx = value;
            else { dx = horizontal; dz = value; }
        }
        return (dx / 1000 * display.DisplacementScale,
            height * display.HeightScale + dz / 1000 * display.DisplacementScale);
    }

    internal void Collect(RasterWindow tile, ReadOnlySpan<double> values, double[] dest, CancellationToken token)
    {
        int row = tile.Row - _area.Row, col = tile.Column - _area.Column;
        if (!tile.Fits(_grid.Height, _grid.Width) || row < 0 || col < 0 || row > _area.Height - tile.Height || col > _area.Width - tile.Width ||
            tile.Width * (long)tile.Height != values.Length)
            throw new InvalidDataException("A terrain strip falls outside the selected area.");
        for (int i = 0; i < values.Length; i++)
        {
            if ((i & 8191) == 0) token.ThrowIfCancellationRequested();
            int y = row + i / tile.Width, x = col + i % tile.Width;
            int r = y / _stride, c = x / _stride;
            bool alignedY = y % _stride == 0, alignedX = x % _stride == 0;
            if (alignedY && alignedX) dest[r * _cols + c] = values[i];
            if (_gaps == null || double.IsFinite(values[i])) continue;
            // A skipped native cell on an edge affects both adjacent patches.
            for (int a = alignedY ? r - 1 : r; a <= r; a++)
                for (int b = alignedX ? c - 1 : c; b <= c; b++)
                    if ((uint)a < _rows - 1 && (uint)b < _cols - 1) _gaps[a * _cols + b] = true;
        }
    }

    internal TerrainMesh Build(TerrainInfo source, TerrainOverlay? overlay, TerrainSampling sampling,
        TerrainDisplay display, int projection, double factor, CancellationToken token)
    {
        int n = 0, badDem = 0, badMotion = 0;
        var vertex = new int[Heights.Length];
        for (int i = 0; i < vertex.Length; i++)
        {
            if ((i & 8191) == 0) token.ThrowIfCancellationRequested();
            bool dem = double.IsFinite(Heights[i]);
            bool measured = (Motion == null || double.IsFinite(Motion[i])) && (East == null || double.IsFinite(East[i]));
            if (!dem) badDem++;
            if (!measured) badMotion++;
            vertex[i] = dem && measured ? n++ : -1;
        }
        token.ThrowIfCancellationRequested();
        if (n == 0)
            throw new DomainException("terrain_no_overlap", "No selected samples share valid terrain and observation data.");

        var rows = new int[n];
        var columns = new int[n];
        var xs = new double[n];
        var ys = new double[n];
        var heights = new double[n];
        double[]? values = Motion == null ? null : new double[n], east = East == null ? null : new double[n];
        for (int i = 0; i < vertex.Length; i++)
        {
            if ((i & 8191) == 0) token.ThrowIfCancellationRequested();
            int k = vertex[i];
            if (k < 0) continue;
            rows[k] = _area.Row + (i / _cols) * _stride;
            columns[k] = _area.Column + (i % _cols) * _stride;
            xs[k] = _grid.XFirst + (columns[k] + .5) * _grid.XStep;
            ys[k] = _grid.YFirst + (rows[k] + .5) * _grid.YStep;
            heights[k] = Heights[i];
            if (values != null) values[k] = Motion![i];
            if (east != null) east[k] = East![i];
        }

        using var transform = new SpatialCoordinates(_grid.Epsg, projection);
        transform.Transform(xs, ys, token);
        var (ox, oy) = transform.Transform(_grid.XFirst + (_area.Column + _area.Width / 2d) * _grid.XStep,
            _grid.YFirst + (_area.Row + _area.Height / 2d) * _grid.YStep);
        var frame = new TerrainFrame(projection, ox * factor, oy * factor, factor, projection != _grid.Epsg);
        var xyz = new double[n * 3];
        for (int i = 0; i < n; i++)
        {
            if ((i & 8191) == 0) token.ThrowIfCancellationRequested();
            var (offset, z) = Adjust(display, overlay?.Component, heights[i], values?[i] ?? 0, east?[i] ?? 0);
            double x = (xs[i] - ox) * factor + offset;
            double y = (ys[i] - oy) * factor;
            if (!double.IsFinite(x) || !double.IsFinite(y) || !double.IsFinite(z))
                throw new InvalidDataException("Terrain coordinates overflowed. Reduce the display scales.");
            xyz[3 * i] = x;
            xyz[3 * i + 1] = y;
            xyz[3 * i + 2] = z;
        }

        int length = 0;
        var used = new bool[n];
        bool reverse = Math.Sign(_grid.XStep) == Math.Sign(_grid.YStep);
        void Faces(int[]? destination)
        {
            void Face(int a, int b, int c, bool gap)
            {
                if (!Supported(a, b, c, gap)) return;
                if (destination == null)
                {
                    length += 3;
                    used[a] = used[b] = used[c] = true;
                }
                else
                {
                    destination[length++] = a;
                    destination[length++] = reverse ? c : b;
                    destination[length++] = reverse ? b : c;
                }
            }
            length = 0;
            for (int i = 0; i < vertex.Length - _cols; i++)
            {
                if ((i & 8191) == 0) token.ThrowIfCancellationRequested();
                if (i % _cols == _cols - 1) continue;
                bool gap = _gaps?[i] == true;
                int a = vertex[i], b = vertex[i + _cols], c = vertex[i + 1], d = vertex[i + _cols + 1];
                Face(a, b, c, gap);
                Face(b, d, c, gap);
            }
        }
        Faces(null);
        var triangles = new int[length];
        Faces(triangles);
        var isolated = Enumerable.Range(0, n).Where(i => !used[i]).ToArray();
        var stats = new TerrainStats(n, length / 3, isolated.Length, badDem, badMotion, _gaps?.Count(v => v) ?? 0,
            heights.Min(), heights.Max(), values?.Min(), values?.Max());
        int parts = Math.Max((n - 1) / VerticesPerPart, (length / 3 - 1) / (2 * VerticesPerPart)) + 1;
        var report = new TerrainReport(1, source, overlay, _grid, _area, sampling, _stride, _rows, _cols,
            frame, display, stats, parts);
        return new(report, new(0, 0, 0, 0, rows, columns, xyz, heights, values, east, triangles, isolated));
    }
}
