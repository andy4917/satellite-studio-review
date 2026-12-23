using System.Text.Json;
using Studio.Raster;

namespace Studio.Backend;

public sealed partial class Studies
{
    public async Task<StudyReview> ReviewAsync(StudyLookup lookup, CancellationToken token = default)
    {
        if (lookup.SelectedPlanId is { } id) RequirePlanId(id);
        var completed = await jobs.ResultsAsync(lookup.ProjectId, lookup.JobId, token).ConfigureAwait(false);
        return await ReviewAsync(completed, lookup.SelectedPlanId, token).ConfigureAwait(false);
    }

    private async Task<StudyReview> ReviewAsync(JobRecord completed, string? selected, CancellationToken token)
    {
        if (completed.Process != "study.run")
            throw new DomainException("wrong_result", "분석 조건을 확인한 뒤 실행한 지도 작업을 선택하세요.");
        var request = completed.Parameters.Deserialize<StudyRun>(StudioJson.ReadOptions)
            ?? throw new InvalidDataException("Missing study parameters.");
        await using var file = await jobs.OpenVerifiedOutputAsync(completed, "study.json", token);
        var plan = StudioJson.Read<StudyPlan>(file);
        if (plan.Schema != 1 || !plan.CanRun || plan.Valid < 1 || plan.Summary is null ||
            completed.ProjectId != request.Draft.ProjectId || completed.Id != request.JobId ||
            plan.PlanId != request.PlanId || plan.PlanId != Identity(request.Draft, plan))
            throw new InvalidDataException("Stored study and reviewed plan do not match.");

        var dataset = store.Find(completed.ProjectId, request.Draft.DatasetId);
        var source = CurrentSource(dataset, plan, token);
        bool same = selected is null || plan.PlanId == selected;
        var status = StudyPolicy.Decide(plan.Valid > 0, plan.Notes.Length > 0, source, same);
        return new(plan, source, same, status);
    }

    private static SourceState CurrentSource(Dataset dataset, StudyPlan plan, CancellationToken token)
    {
        try
        {
            if (Evidence(dataset) != plan.Evidence || dataset.Grid != plan.Grid ||
                SourceWindow(dataset) != plan.Window || dataset.Component != plan.Component)
                return SourceState.Changed;
            MintPyReader.VerifySources(dataset.Sources, token);
            return SourceState.Current;
        }
        catch (SourceChangedException e)
        {
            return File.Exists(e.Path) ? SourceState.Changed : SourceState.Unavailable;
        }
        catch (Exception error) when (error is UnauthorizedAccessException or IOException)
        {
            return SourceState.Unavailable;
        }
    }
}
