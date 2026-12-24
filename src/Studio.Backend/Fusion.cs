using Studio.Gis;
using Studio.Raster;
using Studio.Science;

namespace Studio.Backend;

public enum Track { Ascending, Descending }
public enum AcquisitionAxis { Common, Ascending, Descending, Union, Selected }
public enum AntennaSide { Left, Right }
public sealed record ViewingGeometry(LookAngle? Fixed = null, ScalarBand? Incidence = null,
    ScalarBand? Azimuth = null, double? HeadingDegrees = null, AntennaSide? Side = null);
public sealed record FusionRequest(Guid ProjectId, Guid JobId, Guid AscendingId, Guid DescendingId,
    ViewingGeometry Ascending, ViewingGeometry Descending, StudyPoint[] ReferenceCells,
    DateOnly ReferenceDate, bool AssumeZeroNorth, Period Period,
    Track ReferenceTrack = Track.Ascending, AcquisitionAxis Dates = AcquisitionAxis.Common,
    DateOnly[]? SelectedDates = null, int? MaximumGapDays = null, bool Bilinear = false,
    RasterWindow? Window = null, int Margin = 0, double MaximumCondition = 100);
public sealed record FusionEpoch(DateOnly Date, DateOnly AscendingFrom, DateOnly AscendingTo,
    DateOnly DescendingFrom, DateOnly DescendingTo, double AscendingReferenceM, double DescendingReferenceM, int SolvedCells);
public sealed record FusionReport(int Schema, RasterGrid Grid, Track ReferenceTrack, RasterWindow Window,
    StudyPoint[] ReferenceCells, DateOnly ReferenceDate, int RequestedReferenceCells, double MaximumCondition,
    double WorstAcceptedCondition, int WellConditionedCells, int MissingGeometry, int IllConditioned,
    bool Bilinear, int MaximumGapDays, int Margin, ViewingGeometry Ascending, ViewingGeometry Descending,
    FusionEpoch[] Epochs);

