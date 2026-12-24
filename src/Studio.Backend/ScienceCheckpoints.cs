using System.Text.Json;
using System.Text.Json.Nodes;
using Studio.MintPy;

namespace Studio.Backend;

public enum CheckpointDecision { Unavailable, Mismatch, Ready }

public sealed partial class EngineRuns
{
    public static CheckpointDecision Checkpoint(JobStatus status, bool sameProcessor, bool loadOnly, bool sameInputs) =>
        status != JobStatus.Successful || !sameProcessor || !loadOnly ? CheckpointDecision.Unavailable :
        sameInputs ? CheckpointDecision.Ready : CheckpointDecision.Mismatch;

    private async Task<AuxiliaryFile[]> CheckpointAsync<T>(Guid projectId, Guid sourceId,
        string processing, T request, CancellationToken token)
    {
        var source = jobs.Get(projectId, sourceId);
        bool validation = source.Process == processing + ".validate";
        bool sameProcessor = validation || source.Process == processing + ".run";
        var expected = JsonSerializer.SerializeToNode(request, StudioJson.Options)!.AsObject();
        var original = JsonNode.Parse(source.Parameters.GetRawText())!.AsObject();
        bool loadOnly = original["lastStep"]?.ToString() == "loadData";
        if (validation || loadOnly) expected["lastStep"] = original["lastStep"]?.DeepClone();
        var decision = Checkpoint(source.Status, sameProcessor, validation || loadOnly, JsonNode.DeepEquals(original, expected));
        if (decision == CheckpointDecision.Unavailable)
            throw new DomainException("checkpoint_unavailable", "Select a completed matching validation job.");
        if (decision == CheckpointDecision.Mismatch)
            throw new DomainException("checkpoint_mismatch", "The input selection or processing conditions have changed.");
        var report = await jobs.ReadReportAsync<EngineReport>(projectId, sourceId, "engine.json", token);
        if (report.CompletedStep != ProcessingStep.LoadData || report.Displacement is not null)
            throw new DomainException("checkpoint_unavailable", "Only an unmodified loader checkpoint can be resumed.");
        return source.Outputs.Where(output =>
            Path.GetFileName(output.Name) is "validation.json" or "waterMask.h5" || output.Name.Contains("/inputs/", StringComparison.Ordinal))
            .Select(output => new AuxiliaryFile(jobs.OutputPath(source, output.Name), output.Sha256)).ToArray();
    }
}
