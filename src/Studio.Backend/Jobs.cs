using System.Buffers;
using System.Security.Cryptography;
using System.Text.Json;

namespace Studio.Backend;

public enum JobStatus { Accepted, Running, Successful, Failed, Dismissed }
public sealed record ProgressInfo(string Stage, string Message, int? Percent = null);
public sealed record Artifact(string Name, long Bytes, string Sha256);
public sealed record UnreadableJob(Guid Id, Failure Error);
public sealed record JobIndex(JobRecord[] Jobs, UnreadableJob[] UnreadableJobs);
public sealed record JobRecord(
    int Schema, Guid ProjectId, Guid Id, string Process, JsonElement Parameters, JobStatus Status,
    DateTimeOffset CreatedUtc, DateTimeOffset? StartedUtc, DateTimeOffset? FinishedUtc,
    ProgressInfo Progress, bool CancellationRequested, Artifact[] Outputs, Failure? Error);

public sealed record JobContext(string Directory, CancellationToken Token, Action<ProgressInfo> Progress)
{
    internal PendingMap? Map { get; set; }
}

public static class Completion
{
    // A failed cleanup is actionable even when cancellation was requested.
    public static JobStatus Decide(bool cancellationRequested, Failure? failure, bool hasOutputs)
    {
        if (failure is not null && failure.Code != "cancelled") return JobStatus.Failed;
        if (cancellationRequested) return JobStatus.Dismissed;
        return failure is null && hasOutputs ? JobStatus.Successful : JobStatus.Failed;
    }
}

/// <summary>A job is visible on disk before execution. Only verified outputs can enter a successful record.</summary>
public sealed partial class Jobs : IAsyncDisposable
{
    public const int MaxQueued = 16;
    private sealed class Active(JobRecord record)
    {
        public JobRecord Record = record;
        public readonly CancellationTokenSource Cancel = new();
        public Task Completion = Task.CompletedTask;
    }

    private readonly Dictionary<(Guid, Guid), Active> _active = [];
    private readonly Lock _gate = new();
    private readonly Workspace _workspace;
    private readonly SemaphoreSlim _slot = new(1, 1);
    private bool _closing;

    public Jobs(Workspace workspace) => _workspace = workspace;

    public Task<JobRecord> SubmitAsync<T>(Guid projectId, Guid jobId, string process, T input,
        Func<JobContext, Task<IReadOnlyList<string>>> work)
    {
        Workspace.RequireId(jobId);
        var parameters = JsonSerializer.SerializeToElement(input, StudioJson.Options);
        lock (_gate)
        {
            ObjectDisposedException.ThrowIf(_closing, this);
            _workspace.Open(projectId);
            string path = RecordPath(projectId, jobId);
            if (_active.ContainsKey((projectId, jobId)) || _unwritten.ContainsKey((projectId, jobId)) ||
                File.Exists(path) || File.Exists(FailurePath(path)))
            {
                var existing = Get(projectId, jobId);
                if (existing.Process != process || !JsonElement.DeepEquals(existing.Parameters, parameters))
                    throw new DomainException("id_conflict", "This job ID is already bound to a different request.");
                return existing.Status == JobStatus.Successful
                    ? ResultsAsync(projectId, jobId)
                    : Task.FromResult(existing);
            }
            if (_active.Count >= MaxQueued)
                throw new DomainException("busy", "Wait for queued jobs to finish.", true);

            string folder = Path.GetDirectoryName(path)!;
            // A previous process can stop between mkdir and the first atomic journal write.
            if (Directory.Exists(folder) && Directory.EnumerateFileSystemEntries(folder).Any())
                throw new DomainException("id_conflict", "An incomplete job already uses this identifier.");
            Workspace.EnsureDirectory(folder);
            _workspace.BeginWork(projectId);
            var accepted = new JobRecord(1, projectId, jobId, process, parameters, JobStatus.Accepted,
                DateTimeOffset.UtcNow, null, null, new("accepted", "Waiting for the compute slot.", 0), false, [], null);
            StudioJson.Save(path, accepted, replace: false);
            var entry = new Active(accepted);
            _active.Add((projectId, jobId), entry);
            entry.Completion = Task.Run(() => Run(entry, work));
            return Task.FromResult(accepted);
        }
    }

