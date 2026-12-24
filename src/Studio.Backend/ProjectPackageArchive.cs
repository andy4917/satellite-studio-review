using System.IO.Compression;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;

namespace Studio.Backend;

internal sealed class ProjectPackageArchive : IAsyncDisposable
{
    internal const int MaxMembers = 65536;
    private const int MetadataLimit = 32 * 1024 * 1024;
    private const int DirectoryLimit = 16 * 1024 * 1024;
    private const int BufferSize = 128 * 1024;
    private readonly byte[] _buffer = new byte[BufferSize];
    private readonly ZipArchive _zip;
    private readonly Dictionary<string, ZipArchiveEntry> _entries = new(StringComparer.Ordinal);

    internal ProjectPackageArchive(FileStream file, ZipArchiveMode mode, CancellationToken token)
    {
        token.ThrowIfCancellationRequested();
        var directory = mode == ZipArchiveMode.Read
            ? StudyArchive.CheckDirectory(file, 2, MaxMembers, DirectoryLimit, long.MaxValue) : default;
        _zip = new ZipArchive(file, mode, leaveOpen: true);
        if (mode != ZipArchiveMode.Read) return;
        try
        {
            if (directory.Count != _zip.Entries.Count) throw Invalid();
            file.Position = 0;
            using var headers = new BinaryReader(file, Encoding.UTF8, leaveOpen: true);
            foreach (var e in _zip.Entries)
            {
                token.ThrowIfCancellationRequested();
                if (e.IsEncrypted || e.Comment.Length != 0 || (e.ExternalAttributes & 0x410) != 0 ||
                    ((e.ExternalAttributes >> 16) & 0xf000) is not (0 or 0x8000) ||
                    e.Length < 0 || e.Length != e.CompressedLength ||
                    !_entries.TryAdd(e.FullName, e)) throw Invalid();
                CheckLocal(headers, e, directory.Start);
            }
            if (file.Position != directory.Start) throw Invalid();
        }
        catch { _zip.Dispose(); throw; }
    }

    // Never accept an alternate local filename or hidden gap before the central directory.
    private static void CheckLocal(BinaryReader reader, ZipArchiveEntry entry, long directory)
    {
        var stream = reader.BaseStream;
        if (reader.ReadUInt32() != 0x04034b50) throw Invalid();
        reader.ReadUInt16();
        int flags = reader.ReadUInt16();
        if ((flags & ~0x808) != 0 || reader.ReadUInt16() != 0) throw Invalid();
        reader.ReadUInt32();
        uint crc = reader.ReadUInt32(), packed = reader.ReadUInt32(), size = reader.ReadUInt32();
        int nameLength = reader.ReadUInt16(), extra = reader.ReadUInt16();
        if (nameLength > 4096 || !Encoding.UTF8.GetBytes(entry.FullName).AsSpan().SequenceEqual(reader.ReadBytes(nameLength)))
            throw Invalid();
        bool trailer = (flags & 8) != 0;
        if (trailer)
        {
            if (crc != 0 || packed != 0 || size != 0 || extra != 0) throw Invalid();
        }
        else
        {
            if (entry.Crc32 != crc || packed != size) throw Invalid();
            if (size == uint.MaxValue)
            {
                if (extra != 20 || reader.ReadUInt16() != 1 || reader.ReadUInt16() != 16 ||
                    reader.ReadInt64() != entry.Length || reader.ReadInt64() != entry.Length) throw Invalid();
            }
            else if (size != entry.Length || extra != 0) throw Invalid();
        }
        if (entry.Length > directory - stream.Position) throw Invalid();
        stream.Position += entry.Length;
        // A seekable .NET ZIP writer can discover that a member needs ZIP64 only after it starts.
        if (trailer && (reader.ReadUInt32() != entry.Crc32 ||
            reader.ReadInt64() != entry.Length || reader.ReadInt64() != entry.Length)) throw Invalid();
    }

    public ValueTask DisposeAsync() => _zip.DisposeAsync();

