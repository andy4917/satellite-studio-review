using System.Security.Cryptography;
using System.Text.Json;

namespace Studio.MintPy;

internal sealed class RunFiles : IDisposable
{
    private bool _complete;
    private readonly string _root;
    public string Folder { get; }
    public string LogPath => Path.Combine(Folder, "engine.log");

    public RunFiles(string root, string prefix)
    {
        _root = LocalPaths.Absolute(root);
        Folder = Path.Combine(_root, $"{prefix}_{Guid.NewGuid():N}");
        Directory.CreateDirectory(Folder);
        using var log = new FileStream(LogPath, FileMode.CreateNew, FileAccess.Write);
    }

    public static async Task<string> CopyAsync(string source, string target, CancellationToken token)
    {
        token.ThrowIfCancellationRequested();
        var path = LocalPaths.Absolute(source);
        await using var input = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.Read,
            65536, FileOptions.Asynchronous | FileOptions.SequentialScan);
        await using var output = new FileStream(target, FileMode.CreateNew, FileAccess.Write, FileShare.None,
            65536, FileOptions.Asynchronous | FileOptions.SequentialScan);
        using var digest = SHA256.Create();
        await using var checkedOutput = new CryptoStream(output, digest, CryptoStreamMode.Write, leaveOpen: true);
        await input.CopyToAsync(checkedOutput, token).ConfigureAwait(false);
        await checkedOutput.FlushFinalBlockAsync(token).ConfigureAwait(false);
        return Convert.ToHexString(digest.Hash!);
    }

    public async Task WriteProvenanceAsync(object inputs, CancellationToken token)
    {
        await using var output = new FileStream(Path.Combine(Folder, "studio-input.json"), FileMode.CreateNew);
        await JsonSerializer.SerializeAsync(output, inputs, JsonSerializerOptions.Web, token).ConfigureAwait(false);
    }

    public EngineResult Result(string version, string[] required, params string[] optional)
    {
        var outputs = new List<string>();
        foreach (var name in required.Concat(optional))
        {
            var path = LocalPaths.Absolute(Path.Combine(Folder, name));
            if (!File.Exists(path) && optional.Contains(name)) continue;
            if (!File.Exists(path) || new FileInfo(path).Length == 0)
                throw new MintPyException("invalid_output", $"Missing or empty engine output: {name}.", 0, LogPath);
            outputs.Add(path);
        }
        _complete = true;
        return new EngineResult(Folder, outputs.AsReadOnly(), LogPath, version);
    }

    public void Dispose()
    {
        if (_complete || !Directory.Exists(Folder)) return;
        try
        {
            var dir = new DirectoryInfo(LocalPaths.Absolute(Folder));
            if (dir.Parent?.FullName != _root) throw new IOException("Unexpected processing directory.");
            foreach (var file in dir.EnumerateFileSystemInfos())
            {
                if (file.Attributes.HasFlag(FileAttributes.ReparsePoint))
                    throw new IOException("Unexpected redirect in the private processing directory.");
                if (file is DirectoryInfo child &&
                    (child.Name is "inputs_source" or "inputs" or "uncorrected" or "weather" ||
                     child.Name.StartsWith("sme2_", StringComparison.Ordinal) &&
                     Guid.TryParseExact(child.Name[5..], "N", out _)))
                    child.Delete(recursive: true);
                else if (file is FileInfo item && item.Extension is ".h5" or ".he5" or ".tif") item.Delete();
            }
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or ArgumentException)
        {
            throw new MintPyException("cleanup_failed", "Private working files could not be released.", logPath: LogPath, inner: ex);
        }
    }
}
