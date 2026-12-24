using System.Globalization;
using PureHDF;

namespace Studio.Raster;

/// <summary>Read declarations at the dataset level before falling back to file metadata.</summary>
internal sealed class RasterMetadata(IH5Group file, IH5Dataset data)
{
    private static readonly string[] NoDataNames =
        ["NO_DATA_VALUE", "NoDataValue", "NoData", "_FillValue", "missing_value"];
    private static readonly string[] UnitNames = ["UNIT", "units", "unit"];

    internal string? Get(string name) => Hdf.Attribute(data, name) ?? Hdf.Attribute(file, name);

    private string? Declaration(string label, StringComparison comparison, params string[] names)
    {
        foreach (IH5Object owner in new IH5Object[] { data, file })
        {
            string? declared = null;
            foreach (string name in names)
            {
                if (Hdf.Attribute(owner, name) is not { } value)
                    continue;
                if (declared is not null && !string.Equals(declared, value, comparison))
                    throw new InvalidDataException($"Conflicting {label} declarations on {owner.Name}.");
                declared = value;
            }
            if (declared is not null)
                return declared;
        }
        return null;
    }

    internal static double Number(string value, string name)
    {
        if (!double.TryParse(value, NumberStyles.Float, CultureInfo.InvariantCulture, out double result)
            || !double.IsFinite(result))
            throw new InvalidDataException($"Expected a finite number for {name}.");
        return result;
    }

    internal int? Integer(string name)
    {
        if (Get(name) is not { } text)
            return null;
        double value = Number(text, name);
        if (value != Math.Truncate(value) || value is < int.MinValue or > int.MaxValue)
            throw new InvalidDataException($"Expected an integer for {name}.");
        return (int)value;
    }

    private double Coordinate(string name) =>
        Number(Get(name) ?? throw new InvalidDataException($"Missing raster coordinate {name}."), name);

    internal NativeGeometry Geometry(int height, int width)
    {
        if ((Integer("WIDTH") ?? width) != width || (Integer("LENGTH") ?? height) != height)
            throw new InvalidDataException($"Grid dimensions conflict with {data.Name} metadata.");
        int? epsg = null;
        if (Get("EPSG") is string code)
        {
            if (code.StartsWith("EPSG:", StringComparison.OrdinalIgnoreCase)) code = code[5..].Trim();
            if (!int.TryParse(code, NumberStyles.None, CultureInfo.InvariantCulture, out int parsed) || parsed <= 0)
                throw new InvalidDataException("Invalid EPSG code.");
            epsg = parsed;
        }
        var grid = new NativeGeometry(height, width, epsg, Coordinate("X_FIRST"), Coordinate("Y_FIRST"),
            Coordinate("X_STEP"), Coordinate("Y_STEP"), Get("X_UNIT"), Get("Y_UNIT"));
        if (grid.XFirst + grid.XStep == grid.XFirst || grid.YFirst + grid.YStep == grid.YFirst ||
            !double.IsFinite(grid.XFirst + width * grid.XStep) ||
            !double.IsFinite(grid.YFirst + height * grid.YStep))
            throw new InvalidDataException("Invalid raster coordinate transform.");
        return grid;
    }

    internal void RequireAligned(int height, int width, RasterInfo source, string role,
        bool checkReference = false)
    {
        if (source.Native is not { } native || !SameGrid(native, Geometry(height, width)))
            throw RasterInputException.GridMismatch(role);
        if (checkReference &&
            ((Integer("REF_Y") is int row && source.Reference?.Row is int y && row != y) ||
             (Integer("REF_X") is int column && source.Reference?.Column is int x && column != x)))
            throw new InvalidDataException($"{role} uses a different reference pixel.");
    }

    internal static bool SameGrid(NativeGeometry source, NativeGeometry other) =>
        source.Height == other.Height && source.Width == other.Width && source.Epsg == other.Epsg &&
        CompatibleUnits(source.XUnit, other.XUnit, source.Epsg.HasValue) &&
        CompatibleUnits(source.YUnit, other.YUnit, source.Epsg.HasValue) &&
        Aligned(source.XFirst, source.XStep, other.XFirst, other.XStep, source.Width) &&
        Aligned(source.YFirst, source.YStep, other.YFirst, other.YStep, source.Height);

    internal static NativeGeometry CheckedAxes(NativeGeometry input, Func<int, string>? coordinateUnit)
    {
        if (input.Epsg is not int epsg || coordinateUnit is null) return input;
        string expected = coordinateUnit(epsg);
        if (!CompatibleUnits(expected, input.XUnit, true) || !CompatibleUnits(expected, input.YUnit, true))
            throw new InvalidDataException($"EPSG {epsg}의 좌표 단위({expected})와 X_UNIT 또는 Y_UNIT이 다릅니다.");
        // Resolve omitted units for comparison with companion files only. Preserve the user's declarations on output.
        return input with { XUnit = expected, YUnit = expected };
    }

