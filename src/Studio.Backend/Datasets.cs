using Studio.MintPy;
using Studio.Raster;
using Studio.Science;

namespace Studio.Backend;

public sealed record AttachDataset(Guid ProjectId, long ExpectedRevision, Guid DatasetId, DatasetInput Input);
public sealed record ImportProject(Guid ProjectId, string Name, Guid DatasetId, DatasetInput Input);
public sealed record RelinkDataset(Guid ProjectId, long ExpectedRevision, Guid DatasetId,
    string Path, string? MaskPath = null, string? CoherencePath = null);
public sealed record DatasetKey(Guid ProjectId, Guid DatasetId);
public sealed record ProfileRequest(Guid ProjectId, Guid DatasetId, StudyPoint[] Points,
    StudyReference? RelativeTo = null);

public sealed class Datasets(Workspace store)
{
    public Project Import(ImportProject request, CancellationToken token)
    {
        Workspace.RequireId(request.ProjectId);
        Workspace.RequireId(request.DatasetId);
        var item = Inspect(request.DatasetId, request.Input, token);
        return store.Create(request.ProjectId, request.Name, item, token);
    }

    public Project Relink(RelinkDataset request, CancellationToken token)
    {
        var stored = store.Find(request.ProjectId, request.DatasetId);
        var input = stored.Input with
        {
            Path = request.Path,
            MaskPath = request.MaskPath ?? stored.Input.MaskPath,
            CoherencePath = request.CoherencePath ?? stored.Input.CoherencePath
        };
        var candidate = Inspect(stored.Id, input, token);
        if (candidate.Grid != stored.Grid || !stored.Dates.SequenceEqual(candidate.Dates) ||
            stored.Reference != candidate.Reference || stored.Component != candidate.Component ||
            stored.PositiveDirection != candidate.PositiveDirection || stored.SourceUnit != candidate.SourceUnit ||
            !stored.Sources.Select(s => (s.Size, s.Sha256)).SequenceEqual(candidate.Sources.Select(s => (s.Size, s.Sha256))) ||
            Studies.Evidence(stored) != Studies.Evidence(candidate))
            throw new DomainException("source_changed", "The new files do not match the original observations.");
        return store.ReplaceDataset(new(request.ProjectId, request.ExpectedRevision, request.DatasetId),
            candidate with { AddedUtc = stored.AddedUtc }, token);
    }

    public Project Attach(AttachDataset command, CancellationToken token = default)
    {
        Workspace.RequireId(command.DatasetId);
        var project = store.Open(command.ProjectId);
        if (project.Revision != command.ExpectedRevision && !project.Datasets.Any(d => d.Id == command.DatasetId))
            throw new DomainException("revision_conflict", "Reload the project before changing its inputs.", true);
        var item = Inspect(command.DatasetId, command.Input, token);
        return store.Register(command.ProjectId, command.ExpectedRevision, item, token);
    }

    private static Dataset Inspect(Guid datasetId, DatasetInput selection, CancellationToken token)
    {
        var input = Normalise(selection);
        var scan = MintPyReader.Scan(input.Path, Options(input), cancellationToken: token);
        token.ThrowIfCancellationRequested();
        return FromScan(datasetId, input, scan);
    }

    private static Dataset FromScan(Guid datasetId, DatasetInput input, RasterScan scan)
    {
        var series = scan.Native;
        return new Dataset(datasetId, DateTimeOffset.UtcNow, input, scan.Grid, series.Dates,
            series.Component, series.PositiveDirection, series.SourceUnit, series.Reference, scan.Sources);
    }

    internal static T WithScan<T>(Guid id, DatasetInput selection, Func<Dataset, MintPyReader.ReadBlocks, T> consume,
        CancellationToken token)
    {
        var input = Normalise(selection);
        return MintPyReader.WithScan(input.Path, Options(input) with { CaptureExclusions = true },
            (scan, run) => consume(FromScan(id, input, scan), run), token);
    }

    public static RasterSeries Read(Dataset snapshot, CancellationToken token)
        => Read(snapshot, new(0, 0, snapshot.Grid.Height, snapshot.Grid.Width), token);

    internal static RasterSeries Read(Dataset snapshot, RasterWindow relative, CancellationToken token)
    {
        RasterSeries? result = null;
        VisitWindows(snapshot, [relative], (_, series) => result = series, token);
        return result ?? throw new InvalidDataException("요청한 영역을 읽지 못했습니다.");
    }

    private static void CheckWindow(Dataset snapshot, RasterWindow relative, RasterSeries series)
    {
        var input = snapshot.Input;
        var grid = snapshot.Grid;
        bool whole = relative.Width == grid.Width && relative.Height == grid.Height;
        if ((whole && series.Grid != grid) || !snapshot.Sources.SequenceEqual(series.Sources) ||
            series.Grid.Epsg != grid.Epsg ||
            series.Grid.XStep != grid.XStep || series.Grid.YStep != grid.YStep ||
            !RasterGrid.SameOrigin(grid.XFirst, grid.XStep, input.Window?.Column ?? 0, relative.Column, series.Grid.XFirst) ||
            !RasterGrid.SameOrigin(grid.YFirst, grid.YStep, input.Window?.Row ?? 0, relative.Row, series.Grid.YFirst) ||
            !snapshot.Dates.SequenceEqual(series.Dates) || snapshot.Component != series.Component ||
            snapshot.SourceUnit != series.SourceUnit || snapshot.Reference != series.Reference)
            throw new SourceChangedException(snapshot.Input.Path);
    }

    public const int MaximumProfilePoints = 4096;
    public const int MaximumProfileSamples = 1024 * 1024;

