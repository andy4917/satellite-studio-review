using System.Text.Json.Serialization;
using Studio.Gis;
using Studio.Raster;
using Studio.Regions;

namespace Studio.Backend;

/// <summary>Sectors and selection IDs are local to the checked window. Zero excludes a cell.</summary>
public sealed record RegionRequest(
    Guid ProjectId, Guid JobId, Guid DatasetId, SkaterOptions Options,
    int[]? Sectors = null, int? K = null, Dictionary<int, int>? KByBlock = null,
    [property: JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)] Guid? BoundaryJobId = null,
    [property: JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)] int[]? Blocks = null,
    [property: JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)] SpatialConditions? Conditions = null);
public sealed record PartitionScore(int K, double Sse, SkaterBlock[] Blocks);
public sealed record RegionReport(
    int Schema, Dataset Input, SkaterOptions Options, int KMin, int KMax, int ValidCells, string SseUnit,
    string GridFingerprint, RegionInterval[] Intervals, PartitionScore[] Scores, PartitionScore? Selected,
    Guid? BoundaryJobId = null, int[]? Blocks = null, SkaterRange[]? Ranges = null, SkaterMeans[]? Means = null,
    SpatialConditions? Conditions = null);

public sealed partial class Studies
{
    private const long MaxDerivedBytes = RasterLimits.DefaultBytes;

    public Task<JobRecord> StartAsync(RegionRequest command)
    {
        if (command.Options.MaxBytes > MaxDerivedBytes)
            throw new ArgumentException("Limit regionalisation buffers to 512 MiB.");
        if (!command.K.HasValue && command.KByBlock is not null)
            throw new ArgumentException("Supply a default k with any block overrides.");
        RequireNewJob(command.JobId, command.BoundaryJobId);
        var dataset = store.Find(command.ProjectId, command.DatasetId);
        return jobs.SubmitAsync(command.ProjectId, command.JobId, "analysis.regions", command, async context =>
        {
            var token = context.Token;
            SpatialCells(dataset.Grid, sizeof(int), command.Options.MaxBytes);
            var sectors = await SpatialSectors(command.ProjectId, dataset, command.BoundaryJobId, command.Sectors,
                command.Blocks, token);
            var source = SelectedSeries(dataset, command.Conditions, sectors, token);
            context.Progress(new("partition", "Evaluating within-sector spanning tree cuts.", 35));
            var profile = Skater.Profile(dataset.Grid, source.Dates, SpatialFingerprint(dataset), sectors,
                command.Options, command.K, command.KByBlock, source.Scan, token);
            var sweep = profile.Sweep;
            var scores = sweep.Levels.Select(level => new PartitionScore(level.K, level.Sse, level.Blocks)).ToArray();
            List<string> files = [];
            PartitionScore? selected = null;
            if (profile.Selected is { } chosen)
            {
                selected = new PartitionScore(chosen.K, chosen.Sse, chosen.Blocks);
                string labels = Path.Combine(context.Directory, "regions.tif");
                GeoRaster.WriteIntegers(labels, dataset.Grid, chosen.Labels,
                    "SKATER label (block * 1000 + group, 0 = excluded)", context.Token);
                files.Add(labels);
            }
            var report = new RegionReport(3, ReportInput(dataset), command.Options, sweep.KMin, sweep.KMax,
                sweep.ValidCells, sweep.SseUnit, sweep.GridFingerprint, sweep.Intervals, scores, selected,
                command.BoundaryJobId, command.Blocks, profile.Ranges, profile.Means, command.Conditions);
            string reportPath = Path.Combine(context.Directory, "regions.json");
            StudioJson.Save(reportPath, report, replace: false);
            files.Add(reportPath);
            MintPyReader.VerifySources(dataset.Sources, context.Token);
            return files;
        });
    }
}