    // Preserve the absolute ceiling while bounding accumulated drift even on fine angular grids.
    private static bool Aligned(double origin, double step, double other, double pitch, int cells)
    {
        double drift = Math.Abs(origin - other) + cells * Math.Abs(step - pitch);
        return drift <= Math.Min(1e-9, Math.Abs(step) * 1e-6);
    }

    private static bool CompatibleUnits(string? a, string? b, bool hasCrs)
    {
        // An omitted unit inherits the shared EPSG. Two declarations must agree.
        static string Normalize(string unit) => unit.Trim().ToLowerInvariant() switch
        {
            "metre" or "metres" or "meter" or "meters" => "m",
            "degree" or "degrees" or "°" => "deg",
            "kilometre" or "kilometres" or "kilometer" or "kilometers" => "km",
            "foot" or "feet" or "international foot" => "ft",
            "us survey foot" or "us survey feet" or "ftus" or "us-ft" => "ft-us",
            var value => value
        };
        if (string.IsNullOrWhiteSpace(a) || string.IsNullOrWhiteSpace(b))
            return hasCrs || string.IsNullOrWhiteSpace(a) && string.IsNullOrWhiteSpace(b);
        return Normalize(a) == Normalize(b);
    }

    // A mixed HDF5 file can contain auxiliary cubes. Its global unit describes
    // the primary time series only. Additional cubes must declare their own.
    private static bool HasUnitScope(IH5Dataset candidate) =>
        candidate.Name == "timeseries" || UnitNames.Any(candidate.AttributeExists);

    internal string Unit()
    {
        if (!HasUnitScope(data))
            throw new InvalidDataException($"Dataset {data.Name} requires an explicit displacement unit.");
        var declared = DeclaredUnit();
        return UnitKey(declared) switch
        {
            "m" => "m",
            "cm" => "cm",
            "mm" => "mm",
            _ => throw new InvalidDataException($"Explicit displacement unit m, cm or mm required (found '{declared}').")
        };
    }

    private static string? UnitKey(string? value) => value switch
    {
        "meter" or "metre" or "meters" or "metres" => "m",
        "centimeter" or "centimetre" or "centimeters" or "centimetres" => "cm",
        "millimeter" or "millimetre" or "millimeters" or "millimetres" => "mm",
        "m/yr" => "m/year",
        "cm/yr" => "cm/year",
        "mm/yr" => "mm/year",
        _ => value
    };

    internal string? DeclaredUnit() => Declaration("unit", StringComparison.Ordinal, UnitNames);

    internal string Component()
    {
        var declared = Declaration("component", StringComparison.OrdinalIgnoreCase,
            "V3_COMPONENT", "COMPONENT", "component");
        string component = declared?.ToLowerInvariant() switch
        {
            null or "los" or "line_of_sight" => "los",
            "east" or "e" => "east",
            "up" or "u" or "vertical" => "up",
            _ => throw new InvalidDataException($"Unsupported displacement component: {declared}.")
        };
        if (component == "los" && string.Equals(Get("V3_LOS_CONVERSION_REQUIRED"), "no",
                StringComparison.OrdinalIgnoreCase))
            throw new InvalidDataException("A derived component cannot be interpreted as an original LOS series.");
        return component;
    }

    internal RasterReference? Reference(RasterGrid grid) => Reference(grid.Height, grid.Width);

    internal RasterReference? Reference(int height, int width)
    {
        DateOnly? day = Get("REF_DATE") is { Length: > 0 } value ? ParseDate(value) : null;
        int? row = Integer("REF_Y"), column = Integer("REF_X");
        if (row < 0 || row >= height || column < 0 || column >= width)
            throw new InvalidDataException("Reference pixel lies outside the native grid.");
        string? orbit = Declaration("orbit direction", StringComparison.OrdinalIgnoreCase,
            "ORBIT_DIRECTION", "orbitDirection");
        if (orbit == "") orbit = null;
        return day is null && row is null && column is null && orbit is null
            ? null : new RasterReference(day, row, column, orbit);
    }

    internal PhysicalSamples Samples(bool displacement = false, bool categorical = false)
    {
        var samples = PhysicalSamples.Read(file, data, NoData(displacement), categorical);
        if (data.Name is "timeseries" or "velocity" or "velocityStd" &&
            (samples.Factor != 1 || samples.Offset != 0) && UnitNames.Any(data.AttributeExists))
        {
            var declared = DeclaredUnit();
            foreach (var name in UnitNames)
                if (Hdf.Attribute(file, name) is { } unit && UnitKey(unit) != UnitKey(declared))
                    throw new InvalidDataException("Packed displacement units must agree at the dataset and file level.");
        }
        return samples;
    }

