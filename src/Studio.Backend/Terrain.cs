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
            var heights = new double?[values.Length];
            for (int i = 0; i < values.Length; i++)
                if (double.IsFinite(values[i])) heights[i] = values[i];
            return new TerrainTile(info, target, request.Window, request.Sampling, heights);
        });
    }

    internal static T Visit<T>(TerrainInput source, bool inspect, CancellationToken token,
        Func<TerrainInfo, PlaneWindows, T> consume) where T : class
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
        void Use(RasterGrid grid, string version, string? declared, string? dataset, PlaneWindows read)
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
                GeoRaster.VisitBuffered(path, RasterLimits.PreviewCells, (info, read) => Use(info.Grid, info.SourceVersion, info.Unit, null, new(read)),
                    token, source.SourceVersion);
                break;
            case ".h5":
            case ".he5":
            case ".hdf5":
                PlaneReader.VisitBuffered(path, source.Dataset ?? "height", RasterLimits.PreviewCells,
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
    private readonly TerrainInfo _source;
    private readonly PlaneWindows _read;
    private readonly RasterGrid _target;
    private readonly TerrainSampling _sampling;
    private readonly SpatialCoordinates? _projection;

    internal TerrainSampler(TerrainInfo source, PlaneWindows read, RasterGrid target, TerrainSampling sampling)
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

    /// <summary>The next read may overwrite the returned samples.</summary>
    internal ReadOnlySpan<double> Read(RasterWindow window, CancellationToken token)
    {
        token.ThrowIfCancellationRequested();
        if (!window.Fits(_target.Height, _target.Width) || (long)window.Width * window.Height > RasterLimits.PreviewCells)
            throw new ArgumentOutOfRangeException(nameof(window));
        if (_source.Grid == _target) return Elevations(window, token);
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
        var next = new int[size];
        var patches = new Dictionary<(int Row, int Column), Patch>();
        for (int i = 0; i < size; i++)
        {
            if ((i & 2047) == 0) token.ThrowIfCancellationRequested();
            double col = Snap((x[i] - grid.XFirst) / grid.XStep - .5);
            double row = Snap((y[i] - grid.YFirst) / grid.YStep - .5);
            if (_sampling == TerrainSampling.Nearest)
            {
                row = Math.Floor(row + .5);
                col = Math.Floor(col + .5);
            }
            if (!(row >= 0 && row <= grid.Height - 1 && col >= 0 && col <= grid.Width - 1))
            {
                x[i] = double.NaN;
                continue;
            }
            x[i] = col;
            y[i] = row;
            var key = Patch.Key(row, col);
            if (!patches.TryGetValue(key, out var patch)) patches.Add(key, patch = new Patch());
            next[i] = patch.Include(i, row, col);
        }
        int visited = 0;
        List<int>? separate = null;
        foreach (var patch in patches.Values)
        {
            token.ThrowIfCancellationRequested();
            if (patch.Separate)
            {
                separate ??= [];
                for (int i = patch.Head; i >= 0; i = next[i]) separate.Add(i);
                continue;
            }
            var area = patch.Area;
            var data = Elevations(area, token);
            for (int i = patch.Head; i >= 0; i = next[i])
            {
                if ((visited++ & 2047) == 0) token.ThrowIfCancellationRequested();
                int index = ((int)y[i] - area.Row) * area.Width + ((int)x[i] - area.Column);
                x[i] = Interpolate(data, index, area.Width, y[i], x[i]);
            }
        }
        if (separate != null) ReadSparse(separate, x, y, token);
        token.ThrowIfCancellationRequested();
        return x;
    }

    private void ReadSparse(List<int> indices, double[] x, double[] y, CancellationToken token)
    {
        if (_read.Gather != null)
        {
            (int Row, int Column) Block(int i) => ((int)y[i] / _read.BlockRows, (int)x[i] / _read.BlockColumns);
            indices.Sort((a, b) => Block(a).CompareTo(Block(b)));
        }
        var batch = new RasterWindow[_read.Gather == null ? 1 : Math.Min(256, indices.Count)];
        for (int start = 0; start < indices.Count; start += batch.Length)
        {
            token.ThrowIfCancellationRequested();
            int count = Math.Min(batch.Length, indices.Count - start);
            for (int j = 0; j < count; j++)
            {
                int i = indices[start + j];
                int r = (int)y[i], c = (int)x[i];
                batch[j] = new RasterWindow(r, c, y[i] == r ? 1 : 2, x[i] == c ? 1 : 2);
            }
            var data = count == 1 ? Elevations(batch[0], token) : Scale(_read.Gather!(batch.AsMemory(0, count)), token);
            int offset = 0;
            for (int j = 0; j < count; j++)
            {
                int i = indices[start + j];
                var w = batch[j];
                x[i] = Interpolate(data, offset, w.Width, y[i], x[i]);
                offset += w.Width * w.Height;
            }
        }
    }

    private static double Interpolate(ReadOnlySpan<double> data, int index, int width, double row, double col)
    {
        double fy = row - (int)row, fx = col - (int)col;
        double top = Blend(data, index, fx);
        return fy == 0 ? top : top * (1 - fy) + Blend(data, index + width, fx) * fy;
    }

    private static double Blend(ReadOnlySpan<double> data, int k, double fx) =>
        fx == 0 ? data[k] : data[k] * (1 - fx) + data[k + 1] * fx;

    // Reserve one row and column for the far neighbours of a bilinear sample.
    internal sealed class Patch
    {
        private const int CellsPerSample = 1024;
        private int _count;
        private int _top = int.MaxValue, _left = int.MaxValue, _bottom, _right;
        internal int Head { get; private set; } = -1;
        internal static (int Row, int Column) Key(double row, double col) => ((int)row / 255, (int)col / 255);
        internal RasterWindow Area => new(_top, _left, _bottom - _top + 1, _right - _left + 1);

        internal bool Separate => (_bottom - _top + 1) * (_right - _left + 1) > _count * CellsPerSample;

        internal int Include(int index, double row, double col)
        {
            _top = Math.Min(_top, (int)row);
            _left = Math.Min(_left, (int)col);
            _bottom = Math.Max(_bottom, (int)Math.Ceiling(row));
            _right = Math.Max(_right, (int)Math.Ceiling(col));
            _count++;
            int previous = Head;
            Head = index;
            return previous;
        }
    }

    private static double Snap(double value) =>
        Math.Abs(value - Math.Round(value)) <= 1e-8 ? Math.Round(value) : value;

    private ReadOnlySpan<double> Elevations(RasterWindow window, CancellationToken token)
    {
        token.ThrowIfCancellationRequested();
        return Scale(_read.Read(window), token);
    }

    private ReadOnlySpan<double> Scale(Memory<double> memory, CancellationToken token)
    {
        var values = memory.Span;
        token.ThrowIfCancellationRequested();
        double factor = _source.MetresPerUnit!.Value;
        for (int i = 0; i < values.Length; i++)
        {
            if (_source.Product == TerrainProduct.AsterGdemV3 && values[i] == -9999)
                values[i] = double.NaN;
            else values[i] *= factor;
        }
        token.ThrowIfCancellationRequested();
        return values;
    }
}
