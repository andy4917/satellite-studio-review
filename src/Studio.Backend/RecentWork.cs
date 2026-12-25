using System.Text.Json;
using Studio.Science;

namespace Studio.Backend;

public sealed record RecentQuery(int Limit = 30);
public sealed record RecentProject(ProjectSummary Project, DateTimeOffset ActivityUtc, int UnreadableJobs);
public sealed record RecentJob(Guid ProjectId, string ProjectName, Guid JobId, string Process,
    DateTimeOffset ActivityUtc, JobStatus Status, Guid? DatasetId, Period? Period, Orbit? Orbit,
    StudyPoint? Focus = null, StudyReference? RelativeTo = null);
public sealed record RecentIndex(RecentProject[] Projects, RecentJob[] Jobs, Guid[] UnreadableProjects);

public sealed partial class Workspace
{
    private const string VisitFile = "last-opened.json";

    private void Remember(Guid id, CancellationToken token)
    {
        try { StudioJson.Save(Path.Combine(ProjectDirectory(id), VisitFile), DateTimeOffset.UtcNow, token: token); }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or InvalidDataException)
        {
            token.ThrowIfCancellationRequested();
            Console.Error.WriteLine("recent_update_unavailable");
        }
    }

    internal DateTimeOffset LastActivity(ProjectSummary project)
    {
        string root = ProjectDirectory(project.Id);
        var time = new DateTimeOffset(File.GetLastWriteTimeUtc(Path.Combine(root, "project.json")));
        try
        {
            string name = Path.Combine(root, VisitFile);
            if (File.Exists(name))
            {
                var last = StudioJson.Read<DateTimeOffset>(name);
                if (last > time) time = last;
            }
        }
        catch (Exception ex) when (ex is IOException or InvalidDataException or UnauthorizedAccessException) { }
        return time > project.CreatedUtc ? time : project.CreatedUtc;
    }
}

public sealed partial class Jobs
{
    public CatalogReport RefreshIndex(CancellationToken token) =>
        _workspace.Indexed(IndexScope.All, true, token, catalog =>
        {
            if (catalog is null)
                throw new DomainException("catalog_unavailable", "Cannot update the local catalog. The original records are still available.", true);
            var index = _workspace.List(token, catalog);
            Recent(index, new RecentQuery(), catalog, token);
            return catalog.Report();
        });

    public RecentIndex Recent(RecentQuery query, CancellationToken token)
    {
        if (query.Limit is < 1 or > 200) throw new ArgumentOutOfRangeException(nameof(query));
        var index = _workspace.List(token);
        var small = SmallHistory(index.Projects.Length, i => History(index.Projects[i].Id, token));
        return _workspace.Indexed(IndexScope.Jobs, small is null, token, catalog => Recent(index, query, catalog, token, small));
    }

    private IEnumerable<(Guid Id, string Path)> History(Guid projectId, CancellationToken token)
    {
        token.ThrowIfCancellationRequested();
        string root = _workspace.JobsDirectory(projectId);
        if (!Directory.Exists(root)) yield break;
        foreach (string path in Directory.EnumerateDirectories(root))
        {
            token.ThrowIfCancellationRequested();
            var id = Workspace.RecordId(path);
            if (id != Guid.Empty) yield return (id, path);
        }
    }

    internal static (Guid Id, string Path)[][]? SmallHistory(int projects, Func<int, IEnumerable<(Guid Id, string Path)>> folders)
    {
        if (projects >= Workspace.ProjectIndexThreshold) return null;
        var small = new (Guid, string)[projects][];
        int left = Workspace.JobIndexThreshold;
        for (int i = 0; i < small.Length; i++)
        {
            small[i] = folders(i).Take(left).ToArray();
            left -= small[i].Length;
            if (left == 0) return null;
        }
        return small;
    }

    private static DateTimeOffset TimeOf(JobRecord job) => job.FinishedUtc ?? job.StartedUtc ?? job.CreatedUtc;

    private (DateTimeOffset Stamp, JobRecord? Record) ReadActivity(WorkspaceCatalog? catalog,
        string dir, Guid projectId, Guid jobId)
    {
        lock (_gate)
        {
            var key = (projectId, jobId);
            if (catalog is null || _active.ContainsKey(key) || _unwritten.ContainsKey(key))
                return Direct();

            if (File.GetAttributes(dir).HasFlag(FileAttributes.ReparsePoint))
                throw new InvalidDataException("Workspace records cannot be redirected.");
            string path = Path.Combine(dir, "job.json");
            string failure = FailurePath(path);
            JobRecord? loaded = null;
            if (!File.Exists(failure) && ReadStamp() is { } stamp)
                return (stamp, loaded);

            var current = Direct();
            if (!File.Exists(failure)) _ = ReadStamp();
            return current;

            DateTimeOffset? ReadStamp() => catalog.Read<DateTimeOffset?>(projectId, jobId, path, stream =>
            {
                loaded = StudioJson.Read<JobRecord>(stream);
                Validate(loaded, projectId, jobId);
                return loaded.Status is JobStatus.Accepted or JobStatus.Running ? null : TimeOf(loaded);
            });

            (DateTimeOffset, JobRecord) Direct()
            {
                var job = Get(projectId, jobId);
                return (TimeOf(job), job);
            }
        }
    }

