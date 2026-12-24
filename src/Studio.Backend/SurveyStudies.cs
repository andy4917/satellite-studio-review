using System.Security.Cryptography;
using Studio.Gis;
using Studio.MintPy;
using Studio.Raster;
using Studio.Science;
using Studio.Survey;

namespace Studio.Backend;

public sealed record SurveyFile(string Path, SurveyPositive? InputPositive = null, string? CoordinatesPath = null);
public sealed record SurveyInspection(SurveyDocument Document, SurveyCoordinate[] Coordinates, string? CoordinatesSha256);
public sealed record SurveyComparison(Guid ProjectId, Guid JobId, Guid DatasetId, SurveyFile Survey,
    string SourceSha256, ComparisonOptions Options, string? CoordinatesSha256 = null,
    bool TreatUnlabelledAsObserved = false);
public sealed record SurveyTrace(
    string Path, string Sha256, string Unit, string Positive, string? CoordinatesPath, string? CoordinatesSha256,
    bool TreatUnlabelledAsObserved, int InterpolatedSkipped, int UnlabelledSkipped);
public sealed record StationIssue(string Station, string Reason);

public sealed partial class Studies
{
    public static SurveyInspection InspectSurvey(SurveyFile input, CancellationToken token)
    {
        string? positive = input.InputPositive?.ToString().ToLowerInvariant();
        var document = SurveyReader.Read(LocalPaths.Absolute(input.Path), positive, cancellationToken: token);
        if (input.CoordinatesPath is null) return new(document, [], null);
        string path = LocalPaths.Absolute(input.CoordinatesPath);
        using var stream = File.OpenRead(path);
        var mappings = SurveyReader.ReadCoordinates(path, cancellationToken: token);
        var ids = document.Stations.Select(s => s.Id).ToHashSet(StringComparer.OrdinalIgnoreCase);
        if (mappings.Any(m => !ids.Contains(m.Id)))
            throw new ArgumentException("The coordinate mapping includes an unknown station.");
        var digest = Convert.ToHexStringLower(SHA256.HashData(stream));
        return new(document, mappings.ToArray(), digest);
    }

    public Task<JobRecord> StartAsync(SurveyComparison command)
    {
        var dataset = store.Find(command.ProjectId, command.DatasetId);
        return jobs.SubmitAsync(command.ProjectId, command.JobId, "survey.compare", command,
            context => CompareSurvey(context, command, dataset, null));
    }

    private static Task<IReadOnlyList<string>> CompareSurvey(JobContext context, SurveyComparison command,
        Dataset dataset, StudyPlan? plan)
    {
        FieldComparison.ValidateOptions(dataset.Component, command.Options);
        context.Progress(new("read", "Checking the survey and coordinate files.", 10));
        var inspected = InspectSurvey(command.Survey, context.Token);
        var source = inspected.Document;
        if (!string.Equals(source.SourceSha256, command.SourceSha256, StringComparison.OrdinalIgnoreCase) ||
            !string.Equals(inspected.CoordinatesSha256, command.CoordinatesSha256, StringComparison.OrdinalIgnoreCase))
            throw new DomainException("source_changed", "The survey or coordinate mapping differs from the checked files.");
        if (!source.SignDeclared || source.InputPositive != command.Options.SurveyPositive.ToString().ToLowerInvariant())
            throw new ArgumentException("Declare the survey sign when inspecting the file and use the same sign for comparison.");

        var mapping = inspected.Coordinates.ToDictionary(c => c.Id, StringComparer.OrdinalIgnoreCase);
        List<StationIssue> excluded = [];
        List<Gauge> gauges = [];
        var selected = command.Options.Stations?.ToHashSet(StringComparer.OrdinalIgnoreCase);
        if (selected is not null && selected.Except(source.Stations.Select(s => s.Id), StringComparer.OrdinalIgnoreCase).Any())
            throw new DomainException("unknown_station", "One of the selected stations is not in this file.");
        var omitted = new Dictionary<string, List<ExcludedDate>>();
        int interpolated = 0, unlabelled = 0;
        context.Progress(new("locate", "Matching survey stations to the original cells.", 25));
        foreach (var station in source.Stations)
        {
            context.Token.ThrowIfCancellationRequested();
            if (selected is not null && !selected.Contains(station.Id)) continue;
            var cell = Locate(dataset, station, mapping.GetValueOrDefault(station.Id));
            if (cell is null)
            {
                excluded.Add(new(station.Id, "missing_or_outside_grid"));
                continue;
            }
            List<GaugeReading> readings = [];
            var excludedDates = omitted[station.Id] = [];
            foreach (var o in station.Observations)
            {
                if (o.IsActual == false)
                {
                    interpolated++;
                    excludedDates.Add(new(o.Date, "field_already_interpolated"));
                    continue;
                }
                if (o.IsActual is null && !command.TreatUnlabelledAsObserved)
                {
                    unlabelled++;
                    excludedDates.Add(new(o.Date, "field_unlabelled"));
                    continue;
                }
                readings.Add(new(o.Date, o.ValueMm));
            }
            if (readings.Count < (command.Options.Alignment == DateAlignment.Observed ? command.Options.MinimumPairs : 2))
            {
                excluded.Add(new(station.Id, "insufficient_observed_readings"));
                continue;
            }
            gauges.Add(new Gauge(station.Id, cell.Value.Row, cell.Value.Column, readings.ToArray()));
        }
        var matches = MatchCells(dataset, gauges, command.Options, plan?.RelativeTo, true, context);
        for (int i = 0; i < matches.Length; i++)
            if (matches[i] is null) excluded.Add(new(gauges[i].Id, "insufficient_common_observations"));
        var results = matches.OfType<Comparison>().Select(s => s with
        {
            Skipped = (s.Skipped ?? []).Concat(omitted[s.Id]).OrderBy(r => r.Date).ToArray()
        }).ToArray();
        if (results.Length == 0)
            throw new InvalidDataException(
                $"공통 실측일이 충분한 측점이 없습니다. 좌표와 관측일, 실측 표시를 확인하세요. 보간 {interpolated}건, 실측 미확인 {unlabelled}건을 제외했습니다.");
        var trace = new SurveyTrace(source.SourcePath, source.SourceSha256, source.InputUnit, source.InputPositive,
            command.Survey.CoordinatesPath, inspected.CoordinatesSha256, command.TreatUnlabelledAsObserved,
            interpolated, unlabelled);
        var order = source.Stations.Select((station, index) => (station.Id, index)).ToDictionary(p => p.Id, p => p.index);
        return PublishComparison(context, new(1, dataset, command.Options, results, trace,
            excluded.OrderBy(s => order[s.Station]).ToArray()));
    }

