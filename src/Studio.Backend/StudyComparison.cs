using System.Text.Json;
using System.Text.Json.Serialization;
using Studio.Science;

namespace Studio.Backend;

public sealed record StudyComparison(
    Guid ProjectId, Guid JobId, Guid SourceJobId, string PlanId, SurveyFile Survey, string SourceSha256,
    SurveyPositive SurveyPositive, string? CoordinatesSha256 = null, double? IncidenceDegrees = null,
    bool AssumeZeroHorizontal = false, bool SameSpatialReference = false, int MinimumPairs = 3,
    [property: JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingDefault)] DateAlignment Alignment = DateAlignment.Observed,
    [property: JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)] int? MaximumGapDays = null,
    [property: JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)] string[]? Stations = null,
    [property: JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingDefault)] bool DetailedCsv = false,
    [property: JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingDefault)] bool TreatUnlabelledAsObserved = false);

/// <summary>A field comparison is always relative to each gauge's first matched observation.
/// A period change can use intermediate field dates. A velocity exclusion stays excluded.</summary>
public sealed record ComparisonBasis(int Schema, Guid SourceJobId, string PlanId, StudyReference? RelativeTo,
    bool SameSpatialReference, DateOnly[] ExcludedDates, DateOnly Start, DateOnly End, string CommonOrigin);

public sealed partial class Studies
{
    public Task<JobRecord> StartAsync(StudyComparison command)
    {
        RequirePlanId(command.PlanId);
        Workspace.RequireId(command.SourceJobId);
        if (command.JobId == command.SourceJobId)
            throw new ArgumentException("A comparison needs a different job ID.");
        return jobs.SubmitAsync(command.ProjectId, command.JobId, "study.compare", command, async context =>
        {
            var token = context.Token;
            var job = await jobs.ResultsAsync(command.ProjectId, command.SourceJobId, token);
            var review = await ReviewAsync(job, command.PlanId, token);
            review.RequireCurrent();
            var plan = review.Plan;
            if (plan.Period.Measure == Measure.Epoch)
                throw new DomainException("single_epoch", "기간 변위나 연간 속도를 선택한 뒤 현장 계측과 대조하세요.");
            if (plan.RelativeTo?.Point != null && !command.SameSpatialReference)
                throw new DomainException("reference_unconfirmed",
                    "변경한 기준점과 같은 기준으로 정리한 계측값인지 확인하세요.");
            var request = job.Parameters.Deserialize<StudyRun>(StudioJson.ReadOptions)!;
            var dataset = store.Find(command.ProjectId, request.Draft.DatasetId);
            var options = new ComparisonOptions(command.SurveyPositive, command.IncidenceDegrees,
                command.AssumeZeroHorizontal, plan.IncludedDates[0], plan.IncludedDates[^1], command.MinimumPairs,
                command.Alignment, command.MaximumGapDays, plan.Period.Exclude, command.Stations, command.DetailedCsv);
            var comparison = new SurveyComparison(command.ProjectId, command.JobId, dataset.Id, command.Survey,
                command.SourceSha256, options, command.CoordinatesSha256, command.TreatUnlabelledAsObserved);
            var files = await CompareSurvey(context, comparison, dataset, plan);
            var basis = new ComparisonBasis(1, command.SourceJobId, plan.PlanId, plan.RelativeTo,
                command.SameSpatialReference, plan.Period.Exclude ?? [], plan.IncludedDates[0],
                plan.IncludedDates[^1], command.Alignment == DateAlignment.Observed ?
                    "first-common-observed-date-per-station" : "first-aligned-date-per-station");
            var metadata = Path.Combine(context.Directory, "basis.json");
            StudioJson.Save(metadata, basis, replace: false);
            return [metadata, .. files];
        });
    }
}
