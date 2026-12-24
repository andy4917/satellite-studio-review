using System.Text.Json;
using Studio.Gis;
using Studio.Raster;

namespace Studio.Backend;

public sealed record Sme2Window(Guid ProjectId, Guid JobId, string Date, RasterWindow Window);
public sealed record Sme2Export(Guid ProjectId, Guid JobId, Guid SourceJobId, string Date);
public sealed record SoilObservation(string Date, int Samples, double? Mean, double? Std, double? Minimum,
    double? Maximum, int[]? QualityCounts);
public sealed record SoilSeries(SoilCube Cube, SoilObservation[] Observations);
public sealed record SoilSelection(Guid SourceJobId, string SourceSha256, string Date, RasterGrid Grid, string Unit,
    string QualityPolicy);

public sealed partial class EngineRuns
{
    public async Task<SoilSeries> ObservationsAsync(Guid projectId, Guid jobId, CancellationToken token)
    {
        var source = SoilSource(projectId, jobId);
        await using var file = await jobs.OpenVerifiedOutputAsync(source.Record, source.Cube.Name, token);
        var cube = SoilReader.Inspect(file.Name, token);
        string provenance = Product(source.Record, "provenance.json").Name;
        await using var metadata = await jobs.OpenVerifiedOutputAsync(source.Record, provenance, token);
        if (metadata.Length > 32 * 1024 * 1024)
            throw new InvalidDataException("SME2 provenance exceeds 32 MiB.");
        using var data = await JsonDocument.ParseAsync(metadata, cancellationToken: token);
        var manifest = data.RootElement;
        if (!manifest.TryGetProperty("summary", out var summary) || summary.ValueKind != JsonValueKind.Array ||
            summary.GetArrayLength() != cube.Dates.Length)
            throw new InvalidDataException("SME2 provenance does not match the acquisition list.");

        var observations = new SoilObservation[cube.Dates.Length];
        int size = cube.Grid.Width * cube.Grid.Height;
        for (int i = 0; i < cube.Dates.Length; i++)
        {
            token.ThrowIfCancellationRequested();
            var row = summary[i].Deserialize<Summary>(StudioJson.ReadOptions);
            if (row is null || row.Date != cube.Dates[i] || row.N < 0 || row.N > size ||
                (row.N > 0 && (row.Min is null || row.Max is null || row.Mean is null || row.Std is null)) ||
                (row.N == 0 && (row.Min is not null || row.Max is not null || row.Mean is not null || row.Std is not null)) ||
                row.Max < row.Min || row.Std < 0 || cube.HasQuality != (row.QualityCounts is not null) ||
                (row.QualityCounts is { } counts &&
                 (counts.Length != 6 || counts.Any(x => x < 0) || counts.Sum(x => (long)x) != size)))
                throw new InvalidDataException("Invalid SME2 observation summary.");
            observations[i] = new(row.Date, row.N, row.Mean, row.Std, row.Min, row.Max, row.QualityCounts);
        }
        return new(cube, observations);
    }

    public async Task<SoilTile> WindowAsync(Sme2Window request, CancellationToken token)
    {
        RasterLimits.ValidatePreview([request.Window]);
        var source = SoilSource(request.ProjectId, request.JobId);
        await using var file = await jobs.OpenVerifiedOutputAsync(source.Record, source.Cube.Name, token);
        return SoilReader.Read(file.Name, request.Date, request.Window, token);
    }

    public Task<JobRecord> StartAsync(Sme2Export request) =>
        jobs.SubmitAsync(request.ProjectId, request.JobId, "engine.sme2.export", request, async context =>
        {
            var source = SoilSource(request.ProjectId, request.SourceJobId);
            await using var file = await jobs.OpenVerifiedOutputAsync(source.Record, source.Cube.Name, context.Token);
            string output = Path.Combine(context.Directory, "soil-moisture.tif");
            string receipt = Path.Combine(context.Directory, "selection.json");
            SoilReader.Export(file.Name, request.Date, (cube, read) =>
            {
                GeoRaster.Write(output, cube.Grid, read, cube.Unit,
                    "SME2 surface soil moisture " + request.Date, context.Token);
                StudioJson.Save(receipt, new SoilSelection(request.SourceJobId, source.Cube.Sha256, request.Date,
                    cube.Grid, cube.Unit, cube.QualityPolicy), replace: false);
            }, context.Token);
            return [output, receipt];
        });

    private sealed record Summary(string Date, int N, double? Mean, double? Std, double? Min, double? Max,
        int[]? QualityCounts = null);

    private static Artifact Product(JobRecord record, string name)
    {
        var products = record.Outputs.Where(o => Path.GetFileName(o.Name) == name).Take(2).ToArray();
        if (products.Length != 1) throw new InvalidDataException("Expected a single published SME2 product.");
        return products[0];
    }

    private (JobRecord Record, Artifact Cube) SoilSource(Guid projectId, Guid jobId)
    {
        var record = jobs.Get(projectId, jobId);
        if (record.Process != "engine.sme2.run" || record.Status != JobStatus.Successful)
            throw new DomainException("result_unavailable", "Select a completed SME2 analysis.");
        return (record, Product(record, "soil_moisture.h5"));
    }
}
