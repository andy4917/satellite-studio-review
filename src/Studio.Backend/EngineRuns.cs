using System.Security.Cryptography;
using Studio.MintPy;
using Studio.Raster;

namespace Studio.Backend;

public sealed record HyP3Run(Guid ProjectId, Guid JobId, string InputDirectory, string Fingerprint,
    ReferencePixel? ReferencePixel = null, DateOnly? ReferenceDate = null);
public sealed record Sme2Run(Guid ProjectId, Guid JobId, string[] Files, string Fingerprint,
    GeoBounds? Area = null, bool QualityOnly = true);
public sealed record DemInspection(string Path, string Sha256, Gis.GeoRasterInfo Raster);
public sealed record GunwRun(Guid ProjectId, Guid JobId, string[] Files, string Fingerprint,
    string DemFile, string DemSha256, GeoBounds Area, bool EllipsoidConfirmed,
    bool Ionosphere = false, bool Troposphere = false, bool Tides = false, bool DemError = false);
public sealed record EngineReport(int Schema, string EngineVersion, string[] Products, RasterInfo? Displacement);

/// <summary>Bridge fixed, local analysis operations to the same durable job journal as native analyses.</summary>
public sealed class EngineRuns(Jobs jobs, MintPyEngine? engine)
{
    public MintPyEngine RequireEngine() => engine
        ?? throw new DomainException("engine_not_configured", "Start the host with a verified MintPy Python installation.");

    public Task<JobRecord> StartAsync(HyP3Run command)
    {
        var adapter = RequireEngine();
        CheckFingerprint(command.Fingerprint);
        return jobs.SubmitAsync(command.ProjectId, command.JobId, "engine.hyp3.run", command, async context =>
        {
            var request = new HyP3Request(command.InputDirectory, context.Directory, command.Fingerprint,
                command.ReferencePixel, command.ReferenceDate);
            var result = await adapter.RunHyP3Async(request, new EngineUpdates(context), context.Token);
            return Publish(context, result, displacement: true);
        });
    }

    public Task<JobRecord> StartAsync(Sme2Run command)
    {
        var adapter = RequireEngine();
        CheckFingerprint(command.Fingerprint);
        return jobs.SubmitAsync(command.ProjectId, command.JobId, "engine.sme2.run", command, async context =>
        {
            var request = new Sme2Request(command.Files, context.Directory, command.Area,
                command.QualityOnly, command.Fingerprint);
            var result = await adapter.RunSme2Async(request, new EngineUpdates(context), context.Token);
            return Publish(context, result, displacement: false);
        });
    }

    public static async Task<DemInspection> InspectDemAsync(string file, CancellationToken token)
    {
        string path = LocalPaths.Absolute(file);
        token.ThrowIfCancellationRequested();
        await using var lease = File.OpenRead(path);
        var info = Gis.GeoRaster.Inspect(path, token);
        var digest = await SHA256.HashDataAsync(lease, token).ConfigureAwait(false);
        return new(path, Convert.ToHexStringLower(digest), info);
    }

    public Task<JobRecord> StartAsync(GunwRun command)
    {
        var adapter = RequireEngine();
        CheckFingerprint(command.Fingerprint);
        CheckFingerprint(command.DemSha256);
        return jobs.SubmitAsync(command.ProjectId, command.JobId, "engine.gunw.run", command, async context =>
        {
            var request = new GunwRequest(command.Files, command.DemFile, command.Area, context.Directory,
                command.EllipsoidConfirmed, command.Ionosphere, command.Troposphere, command.Tides,
                command.DemError, command.Fingerprint, command.DemSha256);
            var result = await adapter.RunGunwAsync(request, new EngineUpdates(context), context.Token);
            return Publish(context, result, displacement: true);
        });
    }

    private static void CheckFingerprint(string value)
    {
        if (value.Length != 64 || !value.All(Uri.IsHexDigit))
            throw new ArgumentException("Supply the input fingerprint returned by inspection.");
    }

    private static List<string> Publish(JobContext context, EngineResult result, bool displacement)
    {
        var files = result.Outputs.ToList();
        RasterInfo? series = null;
        if (displacement)
        {
            var timeseries = files.Single(p => Path.GetFileName(p) == "timeseries.h5");
            series = MintPyReader.Inspect(timeseries, cancellationToken: context.Token, coordinateUnit: Gis.GeoRaster.CoordinateUnit);
            // The graph and the exact processing settings influence later interpretation.
            foreach (string candidate in new[] { "inputs/ifgramStack.h5", "inputs/geometryGeo.h5", "studio.cfg", "smallbaselineApp.cfg" })
            {
                string path = Path.Combine(result.Folder, candidate);
                if (File.Exists(path)) files.Add(path);
            }
        }
        var products = files.Select(f => Path.GetRelativePath(context.Directory, f).Replace('\\', '/')).ToArray();
        var report = Path.Combine(context.Directory, "engine.json");
        StudioJson.Save(report, new EngineReport(1, result.EngineVersion, products, series), replace: false);
        files.Add(report);
        files.Add(result.LogPath);
        files.Add(Path.Combine(result.Folder, "studio-input.json"));
        return files;
    }

    private sealed class EngineUpdates(JobContext context) : IProgress<EngineProgress>
    {
        public void Report(EngineProgress value) =>
            context.Progress(new(value.Stage, value.Message.Length > 512 ? value.Message[..512] : value.Message));
    }
}
