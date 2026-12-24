using Studio.Raster;
using Studio.Science;

namespace Studio.Backend;

public sealed partial class Studies
{
    private sealed record Observation(MapSummary? Summary, double[] Values, int[] Samples, double[]? FitRmseMm,
        NetworkStatus[] Network, PointReading? Focus, DateOnly[] Dates, DateOnly[] Gaps)
    {
        public MapLayer RequireMap() => new(Summary ?? throw new InvalidDataException(
            "No cell has enough usable observations for the requested period."), Values, Samples, FitRmseMm);
    }

    private static Observation ObserveMap(Dataset input, Period period, StudyReference? basis, StudyPoint? focus,
        CancellationToken token, Action<ProgressInfo>? progress = null, MintPyReader.ReadBlocks? prepared = null)
    {
        token.ThrowIfCancellationRequested();
        var grid = input.Grid;
        var window = SourceWindow(input);
        int? target = focus is null ? null : Index(focus);
        var dates = Displacement.IncludedDates(input.Dates, period);
        if (basis?.Point is { } selected) Index(selected);
        MapBuilder.CheckCapacity(grid, period.Measure);
        progress?.Invoke(new("read", "Checking sources, reference and observation network.", 5));
        var transform = basis?.Point is null ? Unanchored(input, basis) : null;
        var fit = new MapBuilder(grid, window, input.Dates, period);
        var network = new NetworkStatus[checked(grid.Height * grid.Width)];
        int offset = 0;
        PixelSeries? sample = null;
        RelativeSeries Reference() => transform ?? throw new InvalidDataException("기준점을 읽지 못했습니다.");
        void SetReference(RasterSeries cell) =>
            transform = new RelativeSeries(input.Dates, input.Component, cell, basis?.Date);
        Datasets.Scan(input, basis?.Point, SetReference, raw =>
        {
            var block = Reference().ApplyToScanBlock(raw, token);
            fit.Append(block, token);
            block.Network.CopyTo(network, offset);
            if (focus is not null && target is int index && index >= offset && index - offset < block.Network.Length)
            {
                int local = index - offset;
                sample = Displacement.Sample(block, local / block.Grid.Width, local % block.Grid.Width)
                    with
                { Row = focus.Row, Column = focus.Column };
            }
            offset += block.Network.Length;
            progress?.Invoke(new("fit", "Processing observation blocks.", 5 + (int)(65L * offset / network.Length)));
        }, token, prepared);
        var gaps = Reference().Gaps(basis?.Date is DateOnly date ? dates.Append(date).Distinct().Order().ToArray() : dates);
        var result = fit.Finish();
        PointReading? reading = target is int i
            ? new(sample ?? throw new InvalidDataException("Selected cell is missing from the scan."),
                Finite(result.Values[i]), result.Samples[i], Finite(result.FitRmseMm?[i]))
            : null;
        return new(result.Summary, result.Values, result.Samples, result.FitRmseMm, network, reading, dates, gaps);

        int Index(StudyPoint cell)
        {
            if ((uint)cell.Row >= grid.Height || (uint)cell.Column >= grid.Width)
                throw new ArgumentOutOfRangeException(nameof(cell), "Choose a cell inside the attached grid.");
            return checked(cell.Row * grid.Width + cell.Column);
        }
        static double? Finite(double? value) => value.HasValue && double.IsFinite(value.Value) ? value : null;
    }

    private static RelativeSeries Unanchored(Dataset input, StudyReference? basis)
    {
        if (basis is { Point: null, Date: null })
            throw new ArgumentException("기준점이나 기준일을 지정하거나 원본 기준을 선택하세요.");
        return new RelativeSeries(input.Dates, input.Component, null, basis?.Date);
    }

    // The reference and the requested windows must see the same files. Read them in order
    // under one lease, including the final source check, even when the anchor is off screen.
    internal static void VisitWithReference(Dataset input, StudyReference? basis, IReadOnlyList<RasterWindow> windows,
        Action<int, RasterSeries, RelativeSeries> consume, CancellationToken token, bool captureExclusions = false)
    {
        if (basis?.Point is not { } point)
        {
            var original = Unanchored(input, basis);
            Datasets.VisitWindows(input, windows, (i, block) => consume(i, block, original), token, captureExclusions);
            return;
        }

        RelativeSeries? transform = null;
        Datasets.VisitWindows(input, [new(point.Row, point.Column, 1, 1), .. windows], (i, block) =>
        {
            if (i == 0)
                transform = new RelativeSeries(input.Dates, input.Component, block, basis.Date);
            else
                consume(i - 1, block, transform ?? throw new InvalidDataException("기준점이 먼저 읽히지 않았습니다."));
        }, token, captureExclusions);
    }

    private static RasterWindow SourceWindow(Dataset input) =>
        input.Input.Window ?? new RasterWindow(0, 0, input.Grid.Height, input.Grid.Width);
}
