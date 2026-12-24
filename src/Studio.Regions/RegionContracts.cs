namespace Studio.Regions;

public enum RegionPeriod { Annual, Monthly, Quarterly, Weekly, Observed, Total }
public enum RegionQuantity { Cumulative, Change, Rate, Ols, Stored }
public enum Adjacency { Rook, Queen }
public enum CutObjective { All, Last }
public enum RepresentativeTarget { Mean, Median }
public enum CoverageMode { Cell, Center }

/// <summary>MaxGapDays = 0 permits any bracket length. Interpolation never crosses a missing sample.</summary>
public sealed record SkaterOptions(
    DateOnly Start, DateOnly End, int MaxK = 7,
    RegionPeriod Period = RegionPeriod.Annual,
    RegionQuantity Network = RegionQuantity.Cumulative,
    RegionQuantity Cut = RegionQuantity.Cumulative,
    Adjacency Adjacency = Adjacency.Rook,
    CutObjective Objective = CutObjective.All,
    bool IncludePartial = true,
    int MaxGapDays = 0, int MinimumSamples = 3, long MaxBytes = 536870912);

public sealed record RegionInterval(DateOnly Start, DateOnly End);

/// <summary>Group arrays are ordered by ascending local group number, beginning with group 1.</summary>
public sealed record SkaterBlock(
    int Block, int K, int Cells, int InitialComponents, double Sse, int[] GroupSizes, double[] GroupSse);

/// <summary>Labels are row-major, 0 outside support or block * 1000 + group inside support.</summary>
public sealed record SkaterLevel(int K, double Sse, SkaterBlock[] Blocks, long[] Labels);

public sealed record SkaterSweep(
    int KMin, int KMax, int ValidCells, RegionInterval[] Intervals, SkaterLevel[] Levels,
    string GridFingerprint, string SseUnit);

/// <summary>K is the default. Each block records its actual selection including any overrides.</summary>
public sealed record SkaterSelection(
    int K, double Sse, SkaterBlock[] Blocks, long[] Labels, string GridFingerprint, string SseUnit);

/// <summary>The host supplies the authoritative CRS lookup for the native raster grid.</summary>
public sealed record ProjectedMetricCrs(int Epsg, bool IsProjected, double MetresPerUnit);

/// <summary>
/// FixedCells are additional zero-based row-major indices within the selected raster window.
/// MaxRelations and TimeLimitSeconds apply separately to each group and radius.
/// The time limit bounds the search after building a feasible incumbent. MaxBytes
/// is an estimate for derived buffers, excluding the supplied raster and selection.
/// </summary>
public sealed record PlateOptions(
    DateOnly Start, DateOnly End, double[] RadiiMeters,
    RepresentativeTarget Target = RepresentativeTarget.Mean,
    CoverageMode Coverage = CoverageMode.Cell,
    int[]? FixedCells = null,
    double TimeLimitSeconds = 20, int MaxRelations = 5000000, long MaxBytes = 536870912,
    RegionQuantity Quantity = RegionQuantity.Change, DateOnly? ReferenceDate = null,
    int MaxGapDays = 0, int MinimumSamples = 3);

public sealed record PlateRepresentative(
    int Block, long Label, int Cell, double GroupMean, double TargetValue, double Value);

/// <summary>Cell is local to the read window. SourceRow and SourceColumn refer to the original grid.</summary>
public sealed record PlateStation(
    int Block, long Label, int Cell, int SourceRow, int SourceColumn,
    double EastingMeters, double NorthingMeters, bool Representative, bool Fixed);

/// <summary>Bounds count all stations, including the fixed representative and any extra fixed cells.</summary>
public sealed record PlateGroup(
    int Block, long Label, int Cells, int CoveredCount, int FixedCount,
    int LowerBound, int UpperBound, bool MinimumProven, bool TimedOut);

/// <summary>
/// Both maps are row-major within the selected window. InitiallyCovered includes all fixed stations.
/// A timed-out search can return verified full coverage, without a proven minimum.
/// </summary>
public sealed record PlateLayout(
    double RadiusMeters, int Cells, int InitiallyCoveredCount, int CoveredCount,
    bool CoverageComplete, bool MinimumProven, bool TimedOut,
    PlateGroup[] Groups, PlateStation[] Stations, bool[] InitiallyCovered, bool[] Covered);

public sealed record PlatePlan(
    PlateRepresentative[] Representatives, PlateLayout[] Layouts, string Unit, string PositiveDirection);

public sealed record SkaterRange(int Block, int KMin, int KMax, double[] Sse);

/// <summary>Means of clustering features in native direction, metres or metres per year.</summary>
public sealed record SkaterMeans(long Label, double[] Network, double[] Cuts);

public sealed record SkaterProfile(SkaterSweep Sweep, SkaterRange[] Ranges, SkaterSelection? Selected,
    SkaterMeans[] Means);

public sealed record PlateSites(PlateRepresentative[] Representatives, string Unit, string PositiveDirection);
