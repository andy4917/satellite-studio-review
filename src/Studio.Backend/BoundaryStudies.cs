using System.Text.Json;
using Studio.Gis;
using Studio.Raster;
using Studio.Regions;
using Studio.Science;

namespace Studio.Backend;

public sealed record SpatialConditions(StudyReference? RelativeTo = null, DateOnly[]? Exclude = null);
public sealed record BoundaryRequest(Guid ProjectId, Guid JobId, Guid DatasetId, BoundaryStroke[] Strokes,
    Guid? ParentJobId = null, bool RepairDiagonals = false, Dictionary<int, string>? Names = null);

/// <summary>The boundary band is -1 for a painted wall, 0 outside support or a positive block identifier.</summary>
public sealed record BoundaryReport(int Schema, Dataset Input, string GridFingerprint, Guid? ParentJobId,
    BoundaryBlock[] Blocks, int NextId, int Painted, int Repaired);
public sealed record SpatialWindow(Guid ProjectId, Guid JobId, RasterWindow Window);
public sealed record BoundaryTile(RasterWindow Window, int[] Labels);

public sealed partial class Studies
{
    private const string BoundaryBand = "boundaries.tif";

    public Task<JobRecord> StartAsync(BoundaryRequest command)
    {
        var input = store.Find(command.ProjectId, command.DatasetId);
        RequireNewJob(command.JobId, command.ParentJobId);
        return jobs.SubmitAsync(command.ProjectId, command.JobId, "analysis.boundaries", command, async context =>
        {
            var token = context.Token;
            var grid = input.Grid;
            int count = SpatialCells(grid, 16);
            var previous = command.ParentJobId is Guid prior
                ? await LoadBoundaries(command.ProjectId, prior, input, token) : null;
            var valid = new bool[count];
            context.Progress(new("read", "Checking the grid and the acquisition masks.", 10));
            VisitSpatial(input, token, (strip, offset) =>
            {
                for (int i = 0; i < strip.Network.Length; i++)
                {
                    if ((i & 4095) == 0) token.ThrowIfCancellationRequested();
                    if (strip.Network[i] is NetworkStatus.Missing or NetworkStatus.Disconnected) continue;
                    for (int k = i; k < strip.ValuesMeters.Length; k += strip.Network.Length)
                        if (double.IsFinite(strip.ValuesMeters[k])) { valid[offset + i] = true; break; }
                }
            });

            context.Progress(new("boundaries", "Identifying enclosed cells.", 50));
            var layer = Boundaries.Edit(grid.Width, grid.Height, valid, previous, command.Strokes,
                command.RepairDiagonals, command.Names, token);
            context.Progress(new("export", "Saving the edited boundary and block labels.", 85));
            string path = Path.Combine(context.Directory, BoundaryBand);
            GeoRaster.WriteIntegers(path, grid, layer.Labels,
                "Boundary cells (-1 = painted, 0 = outside, positive = block)", token);
            var report = new BoundaryReport(1, ReportInput(input), SpatialFingerprint(input), command.ParentJobId,
                layer.Blocks, layer.NextId, layer.Labels.Count(v => v == Boundaries.Wall), layer.Repaired);
            string json = Path.Combine(context.Directory, "boundaries.json");
            StudioJson.Save(json, report, replace: false);
            MintPyReader.VerifySources(input.Sources, token);
            return [json, path];
        });
    }

    public async Task<BoundaryTile> BoundaryWindowAsync(SpatialWindow request, CancellationToken token)
    {
        RasterLimits.ValidatePreview([request.Window]);
        var record = SpatialJob(request.ProjectId, request.JobId, "analysis.boundaries");
        var report = await SpatialReport<BoundaryReport>(record, "boundaries.json", token);
        await using var file = await jobs.OpenVerifiedOutputAsync(record, BoundaryBand, token);
        var tile = GeoRaster.ReadWindow(file.Name, request.Window, token);
        if (tile.Source.Grid != report.Input.Grid) throw GridChanged();
        return new(request.Window, Array.ConvertAll(tile.Values, BoundaryLabel));
    }

