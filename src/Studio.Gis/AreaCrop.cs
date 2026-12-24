using System.Globalization;
using OSGeo.GDAL;
using Studio.Raster;

namespace Studio.Gis;

public sealed record CropSource(RasterGrid Grid, int Bands, string SourceVersion);

/// <summary>Translate an aligned native window without changing sample type, resolution or grid registration.</summary>
public static partial class GeoRaster
{
    public static (double X, double Y)[] ProjectBoundary(GeoBounds area, int epsg)
    {
        if (area.West is not (>= -180 and <= 180) || area.East is not (>= -180 and <= 180) ||
            area.South is not (>= -90 and <= 90) || area.North is not (>= -90 and <= 90) ||
            area.East <= area.West || area.East - area.West > 180 || area.South >= area.North)
            throw new ArgumentException("Choose a nonempty WGS84 rectangle.");
        (double X, double Y)[] ends =
        [
            (area.West, area.South), (area.East, area.South), (area.East, area.North),
            (area.West, area.North), (area.West, area.South)
        ];
        if (epsg == 4326) return ends;
        // Project edge samples as well as the corners. Projected meridians and parallels can curve.
        const int steps = 65;
        var samples = new (double X, double Y)[4 * steps + 1];
        try
        {
            using var transform = GdalRuntime.Transform(4326, epsg);
            var point = new double[3];
            for (int edge = 0; edge < 4; edge++)
                for (int i = 0; i < steps; i++)
                {
                    var (x, y) = ends[edge];
                    double fraction = i / (double)steps;
                    transform.TransformPoint(point, x + (ends[edge + 1].X - x) * fraction,
                        y + (ends[edge + 1].Y - y) * fraction, 0);
                    if (!double.IsFinite(point[0]) || !double.IsFinite(point[1]))
                        throw new InvalidDataException("The selected rectangle cannot be projected.");
                    samples[edge * steps + i] = (point[0], point[1]);
                }
            samples[^1] = samples[0];
            return samples;
        }
        catch (ApplicationException ex)
        {
            throw new InvalidDataException("The selected rectangle cannot be projected.", ex);
        }
    }

    /// <summary>ASTER GDEM V003 has 3601 posts with the southwest post centred on the named degree.</summary>
    public static void CheckAsterTile(string path, string fileName, CancellationToken token)
    {
        var match = System.Text.RegularExpressions.Regex.Match(fileName,
            @"^ASTGTMV003_([NS])([0-9]{2})([EW])([0-9]{3})_(dem|num)\.tif\z");
        if (!match.Success) throw new InvalidDataException("Unexpected ASTER tile name.");
        int south = int.Parse(match.Groups[2].Value, CultureInfo.InvariantCulture) * (match.Groups[1].Value == "N" ? 1 : -1);
        int west = int.Parse(match.Groups[4].Value, CultureInfo.InvariantCulture) * (match.Groups[3].Value == "E" ? 1 : -1);
        var expected = match.Groups[5].Value == "num" ? DataType.GDT_Byte : DataType.GDT_Int16;
        const double step = 1.0 / 3600;
        token.ThrowIfCancellationRequested();
        GdalRuntime.EnsureReady();
        try
        {
            using var image = Gdal.OpenEx(path, (uint)(GdalConst.OF_RASTER | GdalConst.OF_READONLY),
                ["GTiff"], ["GEOREF_SOURCES=INTERNAL"], null);
            if (image is null || image.RasterCount != 1 || image.RasterXSize != 3601 || image.RasterYSize != 3601)
                throw new InvalidDataException("Expected one ASTER V003 tile.");
            using var band = image.GetRasterBand(1);
            using var crs = image.GetSpatialRef();
            using var wgs84 = GdalRuntime.Reference(4326);
            var affine = new double[6];
            image.GetGeoTransform(affine);
            if (band.DataType != expected || crs is null || crs.IsSame(wgs84, []) == 0 ||
                affine.Any(v => !double.IsFinite(v)) || affine[2] != 0 || affine[4] != 0 ||
                Math.Abs(affine[0] + step / 2 - west) > 1e-6 || Math.Abs(affine[3] - step / 2 - south - 1) > 1e-6 ||
                Math.Abs(affine[1] - step) > 1e-10 || Math.Abs(affine[5] + step) > 1e-10)
                throw new InvalidDataException("The delivered ASTER product does not match the selected tile.");
            CheckBlockSize(band);
            var rows = new short[3601 * 32];
            for (int y = 0; y < 3601; y += 32)
            {
                token.ThrowIfCancellationRequested();
                int h = Math.Min(32, 3601 - y);
                Check(band.ReadRaster(0, y, 3601, h, rows, 3601, h, 0, 0));
            }
        }
        catch (ApplicationException ex)
        {
            throw new InvalidDataException("The ASTER tile is not readable.", ex);
        }
    }

