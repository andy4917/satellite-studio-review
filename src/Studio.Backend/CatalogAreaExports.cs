using NetTopologySuite.Geometries;
using Studio.Catalog;
using Studio.Gis;
using Studio.MintPy;
using Studio.Raster;

namespace Studio.Backend;

public sealed record CatalogAreaExport(Guid ProjectId, Guid JobId, CatalogAreaKey Area, string[] Products);
public sealed record NativeExtent(double Left, double Bottom, double Right, double Top);

public sealed record CatalogAreaReport(int Schema, Guid AreaId, long Revision, SearchRectangle Requested,
    NativeExtent Projected, NativeExtent Common, bool Clipped, RasterGrid Grid, Studio.Gis.GeoBounds Actual,
    int Pairs, int Rasters, string[] OmittedRadarLayers, int Components, bool HasDem, bool OrbitKnown);

/// <summary>Snap inward inside the requested envelope clipped to all products' common native lattice.</summary>
public sealed class CatalogAreaExports(CatalogAreas areas, Jobs jobs)
{
    public Task<JobRecord> ExportAsync(CatalogAreaExport request)
    {
        var area = areas.Get(request.Area);
        if (area.Rectangle is null) throw new DomainException("area_rectangle", "Save a WGS84 rectangle to export a native window.");
        if (request.Products.Length == 0 || request.Products.Any(string.IsNullOrWhiteSpace))
            throw new ArgumentException("Select one or more HyP3 ZIPs or extracted products.");
        var paths = request.Products.Select(LocalPaths.Absolute).ToArray();
        if (paths.Distinct(StringComparer.OrdinalIgnoreCase).Count() != paths.Length)
            throw new ArgumentException("Select distinct products.");
        return jobs.SubmitAsync(request.ProjectId, request.JobId, "catalog.areaExport", request,
            context => Task.FromResult(Export(context, area, paths)));
    }

    private static IReadOnlyList<string> Export(JobContext context, CatalogArea area, string[] paths)
    {
        var token = context.Token;
        if (paths.Any(path => LocalPaths.Within(context.Directory, path)))
            throw new ArgumentException("Keep the output outside the source products.");
        using var staging = new AreaProducts(context.Directory);
        var products = new List<AreaProduct>();
        var names = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        var pairs = new HashSet<(DateOnly, DateOnly)>();
        foreach (var path in paths)
        {
            token.ThrowIfCancellationRequested();
            context.Progress(new("inspecting", "Checking product identity and grids.", 25 * products.Count / paths.Length));
            var product = staging.Inspect(path, token);
            if (products.Count > 0 && (products[0].Key != product.Key ||
                product.Key.Kind == "scene" && !product.Key.Orbit.HasValue))
                throw new DomainException("area_products", "The products do not share a verified orbit, direction, swath and polarization.");
            if (!names.Add(product.Stem) || !pairs.Add(product.Start < product.End
                    ? (product.Start, product.End) : (product.End, product.Start)))
                throw new DomainException("area_products", "A pair is present more than once.");
            products.Add(product);
        }

        var layers = products.SelectMany(p => p.Layers).ToArray();
        var grids = layers.Select(layer => layer.Source.Grid).ToArray();
        var (grid, projected, common, clipped) = Intersection(area.Rectangle!, grids);
        var report = new CatalogAreaReport(1, area.AreaId, area.Revision, area.Rectangle!, projected, common,
            clipped, grid, GeoRaster.Bounds(grid), products.Count, layers.Length,
            products.SelectMany(p => p.Omitted).ToArray(), Components(pairs), products.Any(p => p.HasDem),
            products[0].Key.Orbit.HasValue);
        var results = new List<string>();
        int done = 0;
        foreach (var product in products)
        {
            string folder = Path.Combine(staging.Output, product.Stem);
            Workspace.EnsureDirectory(folder);
            foreach (var note in product.Notes)
            {
                string target = Path.Combine(folder, note.Key);
                using var file = File.Open(target, FileMode.CreateNew, FileAccess.Write, FileShare.None);
                file.Write(note.Value);
                results.Add(target);
            }
            foreach (var layer in product.Layers)
            {
                token.ThrowIfCancellationRequested();
                context.Progress(new("cropping", "Copying an aligned window.", 25 + 70 * done / layers.Length));
                var source = layer.Source.Grid;
                int x = Nearest((grid.XFirst - source.XFirst) / source.XStep);
                int y = Nearest((grid.YFirst - source.YFirst) / source.YStep);
                var window = new RasterWindow(y, x, grid.Height, grid.Width);
                string target = Path.Combine(folder, layer.Name);
                GeoRaster.Crop(layer.Path, layer.Source, window, target, layer.Phase, token);
                results.Add(target);
                done++;
            }
        }
        var metadata = Path.Combine(staging.Output, "aoi-export.json");
        StudioJson.Save(metadata, report, replace: false);
        results.Add(metadata);
        token.ThrowIfCancellationRequested();
        return staging.Publish(results);
    }

