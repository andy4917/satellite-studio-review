using System.Security.Cryptography;
using Studio.Gis;
using Studio.Raster;
using Studio.Regions;

namespace Studio.Backend;

public sealed record MoranSurvey(SurveyFile File, string SourceSha256, string? CoordinatesSha256 = null,
    bool TreatUnlabelledAsObserved = false);
public sealed record MoranRequest(Guid ProjectId, Guid JobId, Guid DatasetId, RegionCalendar Calendar,
    DistanceOptions Options, int Index = 0, Guid? BoundaryJobId = null, int[]? Blocks = null,
    int[]? Sectors = null, SpatialConditions? Conditions = null, MoranSurvey? Survey = null);

public sealed record DistanceGeometry(int Epsg, double MetresPerUnit, double CellWidthMeters, double CellHeightMeters,
    bool ApproximateGrid);
public sealed record MoranStation(string Id, int Block, double X, double Y, double Value);
public sealed record MoranField(string SourceSha256, string? CoordinatesSha256, string Positive,
    bool TreatUnlabelledAsObserved, MoranStation[] Stations, StationIssue[] Excluded);

public sealed record MoranReport(int Schema, Dataset Input, string GridFingerprint, Guid? BoundaryJobId,
    int[]? Blocks, SpatialConditions? Conditions, RegionCalendar Calendar, int Index, RegionInterval Interval,
    DistanceOptions Options, DistanceGeometry Geometry, string Unit, string PositiveDirection, MoranField? Field,
    string? ValuesFile, string? ScopeFile, DistanceCurve Curve);

public enum MoranNeighbour { Outside, Center, Used, Excluded, Missing }
public sealed record NeighbourRequest(Guid ProjectId, Guid JobId, StudyPoint Center, double RadiusMeters,
    RasterWindow Window);
public sealed record NeighbourTile(RasterWindow Window, double CenterValue, double?[] Values, MoranNeighbour[] Status);

public sealed partial class Studies
{
    public Task<JobRecord> StartAsync(MoranRequest command)
    {
        RequireNewJob(command.JobId, command.BoundaryJobId);
        var input = store.Find(command.ProjectId, command.DatasetId);
        var options = command.Options with { RadiiMeters = DistanceMoran.Radii(command.Options) };
        if (command.Survey != null && command.Conditions?.RelativeTo != null)
            throw new ArgumentException("A satellite reference cannot be applied to a field survey.");
        return jobs.SubmitAsync(command.ProjectId, command.JobId, "analysis.moran", command, async context =>
        {
            var token = context.Token;
            var grid = input.Grid;
            var source = SpatialSeries(input, command.Conditions, token);
            var intervals = command.Calendar.Intervals(source.Dates);
            if ((uint)command.Index >= intervals.Length) throw new ArgumentOutOfRangeException(nameof(command.Index));
            var interval = intervals[command.Index];
            var geometry = DistanceGeometryFor(grid);
            bool scoped = command.BoundaryJobId.HasValue || command.Sectors != null || command.Blocks != null;
            if (scoped) SpatialCells(grid, sizeof(int), options.MaxBytes);
            int[]? sectors = scoped ? await SpatialSectors(command.ProjectId, input, command.BoundaryJobId,
                command.Sectors, command.Blocks, token) : null;
            var files = new List<string>();
            DistanceCurve curve;
            MoranField? field = null;
            string? valuesFile = null, scopeFile = null;
            string unit = command.Calendar.UnitName();
            string sign = input.PositiveDirection;
            context.Progress(new("read", "Reading observations for the selected interval.", 15));
            if (command.Survey is { } survey)
            {
                var inspected = InspectSurvey(survey.File, token);
                field = MeasureStations(survey, inspected, input, geometry, sectors,
                    command.Calendar, interval, command.Conditions?.Exclude, token);
                var points = Array.ConvertAll(field.Stations,
                    s => new DistancePoint(s.X * geometry.MetresPerUnit, s.Y * geometry.MetresPerUnit, s.Block, s.Value));
                context.Progress(new("moran", "Computing field station neighbourhoods.", 45));
                curve = DistanceMoran.Field(points, options, token);
                sign = "down";
                unit = unit == "m" ? "mm" : "mm/year";
                await VerifyMoranSurvey(inspected, survey, token);
            }
            else
            {
                int cells = SpatialCells(grid, sectors == null ? 20 : 24, options.MaxBytes);
                var surface = command.Calendar.Surface(cells, interval, source.Scan, token);
                context.Progress(new("moran", "Computing spatial lags over the selected radii.", 45));
                curve = DistanceMoran.Grid(surface, grid, geometry.CellWidthMeters, geometry.CellHeightMeters,
                    sectors, options, token);
                valuesFile = "moran-values.tif";
                string valuesPath = Path.Combine(context.Directory, valuesFile);
                GeoRaster.Write(valuesPath, grid, surface, unit, "Moran input values before area selection", token);
                files.Add(valuesPath);
                if (sectors != null)
                {
                    scopeFile = "moran-scope.tif";
                    string scopePath = Path.Combine(context.Directory, scopeFile);
                    GeoRaster.WriteIntegers(scopePath, grid, sectors, "Selected blocks (0 = excluded)", token);
                    files.Add(scopePath);
                }
            }
            context.Progress(new("export", "Recording distance statistics and sampling settings.", 95));
            var report = new MoranReport(1, ReportInput(input), SpatialFingerprint(input), command.BoundaryJobId,
                command.Blocks, command.Conditions, command.Calendar, command.Index, interval, options, geometry,
                unit, sign, field, valuesFile, scopeFile, curve);
            string path = Path.Combine(context.Directory, "moran.json");
            StudioJson.Save(path, report, false);
            files.Add(path);
            MintPyReader.VerifySources(input.Sources, token);
            return files;
        });
    }

