using System.Net;
using System.Net.Http.Headers;
using System.Text.Json;
using Studio.Catalog;

namespace Studio.Backend;

public enum EarthdataAuthorization { Bearer, AsfSession }

/// <summary>Used once on the local, non-persistent protocol. Never place this request in a job journal.</summary>
public sealed record EarthdataLogin(string Token, EarthdataAuthorization Method = EarthdataAuthorization.Bearer)
{
    public override string ToString() => nameof(EarthdataLogin);
}

public sealed record Hyp3Account(string AccountId, string ApplicationStatus, decimal RemainingCredits);
public sealed record Hyp3History(DateOnly? From = null, string? Name = null);
public sealed record Hyp3JobKey(Guid RemoteJobId);
public sealed record Hyp3RemoteFile(string FileName, long Bytes, bool Available);
public sealed record Hyp3RemoteJob(Guid RemoteJobId, string? Name, string JobType, string[] Granules,
    string Status, DateTimeOffset SubmittedUtc, DateTimeOffset? ExpiresUtc, decimal? Credits,
    string Identity, Hyp3RemoteFile[] Files);

/// <summary>Only metadata leaves this client. The API credential and expiring product links stay in memory.</summary>
internal sealed class Hyp3Provider(HttpClient http, EarthdataLogin login)
{
    private const int MaxMetadata = 16 * 1024 * 1024;
    private static readonly Uri Api = new("https://hyp3-api.asf.alaska.edu/");
    private static readonly JsonDocumentOptions JsonOptions = new() { AllowDuplicateProperties = false, MaxDepth = 32 };

    internal async Task<Hyp3Account> AccountAsync(CancellationToken token)
    {
        if (!Enum.IsDefined(login.Method) || string.IsNullOrWhiteSpace(login.Token) || login.Token.Length > 8192 ||
            login.Token.Any(c => !char.IsAsciiLetterOrDigit(c) && !"-._~+/=%".Contains(c)))
            throw new DomainException("hyp3_auth", "Use a valid Earthdata credential.");
        return await Request(new(Api, "user"), null, true, json =>
        {
            string account = Text(json, "user_id");
            string status = Text(json, "application_status");
            if (status is not ("APPROVED" or "NOT_STARTED" or "REJECTED" or "PENDING")) throw new JsonException();
            return new Hyp3Account(account, status, Credits(json.GetProperty("remaining_credits")));
        }, token).ConfigureAwait(false);
    }

    internal Task<decimal[]> CostsAsync(Hyp3Plan[] plans, CancellationToken token) =>
        Request(new(Api, "costs"), null, false, json => plans.Select(plan => plan.Cost(json)).ToArray(), token);

    internal Task<Hyp3RemoteJob[]> PostAsync(Hyp3Review review, bool validate, CancellationToken token)
    {
        object body = new
        {
            validate_only = validate,
            jobs = review.Jobs.Select(job => new
            {
                name = review.Name,
                job_type = job.Plan.JobType,
                job_parameters = job.Plan.Parameters()
            })
        };
        return Request(new(Api, "jobs"), body, true, json =>
        {
            if ((json.TryGetProperty("validate_only", out var v) && v.GetBoolean()) != validate)
                throw new JsonException();
            var tasks = ReadJobs(json, review.AccountId, allRequired: true);
            if (!Correspond(review, tasks)) throw new JsonException();
            return tasks;
        }, token);
    }

    internal static bool Correspond(Hyp3Review review, IReadOnlyList<Hyp3RemoteJob> tasks)
    {
        var expected = review.Jobs.ToDictionary(x => x.Plan.Identity(), x => x.Credits, StringComparer.Ordinal);
        return tasks.Count == review.Jobs.Length && tasks.Select(task => task.RemoteJobId).Distinct().Count() == tasks.Count
            && tasks.All(task => task.Name == review.Name && expected.Remove(task.Identity, out var cost) && task.Credits == cost);
    }

