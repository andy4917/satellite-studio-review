using System.Globalization;
using PureHDF;

namespace Studio.Raster;

public enum SoilQuality { NotRecorded, Missing, Outside, Retrieval, Surface, Unknown, Recommended }
public sealed record SoilCube(RasterGrid Grid, string Unit, string QualityPolicy, bool HasQuality, string[] Dates);
public sealed record SoilTile(RasterGrid Grid, string Date, string Unit, RasterWindow Window,
    double?[] Values, SoilQuality[] Quality, double?[]? Unfiltered, double?[]? RetrievalFlags,
    double?[]? SurfaceFlags, double?[]? Uncertainty);

/// <summary>Read one time plane of a published SME2 cube. Times retain the original acquisition precision.</summary>
public static class SoilReader
{
    private static readonly ReadBudget Budget = new(RasterLimits.BlockBytes);

    internal static SoilQuality Classify(bool inside, bool measured, bool? retrievalOk, bool surfaceOk) =>
        (inside, measured, retrievalOk, surfaceOk) switch
        {
            (false, _, _, _) => SoilQuality.Outside,
            (_, false, _, _) => SoilQuality.Missing,
            (_, _, false, _) => SoilQuality.Retrieval,
            (_, _, _, false) => SoilQuality.Surface,
            (_, _, null, _) => SoilQuality.Unknown,
            _ => SoilQuality.Recommended
        };

    internal static bool Available(SoilQuality quality, bool filter) => quality == SoilQuality.Recommended ||
        (!filter && quality is SoilQuality.Retrieval or SoilQuality.Surface or SoilQuality.Unknown);

    private static void CheckQuality(int flags, double[] values, SoilQuality[] quality, double[]? raw,
        double[]? retrieval, double[]? surface)
    {
        if (flags is < 0 or > 6 || (flags & 3) == 3 || ((flags & 3) != 0 && retrieval is null) ||
            ((flags & 4) != 0 && surface is null))
            throw new InvalidDataException("Invalid SME2 quality layers.");
        for (int i = 0; i < values.Length; i++)
        {
            var input = (raw ?? values)[i];
            var flag = retrieval?[i] ?? double.NaN;
            bool? retrieved = (flags & 3) switch
            {
                1 => flag == 0,
                2 => double.IsInteger(flag) && flag % 2 == 0,
                _ => null
            };
            bool surfaceOk = (flags & 4) == 0 || surface![i] == 0;
            var status = Classify(quality[i] != SoilQuality.Outside, double.IsFinite(input), retrieved, surfaceOk);
            bool keep = Available(status, raw is not null);
            if (quality[i] != status || (keep ? values[i] != input : !double.IsNaN(values[i])) ||
                (status == SoilQuality.Outside && !double.IsNaN(input)))
                throw new InvalidDataException("The SME2 value does not agree with the recorded quality policy.");
        }
    }

    public static SoilCube Inspect(string path, CancellationToken token = default)
    {
        token.ThrowIfCancellationRequested();
        return Hdf.WithFile(path, file =>
        {
            string Attribute(string name) => Hdf.Attribute(file, name)
                ?? throw new InvalidDataException($"Missing SME2 attribute: {name}.");
            double Coordinate(string name)
            {
                if (!double.TryParse(Attribute(name), NumberStyles.Float, CultureInfo.InvariantCulture, out double value) ||
                    !double.IsFinite(value))
                    throw new InvalidDataException("Invalid SME2 coordinates.");
                return value;
            }

            if (Attribute("FILE_TYPE") != "soilMoisture" || Attribute("UNIT") != "m^3/m^3" ||
                !int.TryParse(Attribute("EPSG"), NumberStyles.None, CultureInfo.InvariantCulture, out int epsg) ||
                epsg <= 0)
                throw new InvalidDataException("Expected a georeferenced volumetric soil moisture product.");

            var values = Hdf.Required(file, "soilMoisture");
            var shape = Hdf.Dimensions(values, 3);
            Budget.CheckChunk(values);
            var times = Hdf.Required(file, "date");
            int count = Hdf.Dimensions(times, 1)[0];
            if (count != shape[0] || (long)shape[1] * shape[2] > 20_000_000)
                throw new InvalidDataException("The SME2 cube and acquisitions do not agree.");
            var dates = Hdf.Strings(times, Budget.Reserve(count, 512, "soil observation times"));
            for (int i = 0; i < count; i++)
            {
                token.ThrowIfCancellationRequested();
                if (string.IsNullOrWhiteSpace(dates[i]) || dates[i].Length > 64 ||
                    dates[i].Any(char.IsControl) || (i > 0 && string.CompareOrdinal(dates[i - 1], dates[i]) >= 0))
                    throw new InvalidDataException("Invalid or repeated SME2 observation time.");
            }

            var grid = new RasterGrid(shape[1], shape[2], epsg,
                Coordinate("X_FIRST"), Coordinate("Y_FIRST"), Coordinate("X_STEP"), Coordinate("Y_STEP"));
            if (grid.XStep == 0 || grid.YStep == 0 ||
                !double.IsFinite(grid.XFirst + grid.Width * grid.XStep) ||
                !double.IsFinite(grid.YFirst + grid.Height * grid.YStep))
                throw new InvalidDataException("Invalid SME2 grid.");
            var quality = Hdf.Attribute(file, "QUALITY_STATUS_VERSION");
            if (quality is not (null or "1") || (quality is not null) != file.LinkExists("qualityStatus"))
                throw new InvalidDataException("Unsupported SME2 quality coding.");
            return new SoilCube(grid, "m^3/m^3", Attribute("QUALITY_POLICY"), quality is not null, dates);
        });
    }

