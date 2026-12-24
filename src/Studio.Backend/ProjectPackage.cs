using System.IO.Compression;
using System.Security.Cryptography;
using System.Text.Json;
using Studio.MintPy;
using static Studio.Backend.ProjectPackageArchive;

namespace Studio.Backend;

public sealed record ProjectPackage(Guid ProjectId, long ExpectedRevision, bool IncludeSources = false);
public sealed record UnpackProject(string Path, string Sha256);

/// <summary>
/// Local transfer between trusted PCs. The checksum detects changes and provides no proof of origin.
/// Even without source files, calculations and their reports may contain original paths and field measurements.
/// </summary>
public sealed record ProjectPackageInfo(string Path, string Sha256, long Bytes, ProjectSummary Project,
    bool IncludeSources, int Jobs, int Outputs, int Sources, Guid[] OmittedDownloads, int OmittedLogs);

public sealed partial class Workspace
{
    private const string ManifestFile = "manifest.json";
    private const string ProjectFile = "project.json";
    private sealed record PackageManifest(int Schema, bool IncludeSources, Artifact Project,
        Artifact[] Records, Guid[] OmittedDownloads, int OmittedLogs);
    private sealed record PackageSnapshot(ProjectState State, Guid[] Jobs);
    private sealed record PackageResult(ProjectPackageInfo Info, Project? Project);

    private Guid[] PackageJobs(Guid id, CancellationToken token)
    {
        string root = JobsDirectory(id);
        if (!Directory.Exists(root)) return [];
        List<Guid> records = [];
        foreach (var folder in Directory.EnumerateDirectories(root))
        {
            token.ThrowIfCancellationRequested();
            if (!Guid.TryParseExact(Path.GetFileName(folder), "N", out var jobId) || jobId == Guid.Empty) continue;
            CheckRedirect(folder);
            if (records.Count >= MaxMembers) throw new DomainException("package_limit", "Too many job records.");
            records.Add(jobId);
        }
        records.Sort();
        return [.. records];
    }

    private PackageSnapshot Snapshot(Jobs jobs, ProjectPackage request, CancellationToken token) =>
        jobs.WhileIdle(request.ProjectId, () =>
        {
            lock (_writer)
            {
                var project = Current(request.ProjectId, request.ExpectedRevision);
                if (project.CancelledImport)
                    throw new DomainException("project_removed", "Restore this project before transferring it.");
                return new PackageSnapshot(project with { Detached = null }, PackageJobs(project.Id, token));
            }
        });

    private static string JobPrefix(Guid id) => $"jobs/{id:N}/";

