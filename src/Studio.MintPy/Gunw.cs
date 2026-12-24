using System.Text.Json;

namespace Studio.MintPy;

public sealed partial class MintPyEngine
{
    public Task<EngineResult> RunGunwAsync(GunwRequest request, IProgress<EngineProgress>? progress = null,
                                           CancellationToken cancellationToken = default) =>
        WithDeadlineAsync(async token =>
        {
            ArgumentNullException.ThrowIfNull(request);
            CheckSettings(request.MemoryGb, request.LastStep);
            var root = OutputRoot(request.OutputRoot);
            var area = Bounds(request.Area);
            var dem = LocalPaths.Absolute(request.DemFile);
            if (!request.EllipsoidConfirmed || !File.Exists(dem) ||
                Path.GetExtension(dem).ToLowerInvariant() is not (".tif" or ".tiff"))
                throw new ArgumentException("Select a GeoTIFF DEM and confirm its ellipsoidal heights in metres.");

            var (source, inspection) = await CheckedProductsAsync(request.Files, "GUNW", request.ExpectedFingerprint,
                progress, token).ConfigureAwait(false);
            if (!inspection.TimeSeriesReady || (request.DemError && inspection.Dates.Count < 6))
                throw new MintPyException("invalid_inputs", "Insufficient connected observation dates for this GUNW analysis.");

            var corrections = new List<string>();
            if (request.Ionosphere) corrections.Add("ionosphere");
            if (request.Troposphere) corrections.Add("troposphere");
            if (request.Tides) corrections.Add("tides");

            if (corrections.Any(name => !inspection.Details.Corrections.Contains(name)))
                throw new MintPyException("missing_correction", "The requested correction is unavailable on one or more GUNW pairs.");

            // The loader can create hard links. Give it only private working copies.
            using var run = new RunFiles(root, "gunw");
            var inputs = Directory.CreateDirectory(Path.Combine(run.Folder, "inputs_source")).FullName;
            var files = new string[source.Files.Length];
            if (request.ResumeFiles is not null)
            {
                await CopyStageAsync(request.ResumeFiles, run.Folder, token).ConfigureAwait(false);
                files = source.Files;
            }
            for (var index = 0; request.ResumeFiles is null && index < files.Length; index++)
            {
                progress?.Report(new EngineProgress("StageGunw", $"Copying pair {index + 1} of {files.Length}."));
                files[index] = Path.Combine(inputs, $"pair_{index:D5}.h5");
                await source.CopyCheckedAsync(source.Files[index], files[index], token).ConfigureAwait(false);
            }
            source.EnsureCurrent(ObservationFiles.Nisar(source.Files, token));
            var demFile = Path.Combine(inputs, "dem.tif");
            var demSha256 = await RunFiles.CopyAsync(dem, demFile, token).ConfigureAwait(false);
            if (request.ExpectedDemSha256 is { } approved &&
                !string.Equals(demSha256, approved, StringComparison.OrdinalIgnoreCase))
                throw new MintPyException("input_changed", "DEM contents changed after inspection. Review the DEM again.");
            var job = new
            {
                run.Folder,
                files,
                demFile,
                area,
                corrections,
                request.DemError,
                inspection.Dates,
                request.MemoryGb,
                end = EndStep(request.LastStep),
                resume = request.ResumeFiles is not null
            };
            await run.WriteProvenanceAsync(new
            {
                inspection,
                originalFiles = source.Files.Select(source.ContentReference),
                demSha256,
                request.EllipsoidConfirmed,
                area,
                corrections,
                request.DemError,
                request.MemoryGb,
                request.LastStep,
                resumed = request.ResumeFiles is not null
            }, token).ConfigureAwait(false);
            var result = await Worker.InvokeAsync<Displacement>(_python, Operation.RunGunw,
                job, run.LogPath, progress, token).ConfigureAwait(false);
            if (request.ResumeFiles is not null)
            {
                source.EnsureCurrent(ObservationFiles.Nisar(source.Files, token));
                var verify = ObservationFiles.Nisar(source.Files, token);
                await verify.FingerprintAsync(inspection.Fingerprint, progress, token).ConfigureAwait(false);
            }
            if (request.LastStep != ProcessingStep.LoadData && corrections.Count > 0) VerifyCorrections(run, corrections);
            return VerifiedStage(run, result, request.LastStep, inspection.Dates);
        }, cancellationToken);

    private static void VerifyCorrections(RunFiles run, IReadOnlyList<string> corrections)
    {
        using var file = JsonDocument.Parse(File.ReadAllBytes(Path.Combine(run.Folder, "corrections.json")));
        var report = file.RootElement;
        if (report.GetProperty("state").GetString() != "completed" ||
            !corrections.SequenceEqual(report.GetProperty("selected").EnumerateArray().Select(x => x.GetString())) ||
            report.GetProperty("common_valid_pixels").GetInt64() <= 0 ||
            report.GetProperty("comparison").GetProperty("valid_pixels").GetInt64() <= 0 ||
            !File.Exists(Path.Combine(run.Folder, "uncorrected", "velocity.h5")) ||
            !File.Exists(Path.Combine(run.Folder, "correction_velocity_change.tif")))
            throw new MintPyException("invalid_output", "The requested GUNW correction comparison is incomplete.", 0, run.LogPath);
    }
}
