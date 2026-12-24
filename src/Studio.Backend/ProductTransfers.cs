using System.IO.Compression;
using System.Net;
using System.Net.Http.Headers;
using System.Security.Cryptography;
using System.Text.Json;
using System.Xml;
using Studio.Catalog;

namespace Studio.Backend;

public sealed record Hyp3Download(Guid ProjectId, Guid JobId, string AccountId, Guid RemoteJobId, string FileName);
public sealed record CatalogDownload(Guid ProjectId, Guid JobId, string AccountId, CatalogQuery Query, string SceneId);

public sealed record AsterDownload(Guid ProjectId, Guid JobId, string AccountId, string ConceptId, string Name,
    bool SourceCount = false);

public sealed partial class Hyp3Orders
{
    private enum Delivery { Hyp3, Catalog, Aster }

    public Task<JobRecord> DownloadAsync(AsterDownload request, CancellationToken token) =>
        Exclusive(ct =>
        {
            var session = Current();
            EnsureOwner(session, request.AccountId);
            if (!session.Api.IsEarthdataToken)
                throw new DomainException("terrain_auth", "A NASA Earthdata bearer token is required for ASTER products.");
            if (!System.Text.RegularExpressions.Regex.IsMatch(request.Name, @"^ASTGTMV003_[NS][0-9]{2}[EW][0-9]{3}\z") ||
                !System.Text.RegularExpressions.Regex.IsMatch(request.ConceptId, @"^G[0-9]{1,19}-LPCLOUD\z"))
                throw new ArgumentException("Select an ASTGTM V003 granule from CMR.");
            var input = new
            {
                request.ProjectId,
                request.JobId,
                request.Name,
                request.ConceptId,
                request.SourceCount,
                accountTag = Digest(System.Text.Encoding.UTF8.GetBytes(session.Account))
            };
            return jobs.SubmitAsync(request.ProjectId, request.JobId, "terrain.download", input, async context =>
            {
                using var lease = CancellationTokenSource.CreateLinkedTokenSource(context.Token, session.Token);
                var tile = await AsterSearch.ResolveAsync(request.ConceptId, request.Name, lease.Token).ConfigureAwait(false);
                string name = request.Name + (request.SourceCount ? "_num.tif" : "_dem.tif");
                string reference = TransferPolicy.AsterOrigin + name;
                if (tile.Name != request.Name || tile.ConceptId != request.ConceptId ||
                    (request.SourceCount ? tile.NumUrl : tile.DemUrl) != reference)
                    throw new DomainException("terrain_source", "The selected granule does not match the verified CMR asset.");
                var file = new CatalogFile(name, new Uri(reference), null, null);
                return new[] { await ReceiveAsync(context, session, request.ProjectId, request.ConceptId, file,
                    Delivery.Aster, lease.Token).ConfigureAwait(false) };
            });
        }, token);

    public Task<JobRecord> DownloadAsync(Hyp3Download request, CancellationToken token) =>
        Exclusive(ct =>
        {
            var session = Current();
            EnsureOwner(session, request.AccountId);
            Workspace.RequireId(request.RemoteJobId);
            if (!TransferPolicy.FileName(request.FileName) || !request.FileName.EndsWith(".zip", StringComparison.OrdinalIgnoreCase))
                throw new ArgumentException("Select a product ZIP from this account.");
            var input = new
            {
                request.ProjectId,
                request.JobId,
                request.RemoteJobId,
                request.FileName,
                accountTag = Digest(System.Text.Encoding.UTF8.GetBytes(session.Account))
            };
            return jobs.SubmitAsync(request.ProjectId, request.JobId, "hyp3.download", input, async context =>
            {
                using var lease = CancellationTokenSource.CreateLinkedTokenSource(context.Token, session.Token);
                await VerifiedAccountAsync(session, lease.Token).ConfigureAwait(false);
                for (int attempt = 0; ; attempt++)
                {
                    var (job, url) = await session.Api.StatusAsync(session.Account, request.RemoteJobId, request.FileName, lease.Token)
                        .ConfigureAwait(false);
                    if (url is null) throw new DomainException("hyp3_unavailable",
                        "The selected ZIP is unavailable, expired, or has an unsupported delivery location.");
                    var product = job.Files.Single(f => f.FileName == request.FileName);
                    try
                    {
                        var file = new CatalogFile(product.FileName, url, product.Bytes, null);
                        return new[] { await ReceiveAsync(context, session, request.ProjectId, request.RemoteJobId.ToString("N"),
                            file, Delivery.Hyp3, lease.Token).ConfigureAwait(false) };
                    }
                    catch (DomainException error) when (attempt == 0 && error.Code == "hyp3_link_expired") { }
                }
            });
        }, token);