    private static RasterCell? Locate(Dataset data, SurveyStation station, SurveyCoordinate? mapped)
    {
        // A declared point outside the window is evidence too. Only an absent
        // coordinate can be filled in by another source without a consistency check.
        (string Source, RasterCell? Cell)? agreed = null;
        void Include(string source, RasterCell? cell)
        {
            if (agreed is { } other && other.Cell != cell)
                throw new SurveyInputException("coordinate_conflict",
                    $"측점 {station.Id}에서 위치가 일치하지 않습니다({other.Source}, {source}). " +
                    "원본 격자의 행·열과 좌표계를 확인한 뒤 다시 불러오세요.");
            agreed = (source, cell);
        }

        if (station.Longitude is double lon && station.Latitude is double lat)
            Include("원본 경위도", GeoRaster.Locate(data.Grid, lon, lat));
        if (mapped is not null)
            Include("매핑 CSV 좌표", mapped.Crs switch
            {
                "EPSG:32652" => GeoRaster.LocateProjected(data.Grid, mapped.X, mapped.Y, 32652),
                "EPSG:4326" => GeoRaster.Locate(data.Grid, mapped.X, mapped.Y),
                _ => throw new InvalidDataException("Unsupported survey coordinate system.")
            });
        if (station.Row is int row && station.Column is int column)
        {
            var window = SourceWindow(data);
            row -= window.Row;
            column -= window.Column;
            Include("원본 행·열", (uint)row < data.Grid.Height && (uint)column < data.Grid.Width ? new(row, column) : null);
        }
        return agreed?.Cell;
    }

    private static Task<IReadOnlyList<string>> PublishComparison(JobContext context, FieldReport result)
    {
        string report = Path.Combine(context.Directory, "comparison.json");
        StudioJson.Save(report, result, replace: false);
        string csv = Path.Combine(context.Directory, "comparison.csv");
        using (var writer = CsvFile(csv))
        {
            writer.WriteLine("station,row,column,date,measured_down_mm,satellite_down_mm,satellite_minus_measured_mm");
            foreach (var station in result.Stations)
            {
                string id = CsvText(station.Id);
                foreach (var sample in station.Pairs)
                {
                    context.Token.ThrowIfCancellationRequested();
                    writer.WriteLine(FormattableString.Invariant(
                        $"{id},{station.Row},{station.Column},{sample.Date:yyyy-MM-dd},{sample.MeasuredDownMm:R},{sample.SatelliteDownMm:R},{sample.ResidualMm:R}"));
                }
            }
        }
        MintPyReader.VerifySources(result.Dataset.Sources, context.Token);
        if (result.Source is { } source)
        {
            Verify(source.Path, source.Sha256);
            if (source.CoordinatesPath is { } path) Verify(path, source.CoordinatesSha256);
        }
        List<string> outputs = [report, csv];
        if (result.Options.DetailedCsv) outputs.AddRange(WriteComparisonTables(context, result));
        return Task.FromResult<IReadOnlyList<string>>(outputs);

        static void Verify(string path, string? expected)
        {
            using var stream = File.OpenRead(LocalPaths.Absolute(path));
            if (Convert.ToHexStringLower(SHA256.HashData(stream)) != expected) throw new SourceChangedException(path);
        }
    }
}