    internal async Task<Hyp3RemoteJob[]> HistoryAsync(string owner, Hyp3History query, CancellationToken token)
    {
        var parameters = new List<string>();
        if (query.Name is { } name)
        {
            if (string.IsNullOrWhiteSpace(name) || name.Length > 100 || name.Any(char.IsControl))
                throw new ArgumentException("Use a valid HyP3 job name.");
            parameters.Add("name=" + Uri.EscapeDataString(name));
        }
        if (query.From is { } day)
            parameters.Add("start=" + FormattableString.Invariant($"{day:yyyy-MM-dd}T00:00:00Z"));
        string first = "jobs" + (parameters.Count > 0 ? "?" + string.Join('&', parameters) : "");
        Uri? url = new(Api, first);
        var seen = new HashSet<Uri>();
        var jobs = new Dictionary<Guid, Hyp3RemoteJob>();
        while (url is not null)
        {
            if (!seen.Add(url) || seen.Count > 1000) throw InvalidResponse();
            var page = await Request(url, null, true, json =>
            {
                var batch = ReadJobs(json, owner, allRequired: false);
                Uri? next = null;
                if (json.TryGetProperty("next", out var link) && link.ValueKind != JsonValueKind.Null)
                {
                    string href = link.GetString() ?? throw new JsonException();
                    if (href.Length > 8192 || !Uri.TryCreate(Api, href, out next) ||
                        next.AbsolutePath is not ("/jobs" or "/api/jobs") || next.Query.Length == 0)
                        throw new JsonException();
                }
                return (batch, next);
            }, token).ConfigureAwait(false);
            foreach (var job in page.batch)
            {
                if (query.Name is not null && job.Name != query.Name) throw InvalidResponse();
                if (query.From is { } earliest && DateOnly.FromDateTime(job.SubmittedUtc.UtcDateTime) < earliest)
                    throw InvalidResponse();
                jobs[job.RemoteJobId] = job;
            }
            if (jobs.Count > 100_000)
                throw new DomainException("hyp3_history_limit", "Narrow the selected account history.");
            url = page.next;
        }
        return jobs.Values.OrderByDescending(job => job.SubmittedUtc).ThenBy(job => job.RemoteJobId).ToArray();
    }

    internal Task<(Hyp3RemoteJob Job, Uri? Url)> StatusAsync(string owner, Guid id, string? fileName,
        CancellationToken token)
    {
        Workspace.RequireId(id);
        return Request(new(Api, $"jobs/{id:D}"), null, true, json =>
        {
            var item = ReadJob(json, owner, fileName, out var download);
            if (item.RemoteJobId != id) throw new JsonException();
            return (item, download);
        }, token);
    }

    private static Hyp3RemoteJob[] ReadJobs(JsonElement root, string owner, bool allRequired)
    {
        var jobs = new List<Hyp3RemoteJob>();
        foreach (var item in root.GetProperty("jobs").EnumerateArray())
        {
            if (!allRequired && Text(item, "job_type") is not (Hyp3Plan.Slc or Hyp3Plan.Burst or Hyp3Plan.Mosaic))
                continue;
            jobs.Add(ReadJob(item, owner, null, out _));
        }
        return jobs.ToArray();
    }

    private static Hyp3RemoteJob ReadJob(JsonElement json, string owner, string? selected, out Uri? download)
    {
        download = null;
        var id = json.GetProperty("job_id").GetGuid();
        if (Text(json, "user_id") != owner)
            throw new DomainException("hyp3_account", "The requested job belongs to a different account.");
        var jobType = Text(json, "job_type");
        var status = Text(json, "status_code");
        if (id == Guid.Empty || jobType is not (Hyp3Plan.Slc or Hyp3Plan.Burst or Hyp3Plan.Mosaic) ||
            status is not ("PENDING" or "RUNNING" or "SUCCEEDED" or "FAILED")) throw new JsonException();
        decimal? credits = json.TryGetProperty("credit_cost", out var cost) ? Credits(cost) : null;
        var expires = json.TryGetProperty("expiration_time", out var e) && e.ValueKind != JsonValueKind.Null
            ? e.GetDateTimeOffset() : (DateTimeOffset?)null;
        var created = json.GetProperty("request_time").GetDateTimeOffset();
        var parameters = json.GetProperty("job_parameters");
        string[] Granules(string field) => parameters.GetProperty(field).EnumerateArray()
            .Select(g => g.GetString() ?? throw new JsonException()).ToArray();
        var granules = jobType == Hyp3Plan.Mosaic
            ? Granules("reference").Concat(Granules("secondary")).ToArray() : Granules("granules");
        if (granules.Length is < 2 or > 30 || granules.Any(name => name.Length is 0 or > 250 ||
            name.Any(c => !char.IsAsciiLetterOrDigit(c) && c is not ('_' or '-')))) throw new JsonException();
        bool ready = status == "SUCCEEDED" && (expires is null || expires > DateTimeOffset.UtcNow);
        List<Hyp3RemoteFile> files = [];
        var names = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        if (json.TryGetProperty("files", out var entries))
        {
            foreach (var item in entries.EnumerateArray())
            {
                string name = Text(item, "filename");
                if (!name.EndsWith(".zip", StringComparison.OrdinalIgnoreCase)) continue;
                if (!names.Add(name)) throw new JsonException();
                long length = item.GetProperty("size").GetInt64();
                var uri = TransferPolicy.ResultUri(item.GetProperty("url").GetString());
                bool safe = ready && length > 0 && TransferPolicy.FileName(name) && uri is not null;
                files.Add(new(name, length, safe));
                if (safe && name == selected) download = uri;
            }
        }
        var identity = Hyp3Plan.Identity(jobType, parameters);
        return new(id, json.TryGetProperty("name", out var n) ? n.GetString() : null, jobType,
            granules, status, created, expires, credits, identity, files.ToArray());
    }

