using System.Text.Json;
using System.Text.Json.Serialization;
using Studio.Raster;
using Studio.Slope;

namespace Studio.Backend;

/// <summary>Both indices are required and relative to the attached raster window.</summary>
public sealed record SlopeCell(int Row, int Column);

/// <summary>Supply either A and B or a half-open Bounds window and Direction.</summary>
public sealed record SlopeRequest(
    Guid ProjectId, Guid JobId, Guid DatasetId,
    SlopeCell? A = null, SlopeCell? B = null, RasterWindow? Bounds = null, SlopeDirection? Direction = null,
    SlopeOptions? Options = null, Guid? EastDatasetId = null,
    [property: JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)] SlopePeriod? Period = null,
    [property: JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)] ScalarBand? Incidence = null,
    [property: JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)] Guid? SourceJobId = null,
    [property: JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)] string? PlanId = null);

public sealed record SlopePeriod(DateOnly? Start = null, DateOnly? End = null, DateOnly[]? Exclude = null);

public sealed record SlopeReport(
    int Schema, Dataset[] Inputs, SlopeRequest Request, SlopeResult Result,
    string[] Assumptions, string[] Limitations);

public sealed partial class Studies
{
    public Task<JobRecord> StartAsync(SlopeRequest command)
    {
        ArgumentNullException.ThrowIfNull(command);
        if (command is not ({ A: not null, B: not null, Bounds: null, Direction: null } or
            { A: null, B: null, Bounds: not null, Direction: not null }))
            throw new ArgumentException("Choose either two endpoints or a window with a direction.", nameof(command));
        if (command.EastDatasetId == command.DatasetId)
            throw new ArgumentException("The east and up datasets must be distinct.", nameof(command));
        if (command.SourceJobId.HasValue != (command.PlanId is not null) ||
            command.SourceJobId.HasValue && command.Period is not null)
            throw new ArgumentException("Use either a saved map and plan ID or a local period.");
        var primary = store.Find(command.ProjectId, command.DatasetId);
        Dataset? east = command.EastDatasetId is Guid id ? store.Find(command.ProjectId, id) : null;
        if (east is not null && (east.Grid != primary.Grid || SourceWindow(east) != SourceWindow(primary) ||
            !east.Dates.SequenceEqual(primary.Dates) || east.Reference != primary.Reference))
            throw new ArgumentException("Paired east and up observations must have identical coordinates, references and dates.");
        Dataset[] inputs = east is null ? [primary] : [primary, east];
        RasterWindow[] areas = command.Bounds is { } region ? [region] :
            [new(command.A!.Row, command.A.Column, 1, 1), new(command.B!.Row, command.B.Column, 1, 1)];
        long cells = areas.Sum(w => (long)w.Height * w.Width);
        if (areas.Any(w => !w.Fits(primary.Grid.Height, primary.Grid.Width)) || cells > SlopeAnalysis.MaxSelectedCells)
            throw new ArgumentOutOfRangeException(nameof(command), "Select a smaller area inside the grid.");
        if (command.Incidence is not null &&
            (command.Options?.IncidenceGridDegrees is not null || command.Options?.IncidenceDegrees is not null))
            throw new ArgumentException("Choose only one source of incidence angles.");
        if (command.Options?.IncidenceGridDegrees is { } supplied)
        {
            if (supplied.Length > SlopeAnalysis.MaxSamples ||
                supplied.LongLength != (long)primary.Grid.Height * primary.Grid.Width || supplied.Any(a => !double.IsFinite(a)))
                throw new ArgumentException("Supply one finite incidence angle per cell or select an incidence raster.");
            command = command with { Options = command.Options with { IncidenceGridDegrees = [.. supplied] } };
        }

        return jobs.SubmitAsync(command.ProjectId, command.JobId, "analysis.slope", command, async context =>
        {
            var token = context.Token;
            context.Progress(new("read", "Checking profile locations and acquisition dates.", 10));
            var period = command.Period;
            StudyReference? basis = null;
            if (command.SourceJobId is Guid source)
            {
                var review = await ReviewAsync(new(command.ProjectId, source, command.PlanId), token);
                review.RequireCurrent();
                var saved = jobs.Get(command.ProjectId, source).Parameters.Deserialize<StudyRun>(StudioJson.ReadOptions)!;
                if (saved.Draft.DatasetId != command.DatasetId)
                    throw new DomainException("plan_changed", "The saved map belongs to another dataset.");
                var plan = review.Plan;
                period = new(plan.IncludedDates[0], plan.IncludedDates[^1], plan.Period.Exclude);
                basis = plan.RelativeTo;
            }
            var excluded = period?.Exclude?.ToHashSet() ?? [];
            if (period?.Start > period?.End || excluded.Count != (period?.Exclude?.Length ?? 0) ||
                excluded.Any(day => Array.BinarySearch(primary.Dates, day) < 0))
                throw new ArgumentException("Invalid profile period or exclusions.");
            var days = primary.Dates.Where(day => !(day < period?.Start || day > period?.End) &&
                !excluded.Contains(day)).ToArray();
            if (days.Length == 0) throw new DomainException("no_observations", "No acquisition is selected.");
            var settings = command.Options ?? new();
            var reference = settings.ReferenceDate ?? days[0];
            if (Array.BinarySearch(primary.Dates, reference) < 0 || excluded.Contains(reference))
                throw new ArgumentException("The reference date must be an available, non-excluded acquisition.");
            var selected = days.Append(reference).Distinct().Order().ToArray();
            if (selected.Length > SlopeAnalysis.MaxDates || cells * selected.Length > SlopeAnalysis.MaxSamples)
                throw new ArgumentOutOfRangeException(nameof(command), "Reduce the number of selected cells or dates.");
            if (command.Incidence is { } band)
                settings = settings with { IncidenceGridDegrees = ScalarBands.Angles(band, primary, areas, token) };
            else if (settings.IncidenceGridDegrees is { } values)
            {
                var compact = new List<double>((int)cells);
                foreach (var w in areas)
                    for (int i = 0; i < w.Height; i++)
                        compact.AddRange(values.AsSpan((w.Row + i) * primary.Grid.Width + w.Column, w.Width));
                settings = settings with { IncidenceGridDegrees = [.. compact] };
            }
            settings = settings with { ReferenceDate = reference };
            var motion = ReadSelection(primary, areas, selected, basis, token);
            var horizontal = east is null ? null : ReadSelection(east, areas, selected, basis, token);
            context.Progress(new("profile", "Computing local profiles at acquisition dates.", 40));
            var result = command.A is { } a && command.B is { } b
                ? SlopeAnalysis.Pair(motion, new(a.Row, a.Column), new(b.Row, b.Column), settings, horizontal, token,
                    (primary.Grid, SourceWindow(primary)))
                : SlopeAnalysis.Range(motion, new(0, 0, motion.Grid.Height, motion.Grid.Width),
                    command.Direction!.Value, settings, horizontal, token);
            int r0 = command.Bounds?.Row ?? 0, c0 = command.Bounds?.Column ?? 0;
            if (r0 != 0 || c0 != 0 || days.Length != selected.Length)
            {
                var visible = days.ToHashSet();
                result = result with
                {
                    Strips = result.Strips.Select(s => s with
                    {
                        Centerline = s.Centerline.Select(n => n with
                        {
                            Cell = new(n.Cell.Row + r0, n.Cell.Column + c0)
                        }).ToArray(),
                        Epochs = s.Epochs.Where(e => visible.Contains(e.Date)).ToArray()
                    }).ToArray()
                };
            }
            result = result with { Grid = primary.Grid, Window = SourceWindow(primary) };
            context.Progress(new("export", "Writing profiles and source references.", 80));
            string path = Path.Combine(context.Directory, "slope.json");
            if (command.Incidence is { } file) ScalarBands.Inspect(file, token);
            var safe = command with
            {
                Incidence = command.Incidence is { } original ? original with { Path = "source:incidence" } : null,
                Period = period
            };
            StudioJson.Save(path, DescribeSlope(inputs, safe, result), replace: false, token);
            foreach (var input in inputs) MintPyReader.VerifySources(input.Sources, token);
            return (IReadOnlyList<string>)[path];
        });
    }