    private static (RasterGrid Grid, NativeExtent Requested, NativeExtent Common, bool Clipped)
        Intersection(SearchRectangle area, RasterGrid[] grids)
    {
        var reference = grids[0];
        double x = reference.XFirst, y = reference.YFirst, dx = reference.XStep, dy = reference.YStep;
        foreach (var grid in grids)
        {
            if (grid.Epsg != reference.Epsg || grid.XStep != dx || grid.YStep != dy) throw GridError();
            _ = Nearest((grid.XFirst - x) / dx);
            _ = Nearest((grid.YFirst - y) / dy);
        }

        var common = new NativeExtent(grids.Max(g => g.XFirst), grids.Max(g => g.YFirst + g.Height * dy),
            grids.Min(g => g.XFirst + g.Width * dx), grids.Min(g => g.YFirst));
        if (common.Left >= common.Right || common.Bottom >= common.Top) throw NoCoverage();
        var corners = GeoRaster.ProjectBoundary(new(area.West, area.South, area.East, area.North), reference.Epsg);
        var factory = new GeometryFactory(new PrecisionModel(), reference.Epsg);
        var shape = factory.CreatePolygon(corners.Select(c => new Coordinate(c.X, c.Y)).ToArray());
        if (!shape.IsValid || shape.IsEmpty) throw new InvalidDataException("Invalid projected rectangle.");
        var envelope = shape.EnvelopeInternal;
        var projected = new NativeExtent(envelope.MinX, envelope.MinY, envelope.MaxX, envelope.MaxY);
        var coverage = factory.ToGeometry(new Envelope(common.Left, common.Right, common.Bottom, common.Top));
        Geometry inside;
        try { inside = coverage.Intersection(shape); }
        catch (TopologyException) { throw NoCoverage(); }
        if (inside.IsEmpty || inside.Area <= 0) throw NoCoverage();
        var limit = inside.EnvelopeInternal;
        const double edgeTolerance = 1e-7;
        int left = checked((int)Math.Ceiling((limit.MinX - x) / dx - edgeTolerance));
        int top = checked((int)Math.Ceiling((limit.MaxY - y) / dy - edgeTolerance));
        int right = checked((int)Math.Floor((limit.MaxX - x) / dx + edgeTolerance));
        int bottom = checked((int)Math.Floor((limit.MinY - y) / dy + edgeTolerance));
        if (left >= right || top >= bottom) throw NoCoverage();
        var actual = new RasterGrid(bottom - top, right - left, reference.Epsg, x + left * dx, y + top * dy, dx, dy);
        return (actual, projected, common, !coverage.EnvelopeInternal.Covers(envelope));
    }

    private static int Nearest(double value)
    {
        var n = Math.Round(value);
        if (!double.IsFinite(n) || n < int.MinValue || n > int.MaxValue || Math.Abs(n - value) > 1e-7)
            throw GridError();
        return (int)n;
    }

    private static int Components(IEnumerable<(DateOnly A, DateOnly B)> pairs)
    {
        Dictionary<DateOnly, List<DateOnly>> links = [];
        foreach (var (a, b) in pairs)
        {
            if (!links.ContainsKey(a)) links[a] = [];
            if (!links.ContainsKey(b)) links[b] = [];
            links[a].Add(b);
            links[b].Add(a);
        }
        var seen = new HashSet<DateOnly>();
        int count = 0;
        foreach (var date in links.Keys)
        {
            if (!seen.Add(date)) continue;
            count++;
            var pending = new Stack<DateOnly>();
            pending.Push(date);
            while (pending.TryPop(out var current))
                foreach (var adjacent in links[current])
                    if (seen.Add(adjacent)) pending.Push(adjacent);
        }
        return count;
    }

    private static DomainException GridError() =>
        new("area_grid", "The products do not share native pixel spacing, CRS and alignment.");

    private static DomainException NoCoverage() =>
        new("area_coverage", "The shared area must contain at least one complete pixel.");
}
