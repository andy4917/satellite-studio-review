using System.Security.Cryptography;

namespace Studio.MintPy;

public sealed record NisarFolderInspection(string[] Files, NisarInspection Inspection);

public sealed partial class MintPyEngine
{
    private sealed record Issue(string Code, string Message);
    private sealed record Pair(string Path, string Stem, string Variant);
    private sealed record HyP3Data(
        string Status, Pair[] Pairs, string[] Dates, int Width, int Height, Issue[] Messages, string[] Directions,
        string[] Sources, HyP3Details Details);
    private sealed record NisarData(
        string Kind, int FileCount, string[] Dates, int Width, int Height, bool TimeSeriesReady, NisarDetails Details);

    public Task<HyP3Inspection> InspectHyP3Async(string inputDirectory, IProgress<EngineProgress>? progress = null,
                                                 CancellationToken cancellationToken = default) =>
        WithDeadlineAsync(async token =>
        {
            var result = await InspectPairsAsync(LocalPaths.Absolute(inputDirectory), null, progress, token)
                .ConfigureAwait(false);
            return result.Inspection;
        }, cancellationToken);

    public Task<NisarInspection> InspectNisarAsync(IReadOnlyList<string> files, IProgress<EngineProgress>? progress = null,
                                                   CancellationToken cancellationToken = default) =>
        WithDeadlineAsync(token => InspectProductsAsync(ObservationFiles.Nisar(files, token), null, progress, token),
                          cancellationToken);

    public async Task<NisarFolderInspection> InspectNisarFolderAsync(string folder, CancellationToken token)
    {
        var files = ObservationFiles.HyP3(LocalPaths.Absolute(folder), token).Files
            .Where(path => Path.GetExtension(path).ToLowerInvariant() is ".h5" or ".hdf5" or ".he5").ToArray();
        if (files.Length > 4096) throw new ArgumentException("Select a smaller NISAR observation set.");
        return new(files, await InspectNisarAsync(files, cancellationToken: token).ConfigureAwait(false));
    }

    public static async Task<AuxiliaryFile> InspectAuxiliaryAsync(string path, CancellationToken token)
    {
        string file = LocalPaths.Absolute(path);
        if (Path.GetExtension(file).ToLowerInvariant() is not (".h5" or ".grb"))
            throw new ArgumentException("Select a local ionospheric stack or ERA5 GRIB file.");
        await using var source = File.OpenRead(file);
        var digest = await SHA256.HashDataAsync(source, token).ConfigureAwait(false);
        return new(file, Convert.ToHexStringLower(digest));
    }

    private async Task<NisarInspection> InspectProductsAsync(ObservationFiles source, string? expectedFingerprint,
        IProgress<EngineProgress>? progress, CancellationToken token)
    {
        var fingerprint = await source.FingerprintAsync(expectedFingerprint, progress, token).ConfigureAwait(false);
        var data = await Worker.InvokeAsync<NisarData>(_python, Operation.InspectNisar,
            new { source.Files }, null, progress, token).ConfigureAwait(false);
        source.EnsureCurrent(ObservationFiles.Nisar(source.Files, token));
        return new(data.Kind, data.FileCount, data.Dates, data.Width, data.Height,
                   data.TimeSeriesReady, fingerprint, data.Details);
    }

    private async Task<(HyP3Inspection Inspection, Pair[] Pairs, ObservationFiles Source)> InspectPairsAsync(string folder,
        string? expectedFingerprint, IProgress<EngineProgress>? progress, CancellationToken token)
    {
        if (!Directory.Exists(folder)) throw new DirectoryNotFoundException(folder);
        var source = ObservationFiles.HyP3(folder, token);
        var data = await Worker.InvokeAsync<HyP3Data>(_python, Operation.InspectHyP3, new { folder },
            null, progress, token).ConfigureAwait(false);
        var fingerprint = await source.FingerprintAsync(expectedFingerprint, progress, token, data.Sources)
            .ConfigureAwait(false);
        source.EnsureCurrent(ObservationFiles.HyP3(folder, token));

        // V11 marks many loader errors as warnings to support manual review.
        // Unattended execution must not submit incomplete pairs or an invalid network.
        var orbit = data.Directions.Length == 1 ? data.Directions[0] : null;
        bool compatible = data.Status == "READY" || (data.Status == "PREPROCESSING REQUIRED" &&
            data.Details.GridStatus == "CROP_ONLY" && data.Details.CommonArea is not null);
        var ready = compatible && data.Pairs.Length > 0 && data.Dates.Length >= 2 &&
                    orbit is "ASCENDING" or "DESCENDING" &&
                    data.Messages.All(issue => issue.Code is "OPTIONAL_COMPONENTS" or "UNKNOWN_ORBIT"
                        or "ARCHIVES_NOT_CHECKED" or "ADDITIONAL_DATA");
        var issues = data.Messages.Select(m => $"{m.Code}: {m.Message}").ToList();
        if (!ready && issues.Count == 0) issues.Add($"Observation check: {data.Status}");
        var inspection = new HyP3Inspection(ready, data.Pairs.Length, data.Dates, orbit,
            data.Width, data.Height, fingerprint, issues, data.Details);
        return (inspection, data.Pairs, source);
    }
}