    /// <summary>Raw Sentinel-1 burst imagery may use radar coordinates and complex samples.</summary>
    public static void CheckBurstImage(string path, CancellationToken token = default)
    {
        token.ThrowIfCancellationRequested();
        GdalRuntime.EnsureReady();
        try
        {
            using var source = Gdal.OpenEx(path, (uint)(GdalConst.OF_RASTER | GdalConst.OF_READONLY),
                ["GTiff"], ["GEOREF_SOURCES=INTERNAL"], null);
            if (source is null || source.RasterCount != 1 || source.RasterXSize < 1 || source.RasterYSize < 1)
                throw new InvalidDataException("The downloaded burst is not a readable single-band TIFF.");
            using var band = source.GetRasterBand(1);
            CheckBlockSize(band);
            var point = new double[1];
            Check(band.ReadRaster(0, 0, 1, 1, point, 1, 1, 0, 0));
            token.ThrowIfCancellationRequested();
            Check(band.ReadRaster(source.RasterXSize - 1, source.RasterYSize - 1, 1, 1, point, 1, 1, 0, 0));
        }
        catch (ApplicationException ex)
        {
            throw new InvalidDataException("The downloaded burst TIFF is not readable.", ex);
        }
    }

    public static CropSource InspectCropSource(string path, CancellationToken token = default) =>
        ReadCrop(path, null, token, (_, source) => source);

    public static void Crop(string path, CropSource expected, RasterWindow window, string newFile,
        bool requireValidPhase, CancellationToken token = default)
    {
        var target = TiffPath(newFile);
        RequireNewOutput(target);
        if (!window.Fits(expected.Grid.Height, expected.Grid.Width))
            throw new ArgumentException("The export exceeds the source grid.");

        ReadCrop(path, expected, token, (source, info) =>
        {
            if (requireValidPhase && !HasPhase(source, window, token))
                throw new InvalidDataException("No finite unmasked phase is present in this window.");
            string Number(int value) => value.ToString(CultureInfo.InvariantCulture);
            using var options = new GDALTranslateOptions(
                ["-of", "GTiff", "-srcwin", Number(window.Column), Number(window.Row), Number(window.Width),
                    Number(window.Height), "-co", "TILED=YES", "-co", "COMPRESS=DEFLATE", "-co", "BIGTIFF=IF_SAFER"]);
            using (File.Open(target, FileMode.CreateNew, FileAccess.Write, FileShare.None)) { }
            using (var output = Gdal.wrapper_GDALTranslate(target, source, options,
                       (_, _, _) => token.IsCancellationRequested ? 0 : 1, null)
                   ?? throw new IOException("Unable to write the crop."))
            {
                Clean(output);
                for (int i = 1; i <= info.Bands; i++)
                {
                    using var band = output.GetRasterBand(i);
                    Clean(band);
                    using var original = source.GetRasterBand(i);
                    if (original.GetUnitType() is { Length: > 0 } unit) Check(band.SetUnitType(unit));
                }
                Check(output.FlushCache());
                Gdal.ErrorReset();
            }
            token.ThrowIfCancellationRequested();
            if (Gdal.GetLastErrorType() >= (int)CPLErr.CE_Failure || File.Exists(target + ".msk") ||
                File.Exists(target + ".aux.xml") || File.Exists(target + ".ovr"))
                throw new IOException("The cropped raster is not a self-contained GeoTIFF.");
            var grid = info.Grid;
            var expectedGrid = grid with
            {
                XFirst = grid.XFirst + window.Column * grid.XStep,
                YFirst = grid.YFirst + window.Row * grid.YStep,
                Height = window.Height,
                Width = window.Width
            };
            return ReadCrop(target, null, token, (check, written) =>
            {
                if (written.Grid != expectedGrid || written.Bands != info.Bands)
                    throw new InvalidDataException("The exported window does not preserve the source grid.");
                for (int i = 1; i <= info.Bands; i++)
                {
                    using var before = source.GetRasterBand(i);
                    using var after = check.GetRasterBand(i);
                    if (!SameDescription(before, after))
                        throw new InvalidDataException("The export would change the meaning of a layer.");
                }
                return written;
            });
        });
    }

    private static bool SameDescription(Band a, Band b)
    {
        a.GetNoDataValue(out var an, out int hasA);
        b.GetNoDataValue(out var bn, out int hasB);
        a.GetScale(out var scaleA, out int scaledA);
        b.GetScale(out var scaleB, out int scaledB);
        a.GetOffset(out var offsetA, out int shiftedA);
        b.GetOffset(out var offsetB, out int shiftedB);
        return a.DataType == b.DataType && a.GetUnitType() == b.GetUnitType()
            && a.GetColorInterpretation() == b.GetColorInterpretation() && a.GetDescription() == b.GetDescription()
            && a.GetMaskFlags() == b.GetMaskFlags() && hasA == hasB && (hasA == 0 || an.Equals(bn))
            && (scaledA == 0 ? 1 : scaleA) == (scaledB == 0 ? 1 : scaleB)
            && (shiftedA == 0 ? 0 : offsetA) == (shiftedB == 0 ? 0 : offsetB);
    }

