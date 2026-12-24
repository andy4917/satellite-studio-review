using Studio.Gis;
using Studio.MintPy;
using Studio.Raster;

namespace Studio.Backend;

public sealed record ScalarBand(string Path, string? Dataset = null, string? SourceVersion = null, string? Unit = null);
public sealed record ScalarInfo(RasterGrid Grid, string? Unit, string Version, string? Dataset);
public sealed record BandSelection(ScalarBand Band, RasterWindow Window);
public sealed record ScalarTile(ScalarInfo Source, RasterWindow Window, double?[] Values);

public static class ScalarBands
{
    public static ScalarInfo Inspect(ScalarBand input, CancellationToken token)
    {
        ScalarInfo? info = null;
        Visit(input, (meta, _) => info = meta, token);
        return info!;
    }

    public static ScalarTile Read(BandSelection selection, CancellationToken token)
    {
        ScalarTile? result = null;
        Visit(selection.Band, (info, read) =>
        {
            var values = read(selection.Window);
            result = new(info, selection.Window, Array.ConvertAll<double, double?>(values, value =>
                double.IsFinite(value) ? value : null));
        }, token);
        return result!;
    }

    public static void Visit(ScalarBand input, Action<ScalarInfo, Func<RasterWindow, double[]>> consume,
        CancellationToken token)
    {
        var path = LocalPaths.Absolute(input.Path);
        if (Path.GetExtension(path).ToLowerInvariant() is ".tif" or ".tiff")
        {
            if (input.Dataset is not null) throw new ArgumentException("A GeoTIFF has one raster band.");
            GeoRaster.Visit(path, (info, read) =>
                consume(new(info.Grid, Unit(info.Unit, input.Unit), info.SourceVersion, null), read),
                token, input.SourceVersion);
        }
        else
        {
            if (string.IsNullOrWhiteSpace(input.Dataset))
                throw new ArgumentException("Declare the HDF5 dataset containing this plane.");
            PlaneReader.Visit(path, input.Dataset, (info, read) =>
                consume(new(info.Grid, Unit(info.Unit, input.Unit), info.Sha256, info.Dataset), read),
                token, GeoRaster.CoordinateUnit, input.SourceVersion);
        }
    }

    private static string? Unit(string? actual, string? requested)
    {
        static string? Canonical(string? name) => name?.Trim().ToLowerInvariant() switch
        {
            null or "" => null,
            "degree" or "degrees" or "deg" or "°" => "deg",
            "radian" or "radians" or "rad" => "rad",
            "meter" or "meters" or "metre" or "metres" => "m",
            var other => other
        };
        var declared = Canonical(actual);
        var supplied = Canonical(requested);
        if (declared is not null && supplied is not null && declared != supplied)
            throw new DomainException("unit_conflict", "The requested unit conflicts with the source metadata.");
        return declared ?? supplied;
    }

    internal static (double[] Degrees, string Version) Angles(ScalarBand band, Dataset data,
        IReadOnlyList<RasterWindow> areas, CancellationToken token)
    {
        if (string.IsNullOrWhiteSpace(band.SourceVersion))
            throw new ArgumentException("Inspect the angle band and supply its source version.");
        var values = new double[checked((int)areas.Sum(a => (long)a.Height * a.Width))];
        Visit(band, (info, read) =>
        {
            var grid = data.Grid;
            var layer = info.Grid;
            var region = data.Input.Window;
            int row = grid == layer ? 0 : region?.Row ?? 0;
            int col = grid == layer ? 0 : region?.Column ?? 0;
            if (grid.Epsg != layer.Epsg || grid.XStep != layer.XStep || grid.YStep != layer.YStep ||
                !RasterGrid.SameOrigin(layer.XFirst, layer.XStep, 0, col, grid.XFirst) ||
                !RasterGrid.SameOrigin(layer.YFirst, layer.YStep, 0, row, grid.YFirst) ||
                !(new RasterWindow(row, col, grid.Height, grid.Width)).Fits(layer.Height, layer.Width) ||
                (region is null && (grid.Height != layer.Height || grid.Width != layer.Width)))
                throw new DomainException("geometry_grid", "The geometry and observation grids are not aligned.");
            double scale = info.Unit switch
            {
                "deg" => 1, "rad" => 180 / Math.PI,
                _ => throw new DomainException("geometry_unit", "Declare degrees or radians for each angle layer.")
            };
            int offset = 0;
            foreach (var area in areas)
            {
                if (!area.Fits(grid.Height, grid.Width)) throw new ArgumentOutOfRangeException(nameof(areas));
                int across = Math.Min(GeoRaster.MaxWindowPixels, area.Width);
                int rows = Math.Max(1, GeoRaster.MaxWindowPixels / across);
                for (int y = 0; y < area.Height; y += rows)
                    for (int x = 0; x < area.Width; x += across)
                    {
                        var tile = new RasterWindow(row + area.Row + y, col + area.Column + x,
                            Math.Min(rows, area.Height - y), Math.Min(across, area.Width - x));
                        foreach (double sample in read(tile)) values[offset++] = sample * scale;
                    }
            }
        }, token);
        return (values, band.SourceVersion);
    }
}
