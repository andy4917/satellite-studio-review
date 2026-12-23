using OSGeo.OSR;
using Studio.Gis;
using Studio.Raster;

namespace Studio.Slope;

internal readonly record struct XY(double X, double Y)
{
    public static XY operator -(XY a, XY b) => new(a.X - b.X, a.Y - b.Y);
    internal XY OnSection(XY axis) => new(X * axis.X + Y * axis.Y, -X * axis.Y + Y * axis.X);
}

/// <summary>One shared WGS84 local frame for all strips, with cell centres in strip-major order.</summary>
internal sealed record LocalFrame(SlopeFrame Frame, XY[] Positions, XY[] EastAxes, double[]? Widths)
{
    internal static LocalFrame Project(RasterGrid grid, RasterCell[] cells, int along, bool? byRows,
        bool withEast, CancellationToken token)
    {
        // Studio.Gis initializes the offline GDAL runtime and validates the source CRS and grid.
        _ = GeoRaster.Metric(grid.Epsg);
        _ = GeoRaster.Bounds(grid);
        try
        {
            using var native = new SpatialReference(null);
            using var wgs84 = new SpatialReference(null);
            using var local = new SpatialReference(null);
            using var options = new CoordinateTransformationOptions();
            if (!options.SetBallparkAllowed(false))
                throw new InvalidDataException("Unable to require an explicit coordinate transformation.");
            Define(native, grid.Epsg);
            Define(wgs84, 4326);
            using var toGeo = new CoordinateTransformation(native, wgs84, options);
            XY Center(RasterCell cell) => Transform(toGeo,
                grid.XFirst + (cell.Column + .5) * grid.XStep, grid.YFirst + (cell.Row + .5) * grid.YStep);

            var geo = new XY[cells.Length];
            for (int i = 0; i < cells.Length; i++)
            {
                token.ThrowIfCancellationRequested();
                geo[i] = Center(cells[i]);
                if (Math.Abs(geo[i].X) > 180 || Math.Abs(geo[i].Y) >= 90)
                    throw new ArgumentException("A local slope requires geographic cell centres away from the poles.");
            }
            if (geo.Max(p => p.X) - geo.Min(p => p.X) > 180)
                throw new ArgumentException("A single local slope cannot cross the antimeridian.");
            double lon = geo.Average(p => p.X), lat = geo.Average(p => p.Y);
            string definition = FormattableString.Invariant(
                $"+proj=aeqd +lat_0={lat:R} +lon_0={lon:R} +datum=WGS84 +units=m +type=crs");
            if (local.ImportFromProj4(definition) != 0)
                throw new InvalidDataException("The local azimuthal equidistant CRS could not be created.");
            local.SetAxisMappingStrategy(AxisMappingStrategy.OAMS_TRADITIONAL_GIS_ORDER);
            using var toLocal = new CoordinateTransformation(wgs84, local, options);
            var xy = new XY[geo.Length];
            for (int i = 0; i < geo.Length; i++)
            {
                token.ThrowIfCancellationRequested();
                xy[i] = Transform(toLocal, geo[i].X, geo[i].Y);
            }
            var axis = SectionAxis(xy, along);
            var east = withEast ? ProjectEast(geo, xy, axis, wgs84, local, options, token) : new XY[cells.Length];
            var widths = byRows.HasValue ? new double[cells.Length / along] : null;
            var origin = xy[0];
            for (int i = 0; i < cells.Length; i++)
            {
                token.ThrowIfCancellationRequested();
                if (widths is not null)
                {
                    var cell = cells[i];
                    var neighbour = byRows == true ? cell with { Column = cell.Column + 1 } : cell with { Row = cell.Row + 1 };
                    var point = Center(neighbour);
                    var width = Math.Abs((Transform(toLocal, point.X, point.Y) - xy[i]).OnSection(axis).Y);
                    if (!double.IsFinite(width) || width < 1e-7)
                        throw new ArgumentException("The grid has no measurable width perpendicular to the section.");
                    widths[i / along] += width / along;
                }
                xy[i] = (xy[i] - origin).OnSection(axis);
                if (i % along != 0 && xy[i].X <= xy[i - 1].X)
                    throw new ArgumentException("The section is not monotonic in local ground coordinates.");
            }
            return new(new(lon, lat, axis.X, axis.Y), xy, east, widths);
        }
        catch (ApplicationException ex)
        {
            throw new InvalidDataException("The selected cells could not be projected to local metres.", ex);
        }
    }

    private static void Define(SpatialReference reference, int epsg)
    {
        if (reference.ImportFromEPSG(epsg) != 0)
            throw new InvalidDataException($"Cannot load EPSG:{epsg}.");
        reference.SetAxisMappingStrategy(AxisMappingStrategy.OAMS_TRADITIONAL_GIS_ORDER);
    }

    private static XY Transform(CoordinateTransformation transform, double x, double y, double z = 0)
    {
        var result = new double[3];
        transform.TransformPoint(result, x, y, z);
        if (!double.IsFinite(result[0]) || !double.IsFinite(result[1]))
            throw new InvalidDataException("Coordinate transformation produced no ground position.");
        return new(result[0], result[1]);
    }

    private static XY SectionAxis(XY[] points, int along)
    {
        double x = 0, y = 0;
        int count = points.Length / along;
        for (int i = 0; i < points.Length; i += along)
        {
            var delta = points[i + along - 1] - points[i];
            x += delta.X / count;
            y += delta.Y / count;
        }
        var norm = double.Hypot(x, y);
        if (!double.IsFinite(norm) || norm <= 1e-7)
            throw new ArgumentException("Choose distinct cell centres separated by a positive horizontal distance.");
        return new(x / norm, y / norm);
    }

    private static XY[] ProjectEast(XY[] geo, XY[] xy, XY axis, SpatialReference wgs84, SpatialReference local,
        CoordinateTransformationOptions options, CancellationToken token)
    {
        // Project a one-metre tangent step at each individual site. True east is (-sin λ, cos λ, 0)
        // in Earth-centred Cartesian coordinates, even when grid east differs from true east.
        using var earth = new SpatialReference(null);
        Define(earth, 4978);
        using var toEarth = new CoordinateTransformation(wgs84, earth, options);
        using var toLocal = new CoordinateTransformation(earth, local, options);
        var origin = new double[3];
        var east = new XY[geo.Length];
        for (int i = 0; i < geo.Length; i++)
        {
            token.ThrowIfCancellationRequested();
            toEarth.TransformPoint(origin, geo[i].X, geo[i].Y, 0);
            var (sin, cos) = Math.SinCos(geo[i].X * (Math.PI / 180));
            var point = Transform(toLocal, origin[0] - sin, origin[1] + cos, origin[2]);
            east[i] = (point - xy[i]).OnSection(axis);
        }
        return east;
    }
}
