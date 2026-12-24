using System.Text.Json;
using Studio.Gis;
using Studio.Raster;
using Studio.Regions;

namespace Studio.Backend;

public sealed record RegionEvidenceQuery(Guid ProjectId, Guid JobId, RasterWindow Window, int? Index = null);
public enum RegionSupport
{
    Included, OutsideScope, Wall, MaskExcluded, CoherenceExcluded, NetworkMissing, NetworkDisconnected,
    MissingFeature, UnverifiedExclusion
}

public sealed record RegionEvidenceOrigin(Guid JobId, Guid DatasetId, string GridFingerprint,
    string ReportSha256, string LabelsSha256, string SourceSha256, RasterGrid Grid, RasterWindow SourceWindow,
    string Component, string PositiveDirection, bool HasMask, double? CoherenceThreshold, Guid? BoundaryJobId,
    bool InlineSectors, int[]? Blocks);
public sealed record RegionEvidenceInterval(int Index, int Count, RegionInterval Network, string NetworkUnit,
    RegionInterval? Cut, string? CutUnit);
public sealed record RegionEvidenceBlock(int Block, int Included, int K, int KMin, int KMax, double Sse);
public sealed record RegionEvidenceSummary(int Included, int Excluded, int Groups, int Singletons, int InitialComponents,
    int MinimumGroupCells, int K, double Sse, string SseUnit, RegionEvidenceBlock[] Blocks);
public sealed record RegionEvidenceGroup(long Label, int Block, int Group, int Size, double Sse,
    double NetworkMean, double? CutMean, int[] Members);
public readonly record struct RegionEvidenceCell(int Row, int Column, int SourceRow, int SourceColumn, long Label,
    int Block, int Neighbours, int GroupNeighbours, bool Isolated, bool Singleton, RegionSupport Support,
    NetworkStatus? Network, double? NetworkValue, double? CutValue);
public sealed record RegionEvidence(RegionEvidenceOrigin Origin, SourceState Source, SkaterOptions Options,
    SpatialConditions? Conditions, RegionEvidenceInterval Interval, RegionEvidenceSummary Total, RasterWindow Window,
    int WindowIncluded, int WindowExcluded, int WindowIsolated, int WindowSingletons,
    RegionEvidenceGroup[] Groups, RegionEvidenceCell[] Cells);

public sealed partial class Studies
{
    private static DomainException EvidenceMismatch() =>
        new("region_evidence_mismatch", "The saved partition, grid and recorded analysis settings disagree.");

    public async Task<RegionEvidence> RegionEvidenceAsync(RegionEvidenceQuery query, CancellationToken token)
    {
        token.ThrowIfCancellationRequested();
        RasterLimits.ValidatePreview([query.Window]);
        var project = store.Open(query.ProjectId);
        var job = SpatialJob(query.ProjectId, query.JobId, "analysis.regions");
        await using var json = await jobs.OpenVerifiedOutputAsync(job, "regions.json", token);
        var report = StudioJson.Read<RegionReport>(json);
        if (report.Schema != 3 || report.Ranges is null || report.Means is null)
            throw new DomainException("region_evidence_schema", "Recalculate with recorded intervals and group means.");
        if (report.Selected is not { } selected)
            throw new DomainException("region_selection_required", "Select a partition when running the analysis.");
        var input = report.Input;
        var grid = input.Grid;
        var window = query.Window;
        if (!window.Fits(grid.Height, grid.Width))
            throw new ArgumentOutOfRangeException(nameof(query), "Choose a window inside the analysed grid.");
        int index = query.Index ?? report.Intervals.Length - 1;
        if ((uint)index >= report.Intervals.Length) throw new ArgumentOutOfRangeException(nameof(query.Index));
        var summary = CheckPartition(job, report, selected);
        var feature = IntervalEvidence(report, index);
        var blocks = selected.Blocks.ToDictionary(b => b.Block);
        var scope = await ScopeWindowAsync(job, report, window, token);
        await using var labels = await jobs.OpenVerifiedOutputAsync(job, "regions.tif", token);
        var cells = LabelWindow(labels.Name, report, blocks, window, scope, token);
        var groups = WindowGroups(report, feature, blocks, cells, token);
        var dataset = project.Datasets.SingleOrDefault(d => d.Id == input.Id);
        SourceState source = CheckRegionObservations(dataset, report, feature, window, ref cells, token);
        token.ThrowIfCancellationRequested();
        int included = cells.Count(c => c.Label > 0);
        string Digest(string name) => job.Outputs.Single(o => o.Name == name).Sha256;
        var origin = new RegionEvidenceOrigin(job.Id, input.Id, report.GridFingerprint, Digest("regions.json"),
            Digest("regions.tif"), SourceDigest(input), grid, SourceWindow(input), input.Component,
            input.PositiveDirection, input.Input.MaskPath != null, input.Input.CoherenceThreshold,
            report.BoundaryJobId, InlineSectors(job).HasValue, report.Blocks);
        return new(origin, source, report.Options, report.Conditions, feature, summary, window,
            included, cells.Length - included, cells.Count(c => c.Isolated), cells.Count(c => c.Singleton), groups, cells);
    }

