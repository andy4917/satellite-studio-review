using System.IO.Compression;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using Studio.MintPy;

namespace Studio.Backend;

/// <summary>Path-free study products only. The manifest detects changed bytes, not authorship.</summary>
public static class StudyArchive
{
    private const string Study = "study.json", Residual = "map-fit-rmse.tif";
    private const string Readme = "README.ko.txt", Index = "manifest.json";
    private const long GiB = 1L << 30, TotalLimit = 8 * GiB;
    private const int BufferSize = 64 * 1024;
    private static readonly UTF8Encoding Utf8 = new(false, true);
    private sealed record Manifest(int Schema, Artifact[] Files);

    private static string[] Products(bool velocity) => velocity
        ? [Study, "map.csv", "map.tif", "map-samples.tif", Residual]
        : [Study, "map.csv", "map.tif", "map-samples.tif"];

    // Bound decoded bytes rather than compression ratios. Large uniform rasters and
    // repeated CSV records can legitimately compress very well.
    private static long Limit(string name) => name switch
    {
        Index => 16 * 1024,
        Readme => 64 * 1024,
        Study => 32 * 1024 * 1024,
        "map.csv" => 6 * GiB,
        "map.tif" or "map-samples.tif" or Residual => GiB,
        _ => throw new InvalidDataException("Unexpected study archive member.")
    };

    public static async Task WriteAsync(Jobs jobs, JobRecord verified, string archivePath, string description,
        bool velocity, CancellationToken token = default)
    {
        token.ThrowIfCancellationRequested();
        if (verified.Status != JobStatus.Successful || verified.Process != "study.run" ||
            jobs.Get(verified.ProjectId, verified.Id).Process != "study.run")
            throw new DomainException("result_unavailable", "Only successful study runs can be shared.");
        ArgumentException.ThrowIfNullOrWhiteSpace(description);
        if (description.Contains('\0') || Utf8.GetByteCount(description) > Limit(Readme))
            throw new ArgumentException("Use a UTF-8 description of up to 64 KiB.", nameof(description));
        var path = LocalPaths.Absolute(archivePath);
        if (!Path.GetExtension(path).Equals(".zip", StringComparison.OrdinalIgnoreCase))
            throw new ArgumentException("Choose a new .zip file.", nameof(archivePath));
        if (File.Exists(path) || Directory.Exists(path)) throw new IOException("The destination already exists.");
        var products = Products(velocity).Select(name => verified.Outputs.SingleOrDefault(a => a.Name == name)
            ?? throw new InvalidDataException($"Missing study product: {name}.")).ToArray();
        var text = Utf8.GetBytes(description);
        Artifact[] files = [.. products, new(Readme, text.Length, Convert.ToHexStringLower(SHA256.HashData(text)))];
        var manifest = JsonSerializer.SerializeToUtf8Bytes(new Manifest(1, files), StudioJson.Options);
        CheckSizes(files.Select(a => (a.Name, a.Bytes)).Append((Index, manifest.LongLength)));

        var temporary = Path.Combine(Path.GetDirectoryName(path)!, $".{Guid.NewGuid():N}.partial");
        bool created = false;
        try
        {
            await using (var stream = new FileStream(temporary, FileMode.CreateNew, FileAccess.ReadWrite,
                FileShare.None, BufferSize, FileOptions.Asynchronous))
            {
                created = true;
                await using (var zip = new ZipArchive(stream, ZipArchiveMode.Create, leaveOpen: true))
                {
                    foreach (var product in products)
                    {
                        await using var input = await jobs.OpenVerifiedOutputAsync(verified, product.Name, token);
                        // GeoRaster already writes compressed TIFF tiles. Spend compression time on CSV and JSON.
                        var level = product.Name.EndsWith(".tif", StringComparison.Ordinal)
                            ? CompressionLevel.NoCompression : CompressionLevel.Optimal;
                        await using var output = await zip.CreateEntry(product.Name, level).OpenAsync(token);
                        await input.CopyToAsync(output, BufferSize, token);
                    }
                    await using (var output = await zip.CreateEntry(Readme).OpenAsync(token))
                        await output.WriteAsync(text, token);
                    await using (var output = await zip.CreateEntry(Index).OpenAsync(token))
                        await output.WriteAsync(manifest, token);
                }
                stream.Flush(flushToDisk: true);
                var checkedFiles = await VerifyStreamAsync(stream, token);
                if (!files.SequenceEqual(checkedFiles))
                    throw new InvalidDataException("The archive differs from the reviewed products.");
            }
            token.ThrowIfCancellationRequested();
            File.Move(temporary, path, overwrite: false);
            created = false;
        }
        finally
        {
            if (created) File.Delete(temporary);
        }
    }