    public T WhileIdle<T>(Guid projectId, Func<T> action)
    {
        lock (_gate)
        {
            if (_closing || _active.Keys.Any(key => key.Item1 == projectId) ||
                _unwritten.Keys.Any(key => key.Item1 == projectId))
                throw new DomainException("project_busy", "Wait for the project's active jobs to finish.", true);
            return action();
        }
    }

    public JobRecord Get(Guid projectId, Guid jobId)
    {
        lock (_gate)
        {
            if (_active.TryGetValue((projectId, jobId), out var entry)) return entry.Record;
            if (_unwritten.TryGetValue((projectId, jobId), out var failure))
            {
                RetryFailure(failure);
                return failure;
            }
            string path = RecordPath(projectId, jobId);
            var recovery = FailurePath(path);
            bool recovering = File.Exists(recovery);
            JobRecord record = StudioJson.Read<JobRecord>(recovering ? recovery : path);
            Validate(record, projectId, jobId);
            if (recovering)
            {
                if (record.Status != JobStatus.Failed || record.Error?.Code != WriteFailure || record.FinishedUtc is null)
                    throw new InvalidDataException("Invalid terminal write failure record.");
                PromoteFailure(record, path, recovery);
                return record;
            }
            if (record.Status is JobStatus.Accepted or JobStatus.Running)
            {
                // Exclusive workspace ownership means an orphan has no surviving host to publish it.
                record = record with
                {
                    Status = JobStatus.Failed,
                    FinishedUtc = DateTimeOffset.UtcNow,
                    Outputs = [],
                    Progress = new("interrupted", "The previous host stopped."),
                    Error = new("interrupted", "Execution was interrupted. Check the source and retry with a new job ID.", true)
                };
                StudioJson.Save(path, record);
            }
            return record;
        }
    }

    internal static void Validate(JobRecord record, Guid projectId, Guid jobId)
    {
        if (record.Schema != 1 || record.Id != jobId || record.ProjectId != projectId ||
            record.Parameters.ValueKind != JsonValueKind.Object || string.IsNullOrWhiteSpace(record.Process) ||
            record.Outputs.Any(item => item is null || item.Bytes < 0 || string.IsNullOrWhiteSpace(item.Name) ||
                item.Sha256.Length != 64 || !item.Sha256.All(Uri.IsHexDigit)) ||
            record.Outputs.Select(item => item.Name).Distinct(StringComparer.OrdinalIgnoreCase).Count() != record.Outputs.Length ||
            (record.Status == JobStatus.Successful) != (record.Outputs.Length > 0) ||
            (record.Status == JobStatus.Successful && (record.CancellationRequested || record.Error != null)) ||
            (record.Status is JobStatus.Failed or JobStatus.Dismissed && record.Error == null))
            throw new InvalidDataException("Inconsistent job identity, status or output manifest.");
    }

    public JobIndex List(Guid projectId)
    {
        _workspace.Open(projectId);
        string root = _workspace.JobsDirectory(projectId);
        if (!Directory.Exists(root)) return new([], []);
        List<JobRecord> result = [];
        List<UnreadableJob> unreadable = [];
        foreach (string folder in Directory.EnumerateDirectories(root))
        {
            if (!Guid.TryParseExact(Path.GetFileName(folder), "N", out var id) || id == Guid.Empty) continue;
            try { result.Add(Get(projectId, id)); }
            catch (Exception ex) when (ex is IOException or InvalidDataException or UnauthorizedAccessException)
            {
                unreadable.Add(new(id, Failure.From(ex)));
            }
        }
        return new(result.OrderByDescending(r => r.CreatedUtc).ToArray(), unreadable.ToArray());
    }

    public JobRecord Dismiss(Guid projectId, Guid jobId)
    {
        lock (_gate)
        {
            if (!_active.TryGetValue((projectId, jobId), out var entry)) return Get(projectId, jobId);
            if (!entry.Record.CancellationRequested)
            {
                RequestStop(entry);
                // Request the stop even if the journal cannot be written. A
                // subsequent process must see the accepted cancellation too.
                StudioJson.Save(RecordPath(projectId, jobId), entry.Record);
            }
            return entry.Record;
        }
    }

