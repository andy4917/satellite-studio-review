using System.Globalization;
using System.Text;
using System.Text.Unicode;
using Studio.Gis;
using Studio.Raster;
using Studio.Science;

namespace Studio.Backend;

public sealed record Neighbourhood(Adjacency Adjacency, Weights Weights);
public sealed record MapRequest(Guid ProjectId, Guid JobId, Guid DatasetId, Period Period, Neighbourhood? Moran = null);
public sealed record CompareRequest(
    Guid ProjectId, Guid JobId, Guid DatasetId, Gauge[] Gauges, ComparisonOptions Options);
public sealed record DecomposeRequest(
    Guid ProjectId, Guid JobId, Guid AscendingId, Guid DescendingId, DecompositionOptions Options, Period Period);

public sealed record AnalysisReport(
    int Schema, string Method, Dataset[] Inputs, MapSummary[] Maps, MoranResult? Moran,
    string[] Assumptions, string[] Limitations, double? ConditionNumber = null);
public sealed record FieldReport(int Schema, Dataset Dataset, ComparisonOptions Options, Comparison[] Stations,
    SurveyTrace? Source, StationIssue[] Excluded);

public sealed partial class Studies(Workspace store, Jobs jobs)
{
    public Task<JobRecord> StartAsync(MapRequest request)
    {
        var input = store.Find(request.ProjectId, request.DatasetId);
        return jobs.SubmitAsync(request.ProjectId, request.JobId, "analysis.map", request, context =>
        {
            if (request.Moran is null)
                return StreamMap(context, input, request.Period);
            var fit = ObserveMap(input, request.Period, null, null, context.Token, context.Progress, retain: true);
            fit.RequireSummary();
            var map = fit.Layer!;
            var moran = SpatialStatistics.Moran(map, request.Moran.Adjacency, request.Moran.Weights, context.Token);
            var report = new AnalysisReport(1, "native-grid", [input], [map.Summary], moran,
                ["Original grid and component.", "Elapsed days / 365.25 for annual rates."],
                Warnings(input, map.Summary, moran));
            return Publish(context, report, [("map", map, fit.Network!)]);
        });
    }

    public Task<JobRecord> StartAsync(DecomposeRequest request)
    {
        if (request.AscendingId == request.DescendingId)
            throw new ArgumentException("Ascending and descending observations must be distinct.");
        var asc = store.Find(request.ProjectId, request.AscendingId);
        var desc = store.Find(request.ProjectId, request.DescendingId);
        if (asc.Input.Path.Equals(desc.Input.Path, StringComparison.OrdinalIgnoreCase) ||
            string.Equals(SourceDigest(asc), SourceDigest(desc), StringComparison.OrdinalIgnoreCase))
            throw new ArgumentException("Two different LOS sources are required.");
        RequireOrbit(asc, Orbit.Ascending);
        RequireOrbit(desc, Orbit.Descending);
        return jobs.SubmitAsync(request.ProjectId, request.JobId, "analysis.decompose", request, context =>
        {
            DecompositionTrack TrackInput(Dataset input, int progress) => new(input.Grid, SourceWindow(input),
                input.Component, input.Dates, input.Sources, (bytes, consume) =>
                {
                    context.Progress(new("read", "Checking observations on common dates.", progress));
                    Datasets.Scan(input, null, _ => { }, consume, context.Token, null, maxBytes: bytes);
                });
            var components = Decomposition.SolveScans(TrackInput(asc, 10), TrackInput(desc, 25),
                request.Options, context.Token, () =>
                    context.Progress(new("solve", "Solving east and vertical components on common dates.", 40)));
            var east = Displacement.Calculate(components.East, request.Period, context.Token);
            var up = Displacement.Calculate(components.Up, request.Period, context.Token);
            var report = new AnalysisReport(1, "two-look-east-up", [asc, desc], [east.Summary, up.Summary], null,
                ["Zero northward motion.", "Constant look angles supplied in degrees.",
                    "Common reference cell and date on aligned grids. No interpolation."],
                ["Relative to the chosen reference. No external calibration.",
                    "Orbit assignments are supplied by the caller when metadata is absent."],
                components.ConditionNumber);
            return Publish(context, report,
                [("east", east, components.East.Network), ("up", up, components.Up.Network)],
                [("east", components.East), ("up", components.Up)]);
        });
    }

