using System.Text;
using Studio.Gis;
using Studio.MintPy;
using Studio.Raster;
using Studio.Science;

namespace Studio.Backend;

public sealed partial class Studies
{
    public TerrainMesh TerrainPreview(TerrainSettings settings, CancellationToken token)
    {
        if (settings.Budget > TerrainSurface.PreviewVertices)
            throw new ArgumentException($"Preview at most {TerrainSurface.PreviewVertices} terrain samples.");
        return BuildSurface(settings, token);
    }

    public Task<JobRecord> StartAsync(TerrainRequest command)
    {
        if (command.Settings.Motion is { } motion && motion.ProjectId != command.ProjectId)
            throw new ArgumentException("Use observations belonging to the selected project.");
        return jobs.SubmitAsync(command.ProjectId, command.JobId, "analysis.terrain", command, context =>
        {
            var token = context.Token;
            context.Progress(new("terrain", "Sampling terrain and observation data.", 10));
            var mesh = BuildSurface(command.Settings, token);
            context.Progress(new("export", "Writing independent 3D and source measurements.", 85));
            var paths = ExportSurface(context, mesh);
            var overlay = command.Settings;
            if (overlay.Motion is { } timeSeries)
            {
                void Verify(Guid id)
                {
                    var data = store.Find(timeSeries.ProjectId, id);
                    MintPyReader.VerifySources(data.Sources, token);
                }
                Verify(timeSeries.DatasetId);
                if (timeSeries.EastDatasetId is Guid east) Verify(east);
            }
            if (overlay.Velocity != null) MintPyReader.VerifySources(overlay.Velocity.Sources, token);
            if (overlay.Band is { } band)
                GeoRaster.Visit(LocalPaths.Absolute(band.Path), (_, _) => { }, token, band.SourceVersion);
            Terrain.Inspect(command.Settings.Source, token);
            return Task.FromResult<IReadOnlyList<string>>(paths);
        });
    }

    public async Task<TerrainPart> TerrainPartAsync(TerrainLookup command, CancellationToken token)
    {
        var job = SpatialJob(command.ProjectId, command.JobId, "analysis.terrain");
        var report = await SpatialReport<TerrainReport>(job, "terrain.json", token);
        if ((uint)command.Index >= report.Parts) throw new ArgumentOutOfRangeException(nameof(command.Index));
        return await SpatialReport<TerrainPart>(job, PartName(command.Index), token);
    }