    public void CancelAll()
    {
        lock (_gate)
        {
            _closing = true;
            // Ctrl+C must signal every worker even if the disk becomes unavailable.
            // The running jobs each write a final record when they unwind.
            foreach (var entry in _active.Values)
                if (!entry.Record.CancellationRequested) RequestStop(entry);
        }
    }

    private static void RequestStop(Active entry)
    {
        entry.Record = entry.Record with { CancellationRequested = true, Progress = new("cancelling", "Stopping the job.") };
        _ = entry.Cancel.CancelAsync();
    }

    public async Task<JobRecord> WaitAsync(Guid projectId, Guid jobId, CancellationToken token = default)
    {
        Task? task;
        lock (_gate) task = _active.GetValueOrDefault((projectId, jobId))?.Completion;
        if (task is not null) await task.WaitAsync(token).ConfigureAwait(false);
        return Get(projectId, jobId);
    }

    public async Task<JobRecord> ResultsAsync(Guid projectId, Guid jobId, CancellationToken token = default)
    {
        var record = Get(projectId, jobId);
        if (record.Status != JobStatus.Successful)
            throw new DomainException("result_unavailable", $"Job is {record.Status}.",
                record.Status is JobStatus.Accepted or JobStatus.Running);
        await VerifyFilesAsync(record, token).ConfigureAwait(false);
        return record;
    }

    internal async Task VerifyFilesAsync(JobRecord record, CancellationToken token)
    {
        if (record.Outputs.Length == 0) throw new InvalidDataException("The job has no output manifest.");
        foreach (var output in record.Outputs)
        {
            await using var file = await OpenCheckedAsync(record, output, token).ConfigureAwait(false);
        }
    }

    public string OutputPath(JobRecord record, string name)
    {
        if (record.Status != JobStatus.Successful || !record.Outputs.Any(o => o.Name == name))
            throw new DomainException("not_found", "No such published result.");
        var root = Path.GetDirectoryName(RecordPath(record.ProjectId, record.Id))!;
        if (IsJournal(name) ||
            Path.IsPathRooted(name) || name.Contains(':') || name.Contains('\\') ||
            name.Split('/').Any(s => s is "" or ".." or "."))
            throw new InvalidDataException("Invalid result location.");
        string path = root;
        foreach (var segment in name.Split('/'))
        {
            path = Path.Combine(path, segment);
            Workspace.CheckRedirect(path);
        }
        Workspace.RequireRegularFile(path);
        return path;
    }

    private string RecordPath(Guid projectId, Guid id)
    {
        Workspace.RequireId(id);
        string root = Path.Combine(_workspace.JobsDirectory(projectId), id.ToString("N"));
        Workspace.CheckRedirect(root);
        return Path.Combine(root, "job.json");
    }

    private static async Task<Artifact> DescribeAsync(string folder, string path, CancellationToken token)
    {
        string name = Path.GetRelativePath(folder, path).Replace('\\', '/');
        if (name is "." or ".." || IsJournal(name) ||
            Path.IsPathRooted(name) || name.StartsWith("../", StringComparison.Ordinal))
            throw new InvalidDataException("Results must be new files inside the job directory.");
        Workspace.RequireRegularFile(path);
        await using var file = OpenForVerification(path);
        return await DescribeAsync(name, file, token).ConfigureAwait(false);
    }

    private static FileStream OpenForVerification(string path) =>
        new(path, FileMode.Open, FileAccess.Read, FileShare.Read, 1,
            FileOptions.Asynchronous | FileOptions.SequentialScan);

    private static async Task<Artifact> DescribeAsync(string name, FileStream file, CancellationToken token)
    {
        using var hash = IncrementalHash.CreateHash(HashAlgorithmName.SHA256);
        var buffer = ArrayPool<byte>.Shared.Rent((int)Math.Clamp(file.Length, 1, 256 * 1024));
        try
        {
            int count;
            while ((count = await file.ReadAsync(buffer, token).ConfigureAwait(false)) != 0)
                hash.AppendData(buffer, 0, count);
            token.ThrowIfCancellationRequested();
            if (file.Position != file.Length) throw new DomainException("output_changed", $"Output changed: {name}.");
            return new(name, file.Length, Convert.ToHexStringLower(hash.GetHashAndReset()));
        }
        finally { ArrayPool<byte>.Shared.Return(buffer, clearArray: true); }
    }

