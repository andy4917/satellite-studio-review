using System.Text.Json;
using Studio.MintPy;
using Studio.Raster;
using Studio.Science;

namespace Studio.Backend;

public sealed record AttachDataset(Guid ProjectId, long ExpectedRevision, Guid DatasetId, DatasetInput Input);
public sealed record DatasetKey(Guid ProjectId, Guid DatasetId);
public sealed record ProfileRequest(Guid ProjectId, Guid DatasetId, StudyPoint[] Points);
public sealed record LegacyProduct(string Path, string Scope, string? RunId);
public sealed record LegacyInventory(string Name, string Module, string? ApplicationVersion, LegacyProduct[] Products);

public sealed class Datasets(Workspace store)
{
    public Project Attach(AttachDataset command, CancellationToken token = default)
    {
        Workspace.RequireId(command.DatasetId);
        var project = store.Open(command.ProjectId);
        if (project.Revision != command.ExpectedRevision && !project.Datasets.Any(d => d.Id == command.DatasetId))
            throw new DomainException("revision_conflict", "Reload the project before changing its inputs.", true);
        var item = Inspect(command.DatasetId, command.Input, token);
        return store.Register(command.ProjectId, command.ExpectedRevision, item);
    }

    private static Dataset Inspect(Guid datasetId, DatasetInput selection, CancellationToken token)
    {
        var input = Normalise(selection);
        // Inspect the complete selection before committing it. A readable footprint with
        // no usable samples can be explored, but StudyPolicy still blocks publication.
        var scan = MintPyReader.Scan(input.Path, Options(input), cancellationToken: token);
        var series = scan.Native;
        token.ThrowIfCancellationRequested();
        return new Dataset(datasetId, DateTimeOffset.UtcNow, input, scan.Grid, series.Dates,
            series.Component, series.PositiveDirection, series.SourceUnit, series.Reference, scan.Sources);
    }

    /// <summary>For a local plan the subsequent fit checks every cell. Establish the source
    /// identity and native pixel origin here without decoding the entire cube twice.</summary>
    internal static Dataset ForPlanning(Guid id, DatasetInput selection, CancellationToken token)
    {
        var input = Normalise(selection);
        var native = MintPyReader.Inspect(input.Path, input.Dataset, token, Gis.GeoRaster.CoordinateUnit).Grid;
        var area = input.Window ?? new RasterWindow(0, 0, native.Height, native.Width);
        if (!area.Fits(native.Height, native.Width))
            throw new ArgumentOutOfRangeException(nameof(selection), "원본 격자 안의 영역을 선택하세요.");
        var cell = Load(input with { Window = area with { Height = 1, Width = 1 } }, token);
        var grid = cell.Grid with { Height = area.Height, Width = area.Width };
        return new Dataset(id, DateTimeOffset.UtcNow, input, grid, cell.Dates, cell.Component,
            cell.PositiveDirection, cell.SourceUnit, cell.Reference, cell.Sources);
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
        VisitWindows(snapshot, windows, (_, line) =>
        {
            for (int column = 0; column < line.Grid.Width; column++)
            {
                token.ThrowIfCancellationRequested();
                var group = cells[next++];
                var series = Displacement.Sample(line, 0, column) with
                {
                    Row = group.Key.Row, Column = group.Key.Column, X = line.ColumnCenter(column)
                };
                foreach (var index in group) result[index] = series;
            }
        }, token);
        return result;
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
        { CoordinateUnit = Gis.GeoRaster.CoordinateUnit };

    private static RasterSeries Load(DatasetInput input, CancellationToken token) =>
        MintPyReader.Read(input.Path, Options(input), token);

    internal static void Scan(Dataset snapshot, StudyPoint? point, Action<RasterSeries> setReference,
        Action<RasterSeries> consume, CancellationToken token)
    {
        var input = Normalise(snapshot.Input);
        (int, int, Action<RasterSeries>)? reference = point is null ? null : (point.Row, point.Column, cell =>
        {
            CheckWindow(snapshot, new(point.Row, point.Column, 1, 1), cell);
            setReference(cell);
        });
        var options = Options(input) with { CaptureExclusions = true };
        var scan = MintPyReader.Scan(input.Path, options, reference, block =>
        {
            if (!snapshot.Sources.SequenceEqual(block.Sources) || !snapshot.Dates.SequenceEqual(block.Dates) ||
                snapshot.Component != block.Component || snapshot.SourceUnit != block.SourceUnit ||
                snapshot.Reference != block.Reference)
                throw new SourceChangedException(input.Path);
            consume(block);
        }, token);
        if (scan.Grid != snapshot.Grid || !snapshot.Sources.SequenceEqual(scan.Sources))
            throw new SourceChangedException(input.Path);
    }

    /// <summary>List the records only. Never execute a legacy engine or open a referenced external file.</summary>
    public static LegacyInventory InspectLegacy(string path)
    {
        string input = LocalPaths.Absolute(path);
        if (Directory.Exists(input)) input = Path.Combine(input, "project.json");
        var document = StudioJson.Read<JsonElement>(input);
        if (document.ValueKind != JsonValueKind.Object ||
            !document.TryGetProperty("schema_version", out var version) || version.ValueKind != JsonValueKind.Number ||
            !version.TryGetInt32(out int schema) || schema != 1 ||
            !document.TryGetProperty("results", out var results) || results.ValueKind != JsonValueKind.Array)
            throw new InvalidDataException("Expected a V11 project.json with schema_version 1.");
        var module = StringValue(document, "module") ?? "insar";
        if (module is not ("insar" or "nisar" or "moran"))
            throw new InvalidDataException("Unsupported legacy module.");
        List<LegacyProduct> entries = [];
        foreach (var item in results.EnumerateArray())
        {
            if (item.ValueKind != JsonValueKind.Object || !item.TryGetProperty("location", out var location))
                throw new InvalidDataException("Missing legacy result location.");
            string? relative = StringValue(location, "path");
            string? scope = StringValue(location, "scope");
            if (string.IsNullOrWhiteSpace(relative) || scope is not ("project" or "external"))
                throw new InvalidDataException("Invalid legacy location.");
            if (scope == "project")
            {
                if (Path.IsPathRooted(relative) || relative.Contains(':') ||
                    relative.Replace('\\', '/').Split('/').Any(part => part is ".." or "."))
                    throw new InvalidDataException("Invalid project-relative location.");
                relative = Path.GetFullPath(relative, Path.GetDirectoryName(input)!);
            }
            else if (!Path.IsPathFullyQualified(relative))
                throw new InvalidDataException("Expected an absolute external location.");
            entries.Add(new(relative, scope, StringValue(item, "run_id")));
        }

        return new(StringValue(document, "name") ?? throw new InvalidDataException("Missing project name."),
            module, StringValue(document, "application_version"), entries.ToArray());
    }

    private static string? StringValue(JsonElement item, string name) =>
        item.ValueKind == JsonValueKind.Object && item.TryGetProperty(name, out var value) &&
        value.ValueKind == JsonValueKind.String ? value.GetString() : null;
}
