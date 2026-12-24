using Studio.Gis;
using Studio.Raster;
using Studio.Regions;

namespace Studio.Backend;

/// <summary>Sectors and selection IDs are local to the checked window. Zero excludes a cell.</summary>
public sealed record RegionRequest(
    Guid ProjectId, Guid JobId, Guid DatasetId, SkaterOptions Options,
    int[]? Sectors = null, int? K = null, Dictionary<int, int>? KByBlock = null);
public sealed record PartitionScore(int K, double Sse, SkaterBlock[] Blocks);
public sealed record RegionReport(
    int Schema, Dataset Input, SkaterOptions Options, int KMin, int KMax, int ValidCells, string SseUnit,
    string GridFingerprint, RegionInterval[] Intervals, PartitionScore[] Scores, PartitionScore? Selected);

public sealed partial class Studies
{
    private const long MaxDerivedBytes = RasterLimits.DefaultBytes;

    public Task<JobRecord> StartAsync(RegionRequest command)
    {
        if (command.Options.MaxBytes > MaxDerivedBytes)
            throw new ArgumentException("Limit regionalisation buffers to 512 MiB.");
        if (!command.K.HasValue && command.KByBlock is not null)
            throw new ArgumentException("Supply a default k with any block overrides.");
        var dataset = store.Find(command.ProjectId, command.DatasetId);
        return jobs.SubmitAsync(command.ProjectId, command.JobId, "analysis.regions", command, context =>
        {
            var data = Load(context, dataset);
            int[] sectors = command.Sectors ?? Enumerable.Repeat(1, data.Network.Length).ToArray();
            context.Progress(new("partition", "Evaluating within-sector spanning tree cuts.", 35));
            var sweep = Skater.Sweep(data, sectors, command.Options, context.Token);
            var scores = sweep.Levels.Select(level => new PartitionScore(level.K, level.Sse, level.Blocks)).ToArray();
            List<string> files = [];
            PartitionScore? selected = null;
            if (command.K is int k)
            {
                var chosen = Skater.Select(sweep, k, command.KByBlock, context.Token);
                selected = new PartitionScore(chosen.K, chosen.Sse, chosen.Blocks);
                string labels = Path.Combine(context.Directory, "regions.tif");
                GeoRaster.Write(labels, data.Grid, Array.ConvertAll(chosen.Labels, n => (double)n), "1",
                    "SKATER label (block * 1000 + group, 0 = excluded)", context.Token);
                files.Add(labels);
            }
            var report = new RegionReport(2, ReportInput(dataset), command.Options, sweep.KMin, sweep.KMax,
                sweep.ValidCells, sweep.SseUnit, sweep.GridFingerprint, sweep.Intervals, scores, selected);
            string reportPath = Path.Combine(context.Directory, "regions.json");
            StudioJson.Save(reportPath, report, replace: false);
            files.Add(reportPath);
            MintPyReader.VerifySources(data.Sources, context.Token);
            return Task.FromResult<IReadOnlyList<string>>(files);
        });
    }
}