    public async Task<NeighbourTile> NeighboursAsync(NeighbourRequest request, CancellationToken token)
    {
        RasterLimits.ValidatePreview([request.Window]);
        var job = SpatialJob(request.ProjectId, request.JobId, "analysis.moran");
        var report = await SpatialReport<MoranReport>(job, "moran.json", token);
        if (report.Field != null || report.ValuesFile == null)
            throw new ArgumentException("Select an InSAR distance analysis to inspect neighbouring cells.");
        var step = report.Curve.Steps.SingleOrDefault(s => s.RadiusMeters == request.RadiusMeters)
            ?? throw new ArgumentException("Choose a tested radius.");
        var center = request.Center;
        var point = new RasterWindow(center.Row, center.Column, 1, 1);
        var window = request.Window;
        async Task<(double? Sample, double?[] Values)> Read(string name)
        {
            await using var file = await jobs.OpenVerifiedOutputAsync(job, name, token);
            var sample = GeoRaster.ReadWindow(file.Name, point, token);
            var tile = GeoRaster.ReadWindow(file.Name, window, token);
            if (sample.Source.Grid != report.Input.Grid || tile.Source.Grid != report.Input.Grid) throw GridChanged();
            return (sample.Values[0], tile.Values);
        }
        var field = await Read(report.ValuesFile);
        (double? Sample, double?[]? Values) scope = report.ScopeFile == null ? (1, null) : await Read(report.ScopeFile);
        if (field.Sample is not double value || scope.Sample is not > 0)
            throw new DomainException("moran_center_excluded", "Select an observed cell in the analysed area.");
        var result = new MoranNeighbour[field.Values.Length];
        for (int i = 0; i < result.Length; i++)
        {
            if ((i & 4095) == 0) token.ThrowIfCancellationRequested();
            int r = window.Row + i / window.Width - center.Row, c = window.Column + i % window.Width - center.Column;
            if (r == 0 && c == 0) result[i] = MoranNeighbour.Center;
            else if (DistanceMoran.Included(c * report.Geometry.CellWidthMeters, r * report.Geometry.CellHeightMeters,
                report.Options.Shape, step.InnerMeters, step.RadiusMeters))
                result[i] = scope.Values != null && scope.Values[i] is not > 0 ? MoranNeighbour.Excluded :
                    field.Values[i].HasValue ? MoranNeighbour.Used : MoranNeighbour.Missing;
        }
        return new(window, value, field.Values, result);
    }

    private static DistanceGeometry DistanceGeometryFor(RasterGrid grid)
    {
        var metric = GeoRaster.Metric(grid.Epsg);
        if (metric.MetresPerUnit is double factor && metric.IsProjected)
            return new(grid.Epsg, factor, Math.Abs(grid.XStep) * factor, Math.Abs(grid.YStep) * factor, false);
        double x = grid.XFirst + grid.Width * grid.XStep / 2;
        double y = grid.YFirst + grid.Height * grid.YStep / 2;
        using var wgs = new SpatialCoordinates(grid.Epsg, 4326);
        var (lon, lat) = wgs.Transform(x, y);
        int zone = Math.Clamp((int)Math.Floor((lon + 180) / 6) + 1, 1, 60);
        int code = lat > 84 ? 32661 : lat < -80 ? 32761 : (lat < 0 ? 32700 : 32600) + zone;
        using var projection = new SpatialCoordinates(grid.Epsg, code);
        var left = projection.Transform(x - grid.XStep / 2, y);
        var right = projection.Transform(x + grid.XStep / 2, y);
        var top = projection.Transform(x, y - grid.YStep / 2);
        var bottom = projection.Transform(x, y + grid.YStep / 2);
        return new(code, 1, double.Hypot(right.X - left.X, right.Y - left.Y),
            double.Hypot(top.X - bottom.X, top.Y - bottom.Y), true);
    }