    public Task<JobRecord> StartAsync(CompareRequest request)
    {
        if (request.Gauges.Length == 0 || request.Gauges.Any(g => g is null || g.Readings is null ||
                g.Readings.Any(r => r is null)) ||
            request.Gauges.Select(g => g.Id).Distinct(StringComparer.Ordinal).Count() != request.Gauges.Length)
            throw new ArgumentException("Supply stations with unique IDs and dated readings.");
        var dataset = store.Find(request.ProjectId, request.DatasetId);
        if (request.Options.Stations is { } selected)
        {
            var stations = selected.ToHashSet(StringComparer.OrdinalIgnoreCase);
            var subset = request.Gauges.Where(g => stations.Contains(g.Id)).ToArray();
            if (stations.Count != subset.Length)
                throw new DomainException("unknown_station", "One of the selected stations is not in this request.");
            request = request with { Gauges = subset };
        }
        request = request with
        {
            Gauges = request.Gauges.Select(g => g with { Readings = [.. g.Readings] }).ToArray()
        };
        return jobs.SubmitAsync(request.ProjectId, request.JobId, "analysis.compare", request, context =>
        {
            var results = MatchCells(dataset, request.Gauges, request.Options, null, false, context);
            return PublishComparison(context, new(1, dataset, request.Options, results.OfType<Comparison>().ToArray(), null, []));
        });
    }

    private static RasterSeries Load(JobContext context, Dataset dataset)
    {
        context.Progress(new("read", "Checking data and acquisition network.", 10));
        return Datasets.Read(dataset, context.Token);
    }

    internal static Orbit ParseOrbit(string? value) => value?.Trim().ToUpperInvariant() switch
    {
        "ASC" or "ASCENDING" => Orbit.Ascending,
        "DESC" or "DESCENDING" => Orbit.Descending,
        _ => Orbit.Unknown
    };

    private static void RequireOrbit(Dataset source, Orbit expected)
    {
        if (source.Reference?.OrbitDirection is { } declared && ParseOrbit(declared) != expected)
            throw new ArgumentException("자료에 기록된 궤도가 잘못되었거나 선택과 다릅니다. 상행과 하행을 확인하세요.");
    }

    private static string SourceDigest(Dataset dataset) =>
        dataset.Sources.SingleOrDefault(f => string.Equals(f.Path, dataset.Input.Path,
            StringComparison.OrdinalIgnoreCase))?.Sha256
        ?? throw new InvalidDataException("Missing displacement source fingerprint.");

    // Schema 2 tool reports keep role-to-fingerprint links without disclosing local paths.
    private static Dataset ReportInput(Dataset dataset)
    {
        var sources = dataset.Sources;
        var aliases = sources.Select((source, index) =>
            source with { Path = FormattableString.Invariant($"source:{index + 1}") }).ToArray();
        string Alias(string path)
        {
            int index = Array.FindIndex(sources, s => string.Equals(s.Path, path, StringComparison.OrdinalIgnoreCase));
            return index >= 0 ? aliases[index].Path : throw new InvalidDataException("Missing input fingerprint.");
        }

        var input = dataset.Input;
        var reference = dataset.Reference;
        return dataset with
        {
            Input = input with
            {
                Path = Alias(input.Path),
                MaskPath = input.MaskPath is null ? null : Alias(input.MaskPath),
                CoherencePath = input.CoherencePath is null ? null : Alias(input.CoherencePath),
                Dataset = "sha256:" + Hash(Encoding.UTF8.GetBytes(input.Dataset.TrimStart('/')))
            },
            Reference = reference?.OrbitDirection is null ? reference :
                reference with { OrbitDirection = ParseOrbit(reference.OrbitDirection).ToString() },
            Sources = aliases
        };
    }

    private static string[] Warnings(Dataset dataset, MapSummary summary, MoranResult? moran)
    {
        List<string> notes = ["Relative displacement. No independent field calibration."];
        if (ExampleData.Matches(SourceDigest(dataset))) notes.Add("Synthetic training data from the bundled example.");
        if (dataset.Component == "los") notes.Add("LOS is positive toward the satellite. It is not vertical settlement.");
        if (summary.Network.Unknown > 0) notes.Add("Some cells have unverified observation connectivity.");
        if (dataset.Input.MaskPath is null && dataset.Input.CoherencePath is null)
            notes.Add("No additional quality filter was selected.");
        if (summary.Measure == Measure.Velocity) notes.Add("Fit RMSE is a residual in mm, not measurement uncertainty.");
        if (moran is not null) notes.Add("Descriptive Moran's I only. No significance or causal claim.");
        return notes.ToArray();
    }