    private static RegionEvidenceSummary CheckPartition(JobRecord job, RegionReport report, PartitionScore selected)
    {
        var parameters = job.Parameters;
        bool Same<T>(string key, T value) => parameters.TryGetProperty(key, out var field)
            ? JsonElement.DeepEquals(field, JsonSerializer.SerializeToElement(value, StudioJson.Options)) : value is null;
        if (!Same("projectId", job.ProjectId) || !Same("jobId", job.Id) || !Same("datasetId", report.Input.Id) ||
            !Same("options", report.Options) || !Same("k", selected.K) || !Same("boundaryJobId", report.BoundaryJobId) ||
            !Same("blocks", report.Blocks) || !Same("conditions", report.Conditions) ||
            report.Options.MaxK is < 1 or > Skater.MaximumK || report.Intervals.Length == 0)
            throw EvidenceMismatch();
        var overrides = parameters.TryGetProperty("kByBlock", out var value) && value.ValueKind != JsonValueKind.Null
            ? value.Deserialize<Dictionary<int, int>>(StudioJson.ReadOptions) : null;
        var ranges = report.Ranges!.ToDictionary(r => r.Block);
        var summaries = new List<RegionEvidenceBlock>();
        int included = 0, groups = 0, singletons = 0, components = 0;
        foreach (var block in selected.Blocks)
        {
            int k = overrides?.GetValueOrDefault(block.Block, selected.K) ?? selected.K;
            int upper = Math.Min(report.Options.MaxK, block.Cells);
            if (block.Block < 1 || !ranges.Remove(block.Block, out var range) ||
                range.KMin != block.InitialComponents || range.KMax != upper || range.KMin < 1 ||
                k != block.K || k < range.KMin || k > upper || range.Sse.Length != upper - range.KMin + 1 ||
                block.Sse != range.Sse[k - range.KMin] || block.GroupSizes.Length != k || block.GroupSse.Length != k ||
                block.GroupSizes.Any(n => n <= 0) || block.GroupSizes.Sum() != block.Cells)
                throw EvidenceMismatch();
            overrides?.Remove(block.Block);
            included = checked(included + block.Cells);
            components += block.InitialComponents;
            groups += k;
            singletons += block.GroupSizes.Count(n => n == 1);
            summaries.Add(new(block.Block, block.Cells, k, range.KMin, range.KMax, block.Sse));
        }
        var grid = report.Input.Grid;
        int total = checked(grid.Height * grid.Width);
        if (ranges.Count != 0 || overrides?.Count > 0 || included <= 0 || included > total ||
            included != report.ValidCells || groups != report.Means!.Length)
            throw EvidenceMismatch();
        return new(included, total - included, groups, singletons, components, 1, selected.K, selected.Sse,
            report.SseUnit, [.. summaries]);
    }

    private static JsonElement? InlineSectors(JobRecord job) =>
        job.Parameters.TryGetProperty("sectors", out var array) && array.ValueKind != JsonValueKind.Null ? array : null;

    private async Task<int[]> ScopeWindowAsync(JobRecord job, RegionReport report, RasterWindow area, CancellationToken token)
    {
        var grid = report.Input.Grid;
        var inline = InlineSectors(job);
        var selected = report.Blocks?.ToHashSet();
        int[] scope;
        if (report.BoundaryJobId is Guid boundary)
        {
            if (inline.HasValue) throw EvidenceMismatch();
            var parent = SpatialJob(job.ProjectId, boundary, "analysis.boundaries");
            var saved = await SpatialReport<BoundaryReport>(parent, "boundaries.json", token);
            if (saved.GridFingerprint != report.GridFingerprint || saved.Input.Grid != grid) throw GridChanged();
            await using var raster = await jobs.OpenVerifiedOutputAsync(parent, BoundaryBand, token);
            var tile = GeoRaster.ReadWindow(raster.Name, area, token);
            if (tile.Source.Grid != grid) throw GridChanged();
            scope = Array.ConvertAll(tile.Values, BoundaryLabel);
        }
        else
        {
            if (inline is { } ids && (ids.ValueKind != JsonValueKind.Array ||
                ids.GetArrayLength() != (long)grid.Width * grid.Height)) throw EvidenceMismatch();
            scope = new int[area.Width * area.Height];
            for (int i = 0; i < scope.Length; i++)
            {
                if ((i & 4095) == 0) token.ThrowIfCancellationRequested();
                int pos = (area.Row + i / area.Width) * grid.Width + area.Column + i % area.Width;
                if (inline is not { } labels) scope[i] = 1;
                else if (labels[pos].ValueKind != JsonValueKind.Number || !labels[pos].TryGetInt32(out scope[i]) ||
                    scope[i] < 0) throw EvidenceMismatch();
            }
        }
        if (selected != null)
            for (int i = 0; i < scope.Length; i++)
                if (scope[i] > 0 && !selected.Contains(scope[i])) scope[i] = 0;
        return scope;
    }
}