    public PixelSeries[] Profiles(ProfileRequest request, CancellationToken token)
    {
        var snapshot = store.Find(request.ProjectId, request.DatasetId);
        var points = request.Points;
        if (points.Length is < 1 or > MaximumProfilePoints || points.Any(point => point is null) ||
            points.LongLength * snapshot.Dates.Length > MaximumProfileSamples)
            throw new ArgumentException($"Choose 1–{MaximumProfilePoints} cells and at most {MaximumProfileSamples} samples.");
        // Read adjacent cells together, without fetching gaps in a sparse profile.
        // Group only the I/O. Return duplicates and reversed paths in caller order.
        var cells = Enumerable.Range(0, points.Length).GroupBy(i => points[i])
            .OrderBy(g => g.Key.Row).ThenBy(g => g.Key.Column).ToArray();
        var windows = new List<RasterWindow>();
        foreach (var group in cells)
        {
            var point = group.Key;
            if (windows.Count > 0 && windows[^1].CanAppendCell(point.Row, point.Column))
                windows[^1] = windows[^1] with { Width = windows[^1].Width + 1 };
            else
                windows.Add(new(point.Row, point.Column, 1, 1));
        }
        var result = new PixelSeries[points.Length];
        int next = 0;
        if (request.RelativeTo is null)
            VisitWindows(snapshot, windows, Collect, token);
        else
            Studies.VisitWithReference(snapshot, request.RelativeTo, windows,
                (index, line, basis) => Collect(index, basis.Apply(line, token)), token);
        return result;

        void Collect(int _, RasterSeries line)
        {
            for (int column = 0; column < line.Grid.Width; column++)
            {
                token.ThrowIfCancellationRequested();
                var group = cells[next++];
                var series = Displacement.Sample(line, 0, column) with
                {
                    Row = group.Key.Row,
                    Column = group.Key.Column,
                    X = line.ColumnCenter(column)
                };
                foreach (var index in group) result[index] = series;
            }
        }
    }

    internal static void VisitWindows(Dataset snapshot, IReadOnlyList<RasterWindow> windows,
        Action<int, RasterSeries> consume, CancellationToken token, bool captureExclusions = false)
    {
        var grid = snapshot.Grid;
        foreach (var w in windows)
            if (!w.Fits(grid.Height, grid.Width))
                throw new ArgumentOutOfRangeException(nameof(windows), "등록한 격자 안의 영역을 선택하세요.");
        var input = Normalise(snapshot.Input);
        var options = Options(input) with { CaptureExclusions = captureExclusions };
        MintPyReader.VisitWindows(input.Path, options, windows, (i, block) =>
        {
            CheckWindow(snapshot, windows[i], block);
            consume(i, block);
        }, token);
    }

    public Dataset Verify(DatasetKey key, CancellationToken token)
    {
        var snapshot = store.Find(key.ProjectId, key.DatasetId);
        MintPyReader.VerifySources(snapshot.Sources, token);
        return snapshot;
    }

    public PixelSeries Sample(DatasetKey key, int row, int column, CancellationToken token)
    {
        var snapshot = store.Find(key.ProjectId, key.DatasetId);
        var cell = Read(snapshot, new(row, column, 1, 1), token);
        return Displacement.Sample(cell, 0, 0) with { Row = row, Column = column };
    }

    private static DatasetInput Normalise(DatasetInput input) => input with
    {
        Path = LocalPaths.Absolute(input.Path),
        MaskPath = input.MaskPath is null ? null : LocalPaths.Absolute(input.MaskPath),
        CoherencePath = input.CoherencePath is null ? null : LocalPaths.Absolute(input.CoherencePath)
    };

    private static RasterReadOptions Options(DatasetInput input) =>
        new(input.Dataset, input.Window, input.MaskPath, input.CoherencePath, input.CoherenceThreshold)
        { CoordinateUnit = Gis.GeoRaster.CoordinateUnit, ReadNetwork = input.ReadNetwork };

    internal static void Scan(Dataset snapshot, StudyPoint? point, Action<RasterSeries> setReference,
        Action<RasterSeries> consume, CancellationToken token, MintPyReader.ReadBlocks? prepared, RasterWindow? area = null,
        long maxBytes = RasterLimits.DefaultBytes)
    {
        if (maxBytes is <= 0 or > RasterLimits.DefaultBytes ||
            prepared is not null && maxBytes != RasterLimits.DefaultBytes)
            throw new ArgumentOutOfRangeException(nameof(maxBytes), "Use a valid scan budget before opening the raster.");
        var input = Normalise(snapshot.Input);
        (int, int, Action<RasterSeries>)? reference = point is null ? null : (point.Row, point.Column, cell =>
        {
            CheckWindow(snapshot, new(point.Row, point.Column, 1, 1), cell);
            setReference(cell);
        }
        );
        void Accept(RasterSeries block)
        {
            if (!snapshot.Sources.SequenceEqual(block.Sources) || !snapshot.Dates.SequenceEqual(block.Dates) ||
                snapshot.Component != block.Component || snapshot.SourceUnit != block.SourceUnit ||
                snapshot.Reference != block.Reference)
                throw new SourceChangedException(input.Path);
            consume(block);
        }
        if (prepared is not null && area is not null) throw new ArgumentException("A prepared scan already has a fixed area.");
        var scan = prepared is null
            ? MintPyReader.Scan(input.Path, Options(input) with { CaptureExclusions = true, MaxBytes = maxBytes },
                reference, Accept, token, area)
            : prepared(reference, Accept);
        if (scan.Grid != snapshot.Grid || !snapshot.Sources.SequenceEqual(scan.Sources))
            throw new SourceChangedException(input.Path);
    }
}
