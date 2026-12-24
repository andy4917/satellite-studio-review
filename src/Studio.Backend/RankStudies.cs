using System.Text.Json;
using Studio.Gis;
using Studio.Raster;
using Studio.Regions;

namespace Studio.Backend;

public sealed record RankRequest(Guid ProjectId, Guid JobId, Guid DatasetId, RegionCalendar Calendar,
    Guid? BoundaryJobId = null, int[]? Blocks = null, int[]? Sectors = null, Guid? RegionJobId = null,
    RankDirection Direction = RankDirection.Descending, RankAggregate Summary = RankAggregate.Median,
    bool ReverseSign = true, SpatialConditions? Conditions = null, long MaxBytes = RasterLimits.DefaultBytes);

public sealed record RankReport(int Schema, Dataset Input, string GridFingerprint, RegionCalendar Calendar,
    Guid? BoundaryJobId, int[]? Blocks, Guid? RegionJobId, RankDirection Direction, RankAggregate Summary,
    bool ReverseSign, SpatialConditions? Conditions, string Unit, string PositiveDirection,
    RankInterval[] Intervals, RankDifference[] Differences, string SummaryFile, string CountsFile);

public sealed record RankWindow(Guid ProjectId, Guid JobId, RasterWindow Window, int? Index = null);
public sealed record RankTile(RasterWindow Window, int? Index, double?[] Percentages, double?[]? Values, int[] Counts);

public sealed partial class Studies
{
    public Task<JobRecord> StartAsync(RankRequest command)
    {
        RequireNewJob(command.JobId, command.BoundaryJobId);
        RequireNewJob(command.JobId, command.RegionJobId);
        var input = store.Find(command.ProjectId, command.DatasetId);
        return jobs.SubmitAsync(command.ProjectId, command.JobId, "analysis.ranks", command, async context =>
        {
            var token = context.Token;
            var grid = input.Grid;
            SpatialCells(grid, 16, command.MaxBytes);
            string fingerprint = SpatialFingerprint(input);
            long[]? labels = null;
            Guid? boundaryId = command.BoundaryJobId;
            int[]? inline = command.Sectors, selected = command.Blocks;
            if (command.RegionJobId is Guid groupId)
            {
                SpatialCells(grid, 24, command.MaxBytes);
                var record = SpatialJob(command.ProjectId, groupId, "analysis.regions");
                var report = await SpatialReport<RegionReport>(record, "regions.json", token);
                if (report.Selected is null) throw new ArgumentException("Select a SKATER partition first.");
                if (report.Schema != 3 || report.GridFingerprint != fingerprint ||
                    boundaryId.HasValue && boundaryId != report.BoundaryJobId || inline is not null)
                    throw GridChanged();
                var grouped = record.Parameters.Deserialize<RegionRequest>(StudioJson.ReadOptions)
                    ?? throw new InvalidDataException("Missing partition settings.");
                boundaryId = report.BoundaryJobId;
                inline = grouped.Sectors;
                selected ??= report.Blocks;
                await using var file = await jobs.OpenVerifiedOutputAsync(record, "regions.tif", token);
                labels = LoadLabels(file.Name, grid, token);
            }

            var sectors = await SpatialSectors(command.ProjectId, input, boundaryId, inline, selected, token);
            var source = SelectedSeries(input, command.Conditions, sectors, token);
            context.Progress(new("ranking", "Computing tied ranks within each block and interval.", 25));
            List<string> files = [];
            void Save(string name, double[] values, string unit)
            {
                string path = Path.Combine(context.Directory, name);
                GeoRaster.Write(path, grid, values, unit, name, token);
                files.Add(path);
            }

            var result = SpatialRanks.Calculate(grid, sectors, labels, source.Dates, command.Calendar,
                command.Direction, command.Summary, command.ReverseSign, source.Scan, Save, command.MaxBytes, token);
            context.Progress(new("export", "Saving rank aggregates and observation counts.", 90));
            Save("summary.tif", result.Summary, "%");
            string counts = Path.Combine(context.Directory, "valid-intervals.tif");
            GeoRaster.WriteIntegers(counts, grid, result.Counts, "Valid rank intervals", token);
            files.Add(counts);
            string sign = !command.ReverseSign ? input.PositiveDirection : input.Component switch
            {
                "los" => "away-from-satellite",
                "east" => "west",
                "up" => "down",
                _ => throw new InvalidDataException("Unsupported motion component.")
            };
            var summary = new RankReport(1, ReportInput(input), fingerprint, command.Calendar, boundaryId,
                selected, command.RegionJobId, command.Direction, command.Summary, command.ReverseSign,
                command.Conditions, result.Unit, sign, result.Intervals, result.Differences, "summary.tif", Path.GetFileName(counts));
            string json = Path.Combine(context.Directory, "ranks.json");
            StudioJson.Save(json, summary, false);
            files.Add(json);
            MintPyReader.VerifySources(input.Sources, token);
            return files;
        });
    }

    public async Task<RankTile> RankWindowAsync(RankWindow request, CancellationToken token)
    {
        RasterLimits.ValidatePreview([request.Window]);
        var record = SpatialJob(request.ProjectId, request.JobId, "analysis.ranks");
        var report = await SpatialReport<RankReport>(record, "ranks.json", token);
        RankInterval? field = null;
        if (request.Index is int index)
        {
            if ((uint)index >= report.Intervals.Length) throw new ArgumentOutOfRangeException(nameof(request));
            field = report.Intervals[index];
        }
        async Task<double?[]> Read(string name)
        {
            await using var file = await jobs.OpenVerifiedOutputAsync(record, name, token);
            var tile = GeoRaster.ReadWindow(file.Name, request.Window, token);
            if (tile.Source.Grid != report.Input.Grid) throw GridChanged();
            return tile.Values;
        }

        double?[] ranks = await Read(field?.RanksFile ?? report.SummaryFile);
        double?[]? values = field is null ? null : await Read(field.ValuesFile);
        int[] counts = Array.ConvertAll(await Read(report.CountsFile), value =>
            value is double n && n >= 0 && n <= report.Intervals.Length && n == Math.Truncate(n) ?
                (int)n : throw new InvalidDataException("Invalid rank interval count."));
        return new(request.Window, request.Index, ranks, values, counts);
    }
}
