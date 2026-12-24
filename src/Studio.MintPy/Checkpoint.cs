namespace Studio.MintPy;

public sealed partial class MintPyEngine
{
    private static async Task CopyStageAsync(IReadOnlyList<AuxiliaryFile> files, string root,
        CancellationToken token)
    {
        var inputs = Directory.CreateDirectory(Path.Combine(root, "inputs")).FullName;
        var names = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        foreach (var item in files)
        {
            token.ThrowIfCancellationRequested();
            var name = Path.GetFileName(item.Path);
            if (name is not ("ifgramStack.h5" or "geometryGeo.h5" or "ionStack.h5" or "tropoStack.h5"
                or "setStack.h5" or "waterMask.h5" or "validation.json") || !names.Add(name))
                throw new MintPyException("invalid_stage", "Unexpected or duplicate stage artifact.");
            string target = name switch
            {
                "validation.json" => Path.Combine(root, "previous-validation.json"),
                "waterMask.h5" => Path.Combine(root, name),
                _ => Path.Combine(inputs, name)
            };
            await CopyAuxiliaryAsync(item, target, token).ConfigureAwait(false);
        }
        if (!names.Contains("ifgramStack.h5") || !names.Contains("geometryGeo.h5") || !names.Contains("validation.json"))
            throw new MintPyException("invalid_stage", "The verified loader checkpoint is incomplete.");
    }

    private static async Task CopyAuxiliaryAsync(AuxiliaryFile item, string path, CancellationToken token)
    {
        if (item.Sha256.Length != 64 || !item.Sha256.All(Uri.IsHexDigit))
            throw new ArgumentException("The auxiliary input requires a SHA-256 digest.");
        string content = await RunFiles.CopyAsync(LocalPaths.Absolute(item.Path), path, token).ConfigureAwait(false);
        if (!string.Equals(content, item.Sha256, StringComparison.OrdinalIgnoreCase))
            throw new MintPyException("input_changed", "A processing input changed after verification.");
    }

    private static EngineResult VerifiedStage(RunFiles run, Displacement data, ProcessingStep step,
        IReadOnlyList<string> dates)
    {
        if (!data.Loaded || data.Width <= 0 || data.Height <= 0 ||
            !dates.Select(x => x.Replace("-", "")).SequenceEqual(data.Dates))
            throw new MintPyException("invalid_output", "The loaded grid and observation dates differ.", 0, run.LogPath);
        if (step == ProcessingStep.LoadData)
            return run.Result(data.EngineVersion,
                ["validation.json", "inputs/ifgramStack.h5", "inputs/geometryGeo.h5"],
                "inputs/ionStack.h5", "inputs/tropoStack.h5", "inputs/setStack.h5", "studio.cfg", "nisar.cfg", "waterMask.h5");
        var result = DisplacementResult(run, data, dates);
        if (step == ProcessingStep.HdfEos5 && !result.Outputs.Any(p => Path.GetFileName(p) == "displacement.he5"))
            throw new MintPyException("invalid_output", "Missing requested HDF-EOS5 output.", 0, run.LogPath);
        return result;
    }
}