    private async Task<BoundaryLayer> LoadBoundaries(Guid project, Guid jobId, Dataset input, CancellationToken token)
    {
        var record = SpatialJob(project, jobId, "analysis.boundaries");
        var report = await SpatialReport<BoundaryReport>(record, "boundaries.json", token);
        if (report.Schema != 1 || report.GridFingerprint != SpatialFingerprint(input) || report.Input.Grid != input.Grid)
            throw GridChanged();
        int[] labels = new int[SpatialCells(input.Grid, 4)];
        var sizes = new Dictionary<int, int>();
        foreach (var item in report.Blocks)
            if (item.Block <= 0 || item.Block >= report.NextId || item.Cells <= 0 ||
                !sizes.TryAdd(item.Block, item.Cells))
                throw new InvalidDataException("Invalid boundary metadata.");
        int walls = 0;
        await using var file = await jobs.OpenVerifiedOutputAsync(record, BoundaryBand, token);
        VisitSpatialBand(file.Name, input.Grid, token, (index, value) =>
        {
            int label = BoundaryLabel(value);
            if (label == Boundaries.Wall) walls++;
            else if (label > 0)
            {
                if (!sizes.TryGetValue(label, out int remaining) || remaining == 0)
                    throw new InvalidDataException("The saved boundary differs from its region counts.");
                sizes[label] = remaining - 1;
            }
            labels[index] = label;
        });
        if (walls != report.Painted || sizes.Values.Any(size => size != 0))
            throw new InvalidDataException("The saved boundary differs from its region counts.");
        return new(labels, report.Blocks, report.NextId, report.Repaired);
    }

    private static int BoundaryLabel(double? value) =>
        value is double n && n >= Boundaries.Wall && n <= int.MaxValue && n == Math.Truncate(n)
            ? (int)n : throw new InvalidDataException("Invalid boundary value.");

    private async Task<int[]> SpatialSectors(Guid project, Dataset input, Guid? boundaryJobId, int[]? supplied,
        int[]? selected, CancellationToken token)
    {
        int count = SpatialCells(input.Grid, 4);
        int[] sectors;
        if (boundaryJobId is Guid source)
        {
            if (supplied is not null)
                throw new ArgumentException("Choose saved boundaries or an inline block grid.");
            var layer = await LoadBoundaries(project, source, input, token);
            sectors = layer.Labels;
        }
        else
        {
            if (supplied != null && supplied.Length != count)
                throw new ArgumentException("Supply one block ID per cell.");
            sectors = supplied is null ? new int[count] : [.. supplied];
            if (supplied is null) Array.Fill(sectors, 1);
        }
        var filter = selected?.ToHashSet();
        if (selected != null && (filter!.Count == 0 || filter.Count != selected.Length || filter.Any(b => b <= 0)))
            throw new ArgumentException("Choose distinct positive block IDs.");
        var seen = new HashSet<int>();
        bool any = false;
        for (int i = 0; i < count; i++)
        {
            if ((i & 8191) == 0) token.ThrowIfCancellationRequested();
            int sector = sectors[i];
            if (sector < 0 && supplied is not null)
                throw new ArgumentException("Use zero for exclusions and positive block IDs for selected cells.");
            if (sector <= 0 || filter != null && !filter.Contains(sector)) sectors[i] = 0;
            else
            {
                any = true;
                if (filter != null) seen.Add(sector);
            }
        }
        if (!any || filter != null && seen.Count != filter.Count)
            throw new DomainException("empty_region", "Choose existing regions with at least one supported cell.");
        return sectors;
    }

    private static void RequireNewJob(Guid job, Guid? parent)
    {
        if (parent is null) return;
        Workspace.RequireId(parent.Value);
        if (job == parent.Value) throw new ArgumentException("Use a new job ID.");
    }

    private static int SpatialCells(RasterGrid grid, long bytesPerCell, long limit = MaxDerivedBytes)
    {
        long cells = (long)grid.Height * grid.Width;
        if (cells <= 0 || cells > Array.MaxLength || limit <= 0 || limit > MaxDerivedBytes ||
            cells > limit / bytesPerCell)
            throw new DomainException("raster_memory_limit", "Reduce the area or the number of temporal intervals.");
        return (int)cells;
    }

    private static string SpatialFingerprint(Dataset input)
    {
        var report = ReportInput(input);
        return Hash(JsonSerializer.SerializeToUtf8Bytes(new
        {
            report.Grid,
            Window = SourceWindow(report),
            report.Dates,
            report.Component,
            report.SourceUnit,
            report.Reference,
            report.Sources,
            report.Input.Path,
            report.Input.MaskPath,
            report.Input.CoherencePath,
            report.Input.CoherenceThreshold,
            report.Input.Dataset
        }, StudioJson.Options));
    }

    private static DomainException GridChanged() =>
        new("spatial_grid_mismatch", "Use boundaries and results from the same source, window and quality filters.");

    private JobRecord SpatialJob(Guid project, Guid id, string process)
    {
        var record = jobs.Get(project, id);
        if (record.Process != process) throw new ArgumentException($"Select a completed {process} job.");
        if (record.Status != JobStatus.Successful)
            throw new DomainException("result_unavailable", "Select a successful job.");
        return record;
    }

