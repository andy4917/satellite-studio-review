using System.Text.Json;
using Studio.Gis;
using Studio.MintPy;
using Studio.Raster;
using Studio.Science;

namespace Studio.Backend;

public enum GridOrder { Native, Ascending, Descending, Absolute }
public sealed record CellCursor(string QueryId, double Value, int Row, int Column);
public sealed record GridQuery(RasterWindow? Area = null, int Rows = 128, int Columns = 128,
    GridOrder Order = GridOrder.Native, int Limit = 0, CellCursor? After = null);
public sealed record StudyGrid(Guid ProjectId, Guid DatasetId, Period Period, StudyReference? RelativeTo = null,
    GridQuery? Query = null);
public sealed record RateGrid(VelocityInput Input, SourceFingerprint[] Sources, GridQuery? Query = null);
public sealed record BandGrid(ScalarBand Band, GridQuery? Query = null);
public readonly record struct CellReading(int Row, int Column, double Value, int? Samples, double? FitRmseMm);
public readonly record struct GridBin(long Count, double? Mean, double? Minimum, double? Maximum);
public sealed record GridPage(string QueryId, RasterWindow Area, int Rows, int Columns, string? Unit,
    long Valid, long Missing, GridBin[] Bins, CellReading[] Cells, CellCursor? Next);

public sealed partial class Studies
{
    internal static int BinIndex(int position, int bins, int length) => (int)((long)position * bins / length);

    private readonly record struct PageKey(double Priority, long Index) : IComparable<PageKey>
    {
        public int CompareTo(PageKey other)
        {
            int c = Priority.CompareTo(other.Priority);
            return c == 0 ? Index.CompareTo(other.Index) : c;
        }
    }

    private struct Bin
    {
        internal long N;
        internal double Average, Min, Max;
        internal void Add(double value)
        {
            if (N++ == 0) { Average = Min = Max = value; return; }
            Min = Math.Min(Min, value);
            Max = Math.Max(Max, value);
            double step = value - Average;
            Average = double.IsFinite(step) ? Average + step / N : Average * ((N - 1.0) / N) + value / N;
        }
        internal readonly GridBin Result() => N == 0 ? new(0, null, null, null) : new(N, Average, Min, Max);
    }

    private sealed class PageBuilder
    {
        private readonly int _width, _rows, _cols;
        private readonly RasterWindow _area;
        private readonly GridQuery _settings;
        private readonly string _query;
        private readonly Bin[] _bins;
        private readonly PageKey? _after;
        private readonly PriorityQueue<CellReading, PageKey> _page = new(Comparer<PageKey>.Create((a, b) => b.CompareTo(a)));
        private long _valid;

        internal PageBuilder(int height, int width, GridQuery? selection, object basis)
        {
            _width = width;
            _settings = selection ?? new();
            _area = _settings.Area ?? new(0, 0, height, width);
            if (!_area.Fits(height, width) || _settings.Rows is < 1 or > 512 ||
                _settings.Columns is < 1 or > 512 || _settings.Limit is < 0 or > 4096)
                throw new ArgumentException("Choose an area within the grid, up to 512×512 bins and 4096 cells per page.");
            _rows = Math.Min(_settings.Rows, _area.Height);
            _cols = Math.Min(_settings.Columns, _area.Width);
            _bins = new Bin[_rows * _cols];
            _query = Hash(JsonSerializer.SerializeToUtf8Bytes(new { basis, area = _area, _settings.Order }, StudioJson.Options));
            if (_settings.After is { } cursor)
            {
                if (_settings.Limit == 0 || cursor.QueryId != _query || !Contains(cursor.Row, cursor.Column) ||
                    !double.IsFinite(cursor.Value))
                    throw new DomainException("cursor_changed", "Start a new page after changing the source, order or selection.");
                _after = Key(cursor.Row, cursor.Column, cursor.Value);
            }
        }

        internal RasterWindow Area => _area;
        private bool Contains(int row, int col) => row >= _area.Row && col >= _area.Column &&
            row < _area.Row + _area.Height && col < _area.Column + _area.Width;

        private PageKey Key(int row, int col, double value) => new(_settings.Order switch
        {
            GridOrder.Native => 0,
            GridOrder.Ascending => value,
            GridOrder.Descending => -value,
            GridOrder.Absolute => -Math.Abs(value),
            _ => throw new ArgumentException("Invalid sort order.")
        }, (long)row * _width + col);

