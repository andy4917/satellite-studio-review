using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using Studio.Catalog;

namespace Studio.Backend;

public sealed record Hyp3ReviewRequest(Guid ProjectId, string AccountId, Hyp3Selection[] Selections, Hyp3Options Options);
public sealed record PricedHyp3Job(Hyp3Plan Plan, decimal Credits);
public sealed record Hyp3Review(Guid ReviewId, Guid ProjectId, string AccountId, string Name, PricedHyp3Job[] Jobs,
    decimal Credits, decimal RemainingCredits, DateTimeOffset ValidUntil, string Fingerprint);
public sealed record Hyp3Approval(Guid ReviewId, Guid ProjectId, string AccountId, int JobCount, decimal Credits,
    string Fingerprint, bool AuthorizeCredits);
public enum Hyp3Submission { Unknown, Accepted, Rejected }
public sealed record Hyp3Receipt(Guid ReviewId, Guid ProjectId, string Name, DateTimeOffset AttemptedUtc,
    string Fingerprint, string[] Identities, decimal Credits, Hyp3Submission State, Guid[] RemoteJobIds);

/// <summary>A negative response releases only that attempt. An uncertain outcome stays reserved after restart.</summary>
public static class Hyp3Consent
{
    public static bool MayPost(bool approved, bool sameOwner, bool exactQuote, bool current,
        bool covered, bool duplicate) => approved && sameOwner && exactQuote && current && covered && !duplicate;

    public static Hyp3Submission Resolve(Hyp3Submission state, bool confirmed, bool denied) =>
        state != Hyp3Submission.Unknown || confirmed == denied ? state
            : confirmed ? Hyp3Submission.Accepted : Hyp3Submission.Rejected;

    public static bool Reserved(Hyp3Submission state, bool terminalFailure) =>
        state == Hyp3Submission.Unknown || state == Hyp3Submission.Accepted && !terminalFailure;
}