    /// <summary>
    /// Transfer active observations only on explicit request. Descriptions of deleted datasets,
    /// private state, working directories and process logs are never enumerated as transfer inputs.
    /// </summary>
    public async Task<ProjectPackageInfo> PackageAsync(Jobs jobs, ProjectPackage request, CancellationToken token)
    {
        var snapshot = Snapshot(jobs, request, token);
        var state = snapshot.State;
        var sources = PackageSources(state, null, out _);
        if (request.IncludeSources) CheckPackageSources(state, token);
        string directory = LocalPaths.Absolute(Path.Combine(Path.GetDirectoryName(_projects)!, "packages"));
        EnsureDirectory(directory);
        string id = Guid.NewGuid().ToString("N");
        string destination = Path.Combine(directory, $"{state.Id:N}-{id}.satsonar.zip");
        string temporary = Path.Combine(directory, "." + id + ".partial");
        bool created = false;
        try
        {
            var records = new List<Artifact>();
            var skipped = new List<Guid>();
            int outputs = 0, logs = 0;
            string digest;
            long length;
            await using (var file = new FileStream(temporary, FileMode.CreateNew, FileAccess.ReadWrite,
                FileShare.None, 65536, FileOptions.Asynchronous))
            {
                created = true;
                await using (var archive = new ProjectPackageArchive(file, ZipArchiveMode.Create, token))
                {
                    var project = await archive.AddRecordAsync(ProjectFile, state, token);
                    if (request.IncludeSources)
                        foreach (var source in sources)
                        {
                            token.ThrowIfCancellationRequested();
                            await archive.AddFileAsync(source.Member.Name, LocalPaths.Absolute(source.Original),
                                source.Member, true, token);
                        }
                    foreach (var jobId in snapshot.Jobs)
                    {
                        token.ThrowIfCancellationRequested();
                        var job = jobs.Get(state.Id, jobId);
                        switch (SelectJob(job.Status, Download(job.Process), request.IncludeSources))
                        {
                            case PackageJob.Active:
                                throw new DomainException("project_busy", "Wait for active jobs to finish.", true);
                            case PackageJob.Omit:
                                skipped.Add(jobId);
                                continue;
                        }
                        var record = PortableJob(job);
                        CheckPackageJob(record, state.Id, request.IncludeSources);
                        string prefix = JobPrefix(jobId);
                        records.Add(await archive.AddRecordAsync(prefix + "job.json", record, token));
                        logs += job.Outputs.Length - record.Outputs.Length;
                        foreach (var output in record.Outputs)
                        {
                            token.ThrowIfCancellationRequested();
                            await archive.AddFileAsync(prefix + output.Name, jobs.OutputPath(job, output.Name),
                                output, false, token);
                            outputs++;
                        }
                    }
                    var manifest = new PackageManifest(1, request.IncludeSources, project, [.. records], [.. skipped], logs);
                    await archive.AddRecordAsync(ManifestFile, manifest, token);
                }
                file.Flush(flushToDisk: true);
                await using (new ProjectPackageArchive(file, ZipArchiveMode.Read, token)) { }
                file.Position = 0;
                length = file.Length;
                digest = Convert.ToHexStringLower(await SHA256.HashDataAsync(file, token));
            }
            return jobs.WhileIdle(state.Id, () =>
            {
                lock (_writer)
                {
                    var current = Current(state.Id, state.Revision);
                    PublishPackage(temporary, destination, false, !current.CancelledImport &&
                        snapshot.Jobs.SequenceEqual(PackageJobs(state.Id, token)), token);
                    created = false;
                    return new ProjectPackageInfo(destination, digest, length, state.Summary(), request.IncludeSources,
                        records.Count, outputs, request.IncludeSources ? sources.Length : 0, [.. skipped], logs);
                }
            });
        }
        finally { if (created) File.Delete(temporary); }
    }

    public async Task<ProjectPackageInfo> InspectPackageAsync(string path, CancellationToken token) =>
        (await ReadPackageAsync(path, null, null, token)).Info;

    public async Task<Project> UnpackAsync(Jobs jobs, UnpackProject request, CancellationToken token)
    {
        if (request.Sha256.Length != 64 || !request.Sha256.All(char.IsAsciiHexDigit))
            throw new ArgumentException("Supply the complete SHA-256 from project.inspectPackage.");
        return (await ReadPackageAsync(request.Path, request.Sha256, jobs, token)).Project ?? throw Invalid();
    }

