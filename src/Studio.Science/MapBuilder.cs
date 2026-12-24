using Studio.Raster;

namespace Studio.Science;

public sealed class MapCapacityException(long cells, int limit) : InvalidOperationException(
    FormattableString.Invariant($"선택한 영역은 {cells:N0}칸입니다. 이 지도는 {limit:N0}칸까지 계산할 수 있습니다. 영역을 줄여 주세요."));

/// <summary>One fitting implementation for single-window previews and streamed maps.
/// Each cell contributes to the online summary exactly once in row-major order.</summary>
public sealed class MapBuilder
{
    private readonly RasterGrid _grid;
    private readonly RasterWindow _window;
    private readonly DateOnly[] _sourceDates;
    private readonly DateOnly[] _dates;
    private readonly Period _period;
    private readonly int[] _indices;
    private double[] _values;
    private int[] _samples;
    private double[]? _rmse;
    private readonly int _total;
    private readonly bool _stream;
    public bool HasTwoSamples { get; private set; }
    public Coverage Network => new(_counts[(int)NetworkStatus.Connected], _counts[(int)NetworkStatus.Unknown],
        _counts[(int)NetworkStatus.Missing], _counts[(int)NetworkStatus.Disconnected],
        _counts[(int)NetworkStatus.NotApplicable]);
    private readonly int[] _counts = new int[5];
    private string? _component;
    private string? _direction;
    private int _offset;
    private SummaryBuilder _stats;

    // Preserve the map budget, including one Float64 plane of headroom for export.
    public static int MaxCells(Measure measure) =>
        (int)(RasterLimits.DefaultBytes / (sizeof(byte) + sizeof(int) +
            sizeof(double) * (measure == Measure.Velocity ? 3 : 2)));

    public static void CheckCapacity(RasterGrid grid, Measure measure)
    {
        long cells = (long)grid.Width * grid.Height;
        int limit = MaxCells(measure);
        if (cells > limit) throw new MapCapacityException(cells, limit);
    }

    public MapBuilder(RasterGrid grid, RasterWindow window, DateOnly[] dates, Period period, bool stream = false)
    {
        if (grid.Height <= 0 || grid.Width <= 0 || window.Height != grid.Height || window.Width != grid.Width ||
            window.Row < 0 || window.Column < 0 || dates.Length == 0)
            throw new ArgumentException("The map needs a nonempty, matching source window and dates.");
        if (!stream) CheckCapacity(grid, period.Measure);
        _grid = grid;
        _window = window;
        _sourceDates = [.. dates];
        _period = period;
        _indices = Displacement.SelectDates(dates, period);
        _dates = Array.ConvertAll(_indices, i => dates[i]);
        _total = checked(grid.Height * grid.Width);
        _stream = stream;
        int size = stream ? 0 : _total;
        _values = new double[size];
        _samples = new int[size];
        _rmse = period.Measure == Measure.Velocity ? new double[size] : null;
    }

