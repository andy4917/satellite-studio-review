using System.Globalization;
using System.Text.Json;
using OSGeo.GDAL;
using Studio.Raster;

namespace Studio.Gis;

public static partial class GeoRaster
{
    public const int MaxWindowPixels = 512 * 512;
    private const int MaxBlockBytes = 64 * 1024 * 1024;

    public static GeoRasterInfo Inspect(string path, CancellationToken token = default) =>
        Read(path, token, (_, info) => info);

    public static double? ReadPoint(string path, int row, int column, CancellationToken token = default) =>
        ReadWindow(path, new RasterWindow(row, column, 1, 1), token).Values[0];

    /// <summary>Read a bounded native window. Do not resample, normalize signs or invent missing units.</summary>
    public static GeoRasterTile ReadWindow(string path, RasterWindow window, CancellationToken token = default,
        string? sourceVersion = null)
    {
        token.ThrowIfCancellationRequested();
        ArgumentNullException.ThrowIfNull(window);
        if (window.Row < 0 || window.Column < 0 || window.Width <= 0 || window.Height <= 0
            || (long)window.Width * window.Height > MaxWindowPixels)
            throw new ArgumentOutOfRangeException(nameof(window),
                $"Use zero-based origins and request between 1 and {MaxWindowPixels} cells.");
        return Read(path, token, (band, info) =>
        {
            var (row, column, height, width) = window;
            var grid = info.Grid;
            var raw = ReadValues(band, info, window, token);
            var values = new double?[raw.Length];
            for (var i = 0; i < raw.Length; i++)
                if (double.IsFinite(raw[i])) values[i] = raw[i];
            var subset = grid with
            {
                Height = height,
                Width = width,
                XFirst = grid.XFirst + column * grid.XStep,
                YFirst = grid.YFirst + row * grid.YStep
            };
            return new GeoRasterTile(info, subset, window, values);
        }, sourceVersion);
    }

    public static void Visit(string path, Action<GeoRasterInfo, Func<RasterWindow, double[]>> consume,
        CancellationToken token = default, string? sourceVersion = null)
    {
        ArgumentNullException.ThrowIfNull(consume);
        VisitCore(path, consume, token, sourceVersion, 0);
    }

    /// <summary>Each returned slice is valid until the next read or the end of this visit.</summary>
    public static void VisitBuffered(string path, int capacity, Action<GeoRasterInfo, Func<RasterWindow, Memory<double>>> consume,
        CancellationToken token = default, string? sourceVersion = null)
    {
        ArgumentNullException.ThrowIfNull(consume);
        if (capacity is < 1 or > MaxWindowPixels) throw new ArgumentOutOfRangeException(nameof(capacity));
        VisitCore(path, (info, read) => consume(info, w => read(w).AsMemory(0, w.Height * w.Width)),
            token, sourceVersion, capacity);
    }

    private static void VisitCore(string path, Action<GeoRasterInfo, Func<RasterWindow, double[]>> consume,
        CancellationToken token, string? sourceVersion, int capacity)
    {
        Read(path, token, (band, info) =>
        {
            var scratch = capacity > 0 ? new Scratch(capacity) : null;
            bool active = true;
            try
            {
                consume(info, window =>
                {
                    ObjectDisposedException.ThrowIf(!active, band);
                    return ReadValues(band, info, window, token, scratch);
                });
            }
            finally { active = false; }
            return true;
        }, sourceVersion);
    }

    private sealed class Scratch(int size)
    {
        internal readonly int Capacity = size;
        private double[] _values = [];
        private byte[] _mask = [];

        internal double[] Values(int size) =>
            size <= _values.Length ? _values : _values = new double[_values.Length == 0 ? size : Capacity];

        internal byte[] Mask(int size) =>
            size <= _mask.Length ? _mask : _mask = new byte[_mask.Length == 0 ? size : Capacity];
    }

    private static double[] ReadValues(Band band, GeoRasterInfo info, RasterWindow window, CancellationToken token,
        Scratch? scratch = null)
    {
        token.ThrowIfCancellationRequested();
        var (row, column, height, width) = window;
        if (!window.Fits(info.Grid.Height, info.Grid.Width) || (long)width * height > (scratch?.Capacity ?? MaxWindowPixels))
            throw new ArgumentOutOfRangeException(nameof(window), "Window exceeds the source grid or tile limit.");
        var raw = scratch?.Values(height * width) ?? new double[height * width];
        Check(band.ReadRaster(column, row, width, height, raw, width, height, 0, 0));
        byte[]? mask = null;
        var flags = band.GetMaskFlags();
        if (flags != GdalConst.GMF_ALL_VALID && flags != GdalConst.GMF_NODATA)
        {
            mask = scratch?.Mask(height * width) ?? new byte[raw.Length];
            using var maskBand = band.GetMaskBand();
            CheckBlockSize(maskBand);
            Check(maskBand.ReadRaster(column, row, width, height, mask, width, height, 0, 0));
        }
        for (int i = 0; i < height * width; i++)
            if (!double.IsFinite(raw[i]) || raw[i] == info.NoDataValue || mask?[i] == 0) raw[i] = double.NaN;
        token.ThrowIfCancellationRequested();
        return raw;
    }