public sealed partial class Studies
{
    public Task<JobRecord> StartAsync(FusionRequest request)
    {
        if (!request.AssumeZeroNorth || request.AscendingId == request.DescendingId ||
            request.ReferenceCells.Length == 0 || request.ReferenceCells.Any(c => c is null) ||
            request.ReferenceCells.Distinct().Count() != request.ReferenceCells.Length ||
            request.MaximumGapDays is <= 0 || request.Margin < 0 ||
            !double.IsFinite(request.MaximumCondition) || request.MaximumCondition < 1)
            throw new ArgumentException("Check the two tracks, reference cells, constraints and zero-north assumption.");
        var asc = store.Find(request.ProjectId, request.AscendingId);
        var desc = store.Find(request.ProjectId, request.DescendingId);
        RequireOrbit(asc, Orbit.Ascending);
        RequireOrbit(desc, Orbit.Descending);
        if (asc.Component != "los" || desc.Component != "los" || SourceDigest(asc) == SourceDigest(desc))
            throw new ArgumentException("Two distinct LOS time series are required.");
        if (!request.Bilinear && asc.Grid != desc.Grid)
            throw new DomainException("grid_mismatch", "Different grids require explicit resampling.");
        var target = request.ReferenceTrack == Track.Ascending ? asc : desc;
        var window = request.Window ?? new RasterWindow(0, 0, target.Grid.Height, target.Grid.Width);
        if (!window.Fits(target.Grid.Height, target.Grid.Width) ||
            request.ReferenceCells.Any(p => p.Row < window.Row || p.Column < window.Column ||
                p.Row >= window.Row + window.Height || p.Column >= window.Column + window.Width))
            throw new ArgumentException("Select a target area containing the specified reference cells.");
        var grid = target.Grid with
        {
            XFirst = target.Grid.XFirst + window.Column * target.Grid.XStep,
            YFirst = target.Grid.YFirst + window.Row * target.Grid.YStep,
            Width = window.Width,
            Height = window.Height
        };
        var selected = FusionDates(request, asc.Dates, desc.Dates);
        var dates = selected.Append(request.ReferenceDate).Distinct().Order().ToArray();
        if (selected.Length == 0 || dates.Length < 2)
            throw new DomainException("date_gap", "Select a supported timeline and a distinct observation or reference date.");
        var fitPeriod = FitPeriod(selected, dates, request.Period);
        int gap = request.MaximumGapDays ?? 0;
        var upDates = Brackets(asc.Dates);
        var downDates = Brackets(desc.Dates);
        TimeBracket[] Brackets(DateOnly[] days) => Array.ConvertAll(dates, d => TimeBracket.Find(days, d, gap)
            ?? throw new DomainException("date_gap", "A target date lacks observations within the selected interval."));
        long cells = (long)grid.Width * grid.Height;
        if (cells > (RasterLimits.DefaultBytes - 2 * RasterLimits.BlockBytes) / (16L * dates.Length + 144))
            throw new DomainException("fusion_capacity", "Reduce the selected area or number of target dates.");
        return jobs.SubmitAsync(request.ProjectId, request.JobId, "analysis.decomposeAligned", request, async context =>
        {
            var token = context.Token;
            context.Progress(new("align", "Projecting ascending samples and look vectors.", 10));
            var a = AlignTrack(asc, target.Grid, window, upDates, request.Ascending, request.Margin, token);
            context.Progress(new("align", "Projecting descending samples and look vectors.", 35));
            var b = AlignTrack(desc, target.Grid, window, downDates, request.Descending, request.Margin, token);
            context.Progress(new("solve", "Solving only supported east and up components.", 55));
            var solved = SolveFusion(request, grid, window, a, b, dates, asc, desc, upDates, downDates, token);
            int size = checked((int)cells);
            var support = new NetworkStatus[size];
            Array.Fill(support, NetworkStatus.NotApplicable);
            var sources = asc.Sources.Concat(desc.Sources).Distinct().ToArray();
            var refs = solved.Report.ReferenceCells;
            RasterReference origin = refs.Length == 1
                ? new(request.ReferenceDate, refs[0].Row - window.Row, refs[0].Column - window.Column, null)
                : new(request.ReferenceDate, null, null, null);
            RasterSeries Series(string type, double[] values) => new(grid, dates, values, type, "m", support, sources,
                new(0, 0, grid.Height, grid.Width), origin);
            var east = Series("east", a.Values);
            var vertical = Series("up", b.Values);
            var x = Displacement.Calculate(east, fitPeriod, token);
            var z = Displacement.Calculate(vertical, fitPeriod, token);
            var summary = new AnalysisReport(1, "aligned-two-look-east-up", [asc, desc], [x.Summary, z.Summary], null,
                ["Zero northward motion. Positive LOS is toward the satellite.",
                 "Common reference cells are held fixed across dates. See alignment.json for dates, geometry and offsets."],
                ["No temporal or spatial extrapolation. Ill-conditioned pixels are omitted.",
                 "The condition number does not measure physical accuracy."], solved.Report.WorstAcceptedCondition);
            var outputs = await Publish(context, summary, [("east", x, support), ("up", z, support)],
                [("east", east), ("up", vertical)], refs.Length);
            string metadata = Path.Combine(context.Directory, "alignment.json");
            string condition = Path.Combine(context.Directory, "condition.tif");
            GeoRaster.Write(condition, grid, solved.Condition, "1", "LOS matrix condition number", token);
            foreach (var look in new[] { request.Ascending, request.Descending })
            {
                if (look.Incidence is { } incidence) ScalarBands.Inspect(incidence, token);
                if (look.Azimuth is { } azimuth) ScalarBands.Inspect(azimuth, token);
            }
            StudioJson.Save(metadata, solved.Report, replace: false, token);
            return [.. outputs, metadata, condition];
        });
    }

    private static DateOnly[] FusionDates(FusionRequest request, DateOnly[] asc, DateOnly[] desc)
    {
        if ((request.Dates == AcquisitionAxis.Selected) != (request.SelectedDates is { Length: > 0 }) ||
            request.SelectedDates is { } chosen && chosen.Distinct().Count() != chosen.Length)
            throw new ArgumentException("Provide unique target dates for a custom timeline.");
        IEnumerable<DateOnly> dates = request.Dates switch
        {
            AcquisitionAxis.Common => asc.Intersect(desc),
            AcquisitionAxis.Ascending => asc,
            AcquisitionAxis.Descending => desc,
            AcquisitionAxis.Union => asc.Union(desc),
            AcquisitionAxis.Selected => request.SelectedDates!,
            _ => throw new ArgumentException("Invalid timeline.")
        };
        bool InRange(DateOnly d) => d >= asc[0] && d >= desc[0] && d <= asc[^1] && d <= desc[^1];
        if (!InRange(request.ReferenceDate) || request.SelectedDates?.Any(d => !InRange(d)) == true)
            throw new DomainException("date_gap", "Extrapolation outside either track is not supported.");
        return dates.Where(InRange).Distinct().Order().ToArray();
    }

    // The component files must contain the zero plane. Only observations on the chosen axis enter the map.
    internal static Period FitPeriod(DateOnly[] selected, DateOnly[] stored, Period period)
    {
        var used = Displacement.IncludedDates(selected, period);
        return period with
        {
            Start = used[0],
            End = used[^1],
            Exclude = period.Measure == Measure.Velocity
                ? stored.Where(day => day >= used[0] && day <= used[^1]).Except(used).ToArray()
                : null
        };
    }

