using System.IO.Compression;
using System.Text.RegularExpressions;

namespace Studio.Backend;

public static class TransferPolicy
{
    public static bool CanAppend(long retained, long expected, long first, long last, long total, bool sameEntity) =>
        sameEntity && retained > 0 && retained < expected && expected == total &&
        first == retained && last == expected - 1;

    internal static bool Secure(Uri uri) =>
        uri.IsAbsoluteUri && uri.Scheme == Uri.UriSchemeHttps && uri.IsDefaultPort &&
        uri.HostNameType == UriHostNameType.Dns && uri.Host == uri.IdnHost &&
        uri.UserInfo.Length == 0 && uri.Fragment.Length == 0 && uri.OriginalString.Length <= 8192 &&
        !uri.OriginalString.Any(c => char.IsControl(c) || c == '\\');

    internal const string AsterOrigin = "https://data.lpdaac.earthdatacloud.nasa.gov/lp-prod-protected/ASTGTM.003/";

    internal static bool AsterStorage(Uri uri, string name, int redirects)
    {
        if (!Secure(uri)) return false;
        if (redirects == 0) return uri.OriginalString == AsterOrigin + name;
        return uri.Host switch
        {
            "data.lpdaac.earthdatacloud.nasa.gov" or "s3.us-west-2.amazonaws.com" or "s3.amazonaws.com" =>
                uri.AbsolutePath == "/lp-prod-protected/ASTGTM.003/" + name,
            "lp-prod-protected.s3.us-west-2.amazonaws.com" or "lp-prod-protected.s3.amazonaws.com" =>
                uri.AbsolutePath == "/ASTGTM.003/" + name,
            _ => false
        };
    }

    internal static bool SourceHost(Uri uri) =>
        Secure(uri) && uri.Host is "datapool.asf.alaska.edu" or "sentinel1-burst.asf.alaska.edu"
            or "sentinel1.asf.alaska.edu" or "cumulus.asf.alaska.edu";

    internal static bool SourceStorage(Uri uri) => SourceHost(uri) || Secure(uri) &&
        Regex.IsMatch(uri.Host, @"^asf-[a-z0-9-]+\.s3(?:[.-][a-z0-9-]+)?\.amazonaws\.com\z");

    internal static Uri? ResultUri(string? value)
    {
        if (!Uri.TryCreate(value, UriKind.Absolute, out var uri) || !Secure(uri)) return null;
        if (uri.Host is "d3gm2hf49xd6jj.cloudfront.net" or "hyp3.asf.alaska.edu" or "hyp3-api.asf.alaska.edu")
            return uri;
        if (Regex.IsMatch(uri.Host, @"^hyp3-[a-z0-9-]+\.s3(?:[.-][a-z0-9-]+)?\.amazonaws\.com\z")) return uri;
        return Regex.IsMatch(uri.Host, @"^s3(?:[.-][a-z0-9-]+)?\.amazonaws\.com\z")
            && Regex.IsMatch(uri.AbsolutePath, @"^/hyp3-[a-z0-9-]+/") ? uri : null;
    }

    internal static bool FileName(string name)
    {
        if (string.IsNullOrWhiteSpace(name) || name.Length > 220 || name.Trim() != name || name.EndsWith('.') ||
            name.Any(c => char.IsControl(c) || "<>:\"/\\|?*".Contains(c))) return false;
        var device = name.Split('.')[0].TrimEnd().ToUpperInvariant();
        return !Regex.IsMatch(device, @"^(CON|CONIN\$|CONOUT\$|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³])\z");
    }
}

internal static class ProductArchive
{
    private const int MaxEntries = 50_000;
    private const long MaxUnpackedBytes = 256L << 30;

    internal static IEnumerable<ZipArchiveEntry> Files(ZipArchive zip, CancellationToken token)
    {
        if (zip.Entries.Count > MaxEntries) throw Invalid();
        long total = 0;
        HashSet<string> names = new(StringComparer.OrdinalIgnoreCase);
        bool fileFound = false;
        foreach (var entry in zip.Entries)
        {
            token.ThrowIfCancellationRequested();
            string name = entry.FullName.TrimEnd('/');
            int kind = (entry.ExternalAttributes >> 16) & 0xf000;
            if (!names.Add(name) || name.Length > 1024 || name.Split('/').Any(piece => !TransferPolicy.FileName(piece)) ||
                kind is not (0 or 0x4000 or 0x8000) || (entry.ExternalAttributes & (int)FileAttributes.ReparsePoint) != 0 ||
                entry.IsEncrypted || entry.Length < 0 || entry.Length > MaxUnpackedBytes - total)
                throw Invalid();
            total += entry.Length;
            if (entry.Name.Length == 0)
            {
                if (entry.Length != 0 || kind == 0x8000) throw Invalid();
                continue;
            }
            if (kind == 0x4000) throw Invalid();
            fileFound |= entry.Length > 0;
            yield return entry;
        }
        if (!fileFound) throw Invalid();
    }

    // .NET 10 exposes the central-directory CRC but does not check it on reads.
    private static readonly uint[] Table = Enumerable.Range(0, 256).Select(i =>
    {
        uint n = (uint)i;
        for (int k = 0; k < 8; k++) n = (n >> 1) ^ ((n & 1) == 1 ? 0xedb88320u : 0u);
        return n;
    }).ToArray();

    internal static void CopyChecked(ZipArchiveEntry entry, Stream output, byte[] buffer, CancellationToken token)
    {
        using var stream = entry.Open();
        long bytes = 0;
        uint crc = uint.MaxValue;
        while (true)
        {
            token.ThrowIfCancellationRequested();
            int n = stream.Read(buffer);
            if (n == 0) break;
            if (n > entry.Length - bytes) throw Invalid();
            bytes += n;
            for (int i = 0; i < n; i++) crc = Table[(byte)(crc ^ buffer[i])] ^ (crc >> 8);
            output.Write(buffer, 0, n);
        }
        if (bytes != entry.Length || ~crc != entry.Crc32) throw Invalid();
    }

    private static InvalidDataException Invalid() =>
        new("The product archive is unsafe, incomplete, or contains a corrupt entry.");
}