    private RecentIndex Recent(ProjectIndex index, RecentQuery query, WorkspaceCatalog? catalog, CancellationToken token,
        (Guid Id, string Path)[][]? small = null)
    {
        List<RecentProject> projects = [];
        PriorityQueue<RecentJob, (DateTimeOffset, Guid)> recent = new();
        for (int i = 0; i < index.Projects.Length; i++)
        {
            token.ThrowIfCancellationRequested();
            var item = index.Projects[i];
            Project? project = null;
            var activity = _workspace.LastActivity(item);
            int unreadable = 0;
            foreach (var (id, dir) in small is null ? History(item.Id, token) : small[i])
            {
                token.ThrowIfCancellationRequested();
                try
                {
                    var (stamp, loaded) = ReadActivity(catalog, dir, item.Id, id);
                    if (stamp > activity) activity = stamp;
                    if (recent.Count >= query.Limit && recent.TryPeek(out _, out var first) &&
                        (stamp, id).CompareTo(first) <= 0) continue;
                    var job = loaded ?? Get(item.Id, id);
                    var args = job.Parameters;
                    StudyPoint? focus = null;
                    StudyReference? relativeTo = null;
                    if (job.Process == "study.run")
                    {
                        if (!args.TryGetProperty("draft", out var draft) || draft.ValueKind != JsonValueKind.Object)
                            throw new InvalidDataException("Missing saved study settings.");
                        args = draft;
                        if (args.TryGetProperty("focus", out var picked))
                            focus = picked.Deserialize<StudyPoint>(StudioJson.ReadOptions);
                        if (args.TryGetProperty("relativeTo", out var basis))
                            relativeTo = basis.Deserialize<StudyReference>(StudioJson.ReadOptions);
                    }
                    var dataset = args.TryGetProperty("datasetId", out var source) && source.TryGetGuid(out var key)
                        ? (project ??= _workspace.Open(item.Id)).Datasets.FirstOrDefault(d => d.Id == key) : null;
                    Period? period = args.TryGetProperty("period", out var p) ? p.Deserialize<Period>(StudioJson.ReadOptions) : null;
                    Orbit? orbit = dataset is null ? null : Studies.ParseOrbit(dataset.Reference?.OrbitDirection);
                    recent.Enqueue(new(item.Id, item.Name, id, job.Process, stamp, job.Status,
                        dataset?.Id, period, orbit, focus, relativeTo), (stamp, id));
                    if (recent.Count > query.Limit) recent.Dequeue();
                }
                catch (Exception ex) when (ex is IOException or InvalidDataException or UnauthorizedAccessException
                    or JsonException or InvalidOperationException)
                { unreadable++; }
            }
            if (catalog is not null) catalog.Unreadable += unreadable;
            projects.Add(new(item, activity, unreadable));
        }
        return new(projects.OrderByDescending(v => v.ActivityUtc).ThenBy(v => v.Project.Id).Take(query.Limit).ToArray(),
            recent.UnorderedItems.Select(v => v.Element).OrderByDescending(v => v.ActivityUtc).ThenByDescending(v => v.JobId).ToArray(),
            index.Unreadable);
    }

    internal static bool CanRetry(JobStatus status, bool outputLost) =>
        status is JobStatus.Failed or JobStatus.Dismissed || status == JobStatus.Successful && outputLost;

    public async Task RequireRetryAsync(JobRecord job, CancellationToken token)
    {
        bool lost = false;
        token.ThrowIfCancellationRequested();
        if (job.Status == JobStatus.Successful)
        {
            try { await VerifyFilesAsync(job, token).ConfigureAwait(false); }
            catch (Exception ex) when (ex is FileNotFoundException or DirectoryNotFoundException or
                                       DomainException { Code: "output_changed" })
            {
                lost = true;
            }
        }
        token.ThrowIfCancellationRequested();
        if (!CanRetry(job.Status, lost))
            throw new DomainException("retry_unavailable", "Only cancelled, failed or damaged results can be retried.");
    }
}
