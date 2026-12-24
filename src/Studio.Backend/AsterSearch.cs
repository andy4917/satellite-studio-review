using System.Globalization;
using System.Net;
using System.Text.Json;
using System.Text.RegularExpressions;
using Studio.Gis;

namespace Studio.Backend;

public sealed record AsterQuery(double West, double South, double East, double North,
    int PageSize = 100, AsterCursor? After = null);
public sealed record AsterCursor(string Area, int Seen, string Token);
public sealed record AsterTile(string Name, string ConceptId, string DemUrl, string NumUrl, GeoBounds[] Bounds,
    double? GranuleMegabytes);
public sealed record AsterResult(string CollectionId, string Doi, string VerticalDatum, int Epsg,
    int Total, AsterTile[] Tiles, AsterCursor? Next);

/// <summary>Anonymous CMR metadata only. Protected assets must be resolved again by tile and concept ID.</summary>
public static partial class AsterSearch
{
    public const string Collection = "C1711961296-LPCLOUD";
    public const string Doi = "https://doi.org/10.5067/ASTER/ASTGTM.003";
    public const string Datum = "EGM96 orthometric";
    private const string Endpoint = "https://cmr.earthdata.nasa.gov/search/granules.json?collection_concept_id=" + Collection;
    private const string Assets = "https://data.lpdaac.earthdatacloud.nasa.gov/lp-prod-protected/ASTGTM.003/";
    private const int Limit = 16 * 1024 * 1024;
    private static readonly HttpClient Http = new(new SocketsHttpHandler
    {
        AllowAutoRedirect = false,
        UseCookies = false,
        Credentials = null,
        PooledConnectionLifetime = TimeSpan.FromMinutes(5)
    });

    [GeneratedRegex(@"\AG[0-9]{1,19}-LPCLOUD\z", RegexOptions.CultureInvariant)]
    private static partial Regex Granule();

    [GeneratedRegex(@"\AASTGTMV003_[NS][0-9]{2}[EW][0-9]{3}\z", RegexOptions.CultureInvariant)]
    private static partial Regex TileName();

    public static async Task<AsterTile> ResolveAsync(string conceptId, string name, CancellationToken token)
    {
        if (!Granule().IsMatch(conceptId) || !TileName().IsMatch(name))
            throw new ArgumentException("Choose an ASTGTM V003 tile from CMR.");
        var result = await Read($"&concept_id={conceptId}&page_size=1", "", 1, null, token);
        if (result.Total != 1 || result.Tiles is not [var tile] || tile.ConceptId != conceptId || tile.Name != name)
            throw new DomainException("aster_no_tile", "The selected ASTER tile does not match the current CMR record.");
        return tile;
    }

    public static Task<AsterResult> SearchAsync(AsterQuery query, CancellationToken token)
    {
        if (query.West is not (>= -180 and <= 180) || query.East is not (>= -180 and <= 180) ||
            query.West == query.East || query.South is not (>= -90 and < 90) ||
            query.North is not (> -90 and <= 90) || query.South >= query.North || query.PageSize is < 1 or > 100)
            throw new ArgumentException("Choose a WGS84 box and 1–100 tiles per page.");
        string area = FormattableString.Invariant($"{query.West:R},{query.South:R},{query.East:R},{query.North:R}");
        if (query.After is { } after && (after.Area != area || after.Seen < 1 || !ValidCursor(after.Token)))
            throw new ArgumentException("Restart the ASTER query after changing the selected area.");
        return Read($"&bounding_box={area}&page_size={query.PageSize}", area, query.PageSize, query.After, token);
    }

    private static bool ValidCursor(string value)
    {
        if (value.Length is < 2 or > 512 || value.Any(c => c < 32 || c > 126)) return false;
        try
        {
            using var json = JsonDocument.Parse(value);
            return json.RootElement.ValueKind == JsonValueKind.Array && json.RootElement.GetArrayLength() > 0 &&
                json.RootElement.EnumerateArray().All(item => item.ValueKind is JsonValueKind.Number or JsonValueKind.String);
        }
        catch (JsonException) { return false; }
    }

