using System.Globalization;
using System.IO.Compression;
using System.Text;
using System.Text.RegularExpressions;
using Studio.Gis;

namespace Studio.Backend;

internal sealed record ProductKey(string Kind, string Region, string Direction, string Polarization, int? Orbit);
internal sealed record AreaLayer(string Name, string Path, CropSource Source, bool Phase);
internal sealed record AreaProduct(string Stem, ProductKey Key, DateOnly Start, DateOnly End,
    List<AreaLayer> Layers, Dictionary<string, byte[]> Notes, List<string> Omitted, bool HasDem);

/// <summary>Stage only the selected geocoded layers. Never use a ZIP member name as an extraction path.</summary>
internal sealed class AreaProducts : IDisposable
{
    private static readonly Regex Phase = new(@"^(?<stem>.+)_unw_phase(?<suffix>_clip|_clipped)?\.tif\z");
    private static readonly Regex Single = new(
        @"^S1_(?<region>[0-9]{6}_IW[123])_(?<a>[0-9]{8})_(?<b>[0-9]{8})_(?<pol>VV|HH)_INT[0-9]{2}_[0-9A-F]{4}\z");
    private static readonly Regex Mosaic = new(
        @"^S1_(?<orbit>[0-9]{3})_(?<region>[0-9]{6}s1n[0-9]{2}-[0-9]{6}s2n[0-9]{2}-[0-9]{6}s3n[0-9]{2})_IW_(?<a>[0-9]{8})_(?<b>[0-9]{8})_(?<pol>VV|HH)_INT[0-9]{2}_[0-9A-F]{4}\z");
    private static readonly Regex Scene = new(
        @"^S1[ABCD]{2}_(?<a>[0-9]{8})T[0-9]{6}_(?<b>[0-9]{8})T[0-9]{6}_(?<pol>VV|HH)[PRO][0-9]{3,4}_INT[0-9]{2}_G_[uw][ec][123F]_[0-9A-F]{4}\z");
    private readonly string _job;
    private readonly string _temporary;
    private readonly byte[] _buffer = new byte[256 * 1024];
    private long _notes;
    internal string Output { get; }

    public AreaProducts(string job)
    {
        _job = Path.GetFullPath(job);
        _temporary = Path.Combine(_job, $".area-{Guid.NewGuid():N}");
        Output = Path.Combine(_temporary, "products");
        Workspace.EnsureDirectory(Output);
    }

    internal AreaProduct Inspect(string path, CancellationToken token)
    {
        if (Directory.Exists(path)) return Describe(FindFiles(path, token), null, token);
        if (!path.EndsWith(".zip", StringComparison.OrdinalIgnoreCase))
            throw new ArgumentException("Use an extracted HyP3 directory or product ZIP.");
        Workspace.RequireRegularFile(path);
        using var zip = ZipFile.OpenRead(path);
        var members = ProductArchive.Files(zip, token).ToDictionary(
            e => e.FullName.Replace('/', Path.DirectorySeparatorChar), StringComparer.OrdinalIgnoreCase);
        return Describe(members.Keys, members, token);
    }

    private static IEnumerable<string> FindFiles(string path, CancellationToken token)
    {
        var stack = new Stack<string>();
        stack.Push(path);
        while (stack.TryPop(out string? parent))
        {
            Workspace.CheckRedirect(parent);
            foreach (var item in new DirectoryInfo(parent).EnumerateFileSystemInfos())
            {
                token.ThrowIfCancellationRequested();
                if ((item.Attributes & FileAttributes.ReparsePoint) != 0)
                    throw new InvalidDataException("Product directories cannot contain redirected files.");
                if (item is DirectoryInfo) stack.Push(item.FullName);
                else yield return item.FullName;
            }
        }
    }

    private AreaProduct Describe(IEnumerable<string> files, Dictionary<string, ZipArchiveEntry>? entries, CancellationToken token)
    {
        var source = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        foreach (string name in files)
            if (!source.Add(name) || source.Count > 50_000) throw new InvalidDataException("Ambiguous or excessive product files.");
        var phases = source.Where(path => Phase.IsMatch(Path.GetFileName(path))).ToArray();
        if (phases.Length != 1) throw new InvalidDataException("Select one unwrapped phase per HyP3 product.");
        var phase = phases[0];
        string parent = Path.GetDirectoryName(phase) ?? "";
        var matches = Phase.Match(Path.GetFileName(phase));
        var stem = matches.Groups["stem"].Value;
        string variant = matches.Groups["suffix"].Value;
        string Companion(string ending) => Path.Combine(parent, stem + ending);
        if (!source.Contains(Companion(".txt")) || !source.Contains(Companion("_corr" + variant + ".tif")))
            throw new InvalidDataException("The product requires matching metadata and correlation files.");

        var notes = new Dictionary<string, byte[]>();
        foreach (var file in new[] { Companion(".txt"), Companion("_README.md.txt") })
        {
            if (!source.Contains(file)) continue;
            var length = entries is null ? new FileInfo(file).Length : entries[file].Length;
            if (length is <= 0 or > 2_000_000 || (_notes += length) > 32 * 1024 * 1024)
                throw new InvalidDataException("The product metadata is too large or empty.");
            using var sink = new MemoryStream((int)length);
            if (entries is null)
            {
                using var input = File.OpenRead(file);
                if (input.Length != length) throw new InvalidDataException("The metadata changed during inspection.");
                input.CopyTo(sink);
            }
            else ProductArchive.CopyChecked(entries[file], sink, _buffer, token);
            notes[Path.GetFileName(file)] = sink.ToArray();
        }
        var (key, start, end) = Identify(stem, notes[stem + ".txt"]);
        var layers = new List<AreaLayer>();
        var omitted = new List<string>();
        foreach (var file in source.Order(StringComparer.Ordinal))
        {
            token.ThrowIfCancellationRequested();
            string name = Path.GetFileName(file);
            if (Path.GetDirectoryName(file) != parent || !name.StartsWith(stem + "_", StringComparison.Ordinal)
                || Path.GetExtension(name).ToLowerInvariant() is not (".tif" or ".tiff")) continue;
            if (!TransferPolicy.FileName(name)) throw new InvalidDataException("Unsupported product filename.");
            // A radar-indexed layer can have a plausible EPSG tag, but it cannot share a geographic window.
            if (Regex.IsMatch(name, @"_rdr(?:_clip(?:ped)?)?\.tiff?\z", RegexOptions.IgnoreCase))
            {
                omitted.Add(name);
                continue;
            }
            string local = file;
            if (entries is not null)
            {
                if (source.Contains(file + ".msk") || source.Contains(file + ".aux.xml"))
                    throw new InvalidDataException("Extract the product and its raster sidecars together before cropping.");
                local = Path.Combine(_temporary, $"{Guid.NewGuid():N}.tif");
                using var sink = File.Open(local, FileMode.CreateNew, FileAccess.Write, FileShare.None);
                ProductArchive.CopyChecked(entries[file], sink, _buffer, token);
            }
            layers.Add(new(name, local, GeoRaster.InspectCropSource(local, token), file == phase));
        }
        if (!layers.Any(l => l.Phase) || !layers.Any(l => l.Name == stem + "_corr" + variant + ".tif"))
            throw new InvalidDataException("The selected product does not include matching geocoded phase and correlation.");
        return new(stem, key, start, end, layers, notes, omitted,
            layers.Any(l => l.Name == stem + "_dem" + variant + ".tif"));
    }

