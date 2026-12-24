using System.Text.Json;
using System.Text.Json.Nodes;
using System.Text.RegularExpressions;
using Studio.Catalog;
using static Studio.Backend.ProjectPackageArchive;

namespace Studio.Backend;

public sealed partial class Workspace
{
    private sealed record PackageAster(Guid ProjectId, Guid JobId, string Name, string ConceptId, bool SourceCount);
    private sealed record PackageCatalog(Guid ProjectId, Guid JobId, string SceneId, CatalogQuery Query);
    private sealed record PackageHyp3(Guid ProjectId, Guid JobId, Guid RemoteJobId, string FileName);

    private static bool Download(string process) => process is "catalog.download" or "hyp3.download" or "terrain.download";

    private static Type PackageRequestType(string process) => process switch
    {
        "study.run" => typeof(StudyRun),
        "study.export" => typeof(StudyExport),
        "study.compare" => typeof(StudyComparison),
        "analysis.map" => typeof(MapRequest),
        "analysis.compare" => typeof(CompareRequest),
        "analysis.decompose" => typeof(DecomposeRequest),
        "analysis.decomposeAligned" => typeof(FusionRequest),
        "analysis.regions" => typeof(RegionRequest),
        "analysis.boundaries" => typeof(BoundaryRequest),
        "analysis.ranks" => typeof(RankRequest),
        "analysis.moran" => typeof(MoranRequest),
        "analysis.plates" => typeof(PlateRequest),
        "analysis.terrain" => typeof(TerrainRequest),
        "analysis.slope" => typeof(SlopeRequest),
        "slope.export" => typeof(ExportProfile),
        "survey.compare" => typeof(SurveyComparison),
        "survey.save" => typeof(SurveySave),
        "survey.template" => typeof(SurveyTemplate),
        "catalog.areaExport" => typeof(CatalogAreaExport),
        "engine.gunw.run" or "engine.gunw.validate" => typeof(GunwRun),
        "engine.hyp3.run" or "engine.hyp3.validate" => typeof(HyP3Run),
        "engine.sme2.run" => typeof(Sme2Run),
        "engine.sme2.export" => typeof(Sme2Export),
        "terrain.download" => typeof(PackageAster),
        "catalog.download" => typeof(PackageCatalog),
        "hyp3.download" => typeof(PackageHyp3),
        _ => throw new DomainException("package_process_unsupported", "An unrecognized job cannot be transferred.")
    };

    private static JobRecord PortableJob(JobRecord record)
    {
        var parameters = record.Parameters;
        if (Download(record.Process))
        {
            var clean = JsonObject.Create(parameters) ?? throw Invalid();
            clean.Remove("accountTag");
            parameters = JsonSerializer.SerializeToElement(clean, StudioJson.Options);
        }
        var outputs = record.Outputs;
        if (record.Process.StartsWith("engine.", StringComparison.Ordinal))
            outputs = outputs.Where(a => Path.GetFileName(a.Name) != "engine.log").ToArray();
        return record with
        {
            Parameters = parameters,
            Outputs = outputs,
            Progress = new("finished", record.Status.ToString(), record.Status == JobStatus.Successful ? 100 : null),
            Error = record.Error is not { } error ? null :
                error with { Message = "Detailed diagnostics remain in the original workspace." }
        };
    }

    private static void CheckPackageJob(JobRecord record, Guid projectId, bool includeSources)
    {
        Jobs.Validate(record, projectId, record.Id);
        var args = record.Parameters;
        if (record.Id == Guid.Empty || record.FinishedUtc == null ||
            SelectJob(record.Status, Download(record.Process), includeSources) != PackageJob.Include ||
            record.Error is { } error && !Regex.IsMatch(error.Code, @"\A[A-Za-z0-9_-]{1,128}\z") ||
            args.Deserialize(PackageRequestType(record.Process), StudioJson.ReadOptions) is null)
            throw Invalid();
        var parent = record.Process == "study.run" && args.TryGetProperty("draft", out var draft) ? draft : args;
        if (parent.ValueKind != JsonValueKind.Object ||
            !parent.TryGetProperty("projectId", out var project) || !project.TryGetGuid(out var pid) || pid != projectId ||
            !args.TryGetProperty("jobId", out var job) || !job.TryGetGuid(out var jid) || jid != record.Id)
            throw Invalid();
        foreach (var file in record.Outputs)
            if (!AllowedProduct(record.Process, file.Name)) throw Invalid();
    }

