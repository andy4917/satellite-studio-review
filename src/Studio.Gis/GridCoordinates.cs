using Studio.Raster;

namespace Studio.Gis;

public static partial class GeoRaster
{
    /// <summary>Resolve the horizontal unit from the EPSG definition shipped with GDAL.</summary>
    public static string CoordinateUnit(int epsg)
    {
        using var reference = GdalRuntime.Reference(epsg);
        var name = reference.IsProjected() != 0 ? reference.GetLinearUnitsName() : reference.GetAngularUnitsName();
        if (string.IsNullOrWhiteSpace(name) || name.Equals("unknown", StringComparison.OrdinalIgnoreCase))
            throw new InvalidDataException($"EPSG {epsg}의 좌표 단위를 확인할 수 없습니다.");
        return name;
    }

    /// <summary>Return the CRS linear unit, without treating angular coordinates as metric distances.</summary>
    public static MetricInfo Metric(int epsg)
    {
        using var reference = GdalRuntime.Reference(epsg);
        if (reference.IsProjected() == 0)
            return new MetricInfo(epsg, false, null);
        var factor = reference.GetLinearUnits();
        if (!double.IsFinite(factor) || factor <= 0 ||
            string.Equals(reference.GetLinearUnitsName(), "unknown", StringComparison.OrdinalIgnoreCase))
            throw new InvalidDataException("The projected CRS has no usable linear unit.");
        return new MetricInfo(epsg, true, factor);
    }

    /// <summary>Map a WGS84 point into the original half-open pixel grid. Outside returns null.</summary>
    public static RasterCell? Locate(RasterGrid grid, double longitude, double latitude)
    {
        ValidateGrid(grid);
        if (longitude is not (>= -180 and <= 180))
            throw new ArgumentOutOfRangeException(nameof(longitude));
        if (latitude is not (>= -90 and <= 90))
            throw new ArgumentOutOfRangeException(nameof(latitude));

        return LocateNative(grid, longitude, latitude, 4326);
    }

    /// <summary>Locate an easting/northing pair in the declared source CRS's native linear units.</summary>
    public static RasterCell? LocateProjected(RasterGrid grid, double x, double y, int sourceEpsg)
    {
        ValidateGrid(grid);
        if (!double.IsFinite(x))
            throw new ArgumentOutOfRangeException(nameof(x));
        if (!double.IsFinite(y))
            throw new ArgumentOutOfRangeException(nameof(y));
        if (!Metric(sourceEpsg).IsProjected)
            throw new ArgumentException("Specify the projected EPSG of the survey points.", nameof(sourceEpsg));
        return LocateNative(grid, x, y, sourceEpsg);
    }

    private static RasterCell? LocateNative(RasterGrid grid, double x, double y, int sourceEpsg)
    {
        if (grid.Epsg != sourceEpsg)
        {
            try
            {
                using var transform = GdalRuntime.Transform(sourceEpsg, grid.Epsg);
                var xy = new double[3];
                transform.TransformPoint(xy, x, y, 0);
                if (!double.IsFinite(xy[0]) || !double.IsFinite(xy[1]))
                    throw new InvalidDataException("The point could not be projected onto this grid.");
                x = SnapProjected(xy[0], grid.XFirst, grid.XStep);
                y = SnapProjected(xy[1], grid.YFirst, grid.YStep);
            }
            catch (ApplicationException ex)
            {
                throw new InvalidDataException("The point could not be projected onto this grid.", ex);
            }
        }
        int row = FindIndex(y, grid.YFirst, grid.YStep, grid.Height);
        int col = FindIndex(x, grid.XFirst, grid.XStep, grid.Width);
        return row < 0 || col < 0 ? null : new RasterCell(row, col);
    }

    /// <summary>Envelope of the outside pixel edges, with densification for nonlinear projections.</summary>
    public static GeoBounds Bounds(RasterGrid grid)
    {
        ValidateGrid(grid);
        var xLast = grid.XFirst + grid.Width * grid.XStep;
        var yLast = grid.YFirst + grid.Height * grid.YStep;
        var minX = Math.Min(grid.XFirst, xLast);
        var minY = Math.Min(grid.YFirst, yLast);
        var maxX = Math.Max(grid.XFirst, xLast);
        var maxY = Math.Max(grid.YFirst, yLast);
        if (grid.Epsg == 4326)
            return new GeoBounds(minX, minY, maxX, maxY);
        try
        {
            using var transform = GdalRuntime.Transform(grid.Epsg, 4326);
            var envelope = new double[4];
            transform.TransformBounds(envelope, minX, minY, maxX, maxY, 21);
            if (envelope[0] is not (>= -180 and <= 180) || envelope[2] is not (>= -180 and <= 180)
                || envelope[1] is not (>= -90 and <= 90) || envelope[3] is not (>= -90 and <= 90)
                || envelope[1] >= envelope[3] || envelope[0] == envelope[2])
                throw new InvalidDataException("The grid does not have a valid geographic extent.");
            return new GeoBounds(envelope[0], envelope[1], envelope[2], envelope[3]);
        }
        catch (ApplicationException ex)
        {
            throw new InvalidDataException("The grid could not be transformed to WGS84.", ex);
        }
    }

    private static void ValidateGrid(RasterGrid grid)
    {
        ArgumentNullException.ThrowIfNull(grid);
        static bool Invalid(double origin, double step, int count)
        {
            var stop = origin + count * step;
            return count <= 0 || !double.IsFinite(origin) || !double.IsFinite(step) || !double.IsFinite(stop)
                || origin + step == origin || stop - step == stop;
        }
        if (grid.Epsg <= 0 || Invalid(grid.XFirst, grid.XStep, grid.Width) || Invalid(grid.YFirst, grid.YStep, grid.Height))
            throw new ArgumentException("A finite, nonempty axis-aligned grid and a positive EPSG code are required.", nameof(grid));
        if (grid.Epsg == 4326 &&
            (Math.Abs(grid.XFirst) > 180 || Math.Abs(grid.XFirst + grid.Width * grid.XStep) > 180
             || Math.Abs(grid.YFirst) > 90 || Math.Abs(grid.YFirst + grid.Height * grid.YStep) > 90))
            throw new ArgumentException("The grid extends outside the WGS84 longitude/latitude range.", nameof(grid));
    }

    private static double SnapProjected(double coordinate, double origin, double step)
    {
        // Match the V11 plate_cell tolerance for projection noise, in pixels.
        var index = (coordinate - origin) / step;
        var nearest = Math.Round(index);
        return Math.Abs(index - nearest) <= 1e-9 ? origin + nearest * step : coordinate;
    }

    private static int FindIndex(double coordinate, double origin, double step, int size)
    {
        // Compare actual grid edges. Dividing a step such as 0.1 into a
        // coordinate difference can place the edge just below an integer.
        bool Before(int edge) =>
            step > 0 ? coordinate < origin + edge * step : coordinate > origin + edge * step;
        if (Before(0) || !Before(size))
            return -1;
        int low = 0, high = size;
        while (high - low > 1)
        {
            int middle = low + (high - low) / 2;
            if (Before(middle))
                high = middle;
            else
                low = middle;
        }
        return low;
    }
}