/// <summary>Serializes account transitions and credit-bearing requests in the exclusively leased workspace.</summary>
public sealed partial class Hyp3Orders(string directory, Workspace workspace, Jobs jobs, HttpClient http,
    SbasStacks stacks, bool offline) : IDisposable
{
    private sealed record Connection(Hyp3Provider Api, string Account, CancellationTokenSource Lifetime)
    {
        public CancellationToken Token { get; } = Lifetime.Token;
    }
    private readonly SemaphoreSlim _gate = new(1, 1);
    private readonly string _root = Path.Combine(Path.GetFullPath(directory), "acquisition");
    private Connection? _connection;
    private Hyp3Review? _review;

    public Task<Hyp3Account> ConnectAsync(EarthdataLogin login, CancellationToken token) =>
        Exclusive(async ct =>
        {
            CheckOnline();
            Clear();
            var api = new Hyp3Provider(http, login);
            var user = await api.AccountAsync(ct).ConfigureAwait(false);
            ct.ThrowIfCancellationRequested();
            _connection = new(api, user.AccountId, new());
            return user;
        }, token);

    public Task<bool> DisconnectAsync(CancellationToken token) =>
        Exclusive(ct =>
        {
            Clear();
            return Task.FromResult(true);
        }, token);

    public Task<Hyp3Account> AccountAsync(CancellationToken token) =>
        Exclusive(ct => VerifiedAccountAsync(Current(), ct), token);

    public Task<Hyp3RemoteJob[]> HistoryAsync(Hyp3History query, CancellationToken token) =>
        Exclusive(ct =>
        {
            var connection = Current();
            return connection.Api.HistoryAsync(connection.Account, query, ct);
        }, token);

    public Task<Hyp3RemoteJob> StatusAsync(Hyp3JobKey request, CancellationToken token) =>
        Exclusive(async ct =>
        {
            var session = Current();
            return (await session.Api.StatusAsync(session.Account, request.RemoteJobId, null, ct).ConfigureAwait(false)).Job;
        }, token);

    public Task<Hyp3Receipt[]> ReceiptsAsync(CancellationToken token) =>
        Exclusive(async ct =>
        {
            var session = Current();
            var ledger = Ledger(session.Account);
            var attempts = ReadLedger(ledger);
            if (attempts.Any(item => item.State == Hyp3Submission.Unknown))
            {
                var history = await session.Api.HistoryAsync(session.Account, new(), ct).ConfigureAwait(false);
                Recover(ledger, attempts, history);
            }
            return attempts.OrderByDescending(r => r.AttemptedUtc).ToArray();
        }, token);

    public Task<Hyp3Review> ReviewAsync(Hyp3ReviewRequest request, CancellationToken token) =>
        Exclusive(async ct =>
        {
            _review = null;
            var session = Current();
            EnsureOwner(session, request.AccountId);
            workspace.Open(request.ProjectId);
            var plans = Hyp3Plan.Build(stacks, request.Selections, request.Options, ct);
            var account = await VerifiedAccountAsync(session, ct).ConfigureAwait(false);
            var costs = await session.Api.CostsAsync(plans, ct).ConfigureAwait(false);
            decimal total = costs.Sum();
            CheckFunds(account, total);
            if (await HasDuplicateAsync(session, plans, ct).ConfigureAwait(false)) throw Duplicate();
            var id = Guid.NewGuid();
            PricedHyp3Job[] entries = plans.Zip(costs, (plan, price) => new PricedHyp3Job(plan, price)).ToArray();
            var proposed = new Hyp3Review(id, request.ProjectId, session.Account, $"SatSonar-{id:N}", entries,
                total, account.RemainingCredits, DateTimeOffset.UtcNow.AddMinutes(15), "");
            await session.Api.PostAsync(proposed, validate: true, ct).ConfigureAwait(false);
            ct.ThrowIfCancellationRequested();
            _review = proposed with { Fingerprint = Fingerprint(proposed) };
            return _review;
        }, token);

    public Task<Hyp3Receipt> SubmitAsync(Hyp3Approval approval, CancellationToken token) =>
        Exclusive(async ct =>
        {
            var session = Current();
            var review = _review ?? throw MissingReview();
            bool sameScope = approval.ReviewId == review.ReviewId && approval.ProjectId == review.ProjectId
                && approval.JobCount == review.Jobs.Length && approval.Credits == review.Credits
                && approval.Fingerprint == review.Fingerprint && approval.AccountId == session.Account;
            if (!approval.AuthorizeCredits || !sameScope || review.ValidUntil <= DateTimeOffset.UtcNow)
                throw MissingReview();

            var plans = review.Jobs.Select(item => item.Plan).ToArray();
            var ledger = Ledger(session.Account);
            bool duplicate = await HasDuplicateAsync(session, plans, ct).ConfigureAwait(false);
            if (duplicate) throw Duplicate();
            var account = await VerifiedAccountAsync(session, ct).ConfigureAwait(false);
            CheckFunds(account, review.Credits);
            var current = await session.Api.CostsAsync(plans, ct).ConfigureAwait(false);
            bool samePrice = current.SequenceEqual(review.Jobs.Select(job => job.Credits));
            workspace.Open(review.ProjectId);
            if (!Hyp3Consent.MayPost(approval.AuthorizeCredits, review.AccountId == account.AccountId,
                    sameScope && samePrice && Fingerprint(review) == approval.Fingerprint, review.ValidUntil > DateTimeOffset.UtcNow,
                    review.Credits <= account.RemainingCredits && account.ApplicationStatus == "APPROVED", duplicate))
                throw MissingReview();

            // The reservation must reach disk before the first potentially chargeable byte leaves this process.
            var attempt = new Hyp3Receipt(review.ReviewId, review.ProjectId, review.Name, DateTimeOffset.UtcNow,
                review.Fingerprint, plans.Select(p => p.Identity()).ToArray(), review.Credits, Hyp3Submission.Unknown, []);
            var records = ReadLedger(ledger);
            ct.ThrowIfCancellationRequested();
            records.Add(attempt);
            SaveLedger(ledger, records);
            _review = null;
            try
            {
                var accepted = await session.Api.PostAsync(review, validate: false, ct).ConfigureAwait(false);
                var receipt = attempt with
                {
                    State = Hyp3Consent.Resolve(attempt.State, confirmed: true, denied: false),
                    RemoteJobIds = accepted.Select(ordered => ordered.RemoteJobId).ToArray()
                };
                records[^1] = receipt;
                SaveLedger(ledger, records);
                return receipt;
            }
            catch (DomainException e) when (e.Code is "hyp3_auth" or "hyp3_permission" or "hyp3_rejected")
            {
                records[^1] = attempt with { State = Hyp3Consent.Resolve(attempt.State, confirmed: false, denied: true) };
                SaveLedger(ledger, records);
                throw;
            }
            catch (Exception)
            {
                throw new DomainException("hyp3_uncertain",
                    "Submission was attempted. Reconcile the named batch with HyP3 before any further submission.");
            }
        }, token);

    private async Task<bool> HasDuplicateAsync(Connection session, Hyp3Plan[] plans, CancellationToken token)
    {
        var requested = plans.Select(plan => plan.Identity()).ToHashSet(StringComparer.Ordinal);
        if (requested.Count != plans.Length) return true;
        var ledger = Ledger(session.Account);
        var receipts = ReadLedger(ledger);
        var history = await session.Api.HistoryAsync(session.Account, new(), token).ConfigureAwait(false);
        var remote = history.ToDictionary(task => task.RemoteJobId);
        Recover(ledger, receipts, history);
        foreach (var task in history)
            if (requested.Contains(task.Identity) && !Terminal(task)) return true;
        foreach (var receipt in receipts)
        {
            foreach (var identity in receipt.Identities.Where(requested.Contains))
            {
                bool failed = receipt.RemoteJobIds.Any(id => remote.TryGetValue(id, out var job)
                    && job.Identity == identity && Terminal(job));
                if (Hyp3Consent.Reserved(receipt.State, failed)) return true;
            }
        }
        return false;
    }

    private static bool Terminal(Hyp3RemoteJob job) => job.Status == "FAILED" ||
        job.Status == "SUCCEEDED" && job.ExpiresUtc <= DateTimeOffset.UtcNow;

    private static void Recover(string ledger, List<Hyp3Receipt> receipts, Hyp3RemoteJob[] history)
    {
        var batches = history.ToLookup(task => task.Name);
        bool changed = false;
        for (int i = 0; i < receipts.Count; i++)
        {
            var receipt = receipts[i];
            if (receipt.State != Hyp3Submission.Unknown) continue;
            var found = batches[receipt.Name].ToArray();
            bool confirmed = found.Length == receipt.Identities.Length &&
                found.Select(t => t.Identity).Order().SequenceEqual(receipt.Identities.Order());
            var state = Hyp3Consent.Resolve(receipt.State, confirmed, denied: false);
            if (state == receipt.State) continue;
            receipts[i] = receipt with
            {
                State = state,
                RemoteJobIds = found.Select(t => t.RemoteJobId).ToArray()
            };
            changed = true;
        }
        if (changed) SaveLedger(ledger, receipts);
    }

    private string Ledger(string account)
    {
        Workspace.EnsureDirectory(_root);
        return Path.Combine(_root, Digest(Encoding.UTF8.GetBytes(account)) + ".json");
    }

    private sealed record OrderLog(string OwnerTag, List<Hyp3Receipt> Records, string Sha256);

    private static void SaveLedger(string path, List<Hyp3Receipt> records)
    {
        var tag = Path.GetFileNameWithoutExtension(path);
        var hash = Digest(JsonSerializer.SerializeToUtf8Bytes(new { tag, records }, StudioJson.Options));
        StudioJson.Save(path, new OrderLog(tag, records, hash));
    }

    private static List<Hyp3Receipt> ReadLedger(string path)
    {
        OrderLog log;
        try { log = StudioJson.Read<OrderLog>(path); }
        catch (FileNotFoundException) { return []; }
        var records = log.Records;
        var tag = Path.GetFileNameWithoutExtension(path);
        if (log.OwnerTag != tag || log.Sha256 != Digest(JsonSerializer.SerializeToUtf8Bytes(new { tag, records }, StudioJson.Options)))
            throw new DomainException("hyp3_history", "The order ledger changed. Reconcile it before submitting.");
        if (records.Any(r => r is null || r.ReviewId == Guid.Empty || r.Name != $"SatSonar-{r.ReviewId:N}" ||
                r.ProjectId == Guid.Empty || r.Credits < 0 || r.Fingerprint.Length != 64 ||
                r.Identities.Length is 0 or > 200 || r.Identities.Any(k => k is null || k.Length != 64) ||
                r.Identities.Distinct().Count() != r.Identities.Length || r.RemoteJobIds.Any(id => id == Guid.Empty) ||
                r.RemoteJobIds.Distinct().Count() != r.RemoteJobIds.Length ||
                r.RemoteJobIds.Length != (r.State == Hyp3Submission.Accepted ? r.Identities.Length : 0)) ||
            records.Select(r => r.ReviewId).Distinct().Count() != records.Count)
            throw new DomainException("hyp3_history", "The order record is inconsistent. Reconcile the account before submitting.");
        return records;
    }

    private static string Fingerprint(Hyp3Review review) =>
        Digest(JsonSerializer.SerializeToUtf8Bytes(review with { Fingerprint = "" }, StudioJson.Options));
    private static string Digest(byte[] bytes) => Convert.ToHexStringLower(SHA256.HashData(bytes));

    private async Task<T> Exclusive<T>(Func<CancellationToken, Task<T>> work, CancellationToken token)
    {
        await _gate.WaitAsync(token).ConfigureAwait(false);
        try { return await work(token).ConfigureAwait(false); }
        finally { _gate.Release(); }
    }

    private static async Task<Hyp3Account> VerifiedAccountAsync(Connection session, CancellationToken token)
    {
        var user = await session.Api.AccountAsync(token).ConfigureAwait(false);
        EnsureOwner(session, user.AccountId);
        return user;
    }

    private static void EnsureOwner(Connection session, string account)
    {
        if (session.Account != account) throw new DomainException("hyp3_account", "Reconnect the original account.");
    }

    private static void CheckFunds(Hyp3Account account, decimal credits)
    {
        if (account.ApplicationStatus != "APPROVED")
            throw new DomainException("hyp3_permission", "HyP3 has not approved this account for processing.");
        if (credits > account.RemainingCredits)
            throw new DomainException("hyp3_credits", $"Requested credits {credits} exceed the {account.RemainingCredits} remaining.");
    }

    private void CheckOnline()
    {
        if (offline) throw new DomainException("offline", "ASF is disabled for this session.");
    }

    private Connection Current()
    {
        CheckOnline();
        return _connection ?? throw new DomainException("hyp3_auth", "Sign in to Earthdata for this operation.");
    }

    private void Clear()
    {
        _review = null;
        var previous = _connection;
        _connection = null;
        previous?.Lifetime.Cancel();
        previous?.Lifetime.Dispose();
    }

    private static DomainException Duplicate() =>
        new("hyp3_duplicate", "A matching job is active, already available, or awaiting reconciliation.");

    private static DomainException MissingReview() =>
        new("hyp3_approval", "Review the selected pairs, account and credits, then explicitly approve that exact quote.");

    public void Dispose()
    {
        Clear();
        _gate.Dispose();
    }
}
