using Studio.Raster;

namespace Studio.Gis;

/// <summary>Zero-based cell on the original grid, not a resampled map tile.</summary>
public readonly record struct RasterCell(int Row, int Column);

/// <summary>Geographic coordinates have no constant conversion to metres.</summary>
public sealed record MetricInfo(int Epsg, bool IsProjected, double? MetresPerUnit);

/// <summary>Geographic envelope in WGS84 degrees. West greater than East denotes a dateline crossing.</summary>
public sealed record GeoBounds(double West, double South, double East, double North)
{
    public bool CrossesAntimeridian => West > East;
}

/// <summary>When HasNoData is true, a null NoDataValue denotes NaN. An absent unit remains empty.</summary>
public sealed record GeoRasterInfo(
    RasterGrid Grid, string Unit, string Description, string DataType,
    bool HasNoData, double? NoDataValue, GeoBounds Bounds, string SourceVersion);

/// <summary>Source-coordinate window, its native subset grid and row-major cells. Null denotes missing data.</summary>
public sealed record GeoRasterTile(
    GeoRasterInfo Source, RasterGrid Grid, RasterWindow Window, double?[] Values);
