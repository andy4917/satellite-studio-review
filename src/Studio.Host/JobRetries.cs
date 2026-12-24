using System.Text.Json;
using System.Text.Json.Nodes;
using Studio.Backend;

namespace Studio.Host;

internal sealed record RetryJob(Guid ProjectId, Guid SourceJobId, Guid JobId, bool AllowEngineExecution = false);

internal static class JobRetries
{
    public static async Task<JobRecord> StartAsync(Session session, RetryJob request, CancellationToken token)
    {
        if (request.JobId == Guid.Empty || request.JobId == request.SourceJobId)
            throw new ArgumentException("Choose a new job identifier.");
        session.Workspace.Open(request.ProjectId);
        var original = session.Jobs.Get(request.ProjectId, request.SourceJobId);
        bool allowed = original.Process switch
        {
            "study.run" or "study.export" or "study.compare" or "survey.template" or "survey.save" or "survey.compare"
                or "analysis.map" or "analysis.compare" or "analysis.slope" or "slope.export" or "analysis.decompose"
                or "analysis.decomposeAligned" or "analysis.boundaries" or "analysis.regions" or "analysis.ranks"
                or "analysis.plates" or "analysis.moran" or "analysis.terrain" or "catalog.areaExport"
                or "engine.sme2.export" => true,
            "engine.hyp3.run" or "engine.sme2.run" or "engine.gunw.run" or "engine.hyp3.validate"
                or "engine.gunw.validate" => request.AllowEngineExecution,
            _ => false
        };
        if (!allowed || !Operations.Methods.TryGetValue(original.Process, out var operation)
            || operation.ReadsRaster || operation.Output != typeof(JobRecord))
            throw new DomainException("retry_unavailable", "Review the original action and run it explicitly.");
        var args = original.Parameters;
        var parent = original.Process == "study.run" && args.TryGetProperty("draft", out var draft) ? draft : args;
        if (parent.ValueKind != JsonValueKind.Object || !parent.TryGetProperty("projectId", out var project) ||
            project.ValueKind != JsonValueKind.String || !project.TryGetGuid(out var projectId) || projectId != request.ProjectId ||
            !args.TryGetProperty("jobId", out var job) || job.ValueKind != JsonValueKind.String ||
            !job.TryGetGuid(out var jobId) || jobId != request.SourceJobId)
            throw new DomainException("job_mismatch", "The previous parameters do not belong to this job.");
        await session.Jobs.RequireRetryAsync(original, token).ConfigureAwait(false);
        var payload = JsonObject.Create(args)!;
        payload["jobId"] = request.JobId;
        var parameters = JsonSerializer.SerializeToElement(payload, StudioJson.Options);
        token.ThrowIfCancellationRequested();
        return (JobRecord)await operation.Handle(session, parameters, token).ConfigureAwait(false);
    }
}