    private async Task Run(Active entry, Func<JobContext, Task<IReadOnlyList<string>>> work)
    {
        var initial = entry.Record;
        var token = entry.Cancel.Token;
        bool acquired = false;
        Failure? failure = null;
        JobContext? context = null;
        List<Artifact> outputs = [];
        void Report(ProgressInfo info)
        {
            lock (_gate)
            {
                if (!entry.Record.CancellationRequested && entry.Record.Status == JobStatus.Running)
                    entry.Record = entry.Record with { Progress = info };
            }
        }

        try
        {
            string path = RecordPath(initial.ProjectId, initial.Id);
            await _slot.WaitAsync(token).ConfigureAwait(false);
            acquired = true;
            lock (_gate)
            {
                token.ThrowIfCancellationRequested();
                entry.Record = entry.Record with
                {
                    Status = JobStatus.Running,
                    StartedUtc = DateTimeOffset.UtcNow,
                    Progress = new("running", "The job is running.")
                };
                StudioJson.Save(path, entry.Record);
            }
            string folder = Path.GetDirectoryName(path)!;
            context = new(folder, token, Report);
            var files = await work(context).ConfigureAwait(false);
            if (files.Count == 0) throw new InvalidDataException("The job produced no files.");
            Report(new("verifying", "Checking output files."));
            foreach (string file in files.Distinct(StringComparer.OrdinalIgnoreCase))
                outputs.Add(await DescribeAsync(context.Map?.Stage ?? folder, file, token).ConfigureAwait(false));
        }
        catch (Exception ex)
        {
            failure = Failure.From(ex);
        }
        finally
        {
            if (acquired) _slot.Release();
            lock (_gate)
            {
                try
                {
                    var status = Completion.Decide(entry.Record.CancellationRequested, failure, outputs.Count > 0);
                    if (context?.Map is { } map)
                    {
                        if (status == JobStatus.Successful)
                        {
                            try { map.Publish(token); }
                            catch (Exception ex)
                            {
                                failure = Failure.From(ex);
                                status = JobStatus.Failed;
                            }
                        }
                        if (status != JobStatus.Successful && !map.Discard())
                        {
                            status = JobStatus.Failed;
                            failure = new("map_cleanup_failed", "The unpublished map could not be removed. Check file access.", true);
                        }
                    }
                    var done = entry.Record with
                    {
                        Status = status,
                        FinishedUtc = DateTimeOffset.UtcNow,
                        Progress = new("finished", status.ToString(), status == JobStatus.Successful ? 100 : null),
                        Outputs = status == JobStatus.Successful ? outputs.ToArray() : [],
                        Error = status == JobStatus.Dismissed ? new("cancelled", "Cancelled before publication.", false) : failure
                    };
                    entry.Record = CommitTerminal(done);
                    if (status == JobStatus.Successful && entry.Record.Status == JobStatus.Failed &&
                        context?.Map is { } unpublished && !unpublished.Discard())
                        Console.Error.WriteLine("map_cleanup_failed");
                }
                finally
                {
                    _active.Remove((initial.ProjectId, initial.Id));
                    entry.Cancel.Dispose();
                }
            }
        }
    }

    public async ValueTask DisposeAsync()
    {
        Task[] tasks;
        lock (_gate)
        {
            _closing = true;
            tasks = _active.Values.Select(a => a.Completion).ToArray();
        }
        await Task.WhenAll(tasks).ConfigureAwait(false);
        _slot.Dispose();
        lock (_gate)
        {
            foreach (var record in _unwritten.Values.ToArray()) RetryFailure(record);
            if (_unwritten.Count != 0)
                throw new DomainException(WriteFailure, "A job failure could not be saved. Check workspace access and available space.", true);
        }
    }
}