    private TerrainMesh BuildSurface(TerrainSettings settings, CancellationToken token)
    {
        if (settings.Budget is < 1 or > TerrainSurface.ExportVertices)
            throw new ArgumentException($"Choose between 1 and {TerrainSurface.ExportVertices} sampled cells.");
        if ((settings.Motion != null ? 1 : 0) + (settings.Velocity != null ? 1 : 0) + (settings.Band != null ? 1 : 0) > 1)
            throw new ArgumentException("Choose at most one observation source.");
        return Terrain.Visit(settings.Source, false, token, (info, read) =>
        {
            TerrainMesh Build(RasterGrid grid, TerrainOverlay? overlay, Action<TerrainSurface, RasterWindow>? collect)
            {
                var display = ResolveDisplay(settings.Display ?? new(), overlay);
                var area = settings.Window ?? new RasterWindow(0, 0, grid.Height, grid.Width);
                var surface = new TerrainSurface(grid, area, settings.Budget, overlay != null, overlay?.EastInput != null);
                using var sampler = new TerrainSampler(info, read, grid, settings.Sampling);
                foreach (var tile in SurfaceTiles(area))
                    surface.Collect(tile, sampler.Read(tile, token), surface.Heights, token);
                collect?.Invoke(surface, area);
                var frame = DistanceGeometryFor(grid);
                return surface.Build(info, overlay, settings.Sampling, display, frame.Epsg, frame.MetresPerUnit, token);
            }

            if (settings.Motion is { } motion)
            {
                var input = store.Find(motion.ProjectId, motion.DatasetId);
                var east = motion.EastDatasetId is Guid id ? store.Find(motion.ProjectId, id) : null;
                if (east != null && (input.Component != "up" || east.Component != "east" ||
                    east.Grid != input.Grid || !east.Dates.SequenceEqual(input.Dates) ||
                    east.Reference?.Date != input.Reference?.Date || east.Reference?.Row != input.Reference?.Row ||
                    east.Reference?.Column != input.Reference?.Column))
                    throw new DomainException("terrain_component_mismatch",
                        "Pair upward and eastward components with matching grids, dates and references.");
                var dates = Displacement.IncludedDates(input.Dates, motion.Period);
                var trace = new TerrainOverlay(input.Component, input.PositiveDirection,
                    motion.Period.Measure == Measure.Velocity ? "mm/year" : "mm",
                    dates[0], dates[^1], motion.Period, motion.RelativeTo, ReportInput(input),
                    east == null ? null : ReportInput(east),
                    east == null ? [SourceDigest(input)] : [SourceDigest(input), SourceDigest(east)]);
                return Build(input.Grid, trace, (mesh, area) =>
                {
                    CollectObservations(mesh, mesh.Motion!, area, input, motion, token);
                    if (east is null) return;
                    CollectObservations(mesh, mesh.East!, area, east, motion, token);
                    MintPyReader.VerifySources(input.Sources, token);
                });
            }
            TerrainMesh? result = null;
            if (settings.Velocity is { } rate)
            {
                var input = rate.Input with
                {
                    Path = LocalPaths.Absolute(rate.Input.Path),
                    MaskPath = rate.Input.MaskPath == null ? null : LocalPaths.Absolute(rate.Input.MaskPath),
                    CoherencePath = rate.Input.CoherencePath == null ? null : LocalPaths.Absolute(rate.Input.CoherencePath)
                };
                VelocityReader.VisitValues(input, rate.Sources, (metadata, readTile) =>
                {
                    var g = metadata.Grid;
                    if (g.Epsg == null && rate.ConfirmedEpsg == null)
                        throw new DomainException("terrain_crs_required", "Confirm the missing CRS before combining grids.");
                    var grid = metadata.Georeference(rate.ConfirmedEpsg, GeoRaster.CoordinateUnit);
                    var trace = new TerrainOverlay(metadata.Component, metadata.PositiveDirection, "mm/year",
                        metadata.Start, metadata.End, null, null, null, null,
                        rate.Sources.Select(file => file.Sha256!).ToArray(), metadata.CoherenceThreshold,
                        g.Epsg == null ? rate.ConfirmedEpsg : null);
                    result = Build(grid, trace, (mesh, area) =>
                    {
                        foreach (var tile in SurfaceTiles(area))
                        {
                            var values = readTile(tile).Span;
                            mesh.Collect(tile, values, mesh.Motion!, token);
                        }
                    });
                }, token, GeoRaster.CoordinateUnit);
            }
            else if (settings.Band is { } band)
            {
                if (string.IsNullOrWhiteSpace(band.SourceVersion))
                    throw new DomainException("terrain_inspection_required", "Inspect the selected GeoTIFF first.");
                GeoRaster.VisitBuffered(LocalPaths.Absolute(band.Path), RasterLimits.PreviewCells, (metadata, readTile) =>
                {
                    var (unit, scale) = BandScale(metadata.Unit, band.Quantity);
                    var trace = new TerrainOverlay("scalar", "source", unit, null, null,
                        null, null, null, null, [metadata.SourceVersion]);
                    result = Build(metadata.Grid, trace, (mesh, area) =>
                    {
                        foreach (var tile in SurfaceTiles(area))
                        {
                            var values = readTile(tile).Span;
                            for (int i = 0; i < values.Length; i++)
                            {
                                values[i] *= scale;
                                if (double.IsInfinity(values[i]))
                                    throw new InvalidDataException("Observation value out of range.");
                            }
                            mesh.Collect(tile, values, mesh.Motion!, token);
                        }
                    });
                }, token, band.SourceVersion);
            }
            else result = Build(info.Grid, null, null);
            return result ?? throw new InvalidDataException("No terrain samples available.");
        });
    }

