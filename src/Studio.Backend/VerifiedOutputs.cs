namespace Studio.Backend;

public sealed partial class Jobs
{
    /// <summary>
    /// Verify the whole result, then verify the report on the same read-only handle used
    /// for parsing. Another artifact can take minutes to hash after the first check.
    /// </summary>
    public async Task<T> ReadReportAsync<T>(Guid projectId, Guid jobId, string name,
        CancellationToken token = default) where T : class
    {
        var verified = await ResultsAsync(projectId, jobId, token).ConfigureAwait(false);
        await using var file = await OpenVerifiedOutputAsync(verified, name, token).ConfigureAwait(false);
        var report = StudioJson.Read<T>(file);
        token.ThrowIfCancellationRequested();
        return report;
    }

    /// <summary>
    /// Open one artifact against a previously returned manifest and the current job.
    /// The caller owns the stream, positioned at byte zero. Keep it open while consuming
    /// the content. On Windows FileShare.Read prevents replacement or writes during use.
    /// </summary>
    public async Task<FileStream> OpenVerifiedOutputAsync(JobRecord record, string name,
        CancellationToken token = default)
    {
        token.ThrowIfCancellationRequested();
        var current = Get(record.ProjectId, record.Id);
        if (record.Status != JobStatus.Successful || current.Status != JobStatus.Successful)
            throw new DomainException("result_unavailable", "Only completed results can be opened.");
        if (!record.Outputs.SequenceEqual(current.Outputs))
            throw new DomainException("output_changed", "The result manifest has changed.");
        var output = current.Outputs.SingleOrDefault(item => item.Name == name)
            ?? throw new DomainException("not_found", "No such published result.");
        return await OpenCheckedAsync(current, output, token).ConfigureAwait(false);
    }

    private async Task<FileStream> OpenCheckedAsync(JobRecord record, Artifact output, CancellationToken token)
    {
        token.ThrowIfCancellationRequested();
        var path = OutputPath(record, output.Name);
        var file = OpenForVerification(path);
        try
        {
            if (file.Length != output.Bytes ||
                await DescribeAsync(output.Name, file, token).ConfigureAwait(false) != output)
                throw new DomainException("output_changed", $"Output changed: {output.Name}.");
            file.Position = 0;
            return file;
        }
        catch
        {
            await file.DisposeAsync().ConfigureAwait(false);
            throw;
        }
    }
}
