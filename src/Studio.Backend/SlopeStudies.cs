using Studio.Raster;
using Studio.Slope;

namespace Studio.Backend;

/// <summary>Both indices are required and relative to the attached raster window.</summary>
public sealed record SlopeCell(int Row, int Column);

/// <summary>Supply either A and B or a half-open Bounds window and Direction.</summary>
public sealed record SlopeRequest(
    Guid ProjectId, Guid JobId, Guid DatasetId,
    SlopeCell? A = null, SlopeCell? B = null, RasterWindow? Bounds = null, SlopeDirection? Direction = null,
    SlopeOptions? Options = null, Guid? EastDatasetId = null);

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

        var primary = store.Find(command.ProjectId, command.DatasetId);
        Dataset? east = command.EastDatasetId is Guid id ? store.Find(command.ProjectId, id) : null;
        Dataset[] inputs = east is null ? [primary] : [primary, east];
        long bytes = inputs.Sum(SlopeBufferBytes);
        if (command.Bounds is { } bounds)
        {
            long cells = (long)bounds.Height * bounds.Width;
            if (bounds.Height <= 0 || bounds.Width <= 0 || cells > SlopeAnalysis.MaxSelectedCells ||
                cells * primary.Dates.Length > SlopeAnalysis.MaxSamples)
                throw new ArgumentOutOfRangeException(nameof(command),
                    $"Select up to {SlopeAnalysis.MaxSelectedCells} cells and {SlopeAnalysis.MaxSamples} cell-date samples.");
        }
        if (command.Options?.IncidenceGridDegrees is { } angles)
        {
            if (angles.Length > SlopeAnalysis.MaxSamples ||
                angles.LongLength != (long)primary.Grid.Height * primary.Grid.Width || angles.Any(a => !double.IsFinite(a)))
                throw new ArgumentException(
                    $"Supply one finite angle per attached cell, up to {SlopeAnalysis.MaxSamples} angles. Use a smaller dataset window if needed.",
                    nameof(command));
            bytes += angles.LongLength * sizeof(double);
            // The queued calculation must use the same values that were written to job.json.
            command = command with { Options = command.Options with { IncidenceGridDegrees = [.. angles] } };
        }
        if (bytes > SlopeAnalysis.MaxSourceBytes)
            throw new ArgumentOutOfRangeException(nameof(command), "Limit the combined attached source arrays to 512 MiB.");

        return jobs.SubmitAsync(command.ProjectId, command.JobId, "analysis.slope", command, context =>
        {
            var source = LoadSlope(context, primary);
            var horizontal = east is null ? null : LoadSlope(context, east);
            context.Progress(new("profile", "Computing local profiles at acquisition dates.", 40));
            var result = command.A is { } a && command.B is { } b
                ? SlopeAnalysis.Pair(source, new(a.Row, a.Column), new(b.Row, b.Column),
                    command.Options, horizontal, context.Token)
                : SlopeAnalysis.Range(source, command.Bounds!, command.Direction!.Value,
                    command.Options, horizontal, context.Token);

            context.Progress(new("export", "Writing profiles and source references.", 80));
            context.Token.ThrowIfCancellationRequested();
            string path = Path.Combine(context.Directory, "slope.json");
            StudioJson.Save(path, DescribeSlope(inputs, command, result), replace: false);
            foreach (var input in inputs) MintPyReader.VerifySources(input.Sources, context.Token);
            return Task.FromResult<IReadOnlyList<string>>([path]);
        });
    }

    private static long SlopeBufferBytes(Dataset input)
    {
        // Check the combined budget before loading either cube, including the per-cell network.
        long cells = (long)input.Grid.Width * input.Grid.Height;
        int dates = input.Dates.Length;
        if (dates is < 1 or > SlopeAnalysis.MaxDates || cells <= 0 || cells > Array.MaxLength / dates)
            throw new ArgumentException($"Select a smaller source window with at most {SlopeAnalysis.MaxDates} dates.");
        return cells * (dates * sizeof(double) + sizeof(byte)) + dates * sizeof(int);
    }

    private static RasterSeries LoadSlope(JobContext context, Dataset input)
    {
        try { return Load(context, input); }
        catch (Exception ex) when (ex is InvalidDataException or RasterInputException or FileNotFoundException or DirectoryNotFoundException)
        {
            // A replacement may fail to decode before Datasets.Read can compare its fingerprint.
            MintPyReader.VerifySources(input.Sources, context.Token);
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
