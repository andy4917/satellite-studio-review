using Studio.Raster;
using Studio.Science;

namespace Studio.Backend;

/// <summary>All user selections are zero-based within the attached window.</summary>
public sealed record StudyPoint(int Row, int Column);
public sealed record StudyReference(StudyPoint? Point = null, DateOnly? Date = null);
public sealed record StudyDraft(Guid ProjectId, Guid DatasetId, Period Period,
    StudyReference? RelativeTo = null, StudyPoint? Focus = null);
public sealed record StudyRun(Guid JobId, StudyDraft Draft, string PlanId);
public sealed record StudyLookup(Guid ProjectId, Guid JobId, string? SelectedPlanId = null);
public sealed record StudyExport(Guid ProjectId, Guid JobId, Guid SourceJobId, string PlanId);

public enum StudyStatus { Ready, NeedsReview, NoObservations, EarlierSettings, SourceChanged, SourceUnavailable }
public enum SourceState { Current, Changed, Unavailable }
public enum Orbit { Ascending, Descending, Unknown }
public enum StudyNote
{
    LineOfSight, ReferenceUndeclared, RelativeToPoint, ReferenceGaps, NoExtraFilter,
    NetworkUnknown, PartialCoverage, NoObservations, FocusUnavailable, FitResidual, TwoSampleFit
}

public sealed record StudyOrigin(DateOnly? Date, StudyPoint? SourcePoint, Orbit Orbit);
public sealed record StudyEvidence(string SourceSha256, string DatasetNameSha256, string? MaskSha256,
    string? CoherenceSha256, double? CoherenceThreshold, string? ObservationCountsSha256, string? StackSha256);
public sealed record PointReading(PixelSeries Series, double? Value, int Samples, double? FitRmseMm);

/// <summary>Safe for local export. No project names, free-form tags, file paths or job logs.
/// Coordinates and the observed values are intentionally part of a map package.</summary>
public sealed record StudyPlan(int Schema, string PlanId, StudyStatus Status, Period Period,
    DateOnly[] IncludedDates, RasterGrid Grid, RasterWindow Window, string Component, string PositiveDirection,
    string Unit, StudyOrigin Origin, StudyReference? RelativeTo, DateOnly[] MissingReferenceDates,
    StudyEvidence Evidence, int Valid, int Invalid, Coverage Network, MapSummary? Summary,
    PointReading? Focus, StudyNote[] Notes)
{
    public bool CanRun => StudyPolicy.Usable(Status);
}

public sealed record StudyReview(StudyPlan Plan, SourceState Source, bool SameSettings, StudyStatus Status)
{
    public bool CanExport => StudyPolicy.Usable(Status);

    public void RequireCurrent()
    {
        if (CanExport) return;
        var (code, message) = Status switch
        {
            StudyStatus.SourceChanged => ("source_changed", "이전 결과입니다. 원본이 변경되어 새로 검토해야 합니다."),
            StudyStatus.SourceUnavailable => ("source_unavailable", "이전 결과입니다. 원본이 있던 위치와 읽기 권한을 확인하세요."),
            _ => ("plan_changed", "이전 분석 조건의 결과입니다. 현재 조건으로 다시 검토하세요.")
        };
        throw new DomainException(code, message);
    }
}

public static class StudyPolicy
{
    public static StudyStatus Decide(bool observed, bool caution, SourceState source, bool sameSettings) =>
        source switch
        {
            SourceState.Changed => StudyStatus.SourceChanged,
            SourceState.Unavailable => StudyStatus.SourceUnavailable,
            SourceState.Current when !sameSettings => StudyStatus.EarlierSettings,
            SourceState.Current when !observed => StudyStatus.NoObservations,
            SourceState.Current when caution => StudyStatus.NeedsReview,
            SourceState.Current => StudyStatus.Ready,
            _ => throw new ArgumentOutOfRangeException(nameof(source))
        };

    public static bool Usable(StudyStatus status) => status is StudyStatus.Ready or StudyStatus.NeedsReview;
}
