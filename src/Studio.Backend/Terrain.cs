using Studio.Gis;
using Studio.MintPy;
using Studio.Raster;

namespace Studio.Backend;

public enum TerrainProduct { Local, AsterGdemV3 }
public enum ElevationUnit { Auto, Metres, Feet, UsSurveyFeet, Centimetres, Millimetres }
public enum TerrainDatum { Unspecified, Egm96, Wgs84Ellipsoid, Local, Egm2008 }
public enum TerrainSampling { Bilinear, Nearest }

public sealed record TerrainInput(string Path, string? Dataset = null, TerrainProduct Product = TerrainProduct.Local,
    ElevationUnit Unit = ElevationUnit.Auto, TerrainDatum VerticalDatum = TerrainDatum.Unspecified,
    string? SourceVersion = null);
public sealed record TerrainInfo(RasterGrid Grid, string SourceVersion, string Format, TerrainProduct Product,
    ElevationUnit Unit, double? MetresPerUnit, TerrainDatum VerticalDatum, string? DatasetSha256);
public sealed record TerrainWindow(TerrainInput Source, RasterWindow Window, RasterGrid? Target = null,
    TerrainSampling Sampling = TerrainSampling.Bilinear);
public sealed record TerrainTile(TerrainInfo Source, RasterGrid Target, RasterWindow Window, TerrainSampling Sampling,
    double?[] ElevationMetres);

/// <summary>All sampling is confined to a checked DEM lease. The target raster is never modified.</summary>
public static class Terrain
{
    public static TerrainInfo Inspect(TerrainInput source, CancellationToken token = default) =>
        Visit(source, true, token, (info, _) => info);

    public static TerrainTile Read(TerrainWindow request, CancellationToken token = default)
    {
        RasterLimits.ValidatePreview([request.Window]);
        return Visit(request.Source, false, token, (info, read) =>
        {
            var target = request.Target ?? info.Grid;
            if (!request.Window.Fits(target.Height, target.Width)) throw new ArgumentOutOfRangeException(nameof(request));
            using var sampler = new TerrainSampler(info, read, target, request.Sampling);
            var values = sampler.Read(request.Window, token);
            return new TerrainTile(info, target, request.Window, request.Sampling,
                Array.ConvertAll(values, v => double.IsFinite(v) ? (double?)v : null));
        });
    }

    internal static T Visit<T>(TerrainInput source, bool inspect, CancellationToken token,
        Func<TerrainInfo, Func<RasterWindow, double[]>, T> consume) where T : class
    {
        string path = LocalPaths.Absolute(source.Path);
        string filename = Path.GetFileNameWithoutExtension(path);
        if (filename.StartsWith("ASTGTMV003_", StringComparison.OrdinalIgnoreCase) &&
            filename.EndsWith("_num", StringComparison.OrdinalIgnoreCase))
            throw new DomainException("aster_dem_invalid", "Select the elevation DEM instead of the source-count band.");
        if (!inspect && string.IsNullOrWhiteSpace(source.SourceVersion))
            throw new DomainException("terrain_inspection_required", "Inspect the selected elevation source first.");
        if (!Enum.IsDefined(source.Product) || !Enum.IsDefined(source.Unit) || !Enum.IsDefined(source.VerticalDatum))
            throw new ArgumentException("Choose a valid terrain type, elevation unit and vertical reference.");
        T? result = null;
        void Use(RasterGrid grid, string version, string? declared, string? dataset, Func<RasterWindow, double[]> read)
        {
            var datum = source.VerticalDatum;
            var unit = ParseUnit(declared);
            if (source.Product == TerrainProduct.AsterGdemV3)
            {
                if (grid.Epsg != 4326 || dataset != null ||
                    datum is not (TerrainDatum.Egm96 or TerrainDatum.Unspecified) ||
                    unit is not (ElevationUnit.Metres or ElevationUnit.Auto))
                    throw new DomainException("aster_dem_invalid", "Use an ASTER GDEM V003 elevation GeoTIFF in WGS84.");
                datum = TerrainDatum.Egm96;
                unit = ElevationUnit.Metres;
            }
            if (unit != ElevationUnit.Auto && source.Unit != ElevationUnit.Auto && unit != source.Unit)
                throw new DomainException("terrain_unit_conflict", "The selected unit differs from the DEM definition.");
            if (unit == ElevationUnit.Auto) unit = source.Unit;
            double? factor = unit switch
            {
                ElevationUnit.Metres => 1,
                ElevationUnit.Feet => 0.3048,
                ElevationUnit.UsSurveyFeet => 1200d / 3937,
                ElevationUnit.Centimetres => 0.01,
                ElevationUnit.Millimetres => 0.001,
                _ => null
            };
            if (!inspect && factor == null)
                throw new DomainException("terrain_unit_required", "Specify the DEM elevation unit before sampling.");
            var info = new TerrainInfo(grid, version, dataset == null ? "GeoTIFF" : "HDF5",
                source.Product, unit, factor, datum, dataset == null ? null : Convert.ToHexStringLower(
                    System.Security.Cryptography.SHA256.HashData(System.Text.Encoding.UTF8.GetBytes(dataset))));
            result = consume(info, read);
        }
        switch (Path.GetExtension(path).ToLowerInvariant())
        {
            case ".tif":
            case ".tiff":
                if (source.Dataset != null) throw new ArgumentException("Specify a dataset only for HDF5.");
                GeoRaster.Visit(path, (info, read) => Use(info.Grid, info.SourceVersion, info.Unit, null, read),
                    token, source.SourceVersion);
                break;
            case ".h5":
            case ".he5":
            case ".hdf5":
                PlaneReader.Visit(path, source.Dataset ?? "height",
                    (plane, read) => Use(plane.Grid, plane.Sha256, plane.Unit, plane.Dataset, read),
                    token, GeoRaster.CoordinateUnit, source.SourceVersion);
                break;
            default:
                throw new ArgumentException("Choose a local GeoTIFF or georeferenced HDF5 elevation plane.");
        }
        return result ?? throw new InvalidDataException("Unable to read the selected terrain.");
    }

