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
        var scan = MintPyReader.Scan(input.Path, Options(input), cancellationToken: token);
        var series = scan.Native;
        if (!scan.HasObservations)
            throw new InvalidDataException("No finite observation survives the selected quality settings.");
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
        if (area.Row < 0 || area.Column < 0 || area.Height <= 0 || area.Width <= 0 ||
            area.Row > native.Height - area.Height || area.Column > native.Width - area.Width)
            throw new ArgumentOutOfRangeException(nameof(selection), "원본 격자 안의 영역을 선택하세요.");
        var cell = Load(input with { Window = area with { Height = 1, Width = 1 } }, token);
        var grid = cell.Grid with { Height = area.Height, Width = area.Width };
        return new Dataset(id, DateTimeOffset.UtcNow, input, grid, cell.Dates, cell.Component,
            cell.PositiveDirection, cell.SourceUnit, cell.Reference, cell.Sources);
    }

    public static RasterSeries Read(Dataset snapshot, CancellationToken token)
        => Read(snapshot, new(0, 0, snapshot.Grid.Height, snapshot.Grid.Width), token);

    internal static RasterSeries Read(Dataset snapshot, RasterWindow relative, CancellationToken token,
        bool captureExclusions = false)
    {
        var grid = snapshot.Grid;
        if (relative.Row < 0 || relative.Column < 0 || relative.Height <= 0 || relative.Width <= 0 ||
            relative.Row > grid.Height - relative.Height || relative.Column > grid.Width - relative.Width)
            throw new ArgumentOutOfRangeException(nameof(relative), "Select a window inside the attached grid.");
        var input = Normalise(snapshot.Input);
        var window = relative with
        {
            Row = checked((input.Window?.Row ?? 0) + relative.Row),
            Column = checked((input.Window?.Column ?? 0) + relative.Column)
        };
        bool whole = relative.Width == grid.Width && relative.Height == grid.Height;
        var series = Load(whole ? input : input with { Window = window }, token, captureExclusions);
        CheckWindow(snapshot, relative, series);
        return series;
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
        var result = new PixelSeries[points.Length];
        VisitCells(snapshot, points, (i, cell) =>
        {
            result[i] = Displacement.Sample(cell, 0, 0) with { Row = points[i].Row, Column = points[i].Column };
        }, token);
        return result;
    }

    internal static void VisitCells(Dataset snapshot, IReadOnlyList<StudyPoint> points,
        Action<int, RasterSeries> consume, CancellationToken token)
    {
        var input = Normalise(snapshot.Input);
        var windows = points.Select(p => new RasterWindow(p.Row, p.Column, 1, 1)).ToArray();
        MintPyReader.VisitWindows(input.Path, Options(input), windows, (i, cell) =>
        {
            CheckWindow(snapshot, windows[i], cell);
            consume(i, cell);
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

    private static RasterSeries Load(DatasetInput input, CancellationToken token, bool captureExclusions = false) =>
        MintPyReader.Read(input.Path, Options(input) with { CaptureExclusions = captureExclusions }, token);

    internal static void Scan(Dataset snapshot, Action<RasterSeries> consume, CancellationToken token)
    {
        var input = Normalise(snapshot.Input);
        var scan = MintPyReader.Scan(input.Path, Options(input), block =>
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