    private async Task<PackageResult> ReadPackageAsync(string path, string? expected, Jobs? jobs, CancellationToken token)
    {
        token.ThrowIfCancellationRequested();
        path = LocalPaths.Absolute(path);
        RequireRegularFile(path);
        await using var file = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.Read, 65536,
            FileOptions.Asynchronous | FileOptions.SequentialScan);
        string digest = Convert.ToHexStringLower(await SHA256.HashDataAsync(file, token));
        if (expected != null && !digest.Equals(expected, StringComparison.OrdinalIgnoreCase))
            throw new DomainException("package_changed", "The selected package differs from the inspected file.");
        string? stage = null;
        try
        {
            await using var archive = new ProjectPackageArchive(file, ZipArchiveMode.Read, token);
            var index = archive.TakeRecord<PackageManifest>(ManifestFile, null, token);
            if (index.Schema != 1 || index.Records.Length > MaxMembers - index.OmittedDownloads.Length ||
                index.OmittedLogs < 0 ||
                index.OmittedLogs > index.Records.Length || index.IncludeSources && index.OmittedDownloads.Length > 0)
                throw Invalid();
            var state = archive.TakeRecord<ProjectState>(ProjectFile, index.Project, token);
            Validate(state, state.Id);
            if (state.Id == Guid.Empty || state.CancelledImport || state.RemovedUtc != null || state.Detached != null ||
                state.Name.Trim() != state.Name || state.Name.Any(char.IsControl)) throw Invalid();
            string destination = ProjectDirectory(state.Id);
            var sources = PackageSources(state, destination, out var mapped);
            if (jobs != null)
            {
                lock (_writer) RejectDraftCollision(state.Id);
                PermitPublication(destination, true, token);
                string directory = Path.Combine(_projects, $".{Guid.NewGuid():N}.restore");
                PermitPublication(directory, true, token);
                EnsureDirectory(directory);
                stage = directory;
            }

            if (index.IncludeSources)
                foreach (var source in sources)
                {
                    token.ThrowIfCancellationRequested();
                    var key = source.Member.Name;
                    await archive.TakeFileAsync(key, StagePath(stage, key), source.Member, token);
                }
            int outputs = 0;
            HashSet<Guid> seen = [];
            foreach (var skipped in index.OmittedDownloads)
                if (skipped == Guid.Empty || !seen.Add(skipped)) throw Invalid();
            foreach (var item in index.Records)
            {
                token.ThrowIfCancellationRequested();
                if (item == null) throw Invalid();
                var job = archive.TakeRecord<JobRecord>(item.Name, item, token);
                CheckPackageJob(job, state.Id, index.IncludeSources);
                string prefix = JobPrefix(job.Id);
                if (item.Name != prefix + "job.json" || !seen.Add(job.Id)) throw Invalid();
                foreach (var output in job.Outputs)
                {
                    string key = prefix + output.Name;
                    await archive.TakeFileAsync(key, StagePath(stage, key), output, token);
                    outputs++;
                }
                if (stage != null) StudioJson.Save(StagePath(stage, item.Name)!, job, replace: false, token);
            }
            archive.CheckComplete();
            var info = new ProjectPackageInfo(path, digest, file.Length, state.Summary(), index.IncludeSources,
                index.Records.Length, outputs, index.IncludeSources ? sources.Length : 0,
                index.OmittedDownloads, index.OmittedLogs);
            if (stage == null || jobs == null) return new(info, null);

            if (index.IncludeSources)
            {
                PackageSources(state, stage, out var staged);
                CheckPackageSources(staged, token);
            }
            StudioJson.Save(Path.Combine(stage, ProjectFile), mapped, replace: false, token);
            File.Copy(Path.Combine(stage, ProjectFile), Path.Combine(stage, Backup));
            return jobs.WhileIdle(state.Id, () =>
            {
                lock (_writer)
                {
                    RejectDraftCollision(state.Id);
                    PublishPackage(stage, destination, true, true, token);
                    stage = null;
                    return new PackageResult(info, mapped.View());
                }
            });
        }
        catch (Exception error) when (error is InvalidDataException or JsonException or EndOfStreamException)
        {
            throw Invalid();
        }
        finally
        {
            if (stage != null && Directory.Exists(stage))
            {
                CheckRedirect(_projects);
                CheckRedirect(stage);
                if (Path.GetDirectoryName(Path.GetFullPath(stage)) != _projects) throw Invalid();
                Directory.Delete(stage, recursive: true);
            }
        }
    }

    private static string? StagePath(string? root, string key)
    {
        if (root == null) return null;
        string path = root;
        foreach (string segment in key.Split('/'))
        {
            if (!TransferPolicy.FileName(segment)) throw Invalid();
            path = Path.Combine(path, segment);
            CheckRedirect(path);
        }
        if (!LocalPaths.Within(path, root)) throw Invalid();
        EnsureDirectory(Path.GetDirectoryName(path)!);
        return path;
    }

    internal enum PackageJob { Active, Omit, Include }

    internal static PackageJob SelectJob(JobStatus status, bool download, bool includeSources) =>
        status is JobStatus.Accepted or JobStatus.Running ? PackageJob.Active :
        download && !includeSources && status == JobStatus.Successful ? PackageJob.Omit : PackageJob.Include;

    internal static void PublishPackage(string staged, string destination, bool directory, bool unchanged,
        CancellationToken token)
    {
        PermitPublication(destination, unchanged, token);
        StudioJson.Commit(() =>
        {
            if (directory) Directory.Move(staged, destination);
            else File.Move(staged, destination, overwrite: false);
        }, token);
    }

    private static void PermitPublication(string destination, bool unchanged, CancellationToken token)
    {
        token.ThrowIfCancellationRequested();
        if (!unchanged)
            throw new DomainException("revision_conflict", "A job changed during transfer. Start a new package.", true);
        if (Directory.Exists(destination) || File.Exists(destination))
            throw new DomainException("id_conflict", "The destination already exists.");
    }
}