    public Task<JobRecord> DownloadAsync(CatalogDownload request, CancellationToken token) =>
        Exclusive(ct =>
        {
            var session = Current();
            EnsureOwner(session, request.AccountId);
            ArgumentException.ThrowIfNullOrWhiteSpace(request.SceneId);
            if (request.SceneId.Length > 250 || request.SceneId.Any(c => !char.IsAsciiLetterOrDigit(c) && c is not ('_' or '-')))
                throw new ArgumentException("Select one source scene from the search results.");
            _ = SavedSearch.Validate(request.Query);
            var input = new
            {
                request.ProjectId,
                request.JobId,
                request.SceneId,
                request.Query,
                accountTag = Digest(System.Text.Encoding.UTF8.GetBytes(session.Account))
            };
            return jobs.SubmitAsync(request.ProjectId, request.JobId, "catalog.download", input, async context =>
            {
                using var lease = CancellationTokenSource.CreateLinkedTokenSource(context.Token, session.Token);
                await VerifiedAccountAsync(session, lease.Token).ConfigureAwait(false);
                var files = await new AsfCatalogClient(http).FilesAsync(request.Query, request.SceneId, lease.Token)
                    .ConfigureAwait(false);
                if (files.Select(f => f.Name).Distinct(StringComparer.OrdinalIgnoreCase).Count() != files.Length ||
                    files.Any(f => !TransferPolicy.SourceHost(f.Url) || !TransferPolicy.FileName(f.Name)) ||
                    (request.Query.Product == CatalogProduct.Sentinel1Slc
                        ? files.Length != 1 || !files[0].Name.EndsWith(".zip", StringComparison.OrdinalIgnoreCase)
                        : Path.GetExtension(files[0].Name).ToLowerInvariant() is not (".tiff" or ".tif")))
                    throw new DomainException("catalog_delivery", "Unexpected ASF source product metadata.");
                var output = new List<string>();
                foreach (var file in files)
                    output.Add(await ReceiveAsync(context, session, request.ProjectId, request.SceneId, file, Delivery.Catalog, lease.Token)
                        .ConfigureAwait(false));
                return output;
            });
        }, token);

