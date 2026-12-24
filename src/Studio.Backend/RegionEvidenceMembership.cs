using Studio.Gis;
using Studio.Raster;
using Studio.Regions;

namespace Studio.Backend;

public sealed partial class Studies
{
    internal static bool RegionNeighbour(bool queen, int dr, int dc, int block, int otherBlock) =>
        block > 0 && block == otherBlock && dr is >= -1 and <= 1 && dc is >= -1 and <= 1 &&
        (dr != 0 || dc != 0) && (queen || dr == 0 || dc == 0);

    private static RegionEvidenceCell[] LabelWindow(string file, RegionReport report,
        Dictionary<int, SkaterBlock> blocks, RasterWindow area, int[] scope, CancellationToken token)
    {
        var grid = report.Input.Grid;
        var source = SourceWindow(report.Input);
        int top = Math.Max(0, area.Row - 1), left = Math.Max(0, area.Column - 1);
        int bottom = (int)Math.Min(grid.Height, (long)area.Row + area.Height + 1);
        int right = (int)Math.Min(grid.Width, (long)area.Column + area.Width + 1);
        var tile = GeoRaster.ReadWindow(file, new(top, left, bottom - top, right - left), token);
        if (tile.Source.Grid != grid) throw GridChanged();
        long Label(int row, int col)
        {
            if ((uint)row >= grid.Height || (uint)col >= grid.Width) return 0;
            if (tile.Values[(row - top) * tile.Window.Width + col - left] is not double value ||
                value < 0 || value > int.MaxValue * 1000L + Skater.MaximumK || value != Math.Truncate(value))
                throw EvidenceMismatch();
            long label = (long)value;
            if (label > 0 && (!blocks.TryGetValue((int)(label / 1000), out var block) ||
                label % 1000 < 1 || label % 1000 > block.K)) throw EvidenceMismatch();
            return label;
        }

        var cells = new RegionEvidenceCell[scope.Length];
        bool queen = report.Options.Adjacency == Adjacency.Queen;
        for (int i = 0; i < cells.Length; i++)
        {
            if ((i & 4095) == 0) token.ThrowIfCancellationRequested();
            int row = area.Row + i / area.Width, col = area.Column + i % area.Width;
            long label = Label(row, col);
            int block = scope[i];
            int neighbours = 0, inside = 0;
            bool singleton = false;
            if (label > 0)
            {
                if (label / 1000 != block) throw EvidenceMismatch();
                for (int y = -1; y <= 1; y++)
                    for (int x = -1; x <= 1; x++)
                    {
                        long other = Label(row + y, col + x);
                        if (!RegionNeighbour(queen, y, x, block, (int)(other / 1000))) continue;
                        neighbours++;
                        if (label == other) inside++;
                    }
                singleton = blocks[block].GroupSizes[(int)(label % 1000) - 1] == 1;
                if (singleton != (inside == 0)) throw EvidenceMismatch();
            }
            var support = label > 0 ? RegionSupport.Included : block == Boundaries.Wall ? RegionSupport.Wall :
                block == 0 ? RegionSupport.OutsideScope : RegionSupport.UnverifiedExclusion;
            cells[i] = new(row, col, source.Row + row, source.Column + col, label, block, neighbours, inside,
                label > 0 && neighbours == 0, singleton, support, null, null, null);
        }
        return cells;
    }

    private static RegionEvidenceGroup[] WindowGroups(RegionReport report, RegionEvidenceInterval interval,
        Dictionary<int, SkaterBlock> blocks, RegionEvidenceCell[] cells, CancellationToken token)
    {
        var byLabel = new SortedDictionary<long, List<int>>();
        for (int i = 0; i < cells.Length; i++)
        {
            long label = cells[i].Label;
            if (label == 0) continue;
            if (!byLabel.TryGetValue(label, out var group)) byLabel[label] = group = [];
            group.Add(i);
        }
        var grid = report.Input.Grid;
        bool full = cells.Length == (long)grid.Width * grid.Height;
        if (full && byLabel.Count != report.Means!.Length) throw EvidenceMismatch();
        var means = report.Means!.Where(m => byLabel.ContainsKey(m.Label)).ToDictionary(m => m.Label);
        var groups = new List<RegionEvidenceGroup>();
        bool last = report.Options.Objective == CutObjective.Last;
        foreach (var (label, members) in byLabel)
        {
            token.ThrowIfCancellationRequested();
            int block = (int)(label / 1000), number = (int)(label % 1000);
            int size = blocks[block].GroupSizes[number - 1];
            if (members.Count > size || full && members.Count != size || !means.TryGetValue(label, out var mean) ||
                mean.Network.Length != interval.Count || mean.Cuts.Length != (last ? 1 : interval.Count))
                throw EvidenceMismatch();
            groups.Add(new(label, block, number, size, blocks[block].GroupSse[number - 1],
                mean.Network[interval.Index], interval.Cut == null ? null : mean.Cuts[last ? 0 : interval.Index], [.. members]));
        }
        return [.. groups];
    }
}