    /// <summary>Check the allowlist, study type and every payload's length and SHA-256 without extraction.</summary>
    public static async Task<Artifact[]> VerifyAsync(string archivePath, CancellationToken token = default)
    {
        token.ThrowIfCancellationRequested();
        await using var stream = new FileStream(LocalPaths.Absolute(archivePath), FileMode.Open,
            FileAccess.Read, FileShare.Read, BufferSize, FileOptions.Asynchronous);
        return await VerifyStreamAsync(stream, token);
    }

    private static async Task<Artifact[]> VerifyStreamAsync(FileStream stream, CancellationToken token)
    {
        token.ThrowIfCancellationRequested();
        CheckDirectory(stream, 6, 7, 65536, TotalLimit);
        using var archive = new ZipArchive(stream, ZipArchiveMode.Read, leaveOpen: true);
        var entries = new Dictionary<string, ZipArchiveEntry>(StringComparer.Ordinal);
        foreach (var entry in archive.Entries)
        {
            // Reject encrypted files, directories, symlinks, device entries and arbitrary comments.
            if (entry.IsEncrypted || entry.Comment.Length != 0 || (entry.ExternalAttributes & 0x410) != 0 ||
                ((entry.ExternalAttributes >> 16) & 0xf000) is not (0 or 0x8000) ||
                !entries.TryAdd(entry.FullName, entry))
                throw new InvalidDataException("Expected unique regular files in the study archive.");
        }
        CheckSizes(entries.Values.Select(e => (e.FullName, e.Length)));
        if (!entries.ContainsKey(Index) || !entries.ContainsKey(Study))
            throw new InvalidDataException("Missing study or manifest.");
        try
        {
            var manifest = JsonSerializer.Deserialize<Manifest>(await Bytes(entries[Index], token), StudioJson.ReadOptions);
            if (manifest is not { Schema: 1 } || manifest.Files.Length != entries.Count - 1)
                throw new InvalidDataException("Unsupported or incomplete study manifest.");
            var declared = new Dictionary<string, Artifact>(StringComparer.Ordinal);
            foreach (var file in manifest.Files)
            {
                if (file is null || file.Name == Index || !entries.TryGetValue(file.Name, out var entry) ||
                    file.Bytes != entry.Length || !Digest(file.Sha256) || !declared.TryAdd(file.Name, file))
                    throw new InvalidDataException("Invalid or duplicate study manifest entry.");
            }

            var study = await Bytes(entries[Study], token);
            string[] expected = [.. Products(IsVelocity(study)), Readme];
            if (declared.Count != expected.Length || expected.Any(name => !declared.ContainsKey(name)))
                throw new InvalidDataException("Study products do not match the chosen measure.");
            var buffer = new byte[BufferSize];
            foreach (var name in expected)
            {
                token.ThrowIfCancellationRequested();
                byte[] digest;
                if (name == Study) digest = SHA256.HashData(study);
                else if (name == Readme)
                {
                    var bytes = await Bytes(entries[name], token);
                    if (bytes.Contains((byte)0) || string.IsNullOrWhiteSpace(Utf8.GetString(bytes)))
                        throw new InvalidDataException("Expected a UTF-8 study description.");
                    digest = SHA256.HashData(bytes);
                }
                else digest = await HashEntry(entries[name], buffer, token);
                if (Convert.ToHexStringLower(digest) != declared[name].Sha256)
                    throw new InvalidDataException($"Study archive checksum mismatch: {name}.");
            }
            token.ThrowIfCancellationRequested();
            return expected.Select(name => declared[name]).ToArray();
        }
        catch (Exception ex) when (ex is JsonException or DecoderFallbackException)
        {
            throw new InvalidDataException("Invalid study archive metadata.", ex);
        }
    }

    private static bool Digest(string? value) => value is { Length: 64 } && value.All(char.IsAsciiHexDigitLower);

    private static bool IsVelocity(byte[] bytes)
    {
        using var study = JsonDocument.Parse(bytes, new JsonDocumentOptions { AllowDuplicateProperties = false, MaxDepth = 48 });
        var root = study.RootElement;
        if (root.ValueKind != JsonValueKind.Object || !root.TryGetProperty("schema", out var schema) ||
            schema.ValueKind != JsonValueKind.Number || !schema.TryGetInt32(out int value) || value != 1 ||
            !root.TryGetProperty("planId", out var plan) || plan.ValueKind != JsonValueKind.String || !Digest(plan.GetString()) ||
            !root.TryGetProperty("period", out var period) || period.ValueKind != JsonValueKind.Object ||
            !period.TryGetProperty("measure", out var measure) || measure.ValueKind != JsonValueKind.String ||
            measure.GetString() is not ("epoch" or "change" or "velocity"))
            throw new InvalidDataException("Invalid study version, plan or measure.");
        return measure.GetString() == "velocity";
    }

    private static void CheckSizes(IEnumerable<(string Name, long Bytes)> entries)
    {
        long remaining = TotalLimit;
        foreach (var (name, bytes) in entries)
        {
            if (bytes <= 0 || bytes > Limit(name) || bytes > remaining)
                throw new InvalidDataException("Empty or oversized study archive member, or more than 8 GiB in total.");
            remaining -= bytes;
        }
    }

