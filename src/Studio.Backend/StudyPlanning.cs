using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using Studio.Raster;
using Studio.Science;

namespace Studio.Backend;

public sealed partial class Studies
{
    /// <summary>Read-only. Evaluate actual samples and return the exact settings to review.
    /// No job, output folder or project revision is created by planning.</summary>
    public StudyPlan Plan(StudyDraft draft, CancellationToken token = default)
    {
        return Plan(draft, store.Find(draft.ProjectId, draft.DatasetId), token);
    }

    internal static StudyPlan Plan(StudyDraft draft, Dataset input, CancellationToken token,
        MintPyReader.ReadBlocks? prepared = null)
    {
        var observed = ObserveMap(input, draft.Period, draft.RelativeTo, draft.Focus, token, prepared: prepared);
        return Describe(draft, input, observed, token);
    }

    public Task<JobRecord> StartAsync(StudyRun request)
    {
        RequirePlanId(request.PlanId);
        if (request.Draft.Period.Exclude is { } exclusions)
            request = request with { Draft = request.Draft with { Period = request.Draft.Period with { Exclude = [.. exclusions] } } };
        var draft = request.Draft;
        var input = store.Find(draft.ProjectId, draft.DatasetId);
        return jobs.SubmitAsync(draft.ProjectId, request.JobId, "study.run", request,
            context => StreamMap(context, input, draft.Period, request));
    }

    private static StudyPlan Describe(StudyDraft draft, Dataset input, Observation observed, CancellationToken token)
    {
        token.ThrowIfCancellationRequested();
        var summary = observed.Summary;
        int valid = summary?.Valid ?? 0;
        int invalid = checked(input.Grid.Height * input.Grid.Width) - valid;
        var coverage = observed.Coverage;
        var notes = new List<StudyNote>();
        if (input.Component == "los") notes.Add(StudyNote.LineOfSight);
        if ((input.Reference?.Row is null && draft.RelativeTo?.Point is null) ||
            (input.Reference?.Date is null && draft.RelativeTo?.Date is null))
            notes.Add(StudyNote.ReferenceUndeclared);
        if (draft.RelativeTo?.Point is not null) notes.Add(StudyNote.RelativeToPoint);
        if (observed.Gaps.Length != 0) notes.Add(StudyNote.ReferenceGaps);
        if (input.Input is { MaskPath: null, CoherencePath: null }) notes.Add(StudyNote.NoExtraFilter);
        if (coverage.Unknown > 0) notes.Add(StudyNote.NetworkUnknown);
        if (valid == 0) notes.Add(StudyNote.NoObservations);
        else if (invalid > 0) notes.Add(StudyNote.PartialCoverage);
        if (observed.Focus is { Value: null }) notes.Add(StudyNote.FocusUnavailable);
        bool rate = draft.Period.Measure == Measure.Velocity;
        if (rate)
        {
            notes.Add(StudyNote.FitResidual);
            if (draft.Period.MinimumSamples == 2 && observed.HasTwoSamples)
                notes.Add(StudyNote.TwoSampleFit);
        }

        var origin = new StudyOrigin(input.Reference?.Date,
            input.Reference is { Row: int row, Column: int col } ? new(row, col) : null,
            ParseOrbit(input.Reference?.OrbitDirection));
        var period = draft.Period with { Exclude = draft.Period.Exclude?.Order().ToArray() };
        var status = StudyPolicy.Decide(valid > 0, notes.Count > 0, SourceState.Current, true);
        var plan = new StudyPlan(1, "", status, period, observed.Dates, input.Grid, SourceWindow(input),
            input.Component, input.PositiveDirection, rate ? "mm/year" : "mm", origin, draft.RelativeTo,
            observed.Gaps, Evidence(input), valid, invalid, coverage, summary, observed.Focus, notes.ToArray());
        return plan with { PlanId = Identity(draft, plan) };
    }

    internal static StudyEvidence Evidence(Dataset dataset)
    {
        var input = dataset.Input;
        var folder = Path.GetDirectoryName(input.Path)!;
        string? Digest(string? path) => path is null ? null :
            dataset.Sources.SingleOrDefault(f => f.Path.Equals(path, StringComparison.OrdinalIgnoreCase))?.Sha256;
        bool network = input.ReadNetwork && dataset.Component == "los";
        return new(SourceDigest(dataset), Hash(Encoding.UTF8.GetBytes(input.Dataset.TrimStart('/'))),
            Digest(input.MaskPath), Digest(input.CoherencePath), input.CoherenceThreshold,
            network ? Digest(Path.Combine(folder, "numInvIfgram.h5")) : null,
            network ? Digest(Path.Combine(folder, "inputs", "ifgramStack.h5")) : null);
    }

    private static void RequirePlanId(string id)
    {
        if (id.Length != 64 || !id.All(char.IsAsciiHexDigitLower))
            throw new ArgumentException("Use the complete planId from study.plan.");
    }

    private static string Identity(StudyDraft draft, StudyPlan plan) =>
        Hash(JsonSerializer.SerializeToUtf8Bytes(new { draft.ProjectId, draft.DatasetId, plan = plan with { PlanId = "" } },
            StudioJson.Options));

    private static string Hash(byte[] bytes) => Convert.ToHexStringLower(SHA256.HashData(bytes));
}
