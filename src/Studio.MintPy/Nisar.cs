using System.Text.Json;
using System.Text.Json.Nodes;

namespace Studio.MintPy;

public sealed partial class MintPyEngine
{
    private sealed record SoilOutput(string Name, string[] Dates, int Width, int Height);

    private static double[] Bounds(GeoBounds area)
    {
        ArgumentNullException.ThrowIfNull(area);
        if (!(-180 <= area.West && area.West < area.East && area.East <= 180 &&
              -90 <= area.South && area.South < area.North && area.North <= 90))
            throw new ArgumentException("Use a valid west, south, east, north extent in WGS84.", nameof(area));
        return [area.West, area.South, area.East, area.North];
    }

    private async Task<(ObservationFiles Source, NisarInspection Inspection)> CheckedProductsAsync(
        IReadOnlyList<string> files, string kind, string? fingerprint, IProgress<EngineProgress>? progress,
        CancellationToken token)
    {
        var source = ObservationFiles.Nisar(files, token);
        var inspection = await InspectProductsAsync(source, fingerprint, progress, token).ConfigureAwait(false);
        if (inspection.Kind != kind || inspection.FileCount != source.Files.Length)
            throw new MintPyException("invalid_inputs", $"Select a matching set of {kind} files.");
        return (source, inspection);
    }

    public Task<EngineResult> RunSme2Async(Sme2Request request, IProgress<EngineProgress>? progress = null,
                                           CancellationToken cancellationToken = default) =>
        WithDeadlineAsync(async token =>
        {
            ArgumentNullException.ThrowIfNull(request);
            var root = OutputRoot(request.OutputRoot);
            var area = request.Area is null ? null : Bounds(request.Area);
            var (source, inspection) = await CheckedProductsAsync(request.Files, "SME2", request.ExpectedFingerprint,
                progress, token).ConfigureAwait(false);
            using var run = new RunFiles(root, "sme2");
            var job = new { source.Files, run.Folder, area, request.QualityOnly };
            var receipt = new { files = source.Files.Select(source.ContentReference), area, request.QualityOnly };
            await run.WriteProvenanceAsync(new { inspection, job = receipt }, token).ConfigureAwait(false);
            var output = await Worker.InvokeAsync<SoilOutput>(_python, Operation.RunSme2,
                job, run.LogPath, progress, token).ConfigureAwait(false);
            // SME2 reads originals directly. Recheck content before publication,
            // unlike the two workflows that hash their private working copies.
            var current = ObservationFiles.Nisar(source.Files, token);
            source.EnsureCurrent(current);
            await current.FingerprintAsync(inspection.Fingerprint, progress, token).ConfigureAwait(false);
            return PublishSoilMoisture(run, inspection.Dates, output, source);
        }, cancellationToken);

    private static EngineResult PublishSoilMoisture(RunFiles run, IReadOnlyList<string> dates, SoilOutput output,
        ObservationFiles source)
    {
        if (!output.Name.StartsWith("sme2_", StringComparison.Ordinal) || Path.GetFileName(output.Name) != output.Name ||
            output.Width < 1 || output.Height < 1 || !dates.SequenceEqual(output.Dates))
            throw new MintPyException("invalid_output", "Invalid SME2 grid or acquisition dates.", 0, run.LogPath);

        // The native calculation emits a complete bundle in its own child directory.
        // Publish only the expected products alongside the host's log.
        var folder = LocalPaths.Absolute(Path.Combine(run.Folder, output.Name));
        string path = LocalPaths.Absolute(Path.Combine(folder, "provenance.json"));
        var manifest = JsonNode.Parse(File.ReadAllBytes(path));
        if (manifest?["status"]?.GetValue<string>() != "completed" ||
            manifest["summary"] is not JsonArray summary || !summary.Any(entry => entry?["n"]?.GetValue<long>() > 0))
            throw new MintPyException("invalid_output", "SME2 has no usable soil moisture samples.", 0, run.LogPath);
        // The worker sorts by acquisition date, which can differ from file order.
        var remaining = source.Files.ToHashSet(StringComparer.OrdinalIgnoreCase);
        if (manifest["inputs"] is not JsonArray inputs || inputs.Count != remaining.Count)
            throw new MintPyException("invalid_output", "SME2 source count mismatch.", 0, run.LogPath);
        foreach (var input in inputs)
        {
            if (input?["file"]?.GetValue<string>() is not { } file || !remaining.Remove(file))
                throw new MintPyException("invalid_output", "Unexpected SME2 source.", 0, run.LogPath);
            input["file"] = source.ContentReference(file);
        }
        File.WriteAllBytes(path, JsonSerializer.SerializeToUtf8Bytes(manifest));
        var files = new List<string> { "soil_moisture.h5", "latest_soil_moisture.tif", "area_summary.csv", "provenance.json" };
        if (dates.Count > 1) files.Add("change_last_minus_first.tif");
        foreach (var name in files)
            File.Move(LocalPaths.Absolute(Path.Combine(folder, name)), Path.Combine(run.Folder, name));
        Directory.Delete(folder);
        return run.Result("SME2/native-" + manifest["version"]!.GetValue<string>(), files.ToArray());
    }
}
