using Studio.Raster;

namespace Studio.Backend;

public sealed record DatasetInput(
    string Path, RasterWindow? Window = null, string? MaskPath = null,
    string? CoherencePath = null, double? CoherenceThreshold = null, string Dataset = "timeseries",
    bool ReadNetwork = true);

public sealed record Dataset(
    Guid Id, DateTimeOffset AddedUtc, DatasetInput Input, RasterGrid Grid, DateOnly[] Dates,
    string Component, string PositiveDirection, string SourceUnit, RasterReference? Reference,
    SourceFingerprint[] Sources);

public sealed record Project(
    int Schema, Guid Id, string Name, DateTimeOffset CreatedUtc, long Revision, Dataset[] Datasets);

public sealed record ProjectSummary(Guid Id, string Name, DateTimeOffset CreatedUtc, long Revision, int DatasetCount);
public sealed record ProjectIndex(ProjectSummary[] Projects, Guid[] Unreadable);

/// <summary>One local host owns a workspace. Raw source files are never part of the writable store.</summary>
public sealed partial class Workspace : IDisposable
{
    private readonly FileStream _lease;
    private readonly Lock _writer = new();
    private readonly string _projects;
    private readonly bool _draftProjects;
    private readonly Dictionary<Guid, ProjectState> _drafts = [];

    public Workspace(string directory, bool draftProjects = false)
    {
        ArgumentException.ThrowIfNullOrWhiteSpace(directory);
        _draftProjects = draftProjects;
        string root = Path.GetFullPath(directory);
        EnsureDirectory(root);
        try
        {
            _lease = new FileStream(Path.Combine(root, ".studio.lock"), FileMode.OpenOrCreate,
                FileAccess.ReadWrite, FileShare.None);
        }
        catch (IOException ex) when ((ex.HResult & 0xffff) is 32 or 33 or 11)
        {
            throw new DomainException("workspace_busy", "Another host owns this workspace.", true);
        }
        _projects = Path.Combine(root, "projects");
        try { EnsureDirectory(_projects); }
        catch { _lease.Dispose(); throw; }
    }

    public void Dispose()
    {
        _catalogGate.Dispose();
        _lease.Dispose();
    }

    private static void ValidateName(string name)
    {
        ArgumentException.ThrowIfNullOrWhiteSpace(name);
        if (name.Trim() != name || name.Length > 100 || name.Any(char.IsControl))
            throw new ArgumentException("Use a project name of 1–100 characters without control or surrounding whitespace.");
    }

    public Project Create(Guid id, string name, bool preserveEmptyOnCancel = false) =>
        Create(id, name, null, default, preserveEmptyOnCancel);

    internal Project Create(Guid id, string name, Dataset? dataset, CancellationToken token, bool preserveEmptyOnCancel = false)
    {
        RequireId(id);
        ValidateName(name);
        lock (_writer)
        {
            string folder = ProjectDirectory(id);
            if (_drafts.TryGetValue(id, out var draft))
            {
                if (draft.Name != name || dataset is not null)
                    throw new DomainException("id_conflict", "A different import holds this project identifier.");
                return preserveEmptyOnCancel ? Update(draft, token, advance: false) : draft.View();
            }
            if (File.Exists(Path.Combine(folder, "project.json")))
            {
                var existing = Open(id);
                if (existing.Name == name && (dataset is null || existing.Datasets.Any(item =>
                    item.Id == dataset.Id && item.Input == dataset.Input && item.Sources.SequenceEqual(dataset.Sources))))
                    return existing;
                throw new DomainException("id_conflict", "The project identifier already refers to a different project.");
            }
            RequireUnusedProjectPath(folder);
            var project = new ProjectState(1, id, name, DateTimeOffset.UtcNow, 1, dataset is null ? [] : [dataset]);
            if (_draftProjects && dataset is null && !preserveEmptyOnCancel)
            {
                _drafts.Add(id, project);
                return project.View();
            }
            PublishNew(project, token);
            if (dataset is null && !preserveEmptyOnCancel) _newProjects.Add(id);
            return project.View();
        }
    }

    public Project Open(Guid id)
    {
        lock (_writer)
        {
            return ReadActive(id).View();
        }
    }

    private sealed record Card(ProjectSummary Project, DateTimeOffset? RemovedUtc, bool CancelledImport)
    {
        [System.Text.Json.Serialization.JsonIgnore]
        public bool IsRemoved => RemovedUtc is not null || CancelledImport;
    }

    internal static Guid RecordId(string path) =>
        Guid.TryParseExact(Path.GetFileName(path), "N", out var id) ? id : Guid.Empty;

