using System.Net.Http.Headers;

namespace Studio.Catalog;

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

    private async Task<CatalogResult> ExecuteAsync(CatalogQuery query, CatalogScene? reference,
        CancellationToken cancellationToken)
    {
        cancellationToken.ThrowIfCancellationRequested();
        var selection = new CatalogSelection(query, reference);
        if (http.DefaultRequestHeaders.Authorization is not null || http.DefaultRequestHeaders.Contains("Cookie")
            || http.DefaultRequestHeaders.Contains("Proxy-Authorization") || http.DefaultRequestHeaders.Contains("X-Api-Key"))
            throw new CatalogException(CatalogError.InvalidQuery, "Use a dedicated anonymous client for ASF searches.");
        using var request = new HttpRequestMessage(HttpMethod.Get, selection.Uri);
        request.Headers.UserAgent.ParseAdd("GroundMotionDesk/1.0");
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
            return AsfGeoJson.Read(body, selection, deadline.Token);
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
