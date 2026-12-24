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
            CheckSettings(request, inspection);
            var pixel = request.ReferencePixel;
            if (pixel is not null && ((uint)pixel.Row >= inspection.Height || (uint)pixel.Column >= inspection.Width))
                throw new ArgumentException("The reference pixel must be inside the checked grid.");
            string? date = request.ReferenceDate?.ToString("yyyyMMdd", System.Globalization.CultureInfo.InvariantCulture);
            if (date is not null && !inspection.Dates.Contains(date))
                throw new ArgumentException("The reference date must be a checked acquisition.");
            using var run = new RunFiles(root, "hyp3");
            if (request.ResumeFiles is not null)
                await CopyStageAsync(request.ResumeFiles, run.Folder, token).ConfigureAwait(false);
            await StagePairsAsync(input, pairs, source, run, request, date, progress, token).ConfigureAwait(false);
            source.EnsureCurrent(ObservationFiles.HyP3(input, token));
            await run.WriteProvenanceAsync(new
            {
                inspection,
                request.ReferencePixel,
                request.ReferenceDate,
                request.Area,
                request.MemoryGb,
                request.LastStep,
                ionosphereSha256 = request.Settings?.IonosphereStack?.Sha256,
                weather = request.Settings?.Weather?.Select(file => new { name = Path.GetFileName(file.Path), file.Sha256 }),
                resumed = request.ResumeFiles is not null
            },
                token).ConfigureAwait(false);
            var result = await Worker.InvokeAsync<Displacement>(_python, Operation.RunHyP3,
                new
                {
                    run.Folder,
                    inspection.Dates,
                    request.ReferencePixel,
                    area = request.Area is null ? null : Bounds(request.Area),
                    end = EndStep(request.LastStep),
                    resume = request.ResumeFiles is not null,
                    ion = request.Settings?.IonosphereStack is not null,
                    weather = request.Settings?.Weather is not null
                }, run.LogPath, progress, token).ConfigureAwait(false);
            if (request.LastStep != ProcessingStep.LoadData &&
                ((pixel is not null && (result.RefRow is null || result.RefColumn is null ||
                  ReferencePixel.Local(pixel.Row, result.RowOffset, result.Height) != result.RefRow ||
                  ReferencePixel.Local(pixel.Column, result.ColumnOffset, result.Width) != result.RefColumn)) ||
                 (date is not null && date != result.RefDate)))
                throw new MintPyException("reference_mismatch", "MintPy did not apply the requested reference.", 0, run.LogPath);
            if (request.Area is null && (result.Width != inspection.Width || result.Height != inspection.Height))
                throw new MintPyException("invalid_output", "Unexpected HyP3 grid size.");
            return VerifiedStage(run, result, request.LastStep, inspection.Dates);
        }, cancellationToken);

    private static async Task StagePairsAsync(string input, Pair[] pairs, ObservationFiles files, RunFiles run,
        HyP3Request request, string? date,
        IProgress<EngineProgress>? progress, CancellationToken token)
    {
        var geometry = new Dictionary<string, string>();
        var components = 0;
        for (var index = 0; request.ResumeFiles is null && index < pairs.Length; index++)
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
        if (request.ResumeFiles is null && !geometry.ContainsKey("demFile"))
            throw new MintPyException("invalid_inputs", "The staged observations do not include a DEM.");

        if (request.Settings?.IonosphereStack is { } ion)
        {
            if (request.ResumeFiles is null)
            {
                var target = Directory.CreateDirectory(Path.Combine(run.Folder, "inputs")).FullName;
                await CopyAuxiliaryAsync(ion, Path.Combine(target, "ionStack.h5"), token).ConfigureAwait(false);
            }
            else
            {
                var current = await InspectAuxiliaryAsync(ion.Path, token).ConfigureAwait(false);
                if (!string.Equals(current.Sha256, ion.Sha256, StringComparison.OrdinalIgnoreCase))
                    throw new MintPyException("input_changed", "The ionospheric input changed after validation.");
            }
        }
        if (request.Settings?.Weather is { } weather)
        {
            var target = Directory.CreateDirectory(Path.Combine(run.Folder, "weather")).FullName;
            foreach (var grib in weather)
                await CopyAuxiliaryAsync(grib, Path.Combine(target, Path.GetFileName(grib.Path)), token).ConfigureAwait(false);
        }

        var config = new StringBuilder()
            .AppendLine("mintpy.load.processor = hyp3")
            .AppendLine("mintpy.load.unwFile = inputs_source/*/*_unw_phase.tif")
            .AppendLine("mintpy.load.corFile = inputs_source/*/*_corr.tif")
            .AppendLine(components == pairs.Length
                ? "mintpy.load.connCompFile = inputs_source/*/*_conncomp.tif" : "mintpy.load.connCompFile = no")
            .AppendLine("mintpy.compute.cluster = none")
            .AppendLine("mintpy.plot = no");
        WriteSettings(config, request);
        if (date is not null) config.AppendLine($"mintpy.reference.date = {date}");
        foreach (var (key, path) in geometry) config.AppendLine($"mintpy.load.{key} = {path}");
        await File.WriteAllTextAsync(Path.Combine(run.Folder, "studio.cfg"), config.ToString(), token)
            .ConfigureAwait(false);
    }
}
