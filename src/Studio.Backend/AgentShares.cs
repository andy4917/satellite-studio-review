using System.Security.Cryptography;
using System.Text.Json;
using Studio.MintPy;
using Studio.Raster;
using Studio.Science;

namespace Studio.Backend;

public enum AgentClient { Codex, Claude, OtherMcp }

public sealed record AgentScope(Guid ProjectId, long ExpectedRevision, AgentClient Client, Guid[] DatasetIds,
    Guid[] StudyJobIds, bool IncludeLocations = false, bool IncludeSeries = false, int Minutes = 15);

public sealed record AgentDataset(int Index, int Height, int Width, int Observations, DateOnly Start, DateOnly End,
    string Component, string PositiveDirection, RasterGrid? Location);

public sealed record AgentStudy(int Index, Measure Measure, string Unit, string Component, string PositiveDirection,
    DateOnly Start, DateOnly End, int DatesUsed, int ValidCells, int InvalidCells, double Minimum, double Maximum,
    double Mean, bool RelativeToPoint, DateOnly? RelativeToDate, StudyNote[] Notes, RasterGrid? Location);

public sealed record AgentPoint(int Row, int Column, int Epsg, double X, double Y);
public sealed record AgentObservation(DateOnly Date, double? Millimetres);
public sealed record AgentSeries(int StudyIndex, AgentPoint? Location, AgentObservation[] Observations);

public sealed record AgentSnapshot(AgentDataset[] Datasets, AgentStudy[] Studies, AgentSeries[] Series);
public sealed record AgentReview(Guid ReviewId, AgentScope Scope, AgentSnapshot Data, DateTimeOffset ReviewUntil,
    string Fingerprint);
public sealed record AgentApproval(Guid ReviewId, Guid ProjectId, long ExpectedRevision, AgentClient Client,
    string Fingerprint, bool AllowRead);
public sealed record AgentGrant(string ExecutableName, string[] Arguments, string EnvironmentName, string EnvironmentValue,
    DateTimeOffset ExpiresUtc, AgentClient Client)
{
    public override string ToString() => nameof(AgentGrant);
}
public sealed record AgentStatus(bool Authorized, bool Connected, AgentClient? SelectedClient,
    Guid? ProjectId, DateTimeOffset? ExpiresUtc, int DataReads);
public sealed record AgentClientInfo(AgentClient Client, bool? FoundOnPath);
public sealed record AgentDiscovery(string Transport, bool ReadOnly, AgentClientInfo[] Clients, string[] Tools);

public static class AgentPolicy
{
    public static bool MayGrant(bool allowed, bool identity, bool scope, bool unchanged, bool current) =>
        allowed && identity && scope && unchanged && current;

    public static bool MayRead(bool localProof, bool live, bool currentProject, bool included) =>
        localProof && live && currentProject && included;
}

/// <summary>Only allowlisted, typed observations enter the read-only snapshot. No workspace paths, names or logs.</summary>
public sealed class AgentShares(Workspace workspace, Studies studies) : IAsyncDisposable
{
    private const int MaximumBytes = 2 * 1024 * 1024;
    private readonly Lock _gate = new();
    private sealed record Pending(Guid ReviewId, AgentScope Scope, DateTimeOffset ReviewUntil, string Fingerprint);
    private Pending? _pending;
    private AgentPipe? _active;
    private long _generation;

    public static AgentDiscovery Discover()
    {
        static bool OnPath(string tool)
        {
            foreach (var folder in (Environment.GetEnvironmentVariable("PATH") ?? "").Split(Path.PathSeparator))
            {
                if (string.IsNullOrWhiteSpace(folder)) continue;
                try
                {
                    var root = LocalPaths.Absolute(folder.Trim().Trim('"'));
                    if (File.Exists(Path.Combine(root, tool + ".exe")) || File.Exists(Path.Combine(root, tool + ".cmd")))
                        return true;
                }
                catch (Exception e) when (e is IOException or UnauthorizedAccessException or ArgumentException) { }
            }
            return false;
        }

        return new("mcp-stdio", true,
            [new(AgentClient.Codex, OnPath("codex")), new(AgentClient.Claude, OnPath("claude")), new(AgentClient.OtherMcp, null)],
            AgentPipe.ToolNames);
    }

