using System.Text.Json.Serialization;
using Studio.Raster;

namespace Studio.Backend;

public sealed record ProjectChange(Guid ProjectId, long ExpectedRevision);
public sealed record RenameProject(Guid ProjectId, long ExpectedRevision, string Name);
public sealed record CopyProject(Guid ProjectId, long ExpectedRevision, Guid NewProjectId, string Name);
public sealed record DatasetChange(Guid ProjectId, long ExpectedRevision, Guid DatasetId);
public sealed record RemovedProject(ProjectSummary Project, DateTimeOffset? RemovedUtc, bool CancelledImport);
public sealed record RemovedItems(RemovedProject[] Projects, Guid[] Unreadable);
public sealed record RecoveryCandidate(ProjectSummary Snapshot, string Version);
public sealed record RecoverProject(Guid ProjectId, string Version);
public sealed record RecoveryResult(Project Project, string? PreservedFile);

public sealed partial class Workspace
{
    private sealed record ProjectState(
        int Schema, Guid Id, string Name, DateTimeOffset CreatedUtc, long Revision, Dataset[] Datasets,
        [property: JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)] DateTimeOffset? RemovedUtc = null,
        [property: JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)] Dataset[]? Detached = null,
        [property: JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingDefault)] bool CancelledImport = false,
        [property: JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)] Guid? LastRemoved = null)
    {
        public Project View() => new(Schema, Id, Name, CreatedUtc, Revision, Datasets);
        public ProjectSummary Summary() => new(Id, Name, CreatedUtc, Revision, Datasets.Length);
    }

    private readonly HashSet<Guid> _newProjects = [];
    private const string Backup = "project.recovery.json";

    private ProjectState ReadState(Guid id) =>
        Validate(StudioJson.Read<ProjectState>(Path.Combine(ProjectDirectory(id), "project.json")), id);

    private static ProjectState Validate(ProjectState state, Guid id)
    {
        HashSet<Guid> ids = [];
        if (state.Schema != 1 || state.Id != id || state.Revision < 1 ||
            string.IsNullOrWhiteSpace(state.Name) || state.Name.Length > 100 ||
            state.Datasets.Concat(state.Detached ?? []).Any(d => d is null || d.Id == Guid.Empty ||
                d.Sources.Length == 0 || d.Sources.Any(s => s is null) || !ids.Add(d.Id)) ||
            state.CancelledImport && state.Datasets.Length != 0 ||
            state.LastRemoved is { } last && (state.RemovedUtc is null || state.Detached?.Any(d => d.Id == last) != true))
            throw new InvalidDataException("Unexpected project schema or identity.");
        return state;
    }

    private ProjectState ReadActive(Guid id)
    {
        var state = ReadState(id);
        if (state.RemovedUtc is not null)
            throw new DomainException("project_removed", "Restore this project before accessing it.");
        return state;
    }

    private ProjectState Current(Guid id, long revision, bool includeRemoved = false)
    {
        var current = includeRemoved ? ReadState(id) : ReadActive(id);
        if (current.Revision != revision)
            throw new DomainException("revision_conflict", "Reopen the project before applying this change.", true);
        return current;
    }

    private void PublishNew(ProjectState state, CancellationToken token)
    {
        string destination = ProjectDirectory(state.Id);
        string stage = Path.Combine(_projects, "." + Guid.NewGuid().ToString("N") + ".import");
        token.ThrowIfCancellationRequested();
        EnsureDirectory(stage);
        try
        {
            StudioJson.Save(Path.Combine(stage, "project.json"), state, replace: false, token);
            File.Copy(Path.Combine(stage, "project.json"), Path.Combine(stage, Backup));
            token.ThrowIfCancellationRequested();
            if (Directory.Exists(destination))
                throw new DomainException("id_conflict", "This project identifier is already in use.");
            StudioJson.Commit(() => Directory.Move(stage, destination), token);
        }
        finally
        {
            if (Directory.Exists(stage))
            {
                CheckRedirect(stage);
                File.Delete(Path.Combine(stage, "project.json"));
                File.Delete(Path.Combine(stage, Backup));
                Directory.Delete(stage);
            }
        }
    }

    private Project Update(ProjectState state, CancellationToken token = default, bool advance = true)
    {
        string dir = ProjectDirectory(state.Id);
        if (advance) state = state with { Revision = checked(state.Revision + 1) };
        StudioJson.Save(Path.Combine(dir, "project.json"), state, token: token);
        _newProjects.Remove(state.Id);
        // The primary commit is final. A failed checkpoint must never turn it into a reported cancellation.
        try { StudioJson.Save(Path.Combine(dir, Backup), state); }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
        {
            Console.Error.WriteLine("project_checkpoint_unavailable");
        }
        return state.View();
    }

    public Project OpenForUser(Guid id)
    {
        lock (_writer)
        {
            var project = ReadActive(id);
            _newProjects.Remove(id);
            if (!project.CancelledImport) Remember(id);
            return project.View();
        }
    }

    internal Project BeginWork(Guid id)
    {
        lock (_writer)
        {
            var state = ReadActive(id);
            return state.CancelledImport ? Update(state with { CancelledImport = false }) : state.View();
        }
    }

    // Older clients issue create and attach separately. Keep their first cancelled draft recoverable.
    public void CancelInitialAttachment(AttachDataset request)
    {
        lock (_writer)
        {
            if (request.ExpectedRevision != 1 || !_newProjects.Contains(request.ProjectId)) return;
            var state = ReadState(request.ProjectId);
            string jobs = JobsDirectory(request.ProjectId);
            if (state.Revision == 1 && state.Datasets.Length == 0 && state.RemovedUtc is null &&
                (!Directory.Exists(jobs) || !Directory.EnumerateFileSystemEntries(jobs).Any()))
                Update(state with { CancelledImport = true }, advance: false);
        }
    }

    public Project Rename(RenameProject change)
    {
        ValidateName(change.Name);
        lock (_writer)
        {
            var state = Current(change.ProjectId, change.ExpectedRevision);
            return Update(state with { Name = change.Name, CancelledImport = false });
        }
    }

    public Project Copy(CopyProject request, CancellationToken token)
    {
        RequireId(request.NewProjectId);
        ValidateName(request.Name);
        lock (_writer)
        {
            var source = Current(request.ProjectId, request.ExpectedRevision);
            var copy = new ProjectState(1, request.NewProjectId, request.Name, DateTimeOffset.UtcNow, 1, source.Datasets);
            PublishNew(copy, token);
            return copy.View();
        }
    }

    public RemovedItems Removed()
    {
        List<RemovedProject> removed = [];
        List<Guid> unreadable = [];
        lock (_writer)
        {
            foreach (string dir in Directory.EnumerateDirectories(_projects))
            {
                if (!Guid.TryParseExact(Path.GetFileName(dir), "N", out var id) || id == Guid.Empty) continue;
                try
                {
                    var state = ReadState(id);
                    if (state.RemovedUtc is not null || state.CancelledImport)
                        removed.Add(new(state.Summary(), state.RemovedUtc, state.CancelledImport));
                }
                catch (Exception error) when (error is IOException or InvalidDataException or UnauthorizedAccessException)
                {
                    unreadable.Add(id);
                }
            }
        }
        return new(removed.OrderByDescending(p => p.RemovedUtc ?? p.Project.CreatedUtc).ToArray(), [.. unreadable]);
    }

    public ProjectSummary Delete(ProjectChange change)
    {
        lock (_writer)
        {
            var state = Current(change.ProjectId, change.ExpectedRevision);
            var removed = state with { RemovedUtc = DateTimeOffset.UtcNow, CancelledImport = false };
            var saved = Update(removed);
            return removed.Summary() with { Revision = saved.Revision };
        }
    }

    public Project Restore(ProjectChange change)
    {
        lock (_writer)
        {
            var state = Current(change.ProjectId, change.ExpectedRevision, includeRemoved: true);
            if (state.RemovedUtc is null && !state.CancelledImport)
                throw new DomainException("not_removed", "This project has not been removed.");
            if (state.LastRemoved is { } id)
                return RestoreDataset(new(state.Id, state.Revision, id));
            return Update(state with { RemovedUtc = null, CancelledImport = false });
        }
    }

    public Dataset[] RemovedDatasets(Guid id)
    {
        lock (_writer) return ReadState(id).Detached ?? [];
    }

    public Project DeleteDataset(DatasetChange request)
    {
        lock (_writer)
        {
            var state = Current(request.ProjectId, request.ExpectedRevision);
            var item = state.Datasets.SingleOrDefault(d => d.Id == request.DatasetId)
                ?? throw new DomainException("not_found", "The dataset is not attached.");
            bool last = state.Datasets.Length == 1;
            return Update(state with
            {
                Datasets = state.Datasets.Where(d => d.Id != request.DatasetId).ToArray(),
                Detached = [.. state.Detached ?? [], item],
                RemovedUtc = last ? DateTimeOffset.UtcNow : null,
                LastRemoved = last ? item.Id : null
            });
        }
    }

    public Project RestoreDataset(DatasetChange request)
    {
        lock (_writer)
        {
            var state = Current(request.ProjectId, request.ExpectedRevision, includeRemoved: true);
            if (state.RemovedUtc is not null && state.LastRemoved != request.DatasetId)
                throw new DomainException("project_removed", "Restore the project first.");
            var item = state.Detached?.SingleOrDefault(d => d.Id == request.DatasetId)
                ?? throw new DomainException("not_removed", "No matching removed dataset.");
            return Update(state with
            {
                Datasets = [.. state.Datasets, item],
                Detached = state.Detached!.Where(d => d.Id != item.Id).ToArray(),
                RemovedUtc = null, LastRemoved = null
            });
        }
    }

    internal Project ReplaceDataset(DatasetChange request, Dataset updated, CancellationToken token)
    {
        lock (_writer)
        {
            var state = Current(request.ProjectId, request.ExpectedRevision);
            if (updated.Id != request.DatasetId || !state.Datasets.Any(d => d.Id == updated.Id))
                throw new DomainException("not_found", "The original dataset is no longer attached.");
            return Update(state with
            {
                Datasets = Array.ConvertAll(state.Datasets, d => d.Id == updated.Id ? updated : d)
            }, token);
        }
    }

    private (ProjectState State, string Version) ReadCheckpoint(Guid id)
    {
        string path = Path.Combine(ProjectDirectory(id), Backup);
        RequireRegularFile(path);
        using var file = File.OpenRead(path);
        var snapshot = Validate(StudioJson.Read<ProjectState>(file), id);
        file.Position = 0;
        return (snapshot, Convert.ToHexStringLower(System.Security.Cryptography.SHA256.HashData(file)));
    }

    public RecoveryCandidate Recovery(Guid id)
    {
        lock (_writer)
        {
            var checkpoint = ReadCheckpoint(id);
            return new(checkpoint.State.Summary(), checkpoint.Version);
        }
    }

    public RecoveryResult Recover(RecoverProject request, CancellationToken token)
    {
        lock (_writer)
        {
            Guid id = request.ProjectId;
            string folder = ProjectDirectory(id);
            try
            {
                ReadState(id);
                throw new DomainException("project_readable", "The project does not need recovery.");
            }
            catch (Exception ex) when (ex is FileNotFoundException or InvalidDataException) { }
            var snapshot = ReadCheckpoint(id);
            if (snapshot.Version != request.Version)
                throw new DomainException("revision_conflict", "The recovery copy changed. Check it again.", true);
            var state = snapshot.State;
            string path = Path.Combine(folder, "project.json");
            string? preserved = null;
            if (File.Exists(path))
            {
                RequireRegularFile(path);
                preserved = "project.damaged." + Guid.NewGuid().ToString("N") + ".json";
                File.Copy(path, Path.Combine(folder, preserved));
            }
            return new(Update(state, token), preserved);
        }
    }
}
