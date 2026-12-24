namespace Studio.Raster;

/// <summary>Zero-based source window. Both dimensions count cells.</summary>
public sealed record RasterWindow(int Row, int Column, int Height, int Width)
{
    public bool Fits(int height, int width) =>
        FitsAxis(Row, Height, height) && FitsAxis(Column, Width, width);

    public bool CanAppendCell(int row, int column) =>
        Height == 1 && Row == row && (long)Column + Width == column;

    // Do not add untrusted signed coordinates before testing containment.
    internal static bool FitsAxis(int start, int length, int limit) =>
        start >= 0 && length > 0 && length <= limit && start <= limit - length;
}

/// <summary>XFirst and YFirst locate the outer corner of the first pixel.</summary>
public sealed record RasterGrid(
    int Height, int Width, int Epsg, double XFirst, double YFirst, double XStep, double YStep)
{
    // Account for both native and nested window translations. In a window
    // starting near zero, rounding in the large native offset still matters.
    public static bool SameOrigin(double first, double step, int nativeOffset, int relativeOffset, double actual)
    {
        double shift = relativeOffset * step;
        double expected = first + shift;
        if (!double.IsFinite(actual) || !double.IsFinite(expected)) return false;
        if (expected == actual) return true;
        double scale = Math.Max(Math.Abs(first), Math.Max(Math.Abs(nativeOffset * step), Math.Abs(shift)));
        double tolerance = Math.Min(Math.ScaleB(scale, -49), Math.Abs(step) / 4);
        return Math.Abs(expected - actual) <= tolerance;
    }
}

/// <summary>Threshold is mandatory if a temporal coherence file is selected.</summary>
public sealed record RasterReadOptions(
    string Dataset = "timeseries",
    RasterWindow? Window = null,
    string? MaskPath = null,
    string? CoherencePath = null,
    double? CoherenceThreshold = null,
    long MaxBytes = RasterLimits.DefaultBytes)
{
    // The host supplies its offline CRS catalogue. The HDF reader has no native GIS dependency.
    public Func<int, string>? CoordinateUnit { get; init; }
    public bool CaptureExclusions { get; init; }
    public bool ReadNetwork { get; init; } = true;
}

public static class RasterLimits
{
    public const long DefaultBytes = 512L * 1024 * 1024;
    public const long BlockBytes = 32L * 1024 * 1024;
    public const int PreviewCells = 256 * 256;
    public const int PreviewWindows = 8;

    public static void ValidatePreview(RasterWindow[] windows)
    {
        ArgumentNullException.ThrowIfNull(windows);
        if (windows.Length is < 1 or > PreviewWindows)
            throw new ArgumentException($"한 번에 1~{PreviewWindows}개 영역을 요청하세요.");
        if (windows.Any(w => w is null || !w.Fits(int.MaxValue, int.MaxValue) ||
            (long)w.Width * w.Height > PreviewCells))
            throw new ArgumentException($"행과 열은 0부터 세며 각 영역에서 1~{PreviewCells}칸을 선택하세요.");
    }
}

public sealed record RasterScan(RasterInfo Native, RasterGrid Grid, RasterWindow Window,
    SourceFingerprint[] Sources);

/// <summary>Only declared reference metadata. Row and column always use native source coordinates.</summary>
public sealed record RasterReference(DateOnly? Date, int? Row, int? Column, string? OrbitDirection);

/// <summary>The native grid and units before windowing and conversion to metres.</summary>
public sealed record RasterInfo(
    RasterGrid Grid, DateOnly[] Dates, string Dataset, string[] Datasets,
    string Component, string SourceUnit, RasterReference? Reference = null)
{
    // Only used when matching native companion grids. The exported CRS remains the declared EPSG.
    internal NativeGeometry? Native { get; init; }
    public string PositiveDirection => Components.PositiveDirection(Component);
}

/// <summary>Unknown connectivity does not erase an observation. Missing and disconnected cells are excluded.</summary>
public enum NetworkStatus : byte
{
    Unknown,
    Connected,
    Missing,
    Disconnected,
    NotApplicable
}

/// <summary>The first quality gate that excluded a pixel, before testing the observation graph.</summary>
public enum QualityExclusion : byte { None, Mask, Coherence }

/// <summary>Null size and digest preserve the absence of a companion at read time.</summary>
public sealed record SourceFingerprint(string Path, long? Size, string? Sha256);

/// <summary>
/// ValuesMeters uses (date * Grid.Height + row) * Grid.Width + column.
/// NaN marks a missing observation. Network has one status per spatial cell.
/// Grid is the returned footprint and Window is expressed in source coordinates.
/// </summary>
public sealed record RasterSeries(
    RasterGrid Grid, DateOnly[] Dates, double[] ValuesMeters,
    string Component, string SourceUnit, NetworkStatus[] Network,
    SourceFingerprint[] Sources, RasterWindow Window, RasterReference? Reference = null)
{
    public QualityExclusion[]? Exclusions { get; init; }
    internal RasterGrid? NativeGrid { get; init; }

    // Reproduce a one-cell read even when a cropped profile starts between
    // fractional grid lines. Rounding a row origin first can change the last bit.
    public double ColumnCenter(int column)
    {
        if ((uint)column >= Grid.Width) throw new ArgumentOutOfRangeException(nameof(column));
        var native = NativeGrid ?? Grid;
        int index = NativeGrid is null ? column : checked(Window.Column + column);
        return native.XFirst + index * native.XStep + 0.5 * native.XStep;
    }

    public string PositiveDirection => Components.PositiveDirection(Component);
}

public sealed class SourceChangedException(string path)
    : IOException("원본 자료가 바뀌었습니다. 분석 전에 자료를 다시 여세요.")
{
    public string Path { get; } = path;
}

public sealed class RasterInputException : IOException
{
    public string Code { get; }

    internal RasterInputException(string code, string message, Exception? inner = null)
        : base(message, inner) => Code = code;

    internal static RasterInputException MemoryLimit(string message) => new("raster_memory_limit", message);

    internal static RasterInputException GridMismatch(string role) => role switch
    {
        "mask" => new("raster_mask_grid", "마스크의 격자가 원본 자료와 다릅니다."),
        "temporalCoherence" => new("raster_coherence_grid", "일관성 자료의 격자가 원본 자료와 다릅니다."),
        "velocityStd" => new("raster_deviation_grid", "표준편차 자료의 격자가 속도 지도와 다릅니다."),
        _ => new("raster_network_grid", "관측망 자료의 격자가 원본 자료와 다릅니다.")
    };
}

internal static class Components
{
    internal static string PositiveDirection(string component) => component switch
    {
        "los" => "toward-satellite",
        "east" => "east",
        "up" => "up",
        _ => throw new InvalidDataException($"Unsupported displacement component: {component}")
    };
}
