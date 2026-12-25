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

    private void Remember(Guid id)
    {
        try { StudioJson.Save(Path.Combine(ProjectDirectory(id), VisitFile), DateTimeOffset.UtcNow); }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or InvalidDataException)
        {
            Console.Error.WriteLine("recent_update_unavailable");
        }
    }

    internal DateTimeOffset LastActivity(Project project)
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
    public RecentIndex Recent(RecentQuery query, CancellationToken token)
    {
        if (query.Limit is < 1 or > 200) throw new ArgumentOutOfRangeException(nameof(query));
        var index = _workspace.List();
        List<RecentProject> projects = [];
        PriorityQueue<RecentJob, (DateTimeOffset, Guid)> recent = new();
        foreach (var item in index.Projects)
        {
            token.ThrowIfCancellationRequested();
            var project = _workspace.Open(item.Id);
            var activity = _workspace.LastActivity(project);
            string root = _workspace.JobsDirectory(item.Id);
            int unreadable = 0;
            if (Directory.Exists(root))
            {
                foreach (string dir in Directory.EnumerateDirectories(root))
                {
                    token.ThrowIfCancellationRequested();
                    if (!Guid.TryParseExact(Path.GetFileName(dir), "N", out var id) || id == Guid.Empty) continue;
                    try
                    {
                        var job = Get(item.Id, id);
                        var stamp = job.FinishedUtc ?? job.StartedUtc ?? job.CreatedUtc;
                        if (stamp > activity) activity = stamp;
                        if (recent.Count >= query.Limit && recent.TryPeek(out _, out var first) &&
                            (stamp, id).CompareTo(first) <= 0) continue;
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
                            ? project.Datasets.FirstOrDefault(d => d.Id == key) : null;
                        Period? period = args.TryGetProperty("period", out var p) ? p.Deserialize<Period>(StudioJson.ReadOptions) : null;
                        Orbit? orbit = dataset is null ? null : Studies.ParseOrbit(dataset.Reference?.OrbitDirection);
                        recent.Enqueue(new(item.Id, project.Name, id, job.Process, stamp, job.Status,
                            dataset?.Id, period, orbit, focus, relativeTo), (stamp, id));
                        if (recent.Count > query.Limit) recent.Dequeue();
                    }
                    catch (Exception ex) when (ex is IOException or InvalidDataException or UnauthorizedAccessException
                        or JsonException or InvalidOperationException)
                    { unreadable++; }
                }
            }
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