    private static void CollectObservations(TerrainSurface mesh, double[] target, RasterWindow area, Dataset data,
        TerrainMotion motion, CancellationToken token)
    {
        int capacity = (int)Math.Max(1, RasterLimits.BlockBytes / (sizeof(double) * (long)data.Dates.Length + 2));
        if (area.Width == data.Grid.Width && area.Height == data.Grid.Height ||
            (long)area.Width * area.Height / capacity > RasterLimits.PreviewCells)
        {
            var reference = motion.RelativeTo;
            var basis = reference?.Point == null ? Unanchored(data, reference) : null;
            var whole = SourceWindow(data);
            Datasets.Scan(data, reference?.Point, point =>
                basis = new RelativeSeries(data.Dates, data.Component, point, reference?.Date), strip =>
            {
                int y = strip.Window.Row - whole.Row, x = strip.Window.Column - whole.Column;
                int top = Math.Max(y, area.Row), left = Math.Max(x, area.Column);
                int h = Math.Min(y + strip.Window.Height, area.Row + area.Height) - top;
                int w = Math.Min(x + strip.Window.Width, area.Column + area.Width) - left;
                if (w <= 0 || h <= 0) return;
                if (basis is null) throw new InvalidDataException("Missing displacement reference.");
                var field = Displacement.Observe(basis.ApplyToScanBlock(strip, token), motion.Period, token);
                if (w == strip.Grid.Width && h == strip.Grid.Height)
                    mesh.Collect(new(top, left, h, w), field.Values, target, token);
                else
                {
                    var cropped = new double[w * h];
                    for (int row = 0; row < h; row++)
                        Array.Copy(field.Values, (top - y + row) * strip.Grid.Width + left - x, cropped, row * w, w);
                    mesh.Collect(new(top, left, h, w), cropped, target, token);
                }
            }, token, null);
            return;
        }
        var tiles = SurfaceTiles(area, capacity).ToArray();
        VisitWithReference(data, motion.RelativeTo, tiles, (i, strip, basis) =>
        {
            var segment = basis.ApplyToScanBlock(strip, token);
            var field = Displacement.Observe(segment, motion.Period, token);
            mesh.Collect(tiles[i], field.Values, target, token);
        }, token);
    }

    private static IEnumerable<RasterWindow> SurfaceTiles(RasterWindow area, int capacity = RasterLimits.PreviewCells)
    {
        int width = Math.Min(area.Width, Math.Min(capacity, 256));
        int height = Math.Min(256, Math.Max(1, capacity / width));
        for (int row = 0; row < area.Height;)
        {
            int h = Math.Min(height, area.Height - row);
            for (int col = 0; col < area.Width;)
            {
                int w = Math.Min(width, area.Width - col);
                yield return new(area.Row + row, area.Column + col, h, w);
                col += w;
            }
            row += h;
        }
    }

    internal static TerrainDisplay ResolveDisplay(TerrainDisplay display, TerrainOverlay? overlay)
    {
        if (!Enum.IsDefined(display.Movement) || !double.IsFinite(display.HeightScale) ||
            !double.IsFinite(display.DisplacementScale) || display.HeightScale < 0 || display.DisplacementScale < 0)
            throw new ArgumentException("Use finite nonnegative display scales.");
        bool rate = overlay?.Unit == "mm/year";
        bool components = overlay?.Component is "up" or "east";
        var mode = display.Movement == TerrainMovement.Auto
            ? components && !rate ? TerrainMovement.Components : TerrainMovement.ColorOnly : display.Movement;
        if (mode != TerrainMovement.ColorOnly && (overlay == null || rate) ||
            mode == TerrainMovement.Components && !components ||
            mode == TerrainMovement.SignedLift && overlay?.EastInput != null)
            throw new DomainException("terrain_movement_invalid",
                "Rates can only color terrain. An east or up displacement is required for component offsets.");
        return display with { Movement = mode };
    }

    private static (string Unit, double Scale) BandScale(string sourceUnit, RasterQuantity quantity)
    {
        var declared = sourceUnit.Trim().ToLowerInvariant() switch
        {
            "" or "unknown" => RasterQuantity.Auto,
            "mm" => RasterQuantity.Millimetres,
            "cm" => RasterQuantity.Centimetres,
            "m" => RasterQuantity.Metres,
            "mm/yr" or "mm/year" => RasterQuantity.MillimetresPerYear,
            "cm/yr" or "cm/year" => RasterQuantity.CentimetresPerYear,
            "m/yr" or "m/year" => RasterQuantity.MetresPerYear,
            _ => throw new DomainException("terrain_unit_invalid", "Choose a displacement or velocity GeoTIFF.")
        };
        if (quantity == RasterQuantity.Auto) quantity = declared;
        if (declared != RasterQuantity.Auto && declared != quantity)
            throw new DomainException("terrain_unit_conflict", "The selected unit differs from the overlay definition.");
        return quantity switch
        {
            RasterQuantity.Millimetres => ("mm", 1),
            RasterQuantity.Centimetres => ("mm", 10),
            RasterQuantity.Metres => ("mm", 1000),
            RasterQuantity.MillimetresPerYear => ("mm/year", 1),
            RasterQuantity.CentimetresPerYear => ("mm/year", 10),
            RasterQuantity.MetresPerYear => ("mm/year", 1000),
            _ => throw new DomainException("terrain_unit_required", "Specify the velocity or displacement unit.")
        };
    }

