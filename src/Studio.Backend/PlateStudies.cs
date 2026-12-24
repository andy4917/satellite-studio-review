using System.Text.Json.Serialization;
using Studio.Gis;
using Studio.Raster;
using Studio.Regions;

namespace Studio.Backend;

public sealed record PlateRequest(Guid ProjectId, Guid JobId, Guid RegionJobId, PlateOptions Options,
    [property: JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)] Guid? MoranJobId = null);
public sealed record RadiusOrigin(Guid JobId, string Sha256, RegionInterval Interval, bool Survey,
    Guid? BoundaryJobId, double Threshold, double CrossingMeters);

/// <summary>Counts and optimality remain separate. Mask files use 0/1 on the working grid.</summary>
public sealed record LayoutSummary(
    double RadiusMeters, int Cells, int InitiallyCoveredCount, int CoveredCount, bool CoverageComplete,
    bool MinimumProven, bool TimedOut, int LowerBound, int UpperBound, PlateGroup[] Groups, PlateStation[] Stations,
    string InitialMask, string CoverageMask, string StationFile);

public sealed record PlateReport(
    int Schema, Dataset Input, Guid RegionJobId, string LabelSha256, PlateOptions Options,
    string Unit, string PositiveDirection, PlateRepresentative[] Representatives, LayoutSummary[] Layouts,
    RadiusOrigin? Moran = null);

public sealed partial class Studies
{
    public Task<JobRecord> StartAsync(PlateRequest command)
    {
        RequireNewJob(command.JobId, command.MoranJobId);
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
            SpatialCells(dataset.Grid, sizeof(long), command.Options.MaxBytes);
            if (report.Schema is not (1 or 2 or 3) ||
                report.Schema == 3 && report.GridFingerprint != SpatialFingerprint(dataset))
                throw GridChanged();
            var options = command.Options;
            RadiusOrigin? origin = null;
            if (command.MoranJobId is Guid sourceId)
            {
                var record = await jobs.ResultsAsync(command.ProjectId, sourceId, token);
                if (record.Process != "analysis.moran") throw new ArgumentException("Select a completed Moran job.");
                var radius = await SpatialReport<MoranReport>(record, "moran.json", token);
                if (radius.GridFingerprint != SpatialFingerprint(dataset)) throw GridChanged();
                double threshold = radius.Options.Threshold;
                double? first = DistanceMoran.Crossing(radius.Curve.Steps, threshold);
                if (first != radius.Curve.CrossingMeters)
                    throw new InvalidDataException("The crossing distance differs from the saved statistics.");
                if (first is not > 0)
                    throw new DomainException("moran_no_crossing", "No tested radius crossed the threshold. Supply a manual radius.");
                string digest = record.Outputs.Single(o => o.Name == "moran.json").Sha256;
                origin = new(sourceId, digest, radius.Interval, radius.Field != null,
                    radius.BoundaryJobId, threshold, first.Value);
                options = options with { RadiiMeters = options.RadiiMeters.Append(first.Value).Distinct().Order().ToArray() };
            }
            var metric = GeoRaster.Metric(dataset.Grid.Epsg);
            if (!metric.IsProjected || metric.MetresPerUnit is not double factor || Math.Abs(factor - 1) > 1e-12)
                throw new InvalidDataException("Plate placement needs a projected CRS in metres.");
            // GDAL accepts a path. Keep the checked Windows handle alive across all tile reads.
            await using var labelFile = await jobs.OpenVerifiedOutputAsync(parent, "regions.tif", token);
            var labels = LoadLabels(labelFile.Name, dataset.Grid, token);
            var chosen = new SkaterSelection(selected.K, selected.Sse, selected.Blocks,
                labels, report.GridFingerprint, report.SseUnit);
            context.Progress(new("coverage", "Solving coverage separately for each selected group.", 35));

            List<string> files = [];
            var layouts = new List<LayoutSummary>();
            void PublishLayout(PlateLayout item)
            {
                token.ThrowIfCancellationRequested();
                string prefix = FormattableString.Invariant($"layout-{layouts.Count + 1:D3}");
                string Mask(string kind, bool[] flags)
                {
                    string path = Path.Combine(context.Directory, $"{prefix}-{kind}.tif");
                    GeoRaster.WriteMask(path, dataset.Grid, flags,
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
                            $"{item.RadiusMeters:R},{dataset.Grid.Epsg},{s.Block},{s.Label},{s.Cell},{s.SourceRow},{s.SourceColumn},{s.EastingMeters:R},{s.NorthingMeters:R},{s.Representative},{s.Fixed}"));
                    }
                }
                files.Add(csv);
                layouts.Add(new(item.RadiusMeters, item.Cells, item.InitiallyCoveredCount, item.CoveredCount,
                    item.CoverageComplete, item.MinimumProven, item.TimedOut, item.Groups.Sum(g => g.LowerBound),
                    item.Groups.Sum(g => g.UpperBound), item.Groups, item.Stations,
                    Mask("initial", item.InitiallyCovered), Mask("covered", item.Covered), Path.GetFileName(csv)));
            }
            var crs = new ProjectedMetricCrs(metric.Epsg, metric.IsProjected, factor);
            PlateSites sites;
            if (report.Schema < 3)
            {
                var old = PlatePlanner.Plan(Load(context, dataset), chosen, crs, options, token);
                foreach (var item in old.Layouts) PublishLayout(item);
                sites = new(old.Representatives, old.Unit, old.PositiveDirection);
            }
            else
            {
                var source = SelectedSeries(dataset, report.Conditions, chosen.Labels, token);
                sites = PlatePlanner.Stream(dataset.Grid, SourceWindow(dataset), dataset.Component, source.Dates,
                    SpatialFingerprint(dataset), chosen, crs, options, source.Scan, PublishLayout, token);
            }
            context.Progress(new("export", "Saving coverage and station coordinates.", 85));
            var labelDigest = parent.Outputs.Single(a => a.Name == "regions.tif").Sha256;
            var result = new PlateReport(origin == null ? 2 : 3, ReportInput(dataset), command.RegionJobId, labelDigest, options,
                sites.Unit, sites.PositiveDirection, sites.Representatives, layouts.ToArray(), origin);
            var json = Path.Combine(context.Directory, "plates.json");
            StudioJson.Save(json, result, replace: false);
            files.Add(json);
            MintPyReader.VerifySources(dataset.Sources, token);
            var current = await jobs.ResultsAsync(command.ProjectId, command.RegionJobId, token);
            if (!parent.Outputs.SequenceEqual(current.Outputs))
                throw new DomainException("output_changed", "The selected partition has changed.");
            if (origin != null)
            {
                var prior = await jobs.ResultsAsync(command.ProjectId, origin.JobId, token);
                if (!prior.Outputs.Any(o => o.Name == "moran.json" && o.Sha256 == origin.Sha256))
                    throw new DomainException("output_changed", "The Moran radius source changed.");
            }
            return files;
        });
    }

    private static long[] LoadLabels(string path, RasterGrid grid, CancellationToken token)
    {
        var labels = new long[checked(grid.Width * grid.Height)];
        VisitSpatialBand(path, grid, token, (index, value) =>
        {
            if (value is not double label || label < 0 || label != Math.Truncate(label) || label > int.MaxValue * 1000L + 999)
                throw new InvalidDataException("Invalid SKATER label.");
            labels[index] = (long)label;
        });
        return labels;
    }
}
