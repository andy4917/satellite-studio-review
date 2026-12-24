using Studio.Raster;

namespace Studio.Science;

/// <summary>
/// A point is a spatial reference at each acquisition. A date is a constant
/// temporal offset for each pixel. Both choices are explicit, never interpolated.
/// </summary>
public sealed class RelativeSeries
{
    private readonly DateOnly[] _dates;
    private readonly double[]? _point;
    private readonly string _component;
    private readonly int? _origin;

    public RelativeSeries(DateOnly[] dates, string component, RasterSeries? point, DateOnly? date)
    {
        _dates = [.. dates];
        _component = component;
        _origin = date is null ? null : Displacement.RequireDate(dates, date.Value);
        if (point is null) return;
        Displacement.Validate(point);
        if (point.Network.Length != 1 || !_dates.SequenceEqual(point.Dates) || point.Component != component)
            throw new ArgumentException("Use one reference cell from the same component and acquisitions.");
        _point = new double[_dates.Length];
        for (int i = 0; i < _dates.Length; i++)
            _point[i] = Displacement.At(point, i, 0);
    }

    public DateOnly[] Gaps(DateOnly[] selected) => _point is null ? [] : selected
        .Where(date => !double.IsFinite(_point[Displacement.RequireDate(_dates, date)]))
        .ToArray();

    /// <summary>The input block remains unchanged. Missing reference observations
    /// propagate to every dependent value, including the chosen reference cell.</summary>
    public RasterSeries Apply(RasterSeries source, CancellationToken token = default) =>
        Apply(source, reuse: false, token);

    /// <summary>Consumes a scan block whose samples will be overwritten by the next read.
    /// Read the original temporal reference plane until the last iteration.</summary>
    public RasterSeries ApplyToScanBlock(RasterSeries source, CancellationToken token) =>
        Apply(source, reuse: true, token);

    internal static int Epoch(int step, int last, int? origin) =>
        origin is not int date ? step : step == last ? date : step < date ? step : step + 1;

    private RasterSeries Apply(RasterSeries source, bool reuse, CancellationToken token)
    {
        token.ThrowIfCancellationRequested();
        Displacement.Validate(source);
        if (source.Component != _component || !source.Dates.AsSpan().SequenceEqual(_dates))
            throw new InvalidDataException("Reference and observation axes differ.");
        if (_point is null && _origin is null) return source;

        // An entirely filtered block already contains NaN at every epoch.
        // Retain the scan buffer rather than allocating another cube of NaNs.
        if (source.Exclusions is { } quality && !quality.AsSpan().Contains(QualityExclusion.None))
            return source with { Reference = null };

        var values = reuse ? source.ValuesMeters : GC.AllocateUninitializedArray<double>(source.ValuesMeters.Length);
        int size = source.Network.Length;
        for (int step = 0; step < _dates.Length; step++)
        {
            token.ThrowIfCancellationRequested();
            int epoch = reuse ? Epoch(step, _dates.Length - 1, _origin) : step;
            for (int cell = 0; cell < size; cell++)
            {
                if ((cell & 4095) == 0) token.ThrowIfCancellationRequested();
                double relative = Displacement.At(source, epoch, cell) - (_point?[epoch] ?? 0);
                if (_origin is int origin)
                    relative -= Displacement.At(source, origin, cell) - (_point?[origin] ?? 0);
                values[epoch * size + cell] = double.IsFinite(relative) ? relative : double.NaN;
            }
        }
        // The caller reports the original reference and any overrides separately.
        return source with { ValuesMeters = values, Reference = null };
    }
}