    private HashSet<double> NoData(bool displacement)
    {
        var missing = new HashSet<double>();
        // Use the same metadata precedence and case rules as product admission.
        bool inheritedZero = displacement && Get("FILE_TYPE") is { } kind &&
            (kind.Equals("timeseries", StringComparison.OrdinalIgnoreCase) ||
             kind.Equals("velocity", StringComparison.OrdinalIgnoreCase));
        foreach (var name in NoDataNames)
        {
            bool local = data.AttributeExists(name);
            if (!local && !file.AttributeExists(name))
                continue;
            var attribute = local ? data.Attribute(name) : file.Attribute(name);
            foreach (double number in Hdf.Markers(attribute))
            {
                // MintPy can inherit zero-NoData flags from source interferograms.
                // Explicit dataset declarations and fill markers remain authoritative.
                if (inheritedZero && !local && number == 0 && name is ("NO_DATA_VALUE" or "NoDataValue" or "NoData"))
                    continue;
                if (!double.IsFinite(number)) continue;
                // A text or float64 sentinel is compared in the precision of the stored samples.
                // Epsilon comparisons also erase legitimate adjacent float32 observations.
                double stored = data.Type.Class == H5DataTypeClass.FloatingPoint && data.Type.Size == 4
                    ? (double)(float)number : number;
                if (number != 0 && stored == 0)
                    throw new InvalidDataException($"NoData for {data.Name} would round to zero.");
                if (double.IsFinite(stored)) missing.Add(stored);
            }
        }
        return missing;
    }

    internal static DateOnly ParseDate(string text)
    {
        if (string.IsNullOrWhiteSpace(text))
            throw new InvalidDataException("Missing acquisition date.");
        text = text.TrimEnd('\0').Trim();
        string pattern = text.Length == 8 ? "yyyyMMdd" : "yyyy-MM-dd";
        if (!DateOnly.TryParseExact(text, pattern, CultureInfo.InvariantCulture, DateTimeStyles.None, out var day))
            throw new InvalidDataException($"Invalid acquisition date: {text}.");
        return day;
    }

    internal static RasterInfo Inspect(IH5Group file, string name, ReadBudget budget, CancellationToken token,
        Func<int, string>? coordinateUnit = null) => Inspect(file, name, budget, token, out _, coordinateUnit);

    internal static RasterInfo Inspect(IH5Group file, string name, ReadBudget budget, CancellationToken token,
        out PhysicalSamples samples, Func<int, string>? coordinateUnit)
    {
        var data = Hdf.Required(file, name);
        var shape = Hdf.Dimensions(data, 3);
        var metadata = new RasterMetadata(file, data);
        if (data.Type.Class is not (H5DataTypeClass.FixedPoint or H5DataTypeClass.FloatingPoint) ||
            (metadata.Get("FILE_TYPE") is { Length: > 0 } kind &&
             !string.Equals(kind, "timeseries", StringComparison.OrdinalIgnoreCase)))
            throw new InvalidDataException("Expected a numeric displacement time series.");
        samples = metadata.Samples(displacement: true);
        var native = CheckedAxes(metadata.Geometry(shape[1], shape[2]), coordinateUnit);
        var grid = new RasterGrid(native.Height, native.Width,
            native.Epsg ?? throw new InvalidDataException("An explicit EPSG code is required."),
            native.XFirst, native.YFirst, native.XStep, native.YStep);
        var dates = Hdf.Required(file, "date");
        if (Hdf.Dimensions(dates, 1)[0] != shape[0])
            throw new InvalidDataException("Date count differs from the number of displacement planes.");
        budget.Reserve(shape[0], 128, "acquisition dates");
        var labels = Hdf.Strings(dates, budget);
        var days = new DateOnly[shape[0]];
        for (int index = 0; index < days.Length; index++)
        {
            token.ThrowIfCancellationRequested();
            days[index] = ParseDate(labels[index]);
            if (index > 0 && days[index] <= days[index - 1])
                throw new InvalidDataException("Acquisition dates must be unique and strictly increasing.");
        }
        var datasets = file.Children().OfType<IH5Dataset>()
            .Where(candidate => candidate.Space.Rank == 3 &&
                candidate.Space.Dimensions[0] == (ulong)days.Length && HasUnitScope(candidate) &&
                candidate.Type.Class is H5DataTypeClass.FixedPoint or H5DataTypeClass.FloatingPoint)
            .Select(candidate => candidate.Name).Append(name)
            .Distinct(StringComparer.Ordinal).Order(StringComparer.Ordinal).ToArray();
        return new RasterInfo(grid, days, name, datasets, metadata.Component(), metadata.Unit(),
            metadata.Reference(grid))
        { Native = native };
    }
}
