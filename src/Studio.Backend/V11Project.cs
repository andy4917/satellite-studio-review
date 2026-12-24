using System.Security.Cryptography;
using System.Text.Json;

namespace Studio.Backend;

/// <summary>Only registered locations are candidates. Prior commands and application settings are inert.</summary>
internal sealed partial class V11Project : IDisposable
{
    private sealed record Item(string Key, V11Origin Origin, V11Scope Scope, string? Location, V11Run Run, bool Hdf5);
    private readonly FileStream _manifest;
    private readonly Dictionary<string, Item> _items = new(StringComparer.Ordinal);
    private readonly V11Report _report;
    internal string Root => Path.GetDirectoryName(_manifest.Name)!;
    internal bool RequiresRecalculation => _report.RequiresRecalculation;

    private V11Project(FileStream manifest, string version, JsonElement data, CancellationToken token)
    {
        _manifest = manifest;
        if (data.ValueKind != JsonValueKind.Object || !data.TryGetProperty("schema_version", out var schema) ||
            schema.ValueKind != JsonValueKind.Number || !schema.TryGetInt32(out int number) || number != 1)
            throw new DomainException("v11_schema", "Select a version 1 Satellite Studio project.");
        string? name = Text(data, "name");
        if (string.IsNullOrWhiteSpace(Text(data, "id")) || string.IsNullOrWhiteSpace(name) ||
            !data.TryGetProperty("insar_settings", out var settings) || settings.ValueKind != JsonValueKind.Object)
            throw Malformed();
        var module = !data.TryGetProperty("module", out _) ? V11Module.Insar : Text(data, "module") switch
        {
            "insar" => V11Module.Insar,
            "nisar" => V11Module.Nisar,
            "moran" => V11Module.Moran,
            _ => V11Module.Unsupported
        };

        var runs = Entries("runs");
        var prior = new Dictionary<string, V11Run>(StringComparer.Ordinal);
        int completed = 0;
        foreach (var run in runs.EnumerateArray())
        {
            token.ThrowIfCancellationRequested();
            if (run.ValueKind != JsonValueKind.Object) throw Malformed();
            bool success = Text(run, "state") == "process_completed" &&
                run.TryGetProperty("exit_code", out var exit) && exit.ValueKind == JsonValueKind.Number &&
                exit.TryGetInt32(out var code) && code == 0 &&
                (!run.TryGetProperty("preflight", out var check) || check.ValueKind == JsonValueKind.False);
            if (success) completed++;
            if (Text(run, "id") is { Length: > 0 } id &&
                !prior.TryAdd(id, success ? V11Run.ProcessCompleted : V11Run.Incomplete))
                prior[id] = V11Run.Unlinked;
        }

        var results = Entries("results");
        Add(Entries("datasets"), V11Origin.Dataset, "dataset");
        Add(results, V11Origin.Result, "result");
        bool configured = settings.EnumerateObject().Any() || data.TryGetProperty("nisar", out _) ||
            data.TryGetProperty("moran", out _);
        _report = new(version, V11Paths.Label(name), module, [], runs.GetArrayLength(), completed, configured,
            configured || runs.GetArrayLength() != 0 || results.GetArrayLength() != 0);

        JsonElement Entries(string key) =>
            data.TryGetProperty(key, out var value) && value.ValueKind == JsonValueKind.Array ? value : throw Malformed();

        void Add(JsonElement list, V11Origin origin, string prefix)
        {
            int index = 0;
            foreach (var entry in list.EnumerateArray())
            {
                token.ThrowIfCancellationRequested();
                string key = FormattableString.Invariant($"{prefix}:{index++}");
                V11Scope scope = V11Scope.Invalid;
                string? path = null;
                if (entry.ValueKind == JsonValueKind.Object && entry.TryGetProperty("location", out var location))
                {
                    path = Text(location, "path");
                    if (!string.IsNullOrWhiteSpace(path) && !path.Any(char.IsControl))
                        scope = Text(location, "scope") switch
                        {
                            "project" => V11Scope.Project,
                            "external" when Path.IsPathFullyQualified(path) => V11Scope.External,
                            _ => V11Scope.Invalid
                        };
                }
                var history = Text(entry, "run_id") is { Length: > 0 } runId && origin == V11Origin.Result
                    ? prior.GetValueOrDefault(runId, V11Run.Unlinked) : V11Run.None;
                bool hdf5 = entry.ValueKind == JsonValueKind.Object && entry.TryGetProperty("inspection", out var report) &&
                    Text(report, "format") == "HDF5";
                _items.Add(key, new(key, origin, scope, path, history, hdf5));
            }
        }
    }

    private static string? Text(JsonElement data, string key) =>
        data.ValueKind == JsonValueKind.Object && data.TryGetProperty(key, out var value) &&
        value.ValueKind == JsonValueKind.String ? value.GetString() : null;

    private static DomainException Malformed() => new("v11_invalid_project", "The V11 project record is incomplete or damaged.");
    private static DomainException InvalidSelection() => new("v11_selection", "Select distinct entries from the inspected project.");

    internal static V11Project Open(string path, CancellationToken token)
    {
        token.ThrowIfCancellationRequested();
        var location = V11Paths.Absolute(path);
        if (Directory.Exists(location)) location = V11Paths.Absolute(Path.Combine(location, "project.json"));
        if (!string.Equals(Path.GetExtension(location), ".json", StringComparison.OrdinalIgnoreCase))
            throw new DomainException("v11_path", "Select a local project folder or its JSON record.");
        var manifest = V11Paths.Open(location);
        try
        {
            if (manifest.Length is <= 0 or > 32 * 1024 * 1024) throw Malformed();
            byte[] bytes = new byte[manifest.Length];
            for (int start = 0; start < bytes.Length; start += 65536)
            {
                token.ThrowIfCancellationRequested();
                manifest.ReadExactly(bytes, start, Math.Min(65536, bytes.Length - start));
            }
            string version = Convert.ToHexStringLower(SHA256.HashData(bytes));
            using var document = JsonDocument.Parse(bytes.AsMemory(bytes.AsSpan().StartsWith("\ufeff"u8) ? 3 : 0),
                new JsonDocumentOptions { MaxDepth = 48, AllowDuplicateProperties = false });
            return new(manifest, version, document.RootElement, token);
        }
        catch (Exception ex)
        {
            manifest.Dispose();
            if (ex is JsonException or InvalidOperationException) throw Malformed();
            throw;
        }
    }

    public void Dispose() => _manifest.Dispose();

    public static V11Report Inspect(V11Inspect request, CancellationToken token)
    {
        using var source = Open(request.Path, token);
        var links = new Dictionary<string, V11Link>(StringComparer.Ordinal);
        foreach (var link in request.Links ?? [])
        {
            if (link is null || !source._items.ContainsKey(link.Key) || !links.TryAdd(link.Key, link))
                throw InvalidSelection();
        }
        List<V11Entry> results = [];
        foreach (var item in source._items.Values)
        {
            token.ThrowIfCancellationRequested();
            using var files = new V11Files();
            var link = links.GetValueOrDefault(item.Key) ?? new(item.Key);
            results.Add(source.Probe(item, link, Guid.Empty, files, token).Report);
        }
        return source._report with { Entries = [.. results] };
    }
}