        internal void Add(int row, int col, double value, int? samples = null, double? error = null)
        {
            if (!Contains(row, col) || !double.IsFinite(value)) return;
            _valid++;
            int y = BinIndex(row - _area.Row, _rows, _area.Height);
            int x = BinIndex(col - _area.Column, _cols, _area.Width);
            _bins[y * _cols + x].Add(value);
            if (_settings.Limit == 0) return;
            var key = Key(row, col, value);
            if (_after is { } lower && key.CompareTo(lower) <= 0) return;
            if (_page.Count > _settings.Limit && _page.TryPeek(out _, out var worst))
            {
                if (key.CompareTo(worst) >= 0) return;
                _page.Dequeue();
            }
            _page.Enqueue(new(row, col, value, samples, error is double e && double.IsFinite(e) ? e : null), key);
        }

        internal void Add(RasterWindow window, ReadOnlySpan<double> values, CancellationToken token)
        {
            if ((long)window.Height * window.Width != values.Length)
                throw new InvalidDataException("Raster block size does not match its window.");
            for (int i = 0; i < values.Length; i++)
            {
                if ((i & 4095) == 0) token.ThrowIfCancellationRequested();
                Add(window.Row + i / window.Width, window.Column + i % window.Width, values[i]);
            }
        }

        internal GridPage Finish(string? unit)
        {
            bool more = _page.Count > _settings.Limit;
            if (more) _page.Dequeue();
            var rows = new CellReading[_page.Count];
            while (_page.Count != 0) rows[_page.Count - 1] = _page.Dequeue();
            return new(_query, _area, _rows, _cols, unit, _valid, (long)_area.Width * _area.Height - _valid,
                Array.ConvertAll(_bins, b => b.Result()), rows,
                more ? new(_query, rows[^1].Value, rows[^1].Row, rows[^1].Column) : null);
        }
    }

    public GridPage Overview(StudyGrid query, CancellationToken token)
    {
        var data = store.Find(query.ProjectId, query.DatasetId);
        var grid = data.Grid;
        var page = new PageBuilder(grid.Height, grid.Width, query.Query,
            new { query.ProjectId, query.DatasetId, query.Period, query.RelativeTo, data.Sources, data.Input });
        var area = page.Area;
        ObserveMap(data, query.Period, query.RelativeTo, null, token, overview: area, write: (offset, block, values, samples, errors) =>
        {
            for (int i = 0; i < block.Network.Length; i++)
            {
                if ((i & 4095) == 0) token.ThrowIfCancellationRequested();
                page.Add(area.Row + (offset + i) / area.Width, area.Column + (offset + i) % area.Width,
                    values[i], samples[i], errors?[i]);
            }
        });
        return page.Finish(query.Period.Measure == Measure.Velocity ? "mm/year" : "mm");
    }

    public static GridPage Overview(BandGrid query, CancellationToken token)
    {
        if (string.IsNullOrWhiteSpace(query.Band.SourceVersion)) throw new ArgumentException("Inspect the band first.");
        GridPage? result = null;
        ScalarBands.VisitBuffered(query.Band, (info, read) =>
        {
            var page = new PageBuilder(info.Grid.Height, info.Grid.Width, query.Query, new { query.Band, info });
            foreach (var window in Windows(page.Area)) page.Add(window, read(window).Span, token);
            result = page.Finish(info.Unit);
        }, token);
        return result!;
    }

    public static GridPage Overview(RateGrid query, CancellationToken token)
    {
        GridPage? result = null;
        var input = LocalRate(query.Input);
        VelocityReader.VisitValues(input, query.Sources, (info, read) =>
        {
            var page = new PageBuilder(info.Grid.Height, info.Grid.Width, query.Query, new { input, query.Sources });
            foreach (var window in Windows(page.Area)) page.Add(window, read(window).Span, token);
            result = page.Finish("mm/year");
        }, token, GeoRaster.CoordinateUnit);
        return result!;
    }

    internal static VelocityInput LocalRate(VelocityInput input) => input with
    {
        Path = LocalPaths.Absolute(input.Path),
        MaskPath = input.MaskPath is null ? null : LocalPaths.Absolute(input.MaskPath),
        CoherencePath = input.CoherencePath is null ? null : LocalPaths.Absolute(input.CoherencePath)
    };

    private static IEnumerable<RasterWindow> Windows(RasterWindow area)
    {
        int bottom = area.Row + area.Height, right = area.Column + area.Width;
        for (int row = area.Row; row < bottom;)
        {
            int height = Math.Min(256, bottom - row);
            for (int col = area.Column; col < right;)
            {
                int width = Math.Min(256, right - col);
                yield return new(row, col, height, width);
                col += width;
            }
            row += height;
        }
    }
}