    private (List<Card> Cards, Guid[] Unreadable) Cards(bool removed, CancellationToken token, WorkspaceCatalog? index = null)
    {
        Workspace.CheckRedirect(_projects);
        var ids = Directory.EnumerateDirectories(_projects).Select(RecordId).Where(id => id != Guid.Empty).ToArray();
        if (index is not null) return Gather(index);
        return Indexed(IndexScope.Projects, ids.Length >= ProjectIndexThreshold, token, catalog =>
        {
            if (removed) lock (_writer) return Gather(catalog);
            return Gather(catalog);
        });

        (List<Card>, Guid[]) Gather(WorkspaceCatalog? catalog)
        {
            List<Card> items = [];
            List<Guid> unreadable = [];
            foreach (var id in ids)
            {
                token.ThrowIfCancellationRequested();
                try
                {
                    lock (_writer)
                    {
                        static Card ProjectCard(ProjectState p) => new(p.Summary(), p.RemovedUtc, p.CancelledImport);
                        var entry = catalog is null ? ProjectCard(ReadState(id)) : catalog.Read(id, Guid.Empty,
                            Path.Combine(ProjectDirectory(id), "project.json"),
                            stream => ProjectCard(Validate(StudioJson.Read<ProjectState>(stream), id)));
                        if (entry.IsRemoved == removed) items.Add(entry);
                    }
                }
                catch (Exception error) when (error is IOException or InvalidDataException or UnauthorizedAccessException
                    or DomainException { Code: "id_conflict" })
                {
                    unreadable.Add(id);
                }
            }
            if (catalog is not null) catalog.Unreadable += unreadable.Count;
            return (items, [.. unreadable]);
        }
    }

    public ProjectIndex List(CancellationToken token = default) => List(token, null);

    internal ProjectIndex List(CancellationToken token, WorkspaceCatalog? catalog)
    {
        var (rows, unreadable) = Cards(false, token, catalog);
        return new(rows.Select(e => e.Project).OrderByDescending(p => p.CreatedUtc).ToArray(), unreadable);
    }

    public Dataset Find(Guid projectId, Guid datasetId) =>
        Open(projectId).Datasets.SingleOrDefault(d => d.Id == datasetId)
        ?? throw new DomainException("not_found", "No such dataset in this project.");

    public Project Register(Guid projectId, long expectedRevision, Dataset item, CancellationToken token = default)
    {
        RequireId(item.Id);
        lock (_writer)
        {
            var project = ReadActive(projectId);
            if (project.Detached?.Any(d => d.Id == item.Id) == true)
                throw new DomainException("id_conflict", "Restore the removed dataset or supply a new identifier.");
            var existing = project.Datasets.SingleOrDefault(d => d.Id == item.Id);
            if (existing is not null)
            {
                if (existing.Input == item.Input && existing.Sources.SequenceEqual(item.Sources)) return project.View();
                throw new DomainException("id_conflict", "Choose a new identifier for a different dataset or source version.");
            }
            if (project.Revision != expectedRevision)
                throw new DomainException("revision_conflict", "Reopen the project before applying this change.", true);
            return Update(project with { Datasets = [.. project.Datasets, item], CancelledImport = false }, token);
        }
    }

    internal string JobsDirectory(Guid projectId)
    {
        var root = Path.Combine(ProjectDirectory(projectId), "jobs");
        CheckRedirect(root);
        return root;
    }

    private string ProjectDirectory(Guid id)
    {
        RequireId(id);
        CheckRedirect(_projects);
        var folder = Path.Combine(_projects, id.ToString("N"));
        CheckRedirect(folder);
        lock (_writer)
        {
            if (_drafts.ContainsKey(id)) RequireUnusedProjectPath(folder);
        }
        return folder;
    }

    private static void RequireUnusedProjectPath(string path)
    {
        if (Directory.Exists(path) || File.Exists(path))
            throw new DomainException("id_conflict", "The project identifier is already in use.");
    }

    internal static void RequireId(Guid id)
    {
        if (id == Guid.Empty) throw new ArgumentException("A non-empty UUID is required.");
    }

    internal static void CheckRedirect(string path)
    {
        FileAttributes attributes;
        try { attributes = File.GetAttributes(path); }
        catch (FileNotFoundException) { return; }
        catch (DirectoryNotFoundException) { return; }
        if ((attributes & FileAttributes.ReparsePoint) != 0)
            throw new InvalidDataException("Workspace records cannot be redirected.");
    }

    internal static void RequireRegularFile(string path)
    {
        // File.Exists also returns false on access errors. Recovery must distinguish those from a missing file.
        var attributes = File.GetAttributes(path);
        if ((attributes & (FileAttributes.ReparsePoint | FileAttributes.Directory)) != 0)
            throw new InvalidDataException("Expected a regular workspace file.");
    }

    internal static void EnsureDirectory(string path)
    {
        Directory.CreateDirectory(path);
        CheckRedirect(path);
    }
}
