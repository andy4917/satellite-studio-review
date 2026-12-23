using System.Text.Json;

namespace Studio.Backend;

public sealed partial class Jobs
{
    private const string WriteFailure = "journal_write_failed";
    private const string FailureFile = "job.failure.json";

    // Only needed if neither the primary journal nor an independent failure record
    // can be written. Never mistake such a job for an orphan in this host.
    private readonly Dictionary<(Guid, Guid), JobRecord> _unwritten = [];

    private static string FailurePath(string path) => Path.Combine(Path.GetDirectoryName(path)!, FailureFile);
    private static bool IsJournal(string name) =>
        name.Equals("job.json", StringComparison.OrdinalIgnoreCase) ||
        name.Equals(FailureFile, StringComparison.OrdinalIgnoreCase);
    private static bool SaveFailed(Exception ex) =>
        ex is IOException or UnauthorizedAccessException or InvalidDataException;

    // All calls are under _gate. The worker never publishes success from memory.
    private JobRecord CommitTerminal(JobRecord proposed)
    {
        try
        {
            StudioJson.Save(RecordPath(proposed.ProjectId, proposed.Id), proposed);
            return proposed;
        }
        catch (Exception ex) when (SaveFailed(ex))
        {
            var failure = proposed with
            {
                Status = JobStatus.Failed,
                Outputs = [],
                Progress = new("finished", "Failed"),
                Error = new(WriteFailure,
                    "The final job record could not be saved. No results were published. Check the workspace and retry with a new job ID.", true)
            };
            try
            {
                // A reader may be holding job.json without FILE_SHARE_DELETE.
                // Preserve the actual failure across restarts without replacing that file.
                var path = FailurePath(RecordPath(proposed.ProjectId, proposed.Id));
                StudioJson.Save(path, failure, replace: false);
            }
            catch (Exception fallback) when (SaveFailed(fallback))
            {
                _unwritten.Add((proposed.ProjectId, proposed.Id), failure);
            }
            return failure;
        }
    }

    private void RetryFailure(JobRecord failure)
    {
        try
        {
            var path = RecordPath(failure.ProjectId, failure.Id);
            CheckPrevious(failure, path);
            StudioJson.Save(path, failure);
            _unwritten.Remove((failure.ProjectId, failure.Id));
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
        {
            // Keep the original terminal outcome and timestamp. Disposal must
            // report any failure that is still impossible to persist.
        }
    }

    private static void PromoteFailure(JobRecord failure, string path, string recovery)
    {
        try
        {
            CheckPrevious(failure, path);
            File.Move(recovery, path, overwrite: true);
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
        {
            // The lock still exists. The durable side record remains authoritative.
        }
    }

    private static void CheckPrevious(JobRecord failure, string path)
    {
        if (!File.Exists(path)) return;
        var previous = StudioJson.Read<JobRecord>(path);
        if (previous.Schema != failure.Schema || previous.Id != failure.Id ||
            previous.ProjectId != failure.ProjectId || previous.Process != failure.Process ||
            previous.CreatedUtc != failure.CreatedUtc || !JsonElement.DeepEquals(previous.Parameters, failure.Parameters) ||
            previous.Status is not (JobStatus.Accepted or JobStatus.Running))
            throw new InvalidDataException("The recovery record does not match the unfinished job.");
    }
}
