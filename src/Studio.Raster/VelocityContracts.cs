namespace Studio.Raster;

/// <summary>Read-only inspection can describe the native cells without assigning a CRS.
/// GIS operations still require an explicitly identified coordinate system.</summary>
public sealed record NativeGeometry(int Height, int Width, int? Epsg, double XFirst,
    double YFirst, double XStep, double YStep, string? XUnit, string? YUnit);

public sealed record VelocityInput(string Path, int? Row = null, int? Column = null, string? MaskPath = null,
    string? CoherencePath = null, double? CoherenceThreshold = null);

public enum RateSupport { Numeric, NoData, Filtered }

public sealed record VelocityPoint(int Row, int Column, RateSupport Status,
    double? MillimetresPerYear, double? SourceStdMillimetresPerYear, double? TemporalCoherence);

/// <summary>Row-major cells on the source's native grid. Rates and standard deviations use mm/year.</summary>
public sealed record VelocityTile(RasterWindow Window, double?[] Values, RateSupport[] Support,
    double?[]? SourceStd, double?[]? TemporalCoherence);

/// <summary>Numbers in a supplied rate map are not evidence of acquisition support or a new fit.</summary>
public sealed record VelocityReport(NativeGeometry Grid, string SourceUnit, string Unit, string Component,
    string PositiveDirection, RasterReference? DeclaredReference, DateOnly? Start, DateOnly? End,
    long NumericCells, long ZeroCells, long NoDataCells, long FilteredCells,
    double? Minimum, double? Maximum, double? Mean, bool HasSourceStd, bool HasMask,
    double? CoherenceThreshold, VelocityPoint? Point, SourceFingerprint[] Sources);