    private async Task<string> ReceiveAsync(JobContext context, Connection session, Guid projectId,
        string product, CatalogFile file, Delivery source, CancellationToken token)
    {
        Workspace.EnsureDirectory(_root);
        string key = Digest(JsonSerializer.SerializeToUtf8Bytes(new
        { session.Account, projectId, source, product, file.Name, file.Bytes, file.Md5 }));
        var folder = Path.Combine(_root, key);
        Workspace.EnsureDirectory(folder);
        var path = Path.Combine(folder, "product.part");
        var journal = Path.Combine(folder, "transfer.json");
        Workspace.CheckRedirect(path);
        Workspace.CheckRedirect(journal);
        string target = Path.Combine(context.Directory, file.Name);
        if (Path.Exists(target)) throw new IOException("The download destination already exists.");
        context.Progress(new("connecting", "Checking product and retained bytes."));
        try
        {
            var partial = File.Exists(journal) ? StudioJson.Read<Checkpoint>(journal) : null;
            if (partial is null)
            {
                if (File.Exists(path))
                    throw new DomainException("download_incomplete", "There is an unidentified partial download.");
                StudioJson.Save(journal, new Checkpoint(key, 0, file.Bytes, null, Digest([])), replace: false);
            }
            var buffer = new byte[256 * 1024];
            using var digest = IncrementalHash.CreateHash(HashAlgorithmName.SHA256);
            await using (var local = new FileStream(path, partial is null ? FileMode.CreateNew : FileMode.OpenOrCreate, FileAccess.ReadWrite, FileShare.None,
                             1, FileOptions.Asynchronous | FileOptions.SequentialScan))
            {
                bool resume = await CanResumeAsync(local, partial, key, buffer, digest, token).ConfigureAwait(false);
                using var response = await OpenAsync(session, file, source, resume ? partial : null, token)
                    .ConfigureAwait(false);
                var headers = response.Content.Headers;
                string? etag = response.Headers.ETag is { IsWeak: false } tag ? tag.ToString() : null;
                long? expected;
                if (response.StatusCode == HttpStatusCode.PartialContent)
                {
                    var range = headers.ContentRange;
                    if (!resume || range is null || range.Unit != "bytes" ||
                        !TransferPolicy.CanAppend(partial!.Received, partial.Total!.Value, range.From ?? -1,
                            range.To ?? -1, range.Length ?? -1, etag == partial.ETag))
                        throw new DomainException("download_changed", "The delivered product changed during resume.");
                    expected = range.Length;
                }
                else
                {
                    expected = headers.ContentLength ?? file.Bytes;
                    _ = digest.GetHashAndReset();
                    local.Position = 0;
                }
                if (file.Bytes is { } size && expected != size || expected <= 0 ||
                    headers.ContentLength is { } length && length != expected - local.Position ||
                    headers.ContentEncoding.Any(h => h != "identity") ||
                    headers.ContentType?.MediaType?.Equals("text/html", StringComparison.OrdinalIgnoreCase) == true)
                    throw new DomainException("download_changed", "The server supplied a different product or size.");

                long max = source == Delivery.Aster ? 128L << 20 :
                    file.Name.EndsWith(".xml", StringComparison.OrdinalIgnoreCase) ? 32L << 20 : 128L << 30;
                if (expected > max) throw new DomainException("download_limit", "The product exceeds the local transfer budget.");
                long checkpoint = local.Position;
                void Save()
                {
                    local.Flush(flushToDisk: true);
                    StudioJson.Save(journal, new Checkpoint(key, local.Position, expected, etag,
                        Convert.ToHexStringLower(digest.GetCurrentHash())));
                    checkpoint = local.Position;
                }

                local.SetLength(local.Position);
                Save();
                await using var incoming = await response.Content.ReadAsStreamAsync(token).ConfigureAwait(false);
                using var idle = CancellationTokenSource.CreateLinkedTokenSource(token);
                try
                {
                    while (true)
                    {
                        idle.CancelAfter(TimeSpan.FromSeconds(60));
                        int n = await incoming.ReadAsync(buffer, idle.Token).ConfigureAwait(false);
                        if (n == 0) break;
                        if (n > (expected ?? max) - local.Position) throw new InvalidDataException("Unexpected product size.");
                        await local.WriteAsync(buffer.AsMemory(0, n), token).ConfigureAwait(false);
                        digest.AppendData(buffer, 0, n);
                        if (local.Position - checkpoint >= 32L << 20) Save();
                        context.Progress(new("downloading", "Receiving the selected product.",
                            expected.HasValue ? (int)(95 * local.Position / expected.Value) : null));
                    }
                }
                finally
                {
                    if (local.Position != checkpoint) Save();
                }

                if (local.Position == 0 || expected.HasValue && local.Position != expected)
                    throw new DomainException("download_incomplete", "The transfer stopped early. Retry with a new job identifier.", true);
                context.Progress(new("checking", "Verifying the product.", 96));
                await VerifyAsync(local, file, buffer, token).ConfigureAwait(false);
            }
            if (source == Delivery.Aster)
                Gis.GeoRaster.CheckAsterTile(path, file.Name, token);
            else if (Path.GetExtension(file.Name).ToLowerInvariant() is ".tif" or ".tiff")
                Gis.GeoRaster.CheckBurstImage(path, token);
            token.ThrowIfCancellationRequested();
            File.Move(path, target, overwrite: false);
            File.Delete(journal);
            return target;
        }
        catch (OperationCanceledException) when (!token.IsCancellationRequested)
        {
            throw new DomainException("download_timeout", "The product transfer stalled. Retry to resume.", true);
        }
        catch (HttpRequestException)
        {
            token.ThrowIfCancellationRequested();
            throw new DomainException("download_network", "Product transfer failed. Retry to resume.", true);
        }
    }

    private sealed record Checkpoint(string Key, long Received, long? Total, string? ETag, string Sha256);

    private static async Task<bool> CanResumeAsync(FileStream file, Checkpoint? checkpoint, string key,
        byte[] buffer, IncrementalHash digest, CancellationToken token)
    {
        if (checkpoint is null) return false;
        if (checkpoint.Key != key) throw new DomainException("download_changed", "The checkpoint belongs to a different request.");
        if (checkpoint.Received <= 0 || checkpoint.Received > file.Length || checkpoint.Total is null ||
            checkpoint.Total <= checkpoint.Received || checkpoint.ETag is null ||
            !EntityTagHeaderValue.TryParse(checkpoint.ETag, out var tag) || tag.IsWeak || tag.Tag == "*") return false;
        while (file.Position < checkpoint.Received)
        {
            int count = (int)Math.Min(buffer.Length, checkpoint.Received - file.Position);
            int read = await file.ReadAsync(buffer.AsMemory(0, count), token).ConfigureAwait(false);
            if (read == 0) return false;
            digest.AppendData(buffer, 0, read);
        }
        return checkpoint.Sha256 == Convert.ToHexStringLower(digest.GetCurrentHash());
    }