    private static MoranField MeasureStations(MoranSurvey request, SurveyInspection inspected, Dataset input,
        DistanceGeometry geometry, int[]? sectors, RegionCalendar calendar, RegionInterval interval, DateOnly[]? omitted,
        CancellationToken token)
    {
        var document = inspected.Document;
        if (!string.Equals(document.SourceSha256, request.SourceSha256, StringComparison.OrdinalIgnoreCase) ||
            !string.Equals(inspected.CoordinatesSha256, request.CoordinatesSha256, StringComparison.OrdinalIgnoreCase))
            throw new DomainException("source_changed", "The survey or its coordinate mapping has changed.");
        if (!document.SignDeclared) throw new ArgumentException("Declare the direction of field observations.");
        var mapping = inspected.Coordinates.ToDictionary(c => c.Id, StringComparer.OrdinalIgnoreCase);
        var skip = omitted?.ToHashSet();
        List<StationIssue> excluded = [];
        List<MoranStation> stations = [];
        var projections = new Dictionary<int, SpatialCoordinates>();
        (double X, double Y) Project(double x, double y, int epsg)
        {
            if (!projections.TryGetValue(epsg, out var transform))
                projections[epsg] = transform = new SpatialCoordinates(epsg, geometry.Epsg);
            return transform.Transform(x, y);
        }

        try
        {
            foreach (var station in document.Stations)
            {
                token.ThrowIfCancellationRequested();
                var mapped = mapping.GetValueOrDefault(station.Id);
                var cell = Locate(input, station, mapped);
                int block = sectors == null ? 1 :
                    cell is { } at ? sectors[at.Row * input.Grid.Width + at.Column] : 0;
                if (block <= 0)
                {
                    excluded.Add(new(station.Id, "outside_scope"));
                    continue;
                }

                (double X, double Y) point;
                if (mapped is not null)
                {
                    if (!mapped.Crs.StartsWith("EPSG:", StringComparison.OrdinalIgnoreCase) ||
                        !int.TryParse(mapped.Crs.AsSpan(5), out int epsg))
                        throw new InvalidDataException("Invalid EPSG code in coordinate mapping.");
                    point = Project(mapped.X, mapped.Y, epsg);
                }
                else if (station.Longitude is double lon && station.Latitude is double lat)
                    point = Project(lon, lat, 4326);
                else if (cell is { } pixel)
                    point = Project(input.Grid.XFirst + (pixel.Column + .5) * input.Grid.XStep,
                        input.Grid.YFirst + (pixel.Row + .5) * input.Grid.YStep, input.Grid.Epsg);
                else
                {
                    excluded.Add(new(station.Id, "missing_coordinates"));
                    continue;
                }
                var records = station.Observations.Where(o => (o.IsActual ?? request.TreatUnlabelledAsObserved) &&
                    skip?.Contains(o.Date) != true).OrderBy(o => o.Date).ToArray();
                var measurement = calendar.Station(Array.ConvertAll(records, r => r.Date),
                    Array.ConvertAll(records, r => r.ValueMm), interval, token);
                if (measurement is not double value)
                {
                    excluded.Add(new(station.Id, "insufficient_observations"));
                    continue;
                }
                stations.Add(new(station.Id, block, point.X, point.Y, document.InputPositive == "up" ? -value : value));
            }
        }
        finally
        {
            foreach (var item in projections.Values) item.Dispose();
        }
        return new(document.SourceSha256, inspected.CoordinatesSha256, document.InputPositive,
            request.TreatUnlabelledAsObserved, [.. stations], [.. excluded]);
    }

    private static async Task VerifyMoranSurvey(SurveyInspection inspected, MoranSurvey survey, CancellationToken token)
    {
        async Task Verify(string path, string expected)
        {
            await using var file = File.OpenRead(path);
            var digest = await SHA256.HashDataAsync(file, token).ConfigureAwait(false);
            if (!string.Equals(Convert.ToHexStringLower(digest), expected, StringComparison.OrdinalIgnoreCase))
                throw new DomainException("source_changed", "A survey source changed during analysis.");
        }
        await Verify(inspected.Document.SourcePath, inspected.Document.SourceSha256);
        if (survey.File.CoordinatesPath is { } mapped && inspected.CoordinatesSha256 is { } digest)
            await Verify(mapped, digest);
    }
}