    internal static DomainException Invalid() =>
        new("package_invalid", "The package contains incomplete, damaged or unsupported records.");

    internal static string Digest(ReadOnlySpan<byte> bytes) => Convert.ToHexStringLower(SHA256.HashData(bytes));

    private ZipArchiveEntry Add(string key)
    {
        if (_entries.Count >= MaxMembers)
            throw new DomainException("package_limit", "The project has too many package members.");
        var entry = _zip.CreateEntry(key, CompressionLevel.NoCompression);
        if (!_entries.TryAdd(key, entry)) throw Invalid();
        return entry;
    }

    private ZipArchiveEntry Take(string key)
    {
        if (!_entries.Remove(key, out var entry)) throw Invalid();
        return entry;
    }

    internal void CheckComplete()
    {
        if (_entries.Count != 0) throw Invalid();
    }

    internal async Task<Artifact> AddRecordAsync<T>(string key, T record, CancellationToken token)
    {
        token.ThrowIfCancellationRequested();
        var bytes = JsonSerializer.SerializeToUtf8Bytes(record, StudioJson.Options);
        if (bytes.Length > MetadataLimit) throw Invalid();
        await using var stream = await Add(key).OpenAsync(token);
        await stream.WriteAsync(bytes, token);
        return new(key, bytes.Length, Digest(bytes));
    }

    internal T TakeRecord<T>(string key, Artifact? expected, CancellationToken token)
    {
        token.ThrowIfCancellationRequested();
        var entry = Take(key);
        if (entry.Length is <= 0 or > MetadataLimit) throw Invalid();
        var bytes = new byte[(int)entry.Length];
        using (var output = new MemoryStream(bytes, writable: true)) ProductArchive.CopyChecked(entry, output, _buffer, token);
        if (expected != null && expected != new Artifact(key, bytes.Length, Digest(bytes))) throw Invalid();
        return JsonSerializer.Deserialize<T>(bytes, StudioJson.ReadOptions) ?? throw Invalid();
    }

    internal async Task AddFileAsync(string key, string path, Artifact expected, bool source, CancellationToken token)
    {
        Workspace.RequireRegularFile(path);
        await using var input = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.Read, 1,
            FileOptions.Asynchronous | FileOptions.SequentialScan);
        await using var output = await Add(key).OpenAsync(token);
        if (input.Length != expected.Bytes || !await TransferAsync(input, output, expected, token))
            throw new DomainException(source ? "source_changed" : "output_changed",
                "The selected file does not match the recorded version.");
    }

    internal async Task TakeFileAsync(string key, string? destination, Artifact expected, CancellationToken token)
    {
        var entry = Take(key);
        if (entry.Length != expected.Bytes) throw Invalid();
        await using var input = await entry.OpenAsync(token);
        await using var output = destination == null ? null :
            new FileStream(destination, FileMode.CreateNew, FileAccess.Write, FileShare.None, 1,
                FileOptions.Asynchronous | FileOptions.SequentialScan);
        if (!await TransferAsync(input, output, expected, token)) throw Invalid();
        output?.Flush(flushToDisk: true);
    }

    internal static long? Remaining(long budget, int read) =>
        read < 0 || read > budget ? null : budget - read;

    private async Task<bool> TransferAsync(Stream input, Stream? output, Artifact expected, CancellationToken token)
    {
        using var digest = IncrementalHash.CreateHash(HashAlgorithmName.SHA256);
        long remaining = expected.Bytes;
        int read;
        while ((read = await input.ReadAsync(_buffer, token)) > 0)
        {
            if (Remaining(remaining, read) is not { } next) return false;
            remaining = next;
            digest.AppendData(_buffer, 0, read);
            if (output != null) await output.WriteAsync(_buffer.AsMemory(0, read), token);
        }
        token.ThrowIfCancellationRequested();
        return remaining == 0 && Convert.ToHexStringLower(digest.GetHashAndReset()) == expected.Sha256;
    }
}
