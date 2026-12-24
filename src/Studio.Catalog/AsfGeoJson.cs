using System.Globalization;
using System.Text.Json;
using NetTopologySuite.Geometries;

namespace Studio.Catalog;

internal static class AsfGeoJson
{
    internal static CatalogResult Read(ReadOnlyMemory<byte> bytes, CatalogSelection selection, CancellationToken token,
        Action<CatalogScene, JsonElement>? accept = null)
    {
        try
        {
            using var document = JsonDocument.Parse(bytes,
                new JsonDocumentOptions { MaxDepth = 32, AllowDuplicateProperties = false });
            var root = document.RootElement;
            if (Text(root, "type") != "FeatureCollection" || root.TryGetProperty("error", out _))
                throw new JsonException();
            var features = root.GetProperty("features");
            var count = features.GetArrayLength();
            if (count > selection.Limit)
                throw new CatalogException(CatalogError.SizeLimit, "ASF returned more records than requested.");

            var scenes = new List<CatalogScene>();
            var excluded = new List<CatalogExclusion>();
            var seen = new HashSet<string>(StringComparer.Ordinal);
            foreach (var feature in features.EnumerateArray())
            {
                token.ThrowIfCancellationRequested();
                if (Text(feature, "type") != "Feature")
                    throw new JsonException();
                var footprint = Footprints.FromGeoJson(feature.GetProperty("geometry"));
                var scene = Scene(feature.GetProperty("properties"), footprint, selection);
                var reason = seen.Add(scene.Id) ? selection.Exclude(scene, footprint) : ExclusionReason.Duplicate;
                if (reason is { } rejected)
                    excluded.Add(new(scene.Id, rejected));
                else
                {
                    accept?.Invoke(scene, feature.GetProperty("properties"));
                    scenes.Add(scene);
                }
            }
            token.ThrowIfCancellationRequested();
            var ordered = scenes.OrderBy(x => x.Acquired).ThenBy(x => x.Id, StringComparer.Ordinal).ToArray();
            return new(ordered, excluded, count == selection.Limit, count);
        }
        catch (Exception ex) when (ex is JsonException or InvalidOperationException or FormatException
                                    or ArgumentException or KeyNotFoundException or OverflowException or TopologyException)
        {
            throw new CatalogException(CatalogError.InvalidResponse,
                "ASF returned malformed GeoJSON or an unrecognized scene. No partial results were accepted.");
        }
    }

    private static CatalogScene Scene(JsonElement properties, Geometry footprint, CatalogSelection selection)
    {
        var platform = Text(properties, "platform")?.ToUpperInvariant();
        var product = selection.Product;
        bool sentinel = SceneRules.IsSentinel(product);
        var expectedPlatform = sentinel
            ? platform is "SENTINEL-1" or "SENTINEL-1A" or "SENTINEL-1B" or "SENTINEL-1C" or "SENTINEL-1D"
            : platform == "NISAR";
        if (!expectedPlatform || Text(properties, "processingLevel") != SceneRules.Product(product).Level)
            throw new CatalogException(CatalogError.InvalidResponse,
                "ASF returned a different platform or processing level than requested.");

        var fileName = Text(properties, "fileName");
        var name = Text(properties, "sceneName") ?? throw new JsonException();
        var id = Text(properties, "fileID") ?? name;
        var start = Text(properties, "startTime");
        if (start is null || start.Length < 17 || start[10] != 'T'
            || !start.AsSpan(11).ContainsAny('+', '-', 'Z')
            || !properties.GetProperty("startTime").TryGetDateTimeOffset(out var acquired))
            throw new JsonException();
        OrbitDirection? direction = Text(properties, "flightDirection")?.ToUpperInvariant() switch
        {
            "ASCENDING" => OrbitDirection.Ascending,
            "DESCENDING" => OrbitDirection.Descending,
            null => null,
            _ => throw new JsonException()
        };
        var burst = product == CatalogProduct.Sentinel1Burst &&
                    properties.TryGetProperty("burst", out var data) && data.ValueKind == JsonValueKind.Object
            ? Text(data, "fullBurstID") : null;
        var polarization = sentinel
            ? Text(properties, "polarization")?.ToUpperInvariant()
            : MainBand(properties);
        // A parameter search has no common baseline origin, even when a field
        // that looks like a baseline happens to be present in its metadata.
        var reference = selection.Reference?.SceneName;
        return new CatalogScene(id, name, product, acquired.ToUniversalTime(),
            Integer(properties, "pathNumber"), direction, polarization,
            Text(properties, "beamModeType")?.ToUpperInvariant(), footprint.AsText(),
            Integer(properties, "frameNumber"), burst,
            reference is null ? null : Baseline(properties, "temporalBaseline"),
            reference is null ? null : Baseline(properties, "perpendicularBaseline"),
            reference, FileSize(properties, fileName), platform, fileName, Text(properties, "collectionName"));
    }

    private static string? Text(JsonElement obj, string name)
    {
        if (!obj.TryGetProperty(name, out var value) || value.ValueKind == JsonValueKind.Null)
            return null;
        var text = value.GetString()?.Trim();
        if (string.IsNullOrEmpty(text))
            return null;
        if (text.Length > 512 || text.Any(char.IsControl))
            throw new JsonException();
        return text;
    }

    private static int? Integer(JsonElement properties, string name)
    {
        if (!properties.TryGetProperty(name, out var value) || value.ValueKind == JsonValueKind.Null)
            return null;
        return int.TryParse(value.ToString(), NumberStyles.None, CultureInfo.InvariantCulture, out var number)
            ? number : throw new JsonException();
    }

    private static double? Baseline(JsonElement properties, string name) =>
        properties.TryGetProperty(name, out var value) &&
        double.TryParse(value.ToString(), NumberStyles.Float, CultureInfo.InvariantCulture, out var number) &&
        double.IsFinite(number) ? number : null;

    private static string? MainBand(JsonElement properties)
    {
        if (!properties.TryGetProperty("mainBandPolarization", out var value) || value.ValueKind == JsonValueKind.Null)
            return null;
        if (value.ValueKind != JsonValueKind.Array)
            return Text(properties, "mainBandPolarization");
        if (value.GetArrayLength() > 8)
            throw new JsonException();
        var bands = value.EnumerateArray().Select(x => x.GetString()).ToArray();
        if (bands.Any(b => string.IsNullOrWhiteSpace(b) || b.Length > 20))
            throw new JsonException();
        return bands.Length == 0 ? null : string.Join('+', bands);
    }

    private static long? FileSize(JsonElement properties, string? fileName)
    {
        if (!properties.TryGetProperty("bytes", out var value))
            return null;
        // NISAR may report a map of sidecars. Only the named data file counts.
        if (value.ValueKind == JsonValueKind.Object &&
            (fileName is null || !value.TryGetProperty(fileName, out var file)
             || !file.TryGetProperty("bytes", out value)))
            return null;
        return long.TryParse(value.ToString(), NumberStyles.None, CultureInfo.InvariantCulture, out var bytes)
               && bytes > 0 ? bytes : null;
    }
}
