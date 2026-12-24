using Studio.Raster;
using Studio.Science;

namespace Studio.Backend;

public sealed partial class Studies
{
    private delegate void WriteBlock(int offset, RasterSeries input, double[] values, int[] samples, double[]? errors);

    private sealed record Observation(MapSummary? Summary, Coverage Coverage, bool HasTwoSamples,
        PointReading? Focus, DateOnly[] Dates, DateOnly[] Gaps, MapLayer? Layer, NetworkStatus[]? Network)
    {
        public MapSummary RequireSummary() => Summary ?? throw new InvalidDataException(
            "No cell has enough usable observations for the requested period.");
    }

    private static Observation ObserveMap(Dataset input, Period period, StudyReference? basis, StudyPoint? focus,
        CancellationToken token, Action<ProgressInfo>? progress = null, MintPyReader.ReadBlocks? prepared = null,
        bool retain = false, WriteBlock? write = null, RasterWindow? overview = null)
    {
        token.ThrowIfCancellationRequested();
        var grid = input.Grid;
        var window = SourceWindow(input);
        int? target = focus is null ? null : Index(focus);
        var dates = Displacement.IncludedDates(input.Dates, period);
        if (basis?.Point is { } selected && !new RasterWindow(selected.Row, selected.Column, 1, 1).Fits(grid.Height, grid.Width))
            throw new ArgumentOutOfRangeException(nameof(basis), "Choose a reference cell inside the attached grid.");
        if (overview is null) MapBuilder.CheckCapacity(grid, period.Measure);
        else
        {
            if (retain || focus is not null || !overview.Fits(grid.Height, grid.Width))
                throw new ArgumentException("The overview requires a valid area and streamed results.");
            (grid, window) = SelectedGrid(input, overview);
        }
        progress?.Invoke(new("read", "Checking sources, reference and observation network.", 5));
        var transform = basis?.Point is null ? Unanchored(input, basis) : null;
        var fit = new MapBuilder(grid, window, input.Dates, period, stream: !retain);
        int cells = checked(grid.Height * grid.Width);
        var network = retain ? new NetworkStatus[cells] : null;
        int offset = 0;
        PointReading? reading = null;
        RelativeSeries Reference() => transform ?? throw new InvalidDataException("기준점을 읽지 못했습니다.");
        void SetReference(RasterSeries cell) =>
            transform = new RelativeSeries(input.Dates, input.Component, cell, basis?.Date);
        Datasets.Scan(input, basis?.Point, SetReference, raw =>
        {
            var block = Reference().ApplyToScanBlock(raw, token);
            var result = fit.Append(block, token);
            if (network is not null) block.Network.CopyTo(network, offset);
            write?.Invoke(offset, block, result.Values, result.Samples, result.FitRmseMm);
            if (focus is not null && target is int index && index >= offset && index - offset < block.Network.Length)
            {
                int local = index - offset;
                var sample = Displacement.Sample(block, local / block.Grid.Width, local % block.Grid.Width)
                    with
                { Row = focus.Row, Column = focus.Column };
                int position = result.Start + local;
                reading = new(sample, Finite(result.Values[position]), result.Samples[position],
                    Finite(result.FitRmseMm?[position]));
            }
            offset += block.Network.Length;
            progress?.Invoke(new("fit", "Processing observation blocks.", 5 + (int)(65L * offset / cells)));
        }, token, prepared, overview);
        var gaps = Reference().Gaps(basis?.Date is DateOnly date ? dates.Append(date).Distinct().Order().ToArray() : dates);
        if (target.HasValue && reading is null) throw new InvalidDataException("Selected cell is missing from the scan.");
        var summary = fit.FinishSummary();
        MapLayer? layer = null;
        if (retain && summary is not null)
        {
            var data = fit.Finish();
            layer = new(summary, data.Values, data.Samples, data.FitRmseMm);
        }
        return new(summary, fit.Network, fit.HasTwoSamples, reading, dates, gaps, layer, network);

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

    private static (RasterGrid Grid, RasterWindow Window) SelectedGrid(Dataset source, RasterWindow area)
    {
        var grid = source.Grid;
        var native = SourceWindow(source);
        if (!area.Fits(grid.Height, grid.Width)) throw new ArgumentOutOfRangeException(nameof(area));
        if ((long)area.Width * area.Height > int.MaxValue)
            throw new DomainException("overview_capacity", "Register a smaller raster window.");
        return (grid with
        {
            Height = area.Height,
            Width = area.Width,
            XFirst = grid.XFirst + grid.XStep * area.Column,
            YFirst = grid.YFirst + grid.YStep * area.Row
        }, area with { Row = native.Row + area.Row, Column = native.Column + area.Column });
    }

    private static RasterWindow SourceWindow(Dataset input) =>
        input.Input.Window ?? new RasterWindow(0, 0, input.Grid.Height, input.Grid.Width);
}