    private static T Read<T>(string path, CancellationToken token, Func<Band, GeoRasterInfo, T> read,
        string? expectedVersion = null)
    {
        token.ThrowIfCancellationRequested();
        var source = TiffPath(path);
        // Hold the source identity through both the metadata and pixel reads.
        using var lease = File.Open(source, FileMode.Open, FileAccess.Read, FileShare.Read);
        using var mask = TiffVersion.Companion(source + ".msk");
        using var auxiliary = TiffVersion.Companion(source + ".aux.xml");
        var version = TiffVersion.Read(lease, mask, auxiliary, token);
        if (!TiffVersion.Matches(expectedVersion, version))
            throw new SourceChangedException(source);
        GdalRuntime.EnsureReady();
        try
        {
            var flags = (uint)(GdalConst.OF_RASTER | GdalConst.OF_READONLY | GdalConst.OF_VERBOSE_ERROR);
            using var dataset = Gdal.OpenEx(source, flags, ["GTiff"], ["GEOREF_SOURCES=INTERNAL"], null);
            if (dataset is null || dataset.RasterCount != 1)
                throw new InvalidDataException("A single-band GeoTIFF is required.");
            using var band = dataset.GetRasterBand(1);
            var info = Metadata(dataset, band, version);
            token.ThrowIfCancellationRequested();
            var result = read(band, info);
            token.ThrowIfCancellationRequested();
            if ((mask is null && File.Exists(source + ".msk")) ||
                (auxiliary is null && File.Exists(source + ".aux.xml")))
                throw new SourceChangedException(source);
            return result;
        }
        catch (ApplicationException ex)
        {
            throw new InvalidDataException("GDAL could not read the selected GeoTIFF.", ex);
        }
    }

    private static GeoRasterInfo Metadata(Dataset dataset, Band band, string version)
    {
        using var crs = dataset.GetSpatialRef();
        if (crs is null || crs.GetAuthorityName(null) != "EPSG" ||
            !int.TryParse(crs.GetAuthorityCode(null), NumberStyles.None, CultureInfo.InvariantCulture, out var epsg))
            throw new InvalidDataException("The file must declare an EPSG coordinate system.");
        var affine = new double[6];
        dataset.GetGeoTransform(affine);
        if (affine[2] != 0 || affine[4] != 0)
            throw new InvalidDataException("A rotated or sheared raster cannot be described by RasterGrid.");
        if (affine is [0, 1, 0, 0, 0, 1])
        {
            // The C# binding returns the identity for an absent transform.
            // Ask the native metadata reader whether the identity was declared.
            using var options = new GDALInfoOptions(["-json", "-nomd", "-norat", "-noct", "-nofl", "-nogcp"]);
            using var report = JsonDocument.Parse(Gdal.GDALInfo(dataset, options));
            if (!report.RootElement.TryGetProperty("geoTransform", out _))
                throw new InvalidDataException("The file has no declared pixel transform.");
        }

        var grid = new RasterGrid(dataset.RasterYSize, dataset.RasterXSize, epsg,
            affine[0], affine[3], affine[1], affine[5]);
        GeoBounds bounds;
        try
        {
            using var expected = GdalRuntime.Reference(epsg);
            if (crs.IsSame(expected, []) == 0)
                throw new InvalidDataException("The file's CRS differs from the declared EPSG code.");
            bounds = Bounds(grid);
        }
        catch (ArgumentException ex)
        {
            throw new InvalidDataException("Invalid GeoTIFF grid or coordinate system.", ex);
        }

        CheckBlockSize(band);
        if (Gdal.DataTypeIsComplex(band.DataType) != 0 || band.DataType is DataType.GDT_Int64 or DataType.GDT_UInt64)
            throw new InvalidDataException("The raster cannot be represented losslessly as Float64 values.");
        band.GetScale(out var scale, out var hasScale);
        band.GetOffset(out var offset, out var hasOffset);
        if ((hasScale != 0 && scale != 1) || (hasOffset != 0 && offset != 0))
            throw new InvalidDataException("Convert the packed GeoTIFF to physical values before reading it.");
        band.GetNoDataValue(out var noData, out var hasNoData);
        if (hasNoData != 0 && double.IsInfinity(noData))
            throw new InvalidDataException("Use a finite sentinel or NaN to declare missing cells.");
        return new GeoRasterInfo(grid, band.GetUnitType() ?? "", band.GetDescription() ?? "",
            Gdal.GetDataTypeName(band.DataType), hasNoData != 0,
            hasNoData != 0 && double.IsFinite(noData) ? noData : null, bounds, version);
    }

    private static void CheckBlockSize(Band band)
    {
        // Even a point read can decompress one whole native strip.
        band.GetBlockSize(out var width, out var height);
        int bytes = Gdal.GetDataTypeSizeBytes(band.DataType);
        if (width <= 0 || height <= 0 || bytes <= 0 || (long)width * height > MaxBlockBytes / bytes)
            throw new InvalidDataException("Invalid raster block or more than 64 MiB per native block.");
    }

    private static string TiffPath(string path)
    {
        ArgumentException.ThrowIfNullOrWhiteSpace(path);
        var target = Path.GetFullPath(path);
        if (Path.GetExtension(target).ToLowerInvariant() is not (".tif" or ".tiff"))
            throw new ArgumentException("Choose a .tif or .tiff file.", nameof(path));
        return target;
    }

    private static void Check(CPLErr result)
    {
        if (result != CPLErr.CE_None)
            throw new IOException($"GDAL failed ({result}): {Gdal.GetLastErrorMsg()}");
    }
}
