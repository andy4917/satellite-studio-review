using System.Security.Cryptography;
using System.Text.Json;

namespace Studio.MintPy;

internal sealed class RunFiles
{
    public string Folder { get; }
    public string LogPath => Path.Combine(Folder, "engine.log");

    public RunFiles(string root, string prefix)
    {
        Folder = Path.Combine(root, $"{prefix}_{Guid.NewGuid():N}");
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
        return new EngineResult(Folder, outputs.AsReadOnly(), LogPath, version);
    }
}
