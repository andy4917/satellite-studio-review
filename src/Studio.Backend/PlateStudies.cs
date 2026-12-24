using Studio.Gis;
using Studio.Raster;
using Studio.Regions;

namespace Studio.Backend;

public sealed record PlateRequest(Guid ProjectId, Guid JobId, Guid RegionJobId, PlateOptions Options);

/// <summary>Counts and optimality remain separate. Mask files use 0/1 on the working grid.</summary>
public sealed record LayoutSummary(
    double RadiusMeters, int Cells, int InitiallyCoveredCount, int CoveredCount, bool CoverageComplete,
    bool MinimumProven, bool TimedOut, int LowerBound, int UpperBound, PlateGroup[] Groups, PlateStation[] Stations,
    string InitialMask, string CoverageMask, string StationFile);

public sealed record PlateReport(
    int Schema, Dataset Input, Guid RegionJobId, string LabelSha256, PlateOptions Options,
    string Unit, string PositiveDirection, PlateRepresentative[] Representatives, LayoutSummary[] Layouts);

public sealed partial class Studies
{
    public Task<JobRecord> StartAsync(PlateRequest command)
    {
        Workspace.RequireId(command.RegionJobId);
        if (command.JobId == command.RegionJobId)
            throw new ArgumentException("Use a new job ID for plate placement.");
        if (command.Options.MaxBytes > MaxDerivedBytes)
            throw new ArgumentException("Limit plate placement buffers to 512 MiB.");
        return jobs.SubmitAsync(command.ProjectId, command.JobId, "analysis.plates", command, async context =>
        {
            var token = context.Token;
            var parent = await jobs.ResultsAsync(command.ProjectId, command.RegionJobId, token);
            if (parent.Process != "analysis.regions")
                throw new ArgumentException("Use a completed regionalisation job with a selected k.");
            await using var reportFile = await jobs.OpenVerifiedOutputAsync(parent, "regions.json", token);
            var report = StudioJson.Read<RegionReport>(reportFile);
            var selected = report.Selected ?? throw new ArgumentException("Select a partition before planning plates.");
            var dataset = store.Find(command.ProjectId, report.Input.Id);
            var data = Load(context, dataset);
            var metric = GeoRaster.Metric(data.Grid.Epsg);
            if (!metric.IsProjected || metric.MetresPerUnit is not double factor || Math.Abs(factor - 1) > 1e-12)
                throw new InvalidDataException("Plate placement needs a projected CRS in metres.");
            // GDAL accepts a path. Keep the checked Windows handle alive across all tile reads.
            await using var labelFile = await jobs.OpenVerifiedOutputAsync(parent, "regions.tif", token);
            var labels = LoadLabels(labelFile.Name, data.Grid, token);
            var chosen = new SkaterSelection(selected.K, selected.Sse, selected.Blocks,
                labels, report.GridFingerprint, report.SseUnit);
            context.Progress(new("coverage", "Solving coverage separately for each selected group.", 35));
            var plan = PlatePlanner.Plan(data, chosen, new(metric.Epsg, metric.IsProjected, factor), command.Options, token);

            context.Progress(new("export", "Writing station coordinates and independently checked coverage.", 80));
            List<string> files = [];
            var layouts = new List<LayoutSummary>();
            foreach (var item in plan.Layouts)
            {
                token.ThrowIfCancellationRequested();
                string prefix = FormattableString.Invariant($"layout-{layouts.Count + 1:D3}");
                string Mask(string kind, bool[] flags)
                {
                    string path = Path.Combine(context.Directory, $"{prefix}-{kind}.tif");
                    GeoRaster.Write(path, data.Grid, Array.ConvertAll(flags, b => b ? 1.0 : 0.0), "1",
                        $"Plate coverage ({kind}, 1 = covered)", token);
                    files.Add(path);
                    return Path.GetFileName(path);
                }
                string csv = Path.Combine(context.Directory, $"{prefix}-stations.csv");
                using (var writer = CsvFile(csv))
                {
                    writer.WriteLine("radius_m,epsg,block,label,cell,source_row,source_column,easting_m,northing_m,representative,fixed");
                    foreach (var s in item.Stations)
                    {
                        token.ThrowIfCancellationRequested();
                        writer.WriteLine(FormattableString.Invariant(
                            $"{item.RadiusMeters:R},{data.Grid.Epsg},{s.Block},{s.Label},{s.Cell},{s.SourceRow},{s.SourceColumn},{s.EastingMeters:R},{s.NorthingMeters:R},{s.Representative},{s.Fixed}"));
                    }
                }
                files.Add(csv);
                layouts.Add(new(item.RadiusMeters, item.Cells, item.InitiallyCoveredCount, item.CoveredCount,
                    item.CoverageComplete, item.MinimumProven, item.TimedOut, item.Groups.Sum(g => g.LowerBound),
                    item.Groups.Sum(g => g.UpperBound), item.Groups, item.Stations,
                    Mask("initial", item.InitiallyCovered), Mask("covered", item.Covered), Path.GetFileName(csv)));
            }
            var labelDigest = parent.Outputs.Single(a => a.Name == "regions.tif").Sha256;
            var result = new PlateReport(2, ReportInput(dataset), command.RegionJobId, labelDigest, command.Options,
                plan.Unit, plan.PositiveDirection, plan.Representatives, layouts.ToArray());
            var json = Path.Combine(context.Directory, "plates.json");
            StudioJson.Save(json, result, replace: false);
            files.Add(json);
            MintPyReader.VerifySources(data.Sources, token);
            var current = await jobs.ResultsAsync(command.ProjectId, command.RegionJobId, token);
            if (!parent.Outputs.SequenceEqual(current.Outputs))
                throw new DomainException("output_changed", "The selected partition has changed.");
            return files;
        });
    }

    private static long[] LoadLabels(string path, RasterGrid grid, CancellationToken token)
    {
        const int side = 512;
        var labels = new long[checked(grid.Width * grid.Height)];
        for (int row = 0; row < grid.Height; row += side)
            for (int col = 0; col < grid.Width; col += side)
            {
                int width = Math.Min(side, grid.Width - col);
                var tile = GeoRaster.ReadWindow(path, new(row, col, Math.Min(side, grid.Height - row), width), token);
                if (tile.Source.Grid != grid) throw new InvalidDataException("The SKATER label grid has changed.");
                for (int i = 0; i < tile.Values.Length; i++)
                {
                    if (tile.Values[i] is not double label || label < 0 || label != Math.Truncate(label))
                        throw new InvalidDataException("Invalid SKATER label.");
                    labels[(row + i / width) * grid.Width + col + i % width] = checked((long)label);
                }
            }
        return labels;
    }
}