    private static ElevationUnit ParseUnit(string? unit) => unit?.Trim().ToLowerInvariant() switch
    {
        null or "" or "unknown" => ElevationUnit.Auto,
        "m" or "meter" or "meters" or "metre" or "metres" => ElevationUnit.Metres,
        "cm" or "centimeter" or "centimeters" or "centimetre" or "centimetres" => ElevationUnit.Centimetres,
        "mm" or "millimeter" or "millimeters" or "millimetre" or "millimetres" => ElevationUnit.Millimetres,
        "ft" or "feet" or "foot" => ElevationUnit.Feet,
        "us survey foot" or "us survey feet" or "ftus" or "us-ft" => ElevationUnit.UsSurveyFeet,
        _ => throw new DomainException("terrain_unit_invalid", "Choose an elevation band with a supported length unit.")
    };
}

internal sealed class TerrainSampler : IDisposable
{
    private const int Side = 256;
    private readonly TerrainInfo _source;
    private readonly Func<RasterWindow, double[]> _read;
    private readonly RasterGrid _target;
    private readonly TerrainSampling _sampling;
    private readonly SpatialCoordinates? _projection;
    private readonly Dictionary<(int, int), double[]> _cache = [];
    private readonly Queue<(int, int)> _keys = [];

    internal TerrainSampler(TerrainInfo source, Func<RasterWindow, double[]> read, RasterGrid target, TerrainSampling sampling)
    {
        if (!Enum.IsDefined(sampling)) throw new ArgumentException("Choose nearest or bilinear sampling.");
        _source = source;
        _read = read;
        _target = target;
        _sampling = sampling;
        GeoRaster.Bounds(target);
        if (target.Epsg != source.Grid.Epsg)
            _projection = new SpatialCoordinates(target.Epsg, source.Grid.Epsg);
    }

    public void Dispose() => _projection?.Dispose();

    internal double[] Read(RasterWindow window, CancellationToken token)
    {
        token.ThrowIfCancellationRequested();
        if (!window.Fits(_target.Height, _target.Width) || (long)window.Width * window.Height > RasterLimits.PreviewCells)
            throw new ArgumentOutOfRangeException(nameof(window));
        if (_source.Grid == _target) return Elevations(window);
        int size = window.Height * window.Width;
        var x = new double[size];
        var y = new double[size];
        for (int i = 0; i < size; i++)
        {
            x[i] = _target.XFirst + (window.Column + i % window.Width + .5) * _target.XStep;
            y[i] = _target.YFirst + (window.Row + i / window.Width + .5) * _target.YStep;
        }
        _projection?.Transform(x, y, token);
        var grid = _source.Grid;
        for (int i = 0; i < size; i++)
        {
            if ((i & 2047) == 0) token.ThrowIfCancellationRequested();
            double col = Snap((x[i] - grid.XFirst) / grid.XStep - .5);
            double row = Snap((y[i] - grid.YFirst) / grid.YStep - .5);
            x[i] = Sample(row, col);
        }
        return x;
    }

    private static double Snap(double value) =>
        Math.Abs(value - Math.Round(value)) <= 1e-8 ? Math.Round(value) : value;

    private double[] Elevations(RasterWindow window)
    {
        var values = _read(window);
        double factor = _source.MetresPerUnit!.Value;
        for (int i = 0; i < values.Length; i++)
        {
            if (_source.Product == TerrainProduct.AsterGdemV3 && values[i] == -9999)
                values[i] = double.NaN;
            else values[i] *= factor;
        }
        return values;
    }

    private double Sample(double row, double col)
    {
        var grid = _source.Grid;
        if (_sampling == TerrainSampling.Nearest)
        {
            if (!(row >= -.5 && row < grid.Height - .5 && col >= -.5 && col < grid.Width - .5)) return double.NaN;
            return Cell((int)Math.Floor(row + .5), (int)Math.Floor(col + .5));
        }
        if (!(row >= 0 && row <= grid.Height - 1 && col >= 0 && col <= grid.Width - 1)) return double.NaN;
        int r = (int)row, c = (int)col;
        double fy = row - r, fx = col - c;
        double Blend(int y) => fx == 0 ? Cell(y, c) : Cell(y, c) * (1 - fx) + Cell(y, c + 1) * fx;
        return fy == 0 ? Blend(r) : Blend(r) * (1 - fy) + Blend(r + 1) * fy;
    }

    private double Cell(int row, int col)
    {
        var key = (row / Side, col / Side);
        int y = key.Item1 * Side, x = key.Item2 * Side;
        int width = Math.Min(Side, _source.Grid.Width - x);
        if (!_cache.TryGetValue(key, out var tile))
        {
            if (_cache.Count == 16) _cache.Remove(_keys.Dequeue());
            tile = Elevations(new(y, x, Math.Min(Side, _source.Grid.Height - y), width));
            _keys.Enqueue(key);
            _cache.Add(key, tile);
        }
        return tile[(row - y) * width + col - x];
    }
}