    public async Task<AgentReview> ReviewAsync(AgentScope scope, CancellationToken token)
    {
        Workspace.RequireId(scope.ProjectId);
        if (!Enum.IsDefined(scope.Client) || scope.Minutes is < 1 or > 60 ||
            scope.DatasetIds.Length + scope.StudyJobIds.Length == 0 ||
            scope.DatasetIds.Distinct().Count() != scope.DatasetIds.Length ||
            scope.StudyJobIds.Distinct().Count() != scope.StudyJobIds.Length ||
            scope.IncludeSeries && scope.StudyJobIds.Length == 0)
            throw new ArgumentException("Select distinct datasets or saved analyses and a sharing period of 1–60 minutes.");
        long generation;
        lock (_gate)
        {
            generation = ++_generation;
            _pending = null;
        }
        var data = await CaptureAsync(scope, token).ConfigureAwait(false);
        var preview = new AgentReview(Guid.NewGuid(), scope, data, DateTimeOffset.UtcNow.AddMinutes(10), "");
        var fingerprint = Fingerprint(preview);
        lock (_gate)
        {
            token.ThrowIfCancellationRequested();
            if (generation != _generation) throw Stale();
            _pending = new Pending(preview.ReviewId, scope, preview.ReviewUntil, fingerprint);
            return preview with { Fingerprint = fingerprint };
        }
    }

    public async Task<AgentGrant> AuthorizeAsync(AgentApproval approval, CancellationToken token)
    {
        Pending review;
        long generation;
        lock (_gate)
        {
            review = _pending ?? throw Stale();
            if (!approval.AllowRead && approval.ReviewId == review.ReviewId)
            {
                _pending = null;
                _generation++;
                throw Stale();
            }
            if (approval.ReviewId != review.ReviewId || approval.Fingerprint != review.Fingerprint ||
                approval.Client != review.Scope.Client || approval.ProjectId != review.Scope.ProjectId ||
                approval.ExpectedRevision != review.Scope.ExpectedRevision || review.ReviewUntil <= DateTimeOffset.UtcNow)
                throw Stale();
            generation = ++_generation;
            _pending = null;
        }
        var data = await CaptureAsync(review.Scope, token).ConfigureAwait(false);
        bool unchanged = Fingerprint(new(review.ReviewId, review.Scope, data, review.ReviewUntil, "")) == approval.Fingerprint;
        AgentPipe? previous;
        AgentGrant grant;
        lock (_gate)
        {
            token.ThrowIfCancellationRequested();
            if (!AgentPolicy.MayGrant(approval.AllowRead, approval.ReviewId == review.ReviewId,
                    approval.Client == review.Scope.Client && approval.ProjectId == review.Scope.ProjectId &&
                    approval.ExpectedRevision == review.Scope.ExpectedRevision, unchanged,
                    _generation == generation && DateTimeOffset.UtcNow < review.ReviewUntil))
                throw Stale();
            var connection = new AgentPipe(workspace, review.Scope, data);
            grant = connection.Open();
            previous = _active;
            _active = connection;
            previous?.Stop();
        }
        if (previous is not null) await previous.DisposeAsync().ConfigureAwait(false);
        return grant;
    }

    public AgentStatus Status()
    {
        lock (_gate)
            return _active?.Status() ?? new(false, false, null, null, null, 0);
    }

    public async Task<bool> RevokeAsync()
    {
        AgentPipe? previous;
        lock (_gate)
        {
            _generation++;
            _pending = null;
            previous = _active;
            _active = null;
            previous?.Stop();
        }
        if (previous is not null) await previous.DisposeAsync().ConfigureAwait(false);
        return true;
    }

    public async ValueTask DisposeAsync() => await RevokeAsync().ConfigureAwait(false);