    public static SoilTile Read(string path, string date, RasterWindow window, CancellationToken token = default)
    {
        RasterLimits.ValidatePreview([window]);
        return WithPlane(path, date, (cube, read, rule) =>
        {
            if (!window.Fits(cube.Grid.Height, cube.Grid.Width))
                throw new ArgumentException("The requested area is outside this SME2 observation.");
            var values = read("soilMoisture", window)!;
            var codes = read("qualityStatus", window);
            var quality = new SoilQuality[values.Length];
            var raw = read("soilMoistureRaw", window);
            var retrieval = read("retrievalQualityFlag", window);
            var surface = read("surfaceQualityFlag", window);
            if (codes is not null)
            {
                for (int i = 0; i < codes.Length; i++)
                {
                    if (codes[i] is < 1 or > 6 || !double.IsInteger(codes[i]))
                        throw new InvalidDataException("Invalid SME2 quality code.");
                    quality[i] = (SoilQuality)codes[i];
                }
                if ((raw is not null) != (cube.QualityPolicy == "recommended"))
                    throw new InvalidDataException("Missing SME2 observations before quality filtering.");
                CheckQuality(rule, values, quality, raw, retrieval, surface);
            }
            static double?[]? Nullable(double[]? data) =>
                data is null ? null : Array.ConvertAll<double, double?>(data, x => double.IsFinite(x) ? x : null);
            return new SoilTile(cube.Grid, date, cube.Unit, window, Nullable(values)!, quality,
                Nullable(raw), Nullable(retrieval), Nullable(surface), Nullable(read("soilMoistureUncertainty", window)));
        }, token);
    }

    public static void Export(string path, string date, Action<SoilCube, Func<RasterWindow, double[]>> write,
        CancellationToken token = default) =>
        WithPlane(path, date, (cube, read, _) =>
        {
            write(cube, tile => read("soilMoisture", tile)!);
            return true;
        }, token);

    private static T WithPlane<T>(string path, string date,
        Func<SoilCube, Func<string, RasterWindow, double[]?>, int, T> work, CancellationToken token)
    {
        var cube = Inspect(path, token);
        int index = Array.BinarySearch(cube.Dates, date, StringComparer.Ordinal);
        if (index < 0) throw new ArgumentException("Select an exact SME2 acquisition time.");
        return Hdf.WithFile(path, file =>
        {
            var readers = new Dictionary<string, Hdf.TileReader>();
            double[]? Read(string name, RasterWindow area)
            {
                token.ThrowIfCancellationRequested();
                RasterLimits.ValidatePreview([area]);
                if (!area.Fits(cube.Grid.Height, cube.Grid.Width))
                    throw new ArgumentException("The requested area is outside this SME2 observation.");
                if (!readers.TryGetValue(name, out var reader))
                {
                    if (!file.LinkExists(name))
                    {
                        if (name == "soilMoisture" || (name == "qualityStatus" && cube.HasQuality))
                            throw new InvalidDataException($"Missing SME2 dataset: {name}.");
                        return null;
                    }
                    var data = Hdf.Required(file, name);
                    var shape = Hdf.Dimensions(data, 3);
                    if (shape[0] != cube.Dates.Length || shape[1] != cube.Grid.Height || shape[2] != cube.Grid.Width)
                        throw new InvalidDataException("The quality layer and soil moisture grids differ.");
                    Budget.CheckChunk(data);
                    readers.Add(name, reader = new(data));
                }
                return reader.Read(area, index);
            }
            int rule = 0;
            if (cube.HasQuality)
            {
                var metadata = Hdf.Required(file, "qualityRule");
                if (Hdf.Dimensions(metadata, 1)[0] != cube.Dates.Length)
                    throw new InvalidDataException("SME2 quality flags and dates differ.");
                Budget.CheckChunk(metadata);
                rule = checked((int)Hdf.Numbers(metadata, [(ulong)index], [1])[0]);
            }
            return work(cube, Read, rule);
        });
    }
}
