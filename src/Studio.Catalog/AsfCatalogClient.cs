using System.Net.Http.Headers;
using System.Text.Json;

namespace Studio.Catalog;

public sealed record CatalogFile(string Name, Uri Url, long? Bytes, string? Md5);

/// <summary>
/// Read-only public ASF metadata. The caller owns the dedicated HttpClient and should
/// disable cookies, default credentials and automatic redirects on its handler.
/// </summary>
public sealed class AsfCatalogClient
{
    public const int MaxResponseBytes = 32 * 1024 * 1024;
    private readonly HttpClient http;
    private readonly TimeSpan timeout;

    public AsfCatalogClient(HttpClient http, TimeSpan? timeout = null)
    {
        ArgumentNullException.ThrowIfNull(http);
        this.http = http;
        this.timeout = timeout ?? TimeSpan.FromSeconds(60);
        if (this.timeout <= TimeSpan.Zero || this.timeout > TimeSpan.FromMinutes(10))
            throw new ArgumentOutOfRangeException(nameof(timeout));
    }

    public Task<CatalogResult> SearchAsync(CatalogQuery query, CancellationToken cancellationToken = default) =>
        ExecuteAsync(query, null, cancellationToken);

    public Task<CatalogResult> StackAsync(CatalogQuery query, CatalogScene reference,
        CancellationToken cancellationToken = default)
    {
        ArgumentNullException.ThrowIfNull(reference);
        return ExecuteAsync(query, reference, cancellationToken);
    }

    /// <summary>Requery ASF to bind delivery links to a selected scene. No URL is taken from the caller.</summary>
    public async Task<CatalogFile[]> FilesAsync(CatalogQuery query, string id, CancellationToken cancellationToken)
    {
        ArgumentException.ThrowIfNullOrWhiteSpace(id);
        if (!SceneRules.IsSentinel(query.Product))
            throw new CatalogException(CatalogError.UnsupportedProduct, "Select Sentinel-1 SLC or burst source imagery.");
        List<CatalogFile> files = [];
        await ExecuteAsync(query, null, cancellationToken, (scene, row) =>
        {
            if (scene.Id != id) return;
            Uri FileUri(JsonElement item) => Uri.TryCreate(item.GetString(), UriKind.Absolute, out var uri)
                ? uri : throw new JsonException();
            string? md5 = row.TryGetProperty("md5sum", out var hash) ? hash.GetString() : null;
            if (md5 is not null && (md5.Length != 32 || !md5.All(Uri.IsHexDigit))) throw new JsonException();
            files.Add(new(scene.FileName ?? throw new JsonException(), FileUri(row.GetProperty("url")), scene.SizeBytes, md5));
            if (scene.Product != CatalogProduct.Sentinel1Burst) return;
            if (!row.TryGetProperty("additionalUrls", out var extras)) return;
            foreach (var extra in extras.EnumerateArray())
            {
                var link = FileUri(extra);
                if (link.AbsolutePath.EndsWith(".xml", StringComparison.OrdinalIgnoreCase))
                    files.Add(new(id + ".xml", link, null, null));
            }
        }).ConfigureAwait(false);
        if (files.Count == 0)
            throw new CatalogException(CatalogError.InvalidQuery, "Refresh the catalog. The selected source is not in these results.");
        return files.ToArray();
    }

    private async Task<CatalogResult> ExecuteAsync(CatalogQuery query, CatalogScene? reference,
        CancellationToken cancellationToken, Action<CatalogScene, JsonElement>? accept = null)
    {
        cancellationToken.ThrowIfCancellationRequested();
        var selection = new CatalogSelection(query, reference);
        if (http.DefaultRequestHeaders.Authorization is not null || http.DefaultRequestHeaders.Contains("Cookie")
            || http.DefaultRequestHeaders.Contains("Proxy-Authorization") || http.DefaultRequestHeaders.Contains("X-Api-Key"))
            throw new CatalogException(CatalogError.InvalidQuery, "Use a dedicated anonymous client for ASF searches.");
        using var request = new HttpRequestMessage(HttpMethod.Get, selection.Uri);
        request.Headers.UserAgent.ParseAdd("SatSonar/1.0");
        request.Headers.Accept.Add(new MediaTypeWithQualityHeaderValue("application/geo+json"));
        request.Headers.Accept.Add(new MediaTypeWithQualityHeaderValue("application/json"));
        using var deadline = CancellationTokenSource.CreateLinkedTokenSource(cancellationToken);
        deadline.CancelAfter(timeout);
        try
        {
            using var response = await http.SendAsync(request, HttpCompletionOption.ResponseHeadersRead, deadline.Token)
                .ConfigureAwait(false);
            if (!response.IsSuccessStatusCode || (response.RequestMessage?.RequestUri is { } final && final != selection.Uri))
                throw new CatalogException(CatalogError.HttpError,
                    $"ASF search failed or redirected (HTTP {(int)response.StatusCode}).", response.StatusCode);
            var body = await ReadBodyAsync(response.Content, deadline.Token).ConfigureAwait(false);
            return AsfGeoJson.Read(body, selection, deadline.Token, accept);
        }
        catch (OperationCanceledException) when (!cancellationToken.IsCancellationRequested)
        {
            throw new CatalogException(CatalogError.Timeout, "ASF did not finish within the search timeout.");
        }
        catch (Exception ex) when (ex is HttpRequestException or IOException)
        {
            cancellationToken.ThrowIfCancellationRequested();
            throw new CatalogException(CatalogError.NetworkError, "Could not read ASF metadata. Check connectivity and retry.");
        }
    }

    private static async Task<ReadOnlyMemory<byte>> ReadBodyAsync(HttpContent content, CancellationToken token)
    {
        if (content.Headers.ContentLength is > MaxResponseBytes)
            throw TooLarge();
        await using var stream = await content.ReadAsStreamAsync(token).ConfigureAwait(false);
        using var buffer = new MemoryStream();
        var chunk = new byte[64 * 1024];
        while (true)
        {
            token.ThrowIfCancellationRequested();
            var count = await stream.ReadAsync(chunk, token).ConfigureAwait(false);
            if (count == 0)
                return buffer.GetBuffer().AsMemory(0, (int)buffer.Length);
            if (buffer.Length + count > MaxResponseBytes)
                throw TooLarge();
            buffer.Write(chunk, 0, count);
        }
    }

    private static CatalogException TooLarge() => new(CatalogError.SizeLimit,
        "ASF metadata exceeded 32 MiB. Reduce the result limit or narrow the search.");
}
