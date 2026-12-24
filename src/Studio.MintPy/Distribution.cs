using System.Globalization;
using System.Security.Cryptography;

namespace Studio.MintPy;

/// <summary>Only reviewed archives named in the embedded lockfile may reach either offline installer.</summary>
internal sealed class Distribution : IDisposable
{
    private sealed record Archive(Uri Source, long Bytes, byte[] Digest)
    {
        public string Name => Source.Segments[^1];
        public string Group => Source.Host switch
        {
            "files.pythonhosted.org" => "wheels",
            "conda.anaconda.org" => Source.Segments[^2].TrimEnd('/'),
            "github.com" => "tool",
            _ => throw new InvalidDataException("Invalid distribution host.")
        };

        public static Archive Parse(string line)
        {
            var parts = line.Split(' ');
            if (parts.Length != 3 || parts[0].Length != 64 ||
                !long.TryParse(parts[1], NumberStyles.None, CultureInfo.InvariantCulture, out long bytes) || bytes <= 0 ||
                !Uri.TryCreate(parts[2], UriKind.Absolute, out var url) || url.Scheme != "https" ||
                !url.IsDefaultPort || url.UserInfo != "" || url.Fragment != "" || url.Query != "")
                throw new InvalidDataException("Invalid distribution entry.");
            var item = new Archive(url, bytes, Convert.FromHexString(parts[0]));
            if (item.Group is not ("tool" or "win-64" or "noarch" or "wheels") ||
                !item.Name.All(c => char.IsAsciiLetterOrDigit(c) || c is '.' or '_' or '-'))
                throw new InvalidDataException("Invalid distribution path.");
            return item;
        }
    }

    private static readonly Archive[] Packages = ReadPackages();
    private readonly List<FileStream> _leases = [];
    private readonly List<string> _conda = [];
    private readonly List<string> _wheels = [];
    public string Bootstrap { get; private set; } = "";
    public static long TotalBytes { get; } = Packages.Sum(p => p.Bytes);

    private static Archive[] ReadPackages()
    {
        using var stream = typeof(Distribution).Assembly.GetManifestResourceStream("Studio.MintPy.Distribution.lock")
            ?? throw new InvalidDataException("The scientific distribution manifest is missing.");
        using var text = new StreamReader(stream);
        var items = new List<Archive>();
        while (text.ReadLine() is { } line) items.Add(Archive.Parse(line));
        if (items.Count == 0 || items.Count(a => a.Group == "tool") != 1 ||
            items.Select(a => a.Name).Distinct(StringComparer.OrdinalIgnoreCase).Count() != items.Count)
            throw new InvalidDataException("Invalid scientific distribution manifest.");
        return items.ToArray();
    }

    public async Task PrepareAsync(string cache, bool online, Action<long, string> report, CancellationToken token)
    {
        using var client = new HttpClient(new HttpClientHandler
        {
            UseCookies = false,
            UseDefaultCredentials = false,
            MaxAutomaticRedirections = 5
        })
        { Timeout = Timeout.InfiniteTimeSpan };

        long completed = 0;
        foreach (var package in Packages)
        {
            token.ThrowIfCancellationRequested();
            string file = LocalPaths.Absolute(Path.Combine(cache, package.Group, package.Name));
            Directory.CreateDirectory(Path.GetDirectoryName(file)!);
            report(completed, package.Name);
            var lease = await VerifiedAsync(file, package, token).ConfigureAwait(false);
            if (lease is null)
            {
                if (!online)
                    throw new MintPyException("packages_unavailable", $"A verified copy is required: {package.Name}.");
                await DownloadAsync(client, package, file, n => report(completed + n, package.Name), token)
                    .ConfigureAwait(false);
                lease = await VerifiedAsync(file, package, token).ConfigureAwait(false)
                    ?? throw new MintPyException("package_changed", $"The cached archive changed: {package.Name}.");
            }
            _leases.Add(lease);
            completed += package.Bytes;
            if (package.Group == "tool") Bootstrap = file;
            else if (package.Group == "wheels")
                _wheels.Add($"{new Uri(file).AbsoluteUri} --hash=sha256:{Convert.ToHexStringLower(package.Digest)}");
            else _conda.Add($"{new Uri(file).AbsoluteUri}#{Convert.ToHexStringLower(package.Digest)}");
            report(completed, package.Name);
        }
    }

    private static async Task<FileStream?> VerifiedAsync(string file, Archive item, CancellationToken token)
    {
        if (!File.Exists(file)) return null;
        var stream = File.OpenRead(LocalPaths.Absolute(file));
        try
        {
            if (stream.Length == item.Bytes &&
                (await SHA256.HashDataAsync(stream, token).ConfigureAwait(false)).AsSpan().SequenceEqual(item.Digest))
                return stream;
        }
        catch
        {
            stream.Dispose();
            throw;
        }
        stream.Dispose();
        return null;
    }

    private static async Task DownloadAsync(HttpClient client, Archive item, string path, Action<long> report,
        CancellationToken token)
    {
        string temporary = path + $".{Guid.NewGuid():N}.partial";
        try
        {
            using var budget = CancellationTokenSource.CreateLinkedTokenSource(token);
            budget.CancelAfter(TimeSpan.FromMinutes(20));
            using var response = await client.GetAsync(item.Source, HttpCompletionOption.ResponseHeadersRead, budget.Token)
                .ConfigureAwait(false);
            if (!response.IsSuccessStatusCode || response.RequestMessage?.RequestUri?.Scheme != "https")
                throw new MintPyException("download_failed", $"Could not download {item.Name}: HTTP {(int)response.StatusCode}.");
            await using var input = await response.Content.ReadAsStreamAsync(budget.Token).ConfigureAwait(false);
            using var hash = IncrementalHash.CreateHash(HashAlgorithmName.SHA256);
            var buffer = new byte[128 * 1024];
            await using (var output = new FileStream(temporary, FileMode.CreateNew, FileAccess.Write, FileShare.None,
                1, FileOptions.Asynchronous))
            {
                long count = 0;
                int length;
                while ((length = await input.ReadAsync(buffer, budget.Token).ConfigureAwait(false)) > 0)
                {
                    count += length;
                    if (count > item.Bytes)
                        throw new MintPyException("package_changed", $"Invalid size for {item.Name}.");
                    hash.AppendData(buffer, 0, length);
                    await output.WriteAsync(buffer.AsMemory(0, length), budget.Token).ConfigureAwait(false);
                    report(count);
                }
                if (count != item.Bytes || !hash.GetHashAndReset().AsSpan().SequenceEqual(item.Digest))
                    throw new MintPyException("package_changed", $"Size or SHA-256 mismatch for {item.Name}.");
                output.Flush(flushToDisk: true);
            }
            token.ThrowIfCancellationRequested();
            File.Move(temporary, path, overwrite: true);
        }
        catch (OperationCanceledException) when (!token.IsCancellationRequested)
        {
            throw new TimeoutException($"Download timeout: {item.Name}.");
        }
        catch (HttpRequestException ex)
        {
            throw new MintPyException("download_failed", $"Could not download {item.Name}.", inner: ex);
        }
        finally { File.Delete(temporary); }
    }

    public void WriteLists(string directory)
    {
        File.WriteAllLines(Path.Combine(directory, "environment.txt"), ["@EXPLICIT", .. _conda]);
        File.WriteAllLines(Path.Combine(directory, "wheels.txt"), _wheels);
    }

    public void Dispose()
    {
        foreach (var stream in _leases) stream.Dispose();
        _leases.Clear();
    }
}