    private static async Task<AsterResult> Read(string query, string area, int size, AsterCursor? cursor, CancellationToken token)
    {
        using var timeout = CancellationTokenSource.CreateLinkedTokenSource(token);
        timeout.CancelAfter(TimeSpan.FromSeconds(60));
        var stop = timeout.Token;
        using var request = new HttpRequestMessage(HttpMethod.Get, Endpoint + query);
        request.Headers.UserAgent.ParseAdd("SatSonar/1.0");
        if (cursor != null) request.Headers.Add("CMR-Search-After", cursor.Token);
        try
        {
            using var response = await Http.SendAsync(request, HttpCompletionOption.ResponseHeadersRead, stop);
            if (response.StatusCode != HttpStatusCode.OK || response.RequestMessage?.RequestUri != request.RequestUri)
                throw new DomainException("aster_http", $"CMR responded with status {(int)response.StatusCode}.",
                    response.StatusCode == HttpStatusCode.TooManyRequests || (int)response.StatusCode >= 500);
            if (!response.Headers.TryGetValues("CMR-Hits", out var totals) ||
                !int.TryParse(totals.SingleOrDefault(), NumberStyles.None, CultureInfo.InvariantCulture, out int total))
                throw InvalidMetadata();
            if (response.Content.Headers.ContentLength > Limit) throw TooLarge();
            await using var stream = await response.Content.ReadAsStreamAsync(stop);
            using var memory = new MemoryStream();
            var buffer = new byte[65536];
            int count;
            while ((count = await stream.ReadAsync(buffer, stop)) > 0)
            {
                if (memory.Length + count > Limit) throw TooLarge();
                memory.Write(buffer, 0, count);
            }
            using var data = JsonDocument.Parse(memory.GetBuffer().AsMemory(0, (int)memory.Length));
            var entries = data.RootElement.GetProperty("feed").GetProperty("entry");
            if (entries.GetArrayLength() > size) throw InvalidMetadata();
            var tiles = new List<AsterTile>();
            var seen = new HashSet<string>(StringComparer.Ordinal);
            foreach (var item in entries.EnumerateArray())
            {
                stop.ThrowIfCancellationRequested();
                var tile = Parse(item);
                if (!seen.Add(tile.ConceptId) || !seen.Add(tile.Name)) throw InvalidMetadata();
                tiles.Add(tile);
            }
            long collected = (cursor?.Seen ?? 0L) + tiles.Count;
            AsterCursor? next = null;
            if (collected > total) throw InvalidMetadata();
            if (collected < total)
            {
                if (tiles.Count == 0 || !response.Headers.TryGetValues("CMR-Search-After", out var values) ||
                    values.SingleOrDefault() is not { } after || !ValidCursor(after) || cursor?.Token == after)
                    throw InvalidMetadata();
                next = new(area, (int)collected, after);
            }
            return new(Collection, Doi, Datum, 4326, total, [.. tiles], next);
        }
        catch (OperationCanceledException) when (!token.IsCancellationRequested)
        {
            throw new DomainException("aster_timeout", "CMR did not respond in time.", true);
        }
        catch (Exception e) when (e is HttpRequestException or IOException)
        {
            token.ThrowIfCancellationRequested();
            throw new DomainException("aster_network", "Unable to retrieve public ASTER metadata.", true);
        }
        catch (Exception e) when (e is JsonException or KeyNotFoundException or InvalidOperationException or FormatException)
        {
            throw InvalidMetadata();
        }
    }

    private static AsterTile Parse(JsonElement item)
    {
        string id = item.GetProperty("id").GetString() ?? "";
        string name = item.GetProperty("producer_granule_id").GetString() ?? "";
        if (item.GetProperty("collection_concept_id").GetString() != Collection ||
            !Granule().IsMatch(id) || !TileName().IsMatch(name))
            throw InvalidMetadata();
        string dem = Assets + name + "_dem.tif", num = Assets + name + "_num.tif";
        bool height = false, count = false;
        foreach (var link in item.GetProperty("links").EnumerateArray())
        {
            if (link.TryGetProperty("inherited", out var inherited) && inherited.ValueKind == JsonValueKind.True) continue;
            if (!link.TryGetProperty("rel", out var rel) ||
                rel.GetString() != "http://esipfed.org/ns/fedsearch/1.1/data#") continue;
            string? href = link.GetProperty("href").GetString();
            height |= href == dem;
            count |= href == num;
        }
        if (!height || !count) throw InvalidMetadata();
        var boxes = new List<GeoBounds>();
        foreach (var box in item.GetProperty("boxes").EnumerateArray())
        {
            string[] coords = (box.GetString() ?? "").Split(' ', StringSplitOptions.RemoveEmptyEntries);
            if (coords.Length != 4) throw InvalidMetadata();
            var v = Array.ConvertAll(coords, s => double.Parse(s, CultureInfo.InvariantCulture));
            if (!v.All(double.IsFinite) || v[0] >= v[2] || v[0] < -90 || v[2] > 90 ||
                Math.Abs(v[1]) > 180.001 || Math.Abs(v[3]) > 180.001) throw InvalidMetadata();
            boxes.Add(new(v[1], v[0], v[3], v[2]));
        }
        if (boxes.Count == 0) throw InvalidMetadata();
        double? mb = item.TryGetProperty("granule_size", out var size) &&
            double.TryParse(size.ToString(), NumberStyles.Float, CultureInfo.InvariantCulture, out var n) &&
            double.IsFinite(n) && n > 0 ? n : null;
        return new(name, id, dem, num, [.. boxes], mb);
    }

    private static DomainException InvalidMetadata() =>
        new("aster_metadata", "The result does not match ASTGTM V003 tiles. Refresh the search.");
    private static DomainException TooLarge() =>
        new("aster_response_limit", "Choose fewer ASTER results per page.");
}