    private static (FusionReport Report, double[] Condition) SolveFusion(FusionRequest request, RasterGrid grid,
        RasterWindow window, AlignedTrack a, AlignedTrack b, DateOnly[] dates, Dataset asc, Dataset desc,
        TimeBracket[] upDates, TimeBracket[] downDates, CancellationToken token)
    {
        int n = checked(grid.Width * grid.Height), origin = Array.BinarySearch(dates, request.ReferenceDate);
        int Index(StudyPoint c) => (c.Row - window.Row) * grid.Width + c.Column - window.Column;
        var condition = new double[n];
        var solvable = new bool[n];
        double worst = 0;
        int good = 0, missing = 0, unstable = 0;
        for (int i = 0; i < n; i++)
        {
            if ((i & 4095) == 0) token.ThrowIfCancellationRequested();
            var ax = a.East[i]; var az = a.Up[i]; var bx = b.East[i]; var bz = b.Up[i];
            if (!double.IsFinite(ax + az + bx + bz)) { condition[i] = double.NaN; missing++; continue; }
            double sigma = .5 * (double.Hypot(ax + bz, az - bx) + double.Hypot(ax - bz, az + bx));
            double k = sigma * sigma / Math.Abs(ax * bz - az * bx);
            condition[i] = double.IsFinite(k) ? k : double.NaN;
            if (!double.IsFinite(k) || k > request.MaximumCondition || k >= Math.ScaleB(1, 51)) { unstable++; continue; }
            solvable[i] = true;
            worst = Math.Max(worst, k);
            good++;
        }
        if (good == 0) throw new DomainException("unsolvable_geometry", "No well-conditioned common geometry.");
        bool Use(StudyPoint p)
        {
            int i = Index(p);
            if (!solvable[i]) return false;
            for (int t = 0; t < dates.Length; t++, i += n)
                if (!double.IsFinite(a.Values[i]) || !double.IsFinite(b.Values[i])) return false;
            return true;
        }
        var valid = request.ReferenceCells.Where(Use).ToArray();
        if (valid.Length == 0)
            throw new DomainException("invalid_reference", "No common reference cell supports every target date.");
        var offsetsA = new double[dates.Length];
        var offsetsB = new double[dates.Length];
        for (int t = 0; t < dates.Length; t++)
        {
            token.ThrowIfCancellationRequested();
            foreach (var p in valid)
            {
                int i = t * n + Index(p);
                offsetsA[t] += a.Values[i] / valid.Length;
                offsetsB[t] += b.Values[i] / valid.Length;
            }
        }
        var counts = new int[dates.Length];
        for (int i = 0; i < n; i++)
        {
            if ((i & 2047) == 0) token.ThrowIfCancellationRequested();
            double ra = a.Values[origin * n + i] - offsetsA[origin];
            double rb = b.Values[origin * n + i] - offsetsB[origin];
            double det = a.East[i] * b.Up[i] - a.Up[i] * b.East[i];
            for (int t = 0; t < dates.Length; t++)
            {
                int k = t * n + i;
                double x = a.Values[k] - offsetsA[t] - ra, y = b.Values[k] - offsetsB[t] - rb;
                double east = (b.Up[i] * x - a.Up[i] * y) / det;
                double up = (a.East[i] * y - b.East[i] * x) / det;
                if (solvable[i] && double.IsFinite(east) && double.IsFinite(up))
                {
                    a.Values[k] = east;
                    b.Values[k] = up;
                    counts[t]++;
                }
                else a.Values[k] = b.Values[k] = double.NaN;
            }
        }
        var entries = new FusionEpoch[dates.Length];
        for (int i = 0; i < dates.Length; i++)
            entries[i] = new(dates[i], asc.Dates[upDates[i].Left], asc.Dates[upDates[i].Right],
                desc.Dates[downDates[i].Left], desc.Dates[downDates[i].Right], offsetsA[i], offsetsB[i], counts[i]);
        static ScalarBand? Redact(ScalarBand? band) => band is null ? null : band with { Path = "source:geometry" };
        static ViewingGeometry Safe(ViewingGeometry view) =>
            view with { Incidence = Redact(view.Incidence), Azimuth = Redact(view.Azimuth) };
        return (new(1, grid, request.ReferenceTrack, window, valid, request.ReferenceDate,
            request.ReferenceCells.Length, request.MaximumCondition, worst, good, missing, unstable, request.Bilinear,
            request.MaximumGapDays ?? 0, request.Margin, Safe(request.Ascending), Safe(request.Descending), entries), condition);
    }
}