    private static string PartName(int index) => FormattableString.Invariant($"mesh-{index:D3}.json");

    private static List<string> ExportSurface(JobContext context, TerrainMesh mesh)
    {
        var token = context.Token;
        var data = mesh.Data;
        var stats = mesh.Report.Stats;
        string obj = Path.Combine(context.Directory, "surface.obj");
        string csv = Path.Combine(context.Directory, "vertices.csv");
        using (var model = new StreamWriter(new FileStream(obj, FileMode.CreateNew, FileAccess.Write, FileShare.None),
            new UTF8Encoding(false)))
        using (var table = CsvFile(csv))
        {
            string field = mesh.Report.Overlay?.Unit == "mm/year" ? "rate_mm_year" : "displacement_mm";
            var offset = mesh.Report.Overlay?.Input?.Input.Window;
            var grid = mesh.Report.Grid;
            table.WriteLine($"vertex,row,column,source_row,source_column,epsg,x,y,display_x_m,display_y_m,display_z_m,height_m,{field},east_{field}");
            model.WriteLine("# SatSonar display coordinates in metres. See terrain.json for origin and display scales.");
            for (int i = 0; i < stats.Vertices; i++)
            {
                if ((i & 2047) == 0) token.ThrowIfCancellationRequested();
                double x = data.XyzMetres[3 * i], y = data.XyzMetres[3 * i + 1], z = data.XyzMetres[3 * i + 2];
                model.WriteLine(FormattableString.Invariant($"v {x:R} {y:R} {z:R}"));
                int row = data.Rows[i], col = data.Columns[i];
                double px = grid.XFirst + (col + .5) * grid.XStep, py = grid.YFirst + (row + .5) * grid.YStep;
                table.WriteLine(FormattableString.Invariant($"{i + 1},{row},{col},{row + (offset?.Row ?? 0)},{col + (offset?.Column ?? 0)},{grid.Epsg},{px:R},{py:R},{x:R},{y:R},{z:R},{data.ElevationMetres[i]:R},{data.Values?[i]:R},{data.EastValues?[i]:R}"));
            }
            for (int i = 0; i < data.Triangles.Length; i += 3)
            {
                if ((i & 4095) == 0) token.ThrowIfCancellationRequested();
                model.WriteLine(FormattableString.Invariant($"f {data.Triangles[i] + 1} {data.Triangles[i + 1] + 1} {data.Triangles[i + 2] + 1}"));
            }
            foreach (int id in data.Isolated)
            {
                token.ThrowIfCancellationRequested();
                model.WriteLine(FormattableString.Invariant($"p {id + 1}"));
            }
        }
        var outputs = new List<string> { obj, csv };
        for (int i = 0; i < mesh.Report.Parts; i++)
        {
            token.ThrowIfCancellationRequested();
            int start = i * TerrainSurface.VerticesPerPart;
            int first = Math.Min(start, stats.Vertices), last = Math.Min(start + TerrainSurface.VerticesPerPart, stats.Vertices);
            int face = Math.Min(2 * start, stats.Triangles), endFace = Math.Min(2 * (start + TerrainSurface.VerticesPerPart), stats.Triangles);
            int point = Math.Min(start, stats.Isolated), endPoint = Math.Min(start + TerrainSurface.VerticesPerPart, stats.Isolated);
            var part = new TerrainPart(i, first, face, point, data.Rows[first..last], data.Columns[first..last],
                data.XyzMetres[(3 * first)..(3 * last)], data.ElevationMetres[first..last], data.Values?[first..last],
                data.EastValues?[first..last], data.Triangles[(3 * face)..(3 * endFace)], data.Isolated[point..endPoint]);
            string file = Path.Combine(context.Directory, PartName(i));
            StudioJson.Save(file, part, false);
            outputs.Add(file);
        }
        var report = Path.Combine(context.Directory, "terrain.json");
        StudioJson.Save(report, mesh.Report, false);
        outputs.Add(report);
        return outputs;
    }
}
