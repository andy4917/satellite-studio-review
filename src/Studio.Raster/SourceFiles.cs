using System.Buffers;
using System.Security.Cryptography;

namespace Studio.Raster;

/// <summary>Capture every consulted input, including optional files that did not exist.</summary>
internal sealed class SourceFiles(CancellationToken cancellationToken) : IDisposable
{
    private readonly Dictionary<string, SourceFingerprint> _files = new(
        OperatingSystem.IsWindows() ? StringComparer.OrdinalIgnoreCase : StringComparer.Ordinal);

    // Keep read leases for the entire scan. In particular, never mix two
    // versions of the same optional mask in different areas of a single map.
    private readonly List<FileStream> _leases = [];

    public void Dispose()
    {
        foreach (var file in _leases) file.Dispose();
        _leases.Clear();
    }

    internal SourceFingerprint[] Snapshot() => [.. _files.Values];

    internal string Required(string path) =>
        Optional(path) ?? throw new FileNotFoundException("Missing raster input.", path);

    internal string? Optional(string path)
    {
        path = Path.GetFullPath(path);
        if (!_files.TryGetValue(path, out var fingerprint))
        {
            fingerprint = Capture(path, cancellationToken, _leases);
            _files.Add(path, fingerprint);
        }
        return fingerprint.Size.HasValue ? path : null;
    }

    internal static SourceFingerprint Capture(string path, CancellationToken cancellationToken, List<FileStream>? leases = null)
    {
        cancellationToken.ThrowIfCancellationRequested();
        FileStream? stream = null;
        try
        {
            stream = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.Read,
                bufferSize: 1, FileOptions.SequentialScan);
            long length = stream.Length;
            using var hash = IncrementalHash.CreateHash(HashAlgorithmName.SHA256);
            var buffer = ArrayPool<byte>.Shared.Rent((int)Math.Clamp(length, 1, 256 * 1024));
            try
            {
                int count;
                while ((count = stream.Read(buffer)) > 0)
                {
                    cancellationToken.ThrowIfCancellationRequested();
                    hash.AppendData(buffer, 0, count);
                }
            }
            finally { ArrayPool<byte>.Shared.Return(buffer, clearArray: true); }
            if (stream.Position != length || stream.Length != length)
                throw new SourceChangedException(path);
            var result = new SourceFingerprint(path, length, Convert.ToHexStringLower(hash.GetHashAndReset()));
            if (leases is not null)
            {
                leases.Add(stream);
                stream = null;
            }
            return result;
        }
        catch (IOException error) when (error is FileNotFoundException or DirectoryNotFoundException)
        {
            return new SourceFingerprint(path, null, null);
        }
        finally { stream?.Dispose(); }
    }
}