    private async Task<T> SpatialReport<T>(JobRecord job, string name, CancellationToken token)
    {
        await using var file = await jobs.OpenVerifiedOutputAsync(job, name, token);
        return StudioJson.Read<T>(file);
    }

    private static (DateOnly[] Dates, RegionScan Scan) SelectedSeries<T>(
        Dataset input, SpatialConditions? conditions, T[] mask, CancellationToken token) where T : struct, IEquatable<T>
    {
        token.ThrowIfCancellationRequested();
        int width = input.Grid.Width;
        if (mask.LongLength != (long)width * input.Grid.Height) throw GridChanged();
        var rows = RegionRows.Cover(mask, width);
        var source = SpatialSeries(input, conditions, token, rows);
        if (rows is null || rows.Row == 0) return source;
        int origin = checked(rows.Row * width);
        return (source.Dates, visit => source.Scan((strip, offset) => visit(strip, checked(origin + offset))));
    }

    private static (DateOnly[] Dates, RegionScan Scan) SpatialSeries(
        Dataset input, SpatialConditions? conditions, CancellationToken token, RasterWindow? area = null)
    {
        var basis = conditions?.RelativeTo;
        var excludes = conditions?.Exclude ?? [];
        var omitted = excludes.ToHashSet();
        if (omitted.Count != excludes.Length || omitted.Any(d => Array.BinarySearch(input.Dates, d) < 0) ||
            basis?.Date is DateOnly origin && omitted.Contains(origin))
            throw new ArgumentException("Exclude distinct acquisition dates other than the reference date.");
        int[]? indices = omitted.Count == 0 ? null :
            Enumerable.Range(0, input.Dates.Length).Where(i => !omitted.Contains(input.Dates[i])).ToArray();
        DateOnly[] dates = indices is null ? input.Dates : Array.ConvertAll(indices, i => input.Dates[i]);
        if (dates.Length < 2) throw new ArgumentException("Keep at least two acquisition dates.");
        void Scan(Action<RasterSeries, int> consume)
        {
            RelativeSeries? transform = basis is null || basis.Point != null ? null : Unanchored(input, basis);
            double[]? values = null;
            VisitSpatial(input, token, (strip, offset) =>
            {
                var samples = transform?.ApplyToScanBlock(strip, token) ?? strip;
                if (indices != null)
                {
                    int size = samples.Network.Length;
                    int length = checked(size * indices.Length);
                    if (values?.Length != length) values = GC.AllocateUninitializedArray<double>(length);
                    for (int i = 0; i < indices.Length; i++)
                        Array.Copy(samples.ValuesMeters, indices[i] * size, values, i * size, size);
                    samples = samples with { Dates = dates, ValuesMeters = values };
                }
                consume(samples, offset);
            }, basis?.Point, point => transform = new RelativeSeries(input.Dates, input.Component, point, basis?.Date), area);
        }
        return (dates, Scan);
    }

    private static void VisitSpatial(Dataset input, CancellationToken token, Action<RasterSeries, int> consume,
        StudyPoint? reference = null, Action<RasterSeries>? setReference = null, RasterWindow? window = null)
    {
        int offset = 0;
        var area = SourceWindow(input);
        if (window is not null)
        {
            if (!window.Fits(area.Height, area.Width)) throw new ArgumentOutOfRangeException(nameof(window));
            area = window with { Row = area.Row + window.Row, Column = area.Column + window.Column };
        }
        Datasets.Scan(input, reference, setReference ?? (_ => { }), strip =>
        {
            var tile = strip.Window;
            if (tile.Row != area.Row + offset / area.Width || tile.Column != area.Column + offset % area.Width ||
                (tile.Height > 1 && tile.Width != area.Width) || tile.Width != strip.Grid.Width)
                throw GridChanged();
            consume(strip, offset);
            offset = checked(offset + strip.Network.Length);
        }, token, null, window);
        if (offset != (long)area.Width * area.Height) throw GridChanged();
    }

    private static void VisitSpatialBand(string path, RasterGrid grid, CancellationToken token, Action<int, double?> visit)
    {
        const int side = 512;
        for (int row = 0; row < grid.Height; row += side)
            for (int col = 0; col < grid.Width; col += side)
            {
                int width = Math.Min(side, grid.Width - col);
                var tile = GeoRaster.ReadWindow(path, new(row, col, Math.Min(side, grid.Height - row), width), token);
                if (tile.Source.Grid != grid) throw GridChanged();
                for (int i = 0; i < tile.Values.Length; i++)
                    visit((row + i / width) * grid.Width + col + i % width, tile.Values[i]);
            }
    }
}
