using System.Text;

namespace Studio.MintPy;

public sealed partial class MintPyEngine
{
    public Task<EngineResult> RunHyP3Async(HyP3Request request, IProgress<EngineProgress>? progress = null,
                                          CancellationToken cancellationToken = default) =>
        WithDeadlineAsync(async token =>
        {
            ArgumentNullException.ThrowIfNull(request);
            var input = LocalPaths.Absolute(request.InputDirectory);
            var root = OutputRoot(request.OutputRoot, input);
            var (inspection, pairs, source) = await InspectPairsAsync(input, request.ExpectedFingerprint, progress, token)
                .ConfigureAwait(false);
            if (!inspection.Ready)
                throw new MintPyException("invalid_inputs", string.Join(Environment.NewLine, inspection.Issues));
            var pixel = request.ReferencePixel;
            if (pixel is not null && ((uint)pixel.Row >= inspection.Height || (uint)pixel.Column >= inspection.Width))
                throw new ArgumentException("The reference pixel must be inside the checked grid.");
            string? date = request.ReferenceDate?.ToString("yyyyMMdd", System.Globalization.CultureInfo.InvariantCulture);
            if (date is not null && !inspection.Dates.Contains(date))
                throw new ArgumentException("The reference date must be a checked acquisition.");
            var run = new RunFiles(root, "hyp3");
            await StagePairsAsync(input, pairs, source, run, pixel, date, progress, token).ConfigureAwait(false);
            source.EnsureCurrent(ObservationFiles.HyP3(input, token));
            await run.WriteProvenanceAsync(new { input, inspection, pairs, request.ReferencePixel, request.ReferenceDate },
                token).ConfigureAwait(false);
            var result = await Worker.InvokeAsync<Displacement>(_python, Operation.RunHyP3,
                new { run.Folder }, run.LogPath, progress, token).ConfigureAwait(false);
            if ((pixel is not null && (pixel.Row != result.RefRow || pixel.Column != result.RefColumn)) ||
                (date is not null && date != result.RefDate))
                throw new MintPyException("reference_mismatch", "MintPy did not apply the requested reference.", 0, run.LogPath);
            return DisplacementResult(run, result, inspection.Dates, inspection.Width, inspection.Height);
        }, cancellationToken);

    private static async Task StagePairsAsync(string input, Pair[] pairs, ObservationFiles files, RunFiles run,
        ReferencePixel? pixel, string? date,
        IProgress<EngineProgress>? progress, CancellationToken token)
    {
        var geometry = new Dictionary<string, string>();
        var components = 0;
        for (var index = 0; index < pairs.Length; index++)
        {
            token.ThrowIfCancellationRequested();
            var pair = pairs[index];
            var stem = pair.Stem;
            if (!LocalPaths.Within(pair.Path, input) || pair.Variant is not ("" or "_clip" or "_clipped") ||
                !stem.All(c => char.IsAsciiLetterOrDigit(c) || c is '_' or '-') ||
                Path.GetFileName(pair.Path) != $"{stem}_unw_phase{pair.Variant}.tif")
                throw new MintPyException("invalid_inputs", "Unexpected HyP3 source filename.");

            progress?.Report(new EngineProgress("StageHyP3", $"Copying pair {index + 1} of {pairs.Length}."));
            var folder = Path.GetDirectoryName(pair.Path)!;
            var relative = $"inputs_source/pair_{index:D4}";
            var copy = Directory.CreateDirectory(Path.Combine(run.Folder, relative)).FullName;
            await files.CopyCheckedAsync(Path.Combine(folder, stem + ".txt"),
                Path.Combine(copy, stem + ".txt"), token).ConfigureAwait(false);
            foreach (var role in new[] { "unw_phase", "corr", "conncomp", "dem", "lv_theta", "lv_phi" })
            {
                var source = Path.Combine(folder, $"{stem}_{role}{pair.Variant}.tif");
                if (!File.Exists(source) && role is not ("unw_phase" or "corr")) continue;
                var name = $"{stem}_{role}.tif";
                await files.CopyCheckedAsync(source, Path.Combine(copy, name), token).ConfigureAwait(false);
                if (role == "conncomp") components++;
                var key = role switch { "dem" => "demFile", "lv_theta" => "incAngleFile", "lv_phi" => "azAngleFile", _ => null };
                if (key is not null) geometry.TryAdd(key, $"{relative}/{name}");
            }
        }
        if (!geometry.ContainsKey("demFile"))
            throw new MintPyException("invalid_inputs", "The staged observations do not include a DEM.");

        // Fixed offline template. Only normalized, app-created relative paths are used.
        var config = new StringBuilder()
            .AppendLine("mintpy.load.processor = hyp3")
            .AppendLine("mintpy.load.unwFile = inputs_source/*/*_unw_phase.tif")
            .AppendLine("mintpy.load.corFile = inputs_source/*/*_corr.tif")
            .AppendLine(components == pairs.Length
                ? "mintpy.load.connCompFile = inputs_source/*/*_conncomp.tif" : "mintpy.load.connCompFile = no")
            .AppendLine("mintpy.compute.cluster = none")
            .AppendLine("mintpy.plot = no")
            .AppendLine("mintpy.troposphericDelay.method = no")
            .AppendLine("mintpy.topographicResidual = no")
            .AppendLine("mintpy.ionosphericDelay.method = no")
            .AppendLine("mintpy.solidEarthTides = no")
            .AppendLine("mintpy.unwrapError.method = no")
            .AppendLine("mintpy.deramp = no");
        if (pixel is not null)
            config.AppendLine(FormattableString.Invariant($"mintpy.reference.yx = {pixel.Row},{pixel.Column}"));
        if (date is not null) config.AppendLine($"mintpy.reference.date = {date}");
        foreach (var (key, path) in geometry) config.AppendLine($"mintpy.load.{key} = {path}");
        await File.WriteAllTextAsync(Path.Combine(run.Folder, "studio.cfg"), config.ToString(), token)
            .ConfigureAwait(false);
    }
}
