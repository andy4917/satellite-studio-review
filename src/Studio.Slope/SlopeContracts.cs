using Studio.Gis;
using Studio.Raster;

namespace Studio.Slope;

/// <summary>Direction from the upper endpoint A to the lower endpoint B in grid index order.</summary>
public enum SlopeDirection { Rows, RowsReverse, Columns, ColumnsReverse }

/// <summary>
/// Defaults to the first acquisition and a 1 vertical to 2 horizontal initial profile.
/// A pair may replace the ratio by supplying both distance and height. For LOS, supply
/// one incidence angle from vertical or one per cell in row-major source.Grid order.
/// </summary>
public sealed record SlopeOptions(
    DateOnly? ReferenceDate = null,
    double VerticalOverHorizontal = .5,
    double? DistanceMeters = null,
    double? HeightMeters = null,
    bool AssumeVertical = false,
    double? IncidenceDegrees = null,
    double[]? IncidenceGridDegrees = null);

/// <summary>Origin of the local WGS84 azimuthal equidistant projection and its section unit vector.</summary>
public sealed record SlopeFrame(double LongitudeDegrees, double LatitudeDegrees, double AxisEast, double AxisNorth);

/// <summary>Along A to B, transverse to the left, and up. All components are in metres.</summary>
public readonly record struct SlopeVector(double AlongMeters, double TransverseMeters, double UpMeters);

/// <summary>Cell is relative to Grid. SourceCell includes the native Window offset.</summary>
public sealed record SlopeNode(
    RasterCell Cell, RasterCell SourceCell, NetworkStatus Network, NetworkStatus? EastNetwork,
    double? IncidenceDegrees, SlopeVector Baseline);

/// <summary>Observation change since the geometry reference date and the resulting local position.</summary>
public sealed record SlopeSample(SlopeVector Displacement, SlopeVector Position);

/// <summary>Signed heights use A minus B. Undefined ratios are null.</summary>
public sealed record SlopeMetrics(
    double HorizontalDistanceMeters, double HeightDifferenceMeters, double HeightChangeMeters,
    double AngleDegrees, double AngleChangeDegrees, double LengthMeters,
    double? RatioHorizontalOverVertical, double? GradePercent);

/// <summary>Samples follow the centerline. A missing endpoint makes Metrics null.</summary>
public sealed record SlopeEpoch(DateOnly Date, SlopeSample?[] Samples, SlopeMetrics? Metrics);

/// <summary>
/// MapDistanceMeters is the original projection along the section axis before overrides.
/// InitialDistanceMeters includes any transverse offset of the endpoints.
/// </summary>
public sealed record SlopeStrip(
    int Index, double MapDistanceMeters, double? NativeWidthMeters, double InitialDistanceMeters,
    double InitialHeightMeters, double InitialAngleDegrees, SlopeNode[] Centerline, SlopeEpoch[] Epochs);

/// <summary>Reference is the source metadata. ReferenceDate is the chosen geometry reference.</summary>
public sealed record SlopeResult(
    RasterGrid Grid, RasterWindow Window, RasterReference? Reference, string Component,
    string SourceUnit, string PositiveDirection, string? EastSourceUnit,
    DateOnly ReferenceDate, SlopeDirection? Direction, bool DistanceOverridden,
    SlopeFrame Frame, SlopeStrip[] Strips)
{
    public string DistanceUnit => "m";
    public string AngleUnit => "degrees";
    public bool AssumeVertical => Component == "los";
    public bool EastAssumedZero => EastSourceUnit is null;
    public bool NorthAssumedZero => true;
}