    private static (ProductKey Key, DateOnly Start, DateOnly End) Identify(string stem, byte[] text)
    {
        var match = Single.Match(stem);
        string kind = "burst";
        if (!match.Success) { match = Mosaic.Match(stem); kind = "mosaic"; }
        if (!match.Success) { match = Scene.Match(stem); kind = "scene"; }
        if (!match.Success) throw Invalid();
        string a = match.Groups["a"].Value, b = match.Groups["b"].Value;
        string pol = match.Groups["pol"].Value;
        string region = match.Groups["region"].Value;
        if (!DateOnly.TryParseExact(a, "yyyyMMdd", CultureInfo.InvariantCulture, DateTimeStyles.None, out var start)
            || !DateOnly.TryParseExact(b, "yyyyMMdd", CultureInfo.InvariantCulture, DateTimeStyles.None, out var end)
            || start == end) throw Invalid();

        Dictionary<string, string> fields = new(StringComparer.OrdinalIgnoreCase);
        foreach (string row in Encoding.UTF8.GetString(text).TrimStart('\uFEFF').Split('\n'))
        {
            int sep = row.IndexOf(':');
            if (sep <= 0) continue;
            string key = row[..sep].Replace(" ", "").Trim();
            string value = row[(sep + 1)..].Trim();
            if (!fields.TryAdd(key, value) && fields[key] != value &&
                (key.StartsWith("Reference", StringComparison.OrdinalIgnoreCase) ||
                 key.StartsWith("Secondary", StringComparison.OrdinalIgnoreCase))) throw Invalid();
        }
        string Get(string name) => fields.GetValueOrDefault(name, "").ToUpperInvariant();
        var direction = Get("ReferencePassDirection");
        if (direction is not ("ASCENDING" or "DESCENDING") || Get("SecondaryPassDirection") != direction)
            throw Invalid();
        int? orbit = kind == "mosaic" ? int.Parse(match.Groups["orbit"].Value, CultureInfo.InvariantCulture) : null;
        foreach (var (role, day) in new[] { ("Reference", a), ("Secondary", b) })
        {
            var granule = Get(role + "Granule");
            if (!granule.Contains(day, StringComparison.Ordinal)) throw Invalid();
            if (kind == "burst")
            {
                if (!granule.StartsWith($"S1_{region}_{day}T", StringComparison.Ordinal) ||
                    !granule.Contains("_" + pol + "_", StringComparison.Ordinal) ||
                    !granule.EndsWith("-BURST", StringComparison.Ordinal)) throw Invalid();
                continue;
            }
            if (granule.Length < 3 || !int.TryParse(Get(role + "OrbitNumber"), NumberStyles.None,
                    CultureInfo.InvariantCulture, out int absolute)) continue;
            int offset = granule[..3] switch
            {
                "S1A" => 73,
                "S1B" => 202,
                "S1C" => absolute <= 8018 ? 172 : 99,
                "S1D" => 42,
                _ => -1
            };
            if (offset < 0) continue;
            int relative = ((absolute - offset) % 175 + 175) % 175 + 1;
            if (orbit is not null && orbit != relative) throw Invalid();
            orbit = relative;
        }
        return (new(kind, region, direction, pol, orbit), start, end);

        static InvalidDataException Invalid() => new("The HyP3 product and its acquisition metadata do not agree.");
    }

    internal IReadOnlyList<string> Publish(List<string> files)
    {
        string directory = Path.Combine(_job, "products");
        Directory.Move(Output, directory);
        return files.Select(path => Path.Combine(directory, Path.GetRelativePath(Output, path))).ToArray();
    }

    public void Dispose()
    {
        var dir = Path.GetFullPath(_temporary);
        if (Path.GetDirectoryName(dir) != _job || !Path.GetFileName(dir).StartsWith(".area-", StringComparison.Ordinal))
            throw new InvalidDataException("Unexpected staging directory.");
        Workspace.CheckRedirect(dir);
        Directory.Delete(dir, recursive: true);
    }
}
