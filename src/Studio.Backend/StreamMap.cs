using Studio.Gis;
using Studio.Raster;
using Studio.Science;

namespace Studio.Backend;

internal sealed class PendingMap(string directory, string stage, string[] names)
{
    private int _published;
    public string Stage => stage;

    public void Publish(CancellationToken token)
    {
        Workspace.CheckRedirect(directory);
        Workspace.CheckRedirect(stage);
        while (_published < names.Length)
        {
            string name = names[_published];
            string file = Path.Combine(stage, name);
            Workspace.RequireRegularFile(file);
            StudioJson.Commit(() => File.Move(file, Path.Combine(directory, name)), token);
            _published++;
        }
        Directory.Delete(stage);
    }

    public bool Discard()
    {
        try
        {
            Workspace.CheckRedirect(directory);
            Workspace.CheckRedirect(stage);
            for (int i = 0; i < names.Length; i++)
            {
                string file = Path.Combine(i < _published ? directory : stage, names[i]);
                Workspace.CheckRedirect(file);
                StudioJson.Commit(() => File.Delete(file), default);
            }
            if (Directory.Exists(stage)) StudioJson.Commit(() => Directory.Delete(stage), default);
            return true;
        }
        catch (Exception ex) when (ex is IOException or InvalidDataException or UnauthorizedAccessException)
        {
            return false;
        }
    }
}

public sealed partial class Studies
{
    private static Task<IReadOnlyList<string>> StreamMap(JobContext context, Dataset input, Period period,
        StudyRun? run = null)
    {
        var token = context.Token;
        var grid = input.Grid;
        MapBuilder.CheckCapacity(grid, period.Measure);
        var draft = run?.Draft;
        bool velocity = period.Measure == Measure.Velocity;
        string unit = velocity ? "mm/year" : "mm";
        string band = $"{input.Component} {period.Measure} (+{input.PositiveDirection})";
        var pending = Path.Combine(context.Directory, "." + Guid.NewGuid().ToString("N") + ".map");
        string FileAt(string name) => Path.Combine(pending, name);
        var names = new List<string> { "summary.json", "map.csv", "map.tif" };
        if (draft is not null) names.Insert(0, "study.json");
        if (velocity) names.Add("map-fit-rmse.tif");
        names.Add("map-samples.tif");
        Workspace.EnsureDirectory(pending);
        try
        {
            using (var csv = StartMapCsv(FileAt("map.csv")))
            {
                var buffer = new byte[64 * 1024];
                GeoRaster.WriteRows(FileAt("map.tif"), grid, unit, band, token, values =>
                    GeoRaster.WriteRows(FileAt("map-samples.tif"), grid, "1", "Usable acquisitions", token, counts =>
                    {
                        void Scan(GeoRaster.RowWriter? residual)
                        {
                            void Write(int offset, RasterSeries block, double[] data, int[] samples, double[]? errors)
                            {
                                int height = block.Grid.Height, width = block.Grid.Width;
                                values.Append(offset, height, width, data);
                                counts.Append(offset, height, width, samples);
                                residual?.Append(offset, height, width, errors!);
                                WriteMapRows(csv, buffer, grid, input.Component, unit, offset, data, samples, errors,
                                    block.Network, token);
                            }
                            var observed = ObserveMap(input, period, draft?.RelativeTo, draft?.Focus, token,
                                context.Progress, write: Write);
                            if (run is not null)
                            {
                                var plan = Describe(run.Draft, input, observed, token);
                                if (plan.PlanId != run.PlanId)
                                    throw new DomainException("plan_changed", "분석 조건이 바뀌었습니다. 사전 검토 결과를 다시 확인하세요.");
                                if (!plan.CanRun)
                                    throw new DomainException("no_observations", "계산할 수 있는 관측이 없습니다. 기간과 기준, 품질 조건을 확인하세요.");
                                StudioJson.Save(FileAt("study.json"), plan, replace: false, token);
                            }
                            var summary = observed.RequireSummary();
                            string[] assumptions = run is null
                                ? ["Original grid and component.", "Elapsed days / 365.25 for annual rates."]
                                : ["Original grid. Actual elapsed days / 365.25 for annual rates.",
                                    "See study.json for the input and selected references, dates and quality filters."];
                            var report = new AnalysisReport(run is null ? 2 : 1, run is null ? "native-grid" : "reviewed-map",
                                [run is null ? ReportInput(input) : input], [summary], null, assumptions, Warnings(input, summary, null));
                            StudioJson.Save(FileAt("summary.json"), report, replace: false, token);
                            context.Progress(new("export", "Finishing raster files and checking sources.", 75));
                        }
                        if (velocity) GeoRaster.WriteRows(FileAt("map-fit-rmse.tif"), grid, "mm", "Trend fit residual RMS", token, Scan);
                        else Scan(null);
                    }));
            }
            MintPyReader.VerifySources(input.Sources, token);
            var outputs = names.Select(FileAt).ToArray();
            token.ThrowIfCancellationRequested();
            context.Map = new(context.Directory, pending, [.. names]);
            return Task.FromResult<IReadOnlyList<string>>(outputs);
        }
        finally
        {
            if (context.Map is null && !new PendingMap(context.Directory, pending, [.. names]).Discard())
                throw new DomainException("map_cleanup_failed", "Check access to the unpublished map files.", true);
        }
    }
}