    private static Task<IReadOnlyList<string>> Publish(JobContext context, AnalysisReport report,
        (string Name, MapLayer Layer, NetworkStatus[] Network)[] maps,
        (string Name, RasterSeries Series)[]? series = null, int referenceAreaCells = 1)
    {
        context.Progress(new("export", "Writing native cells and provenance.", 75));
        string metadata = Path.Combine(context.Directory, "summary.json");
        var saved = report with { Schema = 2, Inputs = Array.ConvertAll(report.Inputs, ReportInput) };
        StudioJson.Save(metadata, saved, replace: false);
        List<string> outputs = [metadata];
        foreach (var (name, layer, network) in maps)
        {
            string csv = Path.Combine(context.Directory, name + ".csv");
            WriteMap(csv, layer, network, context.Token);
            outputs.Add(csv);
            void WriteRaster(string stem, double[] values, string unit, string description)
            {
                string file = Path.Combine(context.Directory, stem + ".tif");
                GeoRaster.Write(file, layer.Summary.Grid, values, unit, description, context.Token);
                outputs.Add(file);
            }
            WriteRaster(name, layer.Values, layer.Summary.Unit,
                $"{layer.Summary.Component} {layer.Summary.Measure} (+{layer.Summary.PositiveDirection})");
            if (layer.FitRmseMm is not null)
                WriteRaster(name + "-fit-rmse", layer.FitRmseMm, "mm", "Trend fit residual RMS");
            string counts = Path.Combine(context.Directory, name + "-samples.tif");
            GeoRaster.WriteIntegers(counts, layer.Summary.Grid, layer.Samples, "Usable acquisitions", context.Token);
            outputs.Add(counts);
        }
        foreach (var (name, observations) in series ?? [])
        {
            string file = Path.Combine(context.Directory, name + ".h5");
            var metric = GeoRaster.Metric(observations.Grid.Epsg);
            DerivedSeries.Write(file, observations, context.Token,
                projectedMetres: metric.IsProjected && metric.MetresPerUnit == 1, referenceAreaCells: referenceAreaCells);
            outputs.Add(file);
        }
        foreach (var input in report.Inputs) MintPyReader.VerifySources(input.Sources, context.Token);
        return Task.FromResult<IReadOnlyList<string>>(outputs);
    }

    private static StreamWriter CsvFile(string path) =>
        new(new FileStream(path, FileMode.CreateNew, FileAccess.Write, FileShare.None), new UTF8Encoding(true));

    private static string CsvText(string value)
    {
        if (value.TrimStart().FirstOrDefault() is '=' or '+' or '-' or '@' or '\t' or '\r' or '\n')
            value = "'" + value;
        return "\"" + value.Replace("\"", "\"\"") + "\"";
    }

    private static void WriteMap(string path, MapLayer layer, NetworkStatus[] network, CancellationToken token)
    {
        using var file = StartMapCsv(path);
        WriteMapRows(file, new byte[64 * 1024], layer.Summary.Grid, layer.Summary.Component, layer.Summary.Unit,
            0, layer.Values, layer.Samples, layer.FitRmseMm, network, token);
    }

    private static FileStream StartMapCsv(string path)
    {
        var file = new FileStream(path, FileMode.CreateNew, FileAccess.Write, FileShare.None, bufferSize: 1);
        try
        {
            file.Write(Encoding.UTF8.Preamble);
            file.Write("row,column,x,y,epsg,component,value,unit,samples,fit_rmse_mm,network"u8);
            file.Write(MapNewline);
            return file;
        }
        catch { file.Dispose(); throw; }
    }

    private static readonly byte[] MapNewline = Encoding.UTF8.GetBytes(Environment.NewLine);

    private static void WriteMapRows(FileStream file, byte[] buffer, RasterGrid grid, string component, string unit,
        int offset, double[] values, int[] samples, double[]? errors, NetworkStatus[] network, CancellationToken token)
    {
        int used = 0;
        Span<byte> value = stackalloc byte[32];
        Span<byte> residual = stackalloc byte[32];
        for (int i = 0; i < network.Length; i++)
        {
            if ((i & 1023) == 0) token.ThrowIfCancellationRequested();
            if (buffer.Length - used < 512)
            {
                file.Write(buffer.AsSpan(0, used));
                used = 0;
            }
            int row = (offset + i) / grid.Width, col = (offset + i) % grid.Width;
            double x = grid.XFirst + (col + .5) * grid.XStep;
            double y = grid.YFirst + (row + .5) * grid.YStep;
            int length = Number(values[i], value);
            int error = errors is null ? 0 : Number(errors[i], residual);
            if (!Utf8.TryWrite(buffer.AsSpan(used), CultureInfo.InvariantCulture,
                $"{row},{col},{x:R},{y:R},{grid.Epsg},{component},{value[..length]},{unit},{samples[i]},{residual[..error]},{Enum.GetName(network[i])}{MapNewline.AsSpan()}",
                out int written))
                throw new DomainException("map_csv_format", "The map record exceeds its output buffer.");
            used += written;
        }
        file.Write(buffer.AsSpan(0, used));

        static int Number(double number, Span<byte> output)
        {
            if (!double.IsFinite(number)) return 0;
            if (number.TryFormat(output, out int written, "R", CultureInfo.InvariantCulture)) return written;
            throw new DomainException("map_csv_format", "Cannot format a numeric map field.");
        }
    }
}
