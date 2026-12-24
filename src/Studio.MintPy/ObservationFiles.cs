using System.Security.Cryptography;
using System.Text.Json;

namespace Studio.MintPy;

/// <summary>
/// Capture metadata before inspection, then hash only the science files and
/// required metadata selected by the reader. Never load a whole raster into memory.
/// </summary>
internal sealed class ObservationFiles
{
    private sealed record Stamp(string Path, long Length, DateTime LastWriteTimeUtc);
    private readonly Stamp[] _stamps;
    private readonly Dictionary<string, string> _digests = new(StringComparer.OrdinalIgnoreCase);
    public string[] Files { get; }

    public string ContentReference(string path) => _digests.TryGetValue(path, out var digest)
        ? "sha256:" + digest.ToLowerInvariant() : throw Changed();

    private ObservationFiles(IEnumerable<string> paths)
    {
        Files = paths.Order(StringComparer.OrdinalIgnoreCase).ToArray();
        _stamps = Files.Select(path => new FileInfo(path))
            .Select(file => new Stamp(file.FullName, file.Length, file.LastWriteTimeUtc)).ToArray();
    }

    public static ObservationFiles Nisar(IReadOnlyList<string> files, CancellationToken token)
    {
        ArgumentNullException.ThrowIfNull(files);
        if (files.Count == 0) throw new ArgumentException("Supply NISAR HDF5 observations.", nameof(files));
        var paths = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        foreach (var file in files)
        {
            token.ThrowIfCancellationRequested();
            var path = LocalPaths.Absolute(file);
            if (Path.GetExtension(path).ToLowerInvariant() is not (".h5" or ".hdf5" or ".he5") ||
                !File.Exists(path) || !paths.Add(path))
                throw new ArgumentException("Expected distinct local HDF5 files.", nameof(files));
        }
        return new(paths);
    }

    public static ObservationFiles HyP3(string folder, CancellationToken token)
    {
        var files = new List<string>();
        var pending = new Stack<DirectoryInfo>();
        pending.Push(new DirectoryInfo(folder));
        while (pending.TryPop(out var directory))
        {
            token.ThrowIfCancellationRequested();
            foreach (var item in directory.EnumerateFileSystemInfos())
            {
                token.ThrowIfCancellationRequested();
                if (item.Attributes.HasFlag(FileAttributes.ReparsePoint))
                    throw new ArgumentException("HyP3 input folders cannot contain redirected files or directories.");
                if (item is DirectoryInfo subfolder) pending.Push(subfolder);
                else files.Add(item.FullName);
            }
        }
        return new(files);
    }

    public async Task<string> FingerprintAsync(string? expected, IProgress<EngineProgress>? progress,
        CancellationToken token, string[]? selected = null)
    {
        var included = selected?.ToHashSet(StringComparer.OrdinalIgnoreCase);
        var inputs = _stamps.Where(stamp => included is null || included.Contains(stamp.Path)).ToArray();
        if (included is not null && included.Count != inputs.Length) throw Changed();
        foreach (var stamp in inputs)
        {
            token.ThrowIfCancellationRequested();
            progress?.Report(new EngineProgress("Fingerprint", $"Reading input {_digests.Count + 1} of {inputs.Length}."));
            await using var stream = File.OpenRead(LocalPaths.Absolute(stamp.Path));
            var hash = await SHA256.HashDataAsync(stream, token).ConfigureAwait(false);
            _digests.Add(stamp.Path, Convert.ToHexString(hash));
        }
        var records = inputs.Select(stamp => new { stamp, sha256 = _digests[stamp.Path] });
        var fingerprint = Convert.ToHexString(SHA256.HashData(JsonSerializer.SerializeToUtf8Bytes(records)));
        if (expected is not null && fingerprint != expected) throw Changed();
        return fingerprint;
    }

    public async Task CopyCheckedAsync(string source, string target, CancellationToken token)
    {
        if (!_digests.TryGetValue(source, out var expected) ||
            await RunFiles.CopyAsync(source, target, token).ConfigureAwait(false) != expected)
            throw Changed();
    }

    public void EnsureCurrent(ObservationFiles current)
    {
        if (!_stamps.SequenceEqual(current._stamps)) throw Changed();
    }

    private static MintPyException Changed() =>
        new("input_changed", "Observations changed. Inspect the inputs again.");
}