    /// <summary>Buffers returned in streaming mode are borrowed until the next append.</summary>
    public (double[] Values, int[] Samples, double[]? FitRmseMm, int Start) Append(
        RasterSeries series, CancellationToken token = default)
    {
        Displacement.Validate(series);
        var block = series.Window;
        int size = series.Network.Length;
        int column = _offset % _grid.Width;
        token.ThrowIfCancellationRequested();
        var direction = series.PositiveDirection;
        if ((_component != null && series.Component != _component) || !_sourceDates.AsSpan().SequenceEqual(series.Dates) ||
            block.Row - _window.Row != _offset / _grid.Width || block.Column - _window.Column != column ||
            block.Height != series.Grid.Height || block.Width != series.Grid.Width ||
            series.Grid.Epsg != _grid.Epsg || series.Grid.XStep != _grid.XStep || series.Grid.YStep != _grid.YStep ||
            !RasterGrid.SameOrigin(_grid.XFirst, _grid.XStep, _window.Column, column, series.Grid.XFirst) ||
            !RasterGrid.SameOrigin(_grid.YFirst, _grid.YStep, _window.Row, _offset / _grid.Width, series.Grid.YFirst) ||
            column + (long)block.Width > _grid.Width || (block.Height > 1 && block.Width != _grid.Width) ||
            size > _total - _offset)
            throw new InvalidDataException("Map blocks must cover the source window once in row-major order.");
        int start = _stream ? 0 : _offset;
        if (_stream && size > 4 * RasterLimits.PreviewCells)
            throw new ArgumentOutOfRangeException(nameof(series), "The streamed block exceeds the scan buffer.");
        if (_stream && size > _values.Length)
        {
            _values = GC.AllocateUninitializedArray<double>(size);
            _samples = GC.AllocateUninitializedArray<int>(size);
            if (_rmse is not null) _rmse = GC.AllocateUninitializedArray<double>(size);
        }
        var stats = _stats;
        Span<int> counts = stackalloc int[_counts.Length];
        _counts.CopyTo(counts);
        for (int pixel = 0; pixel < size; pixel++)
        {
            if ((pixel & 1023) == 0) token.ThrowIfCancellationRequested();
            counts[(int)series.Network[pixel]]++;
            // The reader excludes these cells for every epoch. They still contribute
            // to network coverage, but no reference or date selection can recover a fit.
            if (series.Network[pixel] is NetworkStatus.Missing or NetworkStatus.Disconnected ||
                series.Exclusions?[pixel] is QualityExclusion.Mask or QualityExclusion.Coherence)
            {
                int index = start + pixel;
                _values[index] = double.NaN;
                _samples[index] = 0;
                if (_rmse is not null) _rmse[index] = double.NaN;
                continue;
            }
            double mm;
            if (_period.Measure == Measure.Velocity)
            {
                var regression = new Trend();
                foreach (int d in _indices)
                {
                    double v = Displacement.At(series, d, pixel);
                    if (double.IsFinite(v)) regression.Add(series.Dates[d], v);
                }
                _samples[start + pixel] = regression.Count;
                mm = regression.Count >= _period.MinimumSamples ? regression.PerYear * 1000 : double.NaN;
                // Residuals describe the fit on the actual observations, never sensor accuracy.
                _rmse![start + pixel] = double.NaN;
                if (double.IsFinite(mm))
                {
                    double squared = 0;
                    foreach (int d in _indices)
                    {
                        double v = Displacement.At(series, d, pixel);
                        if (!double.IsFinite(v)) continue;
                        double error = (v - regression.Predict(series.Dates[d])) * 1000;
                        squared += error * error;
                    }
                    _rmse[start + pixel] = Math.Sqrt(squared / regression.Count);
                }
            }
            else
            {
                double a = Displacement.At(series, _indices[0], pixel);
                double b = Displacement.At(series, _indices[^1], pixel);
                bool single = _period.Measure == Measure.Epoch;
                _samples[start + pixel] = (double.IsFinite(a) ? 1 : 0) + (!single && double.IsFinite(b) ? 1 : 0);
                mm = (single ? a : b - a) * 1000;
            }

            _values[start + pixel] = double.IsFinite(mm) ? mm : double.NaN;
            if (double.IsFinite(mm)) stats.Add(mm);
        }
        _component ??= series.Component;
        _direction ??= direction;
        _stats = stats;
        counts.CopyTo(_counts);
        if (_period.MinimumSamples == 2 && !HasTwoSamples)
            HasTwoSamples = _samples.AsSpan(start, size).Contains(2);
        _offset += size;
        return (_values, _samples, _rmse, start);
    }

    public (MapSummary? Summary, double[] Values, int[] Samples, double[]? FitRmseMm) Finish()
    {
        if (_stream) throw new InvalidOperationException("A streamed map retains only the last block.");
        return (FinishSummary(), _values, _samples, _rmse);
    }

    public MapSummary? FinishSummary()
    {
        if (_offset != _total)
            throw new InvalidDataException("The scan did not cover the full map.");
        if (_stats.Count == 0) return null;
        return new MapSummary(_grid, _component!, _direction!,
            _period.Measure, _period.Measure == Measure.Velocity ? "mm/year" : "mm",
            _dates[0], _dates[^1], _dates, _stats.Count, _total - _stats.Count, _stats.Min, _stats.Max, _stats.Mean, Network);
    }
}