    private static RasterSeries ReadSelection(Dataset input, RasterWindow[] areas, DateOnly[] selected,
        StudyReference? basis, CancellationToken token)
    {
        bool pair = areas.Length == 2;
        int count = pair ? 2 : areas[0].Height * areas[0].Width;
        var values = new double[checked(selected.Length * count)];
        var indices = Array.ConvertAll(selected, d => Array.BinarySearch(input.Dates, d));
        var support = new NetworkStatus[count];
        RasterSeries? prepared = null;
        try
        {
            VisitWithReference(input, basis, areas, (i, raw, transform) =>
            {
                var block = transform.Apply(raw, token);
                int size = block.Network.Length;
                Array.Copy(block.Network, 0, support, i, size);
                for (int t = 0; t < indices.Length; t++)
                    Array.Copy(block.ValuesMeters, indices[t] * size, values, t * count + i, size);
                prepared ??= block with
                {
                    Grid = pair ? input.Grid with { Height = 1, Width = 2 } : block.Grid,
                    Window = pair ? new(0, 0, 1, 2) : block.Window,
                    Network = support,
                    ValuesMeters = values,
                    Dates = selected,
                    Exclusions = null
                };
            }, token);
            return prepared ?? throw new InvalidDataException("Empty profile selection.");
        }
        catch (Exception ex) when (ex is InvalidDataException or RasterInputException or FileNotFoundException or DirectoryNotFoundException)
        {
            MintPyReader.VerifySources(input.Sources, token);
            throw;
        }
    }

    private static SlopeReport DescribeSlope(Dataset[] inputs, SlopeRequest request, SlopeResult result)
    {
        List<string> assumptions =
        [
            "Cumulative displacement minus the selected reference observation, in metres. Height is A minus B.",
            "Local WGS84 azimuthal equidistant projection at cell centres.",
            result.EastAssumedZero ? "Zero east and north motion." : "Paired east and up observations with zero north motion."
        ];
        if (result.AssumeVertical)
            assumptions.Add("LOS is positive toward the satellite. Up equals LOS divided by the cosine of incidence from vertical.");
        List<string> limits =
        [
            "Initial height is specified or inferred from the chosen slope ratio. It is not a measured elevation.",
            "Acquisition dates only. Missing samples are not interpolated. Both endpoints are required for metrics."
        ];
        if (result.Strips.Any(s => s.Centerline.Any(n => n.Network == NetworkStatus.Unknown)))
            limits.Add("Some selected cells have unverified observation connectivity.");
        if (result.Strips.All(s => s.Epochs.All(e => e.Metrics is null)))
            limits.Add("No strip has two usable endpoints on the same date.");
        return new(2, Array.ConvertAll(inputs, ReportInput), request, result, [.. assumptions], [.. limits]);
    }
}