    private static async Task<byte[]> Bytes(ZipArchiveEntry entry, CancellationToken token)
    {
        var bytes = new byte[checked((int)entry.Length)];
        await using var input = await entry.OpenAsync(token);
        try { await input.ReadExactlyAsync(bytes, token); }
        catch (EndOfStreamException ex) { throw new InvalidDataException("Truncated archive metadata.", ex); }
        if (await input.ReadAsync(new byte[1], token) != 0)
            throw new InvalidDataException("Incorrect metadata length.");
        return bytes;
    }

    private static async Task<byte[]> HashEntry(ZipArchiveEntry entry, byte[] buffer, CancellationToken token)
    {
        using var hash = IncrementalHash.CreateHash(HashAlgorithmName.SHA256);
        await using var input = await entry.OpenAsync(token);
        int prefix = (int)Math.Min(4096L, entry.Length);
        try { await input.ReadExactlyAsync(buffer.AsMemory(0, prefix), token); }
        catch (EndOfStreamException ex) { throw new InvalidDataException("Truncated study product.", ex); }
        CheckFormat(entry.FullName, buffer.AsSpan(0, prefix));
        hash.AppendData(buffer, 0, prefix);
        long remaining = entry.Length - prefix;
        int count;
        while ((count = await input.ReadAsync(buffer, token)) != 0)
        {
            token.ThrowIfCancellationRequested();
            if (count > remaining) throw new InvalidDataException("Archive member exceeds its declared size.");
            remaining -= count;
            hash.AppendData(buffer, 0, count);
        }
        if (remaining != 0) throw new InvalidDataException("Truncated archive member.");
        return hash.GetHashAndReset();
    }

    // Reject renamed non-map files without trying to decode pixels or infer scientific validity.
    private static void CheckFormat(string name, ReadOnlySpan<byte> prefix)
    {
        if (name == "map.csv")
        {
            int newline = prefix.IndexOf((byte)'\n');
            if (newline <= 0) throw new InvalidDataException("Missing map CSV header.");
            string header = Utf8.GetString(prefix[..newline]).TrimStart('\uFEFF').TrimEnd('\r');
            if (!header.Contains(',') || header.Any(char.IsControl) || header.Split(',').Any(string.IsNullOrWhiteSpace))
                throw new InvalidDataException("Invalid map CSV header.");
            return;
        }
        if (prefix.Length >= 8 && (prefix.StartsWith("II*\0"u8) || prefix.StartsWith("MM\0*"u8))) return;
        if (prefix.Length >= 16 && (prefix.StartsWith("II+\0\b\0\0\0"u8) || prefix.StartsWith("MM\0+\0\b\0\0"u8))) return;
        throw new InvalidDataException("Expected TIFF or BigTIFF map bytes.");
    }

    // ZipArchive materializes the central directory on first use. Before it can
    // allocate, bound the directory of this fixed, single-volume, comment-free format.
    internal static (int Count, long Start) CheckDirectory(FileStream stream, int minCount, int maxCount,
        int maxDirectory, long maxBytes)
    {
        const uint End = 0x06054b50, Locator64 = 0x07064b50, End64 = 0x06064b50;
        const int Footer = 22, ExtendedFooter = 56 + 20 + Footer;
        static InvalidDataException Invalid() => new("Invalid or oversized ZIP directory.");
        if (stream.Length < Footer || stream.Length > maxBytes) throw Invalid();
        using var reader = new BinaryReader(stream, Utf8, leaveOpen: true);
        long end = stream.Length - Footer;
        stream.Position = end;
        if (reader.ReadUInt32() != End || reader.ReadUInt32() != 0) throw Invalid();
        long count = reader.ReadUInt16();
        if (reader.ReadUInt16() != count) throw Invalid();
        long size = reader.ReadUInt32(), start = reader.ReadUInt32();
        if (reader.ReadUInt16() != 0) throw Invalid();
        if (start == uint.MaxValue || size == uint.MaxValue || count == ushort.MaxValue)
        {
            if (stream.Length < ExtendedFooter) throw Invalid();
            end = stream.Length - ExtendedFooter;
            stream.Position = end;
            if (reader.ReadUInt32() != End64 || reader.ReadUInt64() != 44) throw Invalid();
            stream.Position += 4; // version fields
            if (reader.ReadUInt64() != 0) throw Invalid();
            count = reader.ReadInt64();
            if (reader.ReadInt64() != count) throw Invalid();
            size = reader.ReadInt64();
            start = reader.ReadInt64();
            if (reader.ReadUInt32() != Locator64 || reader.ReadUInt32() != 0 ||
                reader.ReadInt64() != end || reader.ReadUInt32() != 1) throw Invalid();
        }
        if (count < minCount || count > maxCount || size <= 0 || size > maxDirectory ||
            size > end || start != end - size) throw Invalid();
        stream.Position = 0;
        return ((int)count, start);
    }
}