    private async Task<T> Request<T>(Uri endpoint, object? body, bool authenticated, Func<JsonElement, T> read,
        CancellationToken token)
    {
        if (!TransferPolicy.Secure(endpoint) || endpoint.IdnHost != Api.Host)
            throw InvalidResponse();
        using var req = new HttpRequestMessage(body is null ? HttpMethod.Get : HttpMethod.Post, endpoint);
        req.Headers.Accept.Add(new MediaTypeWithQualityHeaderValue("application/json"));
        req.Headers.UserAgent.ParseAdd("SatSonar/1.0");
        if (authenticated) Authenticate(req);
        if (body is not null)
        {
            req.Content = new ByteArrayContent(JsonSerializer.SerializeToUtf8Bytes(body));
            req.Content.Headers.ContentType = new MediaTypeHeaderValue("application/json");
        }
        using var deadline = CancellationTokenSource.CreateLinkedTokenSource(token);
        deadline.CancelAfter(TimeSpan.FromSeconds(60));
        try
        {
            using var response = await http.SendAsync(req, HttpCompletionOption.ResponseHeadersRead, deadline.Token)
                .ConfigureAwait(false);
            if ((int)response.StatusCode is >= 300 and < 400 ||
                response.RequestMessage?.RequestUri is { } final && final != endpoint) throw InvalidResponse();
            if (response.StatusCode != HttpStatusCode.OK)
                throw response.StatusCode switch
                {
                    HttpStatusCode.Unauthorized => new DomainException("hyp3_auth", "Sign in again to the same Earthdata account."),
                    HttpStatusCode.Forbidden => new DomainException("hyp3_permission", "HyP3 denied the requested operation."),
                    HttpStatusCode.BadRequest => new DomainException("hyp3_rejected", "HyP3 rejected the request. Check the job parameters and credits."),
                    HttpStatusCode.NotFound => new DomainException("hyp3_not_found", "The remote job was not found."),
                    _ => new DomainException("hyp3_response", $"HyP3 request failed (HTTP {(int)response.StatusCode}).", true)
                };
            if (response.Content.Headers.ContentLength > MaxMetadata) throw InvalidResponse();
            await response.Content.LoadIntoBufferAsync(MaxMetadata, deadline.Token).ConfigureAwait(false);
            var bytes = await response.Content.ReadAsByteArrayAsync(deadline.Token).ConfigureAwait(false);
            using var document = JsonDocument.Parse(bytes, JsonOptions);
            return read(document.RootElement);
        }
        catch (OperationCanceledException) when (!token.IsCancellationRequested)
        {
            throw new DomainException("hyp3_timeout", "The HyP3 request timed out.", true);
        }
        catch (Exception ex) when (ex is IOException or HttpRequestException)
        {
            token.ThrowIfCancellationRequested();
            throw new DomainException("hyp3_network", "Could not reach HyP3.", true);
        }
        catch (Exception ex) when (ex is InvalidOperationException or JsonException or KeyNotFoundException
            or OverflowException or ArgumentException or FormatException)
        {
            throw InvalidResponse();
        }
    }

    internal bool IsEarthdataToken => login.Method == EarthdataAuthorization.Bearer;

    internal void Authenticate(HttpRequestMessage request)
    {
        if (login.Method == EarthdataAuthorization.Bearer)
            request.Headers.Authorization = new AuthenticationHeaderValue("Bearer", login.Token);
        else request.Headers.Add("Cookie", "asf-urs=" + login.Token);
    }

    private static string Text(JsonElement row, string key)
    {
        var value = row.GetProperty(key).GetString();
        return string.IsNullOrWhiteSpace(value) || value.Length > 250 || value.Any(char.IsControl)
            ? throw new JsonException() : value;
    }

    private static decimal Credits(JsonElement item) =>
        item.TryGetDecimal(out decimal value) && value >= 0 ? value : throw new JsonException();

    private static DomainException InvalidResponse() =>
        new("hyp3_invalid_response", "HyP3 returned inconsistent metadata or an unexpected destination.");
}