    private async Task<HttpResponseMessage> OpenAsync(Connection session, CatalogFile product, Delivery source,
        Checkpoint? checkpoint, CancellationToken token)
    {
        Uri address = product.Url;
        for (int redirects = 0; redirects <= 4; redirects++)
        {
            bool permitted = source switch
            {
                Delivery.Catalog => TransferPolicy.SourceStorage(address),
                Delivery.Aster => TransferPolicy.AsterStorage(address, product.Name, redirects),
                _ => TransferPolicy.ResultUri(address.OriginalString) != null
            };
            if (!permitted)
                throw new DomainException("download_host", "The product has an unsupported delivery location.");
            using var request = new HttpRequestMessage(HttpMethod.Get, address);
            request.Headers.UserAgent.ParseAdd("SatSonar/1.0");
            if (redirects == 0 && (source == Delivery.Catalog && TransferPolicy.SourceHost(address) ||
                source == Delivery.Aster)) session.Api.Authenticate(request);
            if (checkpoint is not null)
            {
                request.Headers.Range = new RangeHeaderValue(checkpoint.Received, null);
                request.Headers.IfRange = new RangeConditionHeaderValue(EntityTagHeaderValue.Parse(checkpoint.ETag!));
            }
            using var limit = CancellationTokenSource.CreateLinkedTokenSource(token);
            limit.CancelAfter(TimeSpan.FromSeconds(60));
            var response = await http.SendAsync(request, HttpCompletionOption.ResponseHeadersRead, limit.Token)
                .ConfigureAwait(false);
            if (response.StatusCode is HttpStatusCode.OK or HttpStatusCode.PartialContent &&
                (response.RequestMessage?.RequestUri is null || response.RequestMessage.RequestUri == address))
                return response;
            using (response)
            {
                if ((int)response.StatusCode is 301 or 302 or 303 or 307 or 308 &&
                    response.Headers.Location is { } next && Uri.TryCreate(address, next, out var target))
                {
                    address = target;
                    continue;
                }
                if (source == Delivery.Catalog && response.StatusCode == HttpStatusCode.Accepted)
                    throw new DomainException("catalog_preparing", "ASF is preparing the burst. Retry this download later.", true);
                if (response.StatusCode is HttpStatusCode.Unauthorized or HttpStatusCode.Forbidden or
                    HttpStatusCode.NotFound or HttpStatusCode.Gone)
                    throw new DomainException(source == Delivery.Hyp3 ? "hyp3_link_expired" : source == Delivery.Aster ? "terrain_auth" : "catalog_access",
                        "Refresh the account and product status before retrying.", true);
                throw new DomainException("download_failed", $"Product request failed (HTTP {(int)response.StatusCode}).", true);
            }
        }
        throw new DomainException("download_host", "The product redirected too many times.");
    }

    private static async Task VerifyAsync(FileStream local, CatalogFile file, byte[] buffer, CancellationToken token)
    {
        local.Position = 0;
        if (file.Md5 is not null)
        {
            var md5 = await MD5.HashDataAsync(local, token).ConfigureAwait(false);
            if (!file.Md5.Equals(Convert.ToHexStringLower(md5), StringComparison.OrdinalIgnoreCase))
                throw new InvalidDataException("The received file does not match ASF's product checksum.");
            local.Position = 0;
        }
        switch (Path.GetExtension(file.Name).ToLowerInvariant())
        {
            case ".zip":
                using (var zip = new ZipArchive(local, ZipArchiveMode.Read, leaveOpen: true))
                    foreach (var entry in ProductArchive.Files(zip, token))
                        ProductArchive.CopyChecked(entry, Stream.Null, buffer, token);
                break;
            case ".xml":
                using (var reader = XmlReader.Create(local,
                           new XmlReaderSettings { DtdProcessing = DtdProcessing.Prohibit, XmlResolver = null }))
                {
                    try { while (reader.Read()) token.ThrowIfCancellationRequested(); }
                    catch (XmlException) { throw new InvalidDataException("The downloaded XML is malformed."); }
                }
                break;
            case ".tif" or ".tiff":
                await local.ReadExactlyAsync(buffer.AsMemory(0, 4), token).ConfigureAwait(false);
                if (buffer.AsSpan(0, 4) is not ([73, 73, 42 or 43, 0] or [77, 77, 0, 42 or 43]))
                    throw new InvalidDataException("The download is not a TIFF.");
                break;
            default:
                throw new InvalidDataException("Unexpected product format.");
        }
    }
}
