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

    internal static StudyPlan Plan(StudyDraft draft, Dataset input, CancellationToken token)
    {
        var observed = ObserveMap(input, draft.Period, draft.RelativeTo, draft.Focus, token);
        return Describe(draft, input, observed, token);
    }

    public Task<JobRecord> StartAsync(StudyRun request)
    {
        RequirePlanId(request.PlanId);
        if (request.Draft.Period.Exclude is { } exclusions)
            request = request with { Draft = request.Draft with { Period = request.Draft.Period with { Exclude = [.. exclusions] } } };
        var draft = request.Draft;
        var input = store.Find(draft.ProjectId, draft.DatasetId);
        return jobs.SubmitAsync(draft.ProjectId, request.JobId, "study.run", request, async context =>
        {
            // Recompute on the current, fingerprinted sources. Never accept a client result as evidence.
            var observed = ObserveMap(input, draft.Period, draft.RelativeTo, draft.Focus, context.Token, context.Progress);
            var plan = Describe(draft, input, observed, context.Token);
            if (plan.PlanId != request.PlanId)
                throw new DomainException("plan_changed", "분석 조건이 바뀌었습니다. 사전 검토 결과를 다시 확인하세요.");
            if (!plan.CanRun)
                throw new DomainException("no_observations", "계산할 수 있는 관측이 없습니다. 기간과 기준, 품질 조건을 확인하세요.");
            var map = observed.RequireMap();
            var report = new AnalysisReport(1, "reviewed-map", [input], [map.Summary], null,
                ["Original grid. Actual elapsed days / 365.25 for annual rates.",
                    "See study.json for the input and selected references, dates and quality filters."],
                Warnings(input, map.Summary, null));
            var file = Path.Combine(context.Directory, "study.json");
            StudioJson.Save(file, plan, replace: false);
            var outputs = await Publish(context, report, [("map", map, observed.Network)]);
            return [file, .. outputs];
        });
    }

    private static StudyPlan Describe(StudyDraft draft, Dataset input, Observation observed, CancellationToken token)
    {
        token.ThrowIfCancellationRequested();
        var summary = observed.Summary;
        int valid = summary?.Valid ?? 0;
        int invalid = observed.Values.Length - valid;
        var coverage = summary?.Network ?? CountNetwork(observed.Network, token);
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
            if (draft.Period.MinimumSamples == 2 && Array.IndexOf(observed.Samples, 2) >= 0)
                notes.Add(StudyNote.TwoSampleFit);
        }

        var origin = new StudyOrigin(input.Reference?.Date,
            input.Reference is { Row: int row, Column: int col } ? new(row, col) : null,
            input.Reference?.OrbitDirection?.ToUpperInvariant() switch
            {
                "ASC" or "ASCENDING" => Orbit.Ascending,
                "DESC" or "DESCENDING" => Orbit.Descending,
                _ => Orbit.Unknown
            });
        var period = draft.Period with { Exclude = draft.Period.Exclude?.Order().ToArray() };
        var status = StudyPolicy.Decide(valid > 0, notes.Count > 0, SourceState.Current, true);
        var plan = new StudyPlan(1, "", status, period, observed.Dates, input.Grid, SourceWindow(input),
            input.Component, input.PositiveDirection, rate ? "mm/year" : "mm", origin, draft.RelativeTo,
            observed.Gaps, Evidence(input), valid, invalid, coverage, summary, observed.Focus, notes.ToArray());
        return plan with { PlanId = Identity(draft, plan) };
    }

    private static Coverage CountNetwork(NetworkStatus[] statuses, CancellationToken token)
    {
        Span<int> counts = stackalloc int[5];
        counts.Clear();
        for (int i = 0; i < statuses.Length; i++)
        {
            if ((i & 4095) == 0) token.ThrowIfCancellationRequested();
            counts[(int)statuses[i]]++;
        }
        return new(counts[(int)NetworkStatus.Connected], counts[(int)NetworkStatus.Unknown],
            counts[(int)NetworkStatus.Missing], counts[(int)NetworkStatus.Disconnected],
            counts[(int)NetworkStatus.NotApplicable]);
    }

    private static StudyEvidence Evidence(Dataset dataset)
    {
        var input = dataset.Input;
        var folder = Path.GetDirectoryName(input.Path)!;
        string? Digest(string? path) => path is null ? null :
            dataset.Sources.SingleOrDefault(f => f.Path.Equals(path, StringComparison.OrdinalIgnoreCase))?.Sha256;
        return new(SourceDigest(dataset), Hash(Encoding.UTF8.GetBytes(input.Dataset.TrimStart('/'))),
            Digest(input.MaskPath), Digest(input.CoherencePath), input.CoherenceThreshold,
            Digest(Path.Combine(folder, "numInvIfgram.h5")), Digest(Path.Combine(folder, "inputs", "ifgramStack.h5")));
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