    private static void Clean(MajorObject obj)
    {
        var tags = obj.GetMetadata("") ?? [];
        var keep = tags.Where(tag =>
        {
            var key = tag.Split('=', 2)[0].ToUpperInvariant();
            return key is not ("WIDTH" or "LENGTH" or "FILE_LENGTH" or "X_FIRST" or "Y_FIRST" or "X_LAST" or "Y_LAST")
                && !key.StartsWith("STATISTICS_", StringComparison.Ordinal)
                && !key.StartsWith("LAT_REF", StringComparison.Ordinal) && !key.StartsWith("LON_REF", StringComparison.Ordinal);
        }).ToArray();
        if (keep.Length != tags.Length) Check(obj.SetMetadata(keep, ""));
    }

    private static bool HasPhase(Dataset image, RasterWindow area, CancellationToken token)
    {
        if (image.RasterCount != 1) throw new InvalidDataException("An unwrapped phase layer must have a single band.");
        using var band = image.GetRasterBand(1);
        using var mask = band.GetMaskBand();
        var values = new double[256 * 256];
        var valid = new byte[values.Length];
        for (int y = 0; y < area.Height;)
        {
            int h = Math.Min(256, area.Height - y);
            for (int x = 0; x < area.Width;)
            {
                token.ThrowIfCancellationRequested();
                int w = Math.Min(256, area.Width - x);
                Check(band.ReadRaster(area.Column + x, area.Row + y, w, h, values, w, h, 0, 0));
                Check(mask.ReadRaster(area.Column + x, area.Row + y, w, h, valid, w, h, 0, 0));
                for (int i = 0; i < w * h; i++)
                    if (valid[i] != 0 && double.IsFinite(values[i])) return true;
                x += w;
            }
            y += h;
        }
        return false;
    }

    private static T ReadCrop<T>(string file, CropSource? expected, CancellationToken token,
        Func<Dataset, CropSource, T> action)
    {
        var name = TiffPath(file);
        token.ThrowIfCancellationRequested();
        using var main = File.OpenRead(name);
        using var mask = TiffVersion.Companion(name + ".msk");
        using var auxiliary = TiffVersion.Companion(name + ".aux.xml");
        var version = TiffVersion.Read(main, mask, auxiliary, token);
        if (expected is not null && version != expected.SourceVersion) throw new SourceChangedException(name);
        GdalRuntime.EnsureReady();
        try
        {
            var flags = (uint)(GdalConst.OF_RASTER | GdalConst.OF_READONLY | GdalConst.OF_VERBOSE_ERROR);
            using var image = Gdal.OpenEx(name, flags, ["GTiff"], ["GEOREF_SOURCES=INTERNAL"], null);
            if (image is null || image.RasterCount is < 1 or > 64)
                throw new InvalidDataException("A GeoTIFF with 1–64 bands is required.");
            using var crs = image.GetSpatialRef();
            if (crs is null || crs.GetAuthorityName(null) != "EPSG" ||
                !int.TryParse(crs.GetAuthorityCode(null), NumberStyles.None, CultureInfo.InvariantCulture, out var epsg))
                throw new InvalidDataException("The product has no EPSG identifier.");
            using var canonical = GdalRuntime.Reference(epsg);
            if (crs.IsSame(canonical, []) == 0) throw new InvalidDataException("The product CRS and EPSG disagree.");
            double[] affine = new double[6];
            image.GetGeoTransform(affine);
            if (affine[2] != 0 || affine[4] != 0 || affine[1] <= 0 || affine[5] >= 0)
                throw new InvalidDataException("Choose north-up, axis-aligned product rasters.");
            var grid = new RasterGrid(image.RasterYSize, image.RasterXSize, epsg,
                affine[0], affine[3], affine[1], affine[5]);
            ValidateGrid(grid);
            for (int i = 1; i <= image.RasterCount; i++)
            {
                using var band = image.GetRasterBand(i);
                CheckBlockSize(band);
                using var validity = band.GetMaskBand();
                CheckBlockSize(validity);
                if (band.GetMaskFlags() == 0)
                    throw new InvalidDataException("An individual band mask cannot be preserved in a shared TIFF mask.");
            }
            var source = new CropSource(grid, image.RasterCount, version);
            if (expected is not null && source != expected) throw new SourceChangedException(name);
            var result = action(image, source);
            token.ThrowIfCancellationRequested();
            if ((mask is null && File.Exists(name + ".msk")) || (auxiliary is null && File.Exists(name + ".aux.xml")))
                throw new SourceChangedException(name);
            return result;
        }
        catch (ApplicationException error)
        {
            token.ThrowIfCancellationRequested();
            throw new InvalidDataException("GDAL could not process this GeoTIFF.", error);
        }
    }
}