    private static string Fingerprint(AgentReview review)
    {
        var bytes = JsonSerializer.SerializeToUtf8Bytes(review with { Fingerprint = "" }, StudioJson.Options);
        if (bytes.Length > MaximumBytes) throw TooLarge();
        return Convert.ToHexStringLower(SHA256.HashData(bytes));
    }

    private async Task<AgentSnapshot> CaptureAsync(AgentScope scope, CancellationToken token)
    {
        var project = workspace.Open(scope.ProjectId);
        if (project.Revision != scope.ExpectedRevision) throw Stale();
        int remaining = MaximumBytes;
        T Budget<T>(T value)
        {
            remaining -= JsonSerializer.SerializeToUtf8Bytes(value, StudioJson.Options).Length;
            if (remaining < 0) throw TooLarge();
            return value;
        }
        List<AgentDataset> selected = [];
        var available = project.Datasets.ToDictionary(d => d.Id);
        foreach (var id in scope.DatasetIds)
        {
            token.ThrowIfCancellationRequested();
            if (!available.TryGetValue(id, out var dataset) || dataset.Dates.Length == 0) throw Stale();
            ValidateAxis(dataset.Component, dataset.PositiveDirection);
            selected.Add(Budget(new AgentDataset(selected.Count + 1, dataset.Grid.Height, dataset.Grid.Width,
                dataset.Dates.Length, dataset.Dates[0], dataset.Dates[^1], dataset.Component, dataset.PositiveDirection,
                scope.IncludeLocations ? dataset.Grid : null)));
        }

        List<AgentStudy> maps = [];
        List<AgentSeries> profiles = [];
        foreach (var job in scope.StudyJobIds)
        {
            token.ThrowIfCancellationRequested();
            var reviewed = await studies.ReviewAsync(new(project.Id, job), token).ConfigureAwait(false);
            reviewed.RequireCurrent();
            var plan = reviewed.Plan;
            ValidateAxis(plan.Component, plan.PositiveDirection);
            if (plan.Unit is not ("mm" or "mm/year") || plan.Summary is not { } summary) throw Stale();
            maps.Add(Budget(new AgentStudy(maps.Count + 1, plan.Period.Measure, plan.Unit, plan.Component,
                plan.PositiveDirection, summary.Start, summary.End, plan.IncludedDates.Length, plan.Valid, plan.Invalid,
                summary.Minimum, summary.Maximum, summary.Mean, plan.RelativeTo?.Point is not null, plan.RelativeTo?.Date,
                plan.Notes, scope.IncludeLocations ? plan.Grid : null)));
            if (!scope.IncludeSeries) continue;
            if (plan.Focus?.Series is not { } s)
                throw new DomainException("agent_no_series", "Choose a saved map with a selected point to share its observations.");
            if (plan.IncludedDates.Length > remaining / 30) throw TooLarge();
            var dates = plan.IncludedDates.ToHashSet();
            var samples = s.Dates.Zip(s.Millimetres).Where(item => dates.Contains(item.First))
                .Select(item => new AgentObservation(item.First, item.Second)).ToArray();
            if (samples.Length != plan.IncludedDates.Length) throw Stale();
            profiles.Add(Budget(new AgentSeries(maps.Count, scope.IncludeLocations
                ? new AgentPoint(s.Row, s.Column, s.Epsg, s.X, s.Y) : null, samples)));
        }
        if (workspace.Open(scope.ProjectId).Revision != project.Revision) throw Stale();
        return new(selected.ToArray(), maps.ToArray(), profiles.ToArray());
    }

    private static void ValidateAxis(string component, string positive)
    {
        if ((component, positive) is not (("los", "toward-satellite") or ("east", "east") or ("up", "up")))
            throw new InvalidDataException("Unexpected measurement axis.");
    }

    private static DomainException TooLarge() =>
        new("agent_size", "Reduce the selected data to a snapshot of at most 2 MiB.");

    private static DomainException Stale() =>
        new("agent_review", "Review the selected project, data and client again before allowing access.");
}