    private static bool AllowedProduct(string process, string name)
    {
        if (name.Length > 1024 || name.Split('/').Any(piece => !TransferPolicy.FileName(piece))) return false;
        static bool Match(string value, string pattern) => Regex.IsMatch(value, @"\A" + pattern + @"\z",
            RegexOptions.CultureInvariant | RegexOptions.NonBacktracking);
        return process switch
        {
            "study.run" or "analysis.map" => name is "summary.json" or "map.csv" or "map.tif" or
                "map-fit-rmse.tif" or "map-samples.tif" || process == "study.run" && name == "study.json",
            "study.export" => name == Studies.ArchiveName,
            "study.compare" or "survey.compare" or "analysis.compare" =>
                name is "comparison.json" or "comparison.csv" or "alignment.csv" or "station-metrics.csv" or
                    "excluded.csv" || process == "study.compare" && name == "basis.json",
            "analysis.decompose" or "analysis.decomposeAligned" =>
                name is "summary.json" or "condition.tif" or "alignment.json" ||
                Match(name, @"(?:east|up)(?:\.(?:csv|tif|h5)|-(?:fit-rmse|samples)\.tif)"),
            "analysis.slope" => name == "slope.json",
            "slope.export" => name is "profiles.csv" or "profile.svg",
            "survey.save" => name is "survey.xlsx" or "survey.csv",
            "survey.template" => name is "template.xlsx" or "template.csv",
            "analysis.boundaries" => name is "boundaries.json" or "boundaries.tif",
            "analysis.regions" => name is "regions.json" or "regions.tif",
            "analysis.moran" => name is "moran.json" or "moran-values.tif" or "moran-scope.tif",
            "analysis.plates" => name == "plates.json" ||
                Match(name, @"layout-[0-9]+-(?:stations\.csv|(?:initial|covered)\.tif)"),
            "analysis.ranks" => name is "ranks.json" or "summary.tif" or "valid-intervals.tif" ||
                Match(name, @"interval-[0-9]+-(?:values|ranks)\.tif"),
            "analysis.terrain" => name is "surface.obj" or "vertices.csv" or "terrain.json" ||
                Match(name, @"mesh-[0-9]+\.json"),
            "engine.sme2.export" => name is "soil-moisture.tif" or "selection.json",
            "catalog.areaExport" => name == "products/aoi-export.json" || name.Split('/') is ["products", var stem, var leaf] &&
                (leaf == stem + ".txt" || leaf == stem + "_README.md.txt" ||
                leaf.StartsWith(stem + "_", StringComparison.Ordinal) &&
                Path.GetExtension(leaf).ToLowerInvariant() is ".tif" or ".tiff"),
            "terrain.download" => Match(name, @"ASTGTMV003_[NS][0-9]{2}[EW][0-9]{3}_(?:dem|num)\.tif"),
            "catalog.download" or "hyp3.download" => !name.Contains('/') &&
                Path.GetExtension(name).ToLowerInvariant() is ".tif" or ".tiff" or ".zip",
            _ => process.StartsWith("engine.", StringComparison.Ordinal) && EngineProduct(name)
        };
    }

    private static bool EngineProduct(string name)
    {
        if (name == "engine.json") return true;
        int slash = name.IndexOf('/');
        if (slash <= 0 || !Regex.IsMatch(name[..slash], @"\A(?:gunw|hyp3|sme2)_[a-f0-9]{32}\z")) return false;
        return name[(slash + 1)..] is "inputs/ifgramStack.h5" or "inputs/geometryGeo.h5" or "inputs/ionStack.h5" or
            "inputs/tropoStack.h5" or "inputs/setStack.h5" or "studio.cfg" or "nisar.cfg" or "smallbaselineApp.cfg" or
            "waterMask.h5" or "validation.json" or "studio-input.json" or "timeseries.h5" or "velocity.h5" or
            "temporalCoherence.h5" or "maskTempCoh.h5" or "numInvIfgram.h5" or "corrections.json" or
            "correction_velocity_change.tif" or "displacement.he5" or "soil_moisture.h5" or "latest_soil_moisture.tif" or
            "area_summary.csv" or "provenance.json" or "change_last_minus_first.tif";
    }
}
