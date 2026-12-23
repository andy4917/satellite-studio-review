using System.Globalization;
using System.Text.Json;
using NetTopologySuite.Geometries;
using NetTopologySuite.IO;

namespace Studio.Catalog;

/// <summary>Validate WGS84 input locally. An unsupported area must never become a broader query.</summary>
internal static class Footprints
{
    private const int MaxVertices = 4096;
    private const int MaxWktLength = 256 * 1024;
    private static readonly GeometryFactory Factory = new(new PrecisionModel(), 4326);

    internal static Geometry SearchArea(string value)
    {
        if (string.IsNullOrWhiteSpace(value) || value.Length > 6_000)
            throw InvalidArea();

        var text = value.Trim();
        Geometry area;
        if (char.IsAsciiLetter(text[0]))
        {
            // https://docs.asf.alaska.edu/api/keywords/ — intersectsWith
            // ASF ignores interior rings and does not accept MultiPolygon.
            area = ReadWkt(text, CatalogError.InvalidQuery);
            if (area is not (Point or Polygon { NumInteriorRings: 0 }))
                throw new CatalogException(CatalogError.InvalidQuery,
                    "Use one point or a polygon without holes. Search separate areas individually.");
        }
        else
        {
            var values = text.Split(',', StringSplitOptions.TrimEntries);
            if (values.Length == 1)
                values = text.Split((char[]?)null, StringSplitOptions.RemoveEmptyEntries);
            if (values.Length is not (2 or 4))
                throw InvalidArea();

            Span<double> xy = stackalloc double[4];
            for (var i = 0; i < values.Length; i++)
                if (!double.TryParse(values[i], NumberStyles.Float, CultureInfo.InvariantCulture, out xy[i]))
                    throw InvalidArea();

            if (values.Length == 2)
                area = Factory.CreatePoint(new Coordinate(xy[0], xy[1]));
            else if (xy[0] < xy[2] && xy[1] < xy[3])
                area = Factory.CreatePolygon([
                    new(xy[0], xy[1]), new(xy[2], xy[1]), new(xy[2], xy[3]),
                    new(xy[0], xy[3]), new(xy[0], xy[1])]);
            else
                throw InvalidArea();
        }
        if (!Valid(area) || area.EnvelopeInternal.Width > 180)
            throw InvalidArea();
        return area;
    }

    internal static Geometry FromWkt(string value)
    {
        var geometry = ReadWkt(value, CatalogError.InvalidCriteria);
        if (!ValidFootprint(geometry))
            throw new CatalogException(CatalogError.InvalidCriteria, "A selected scene has an invalid footprint.");
        return geometry;
    }

    internal static Geometry FromGeoJson(JsonElement value)
    {
        // Check dimensions and count before asking the geometry engine for topology.
        var remaining = MaxVertices;
        LinearRing Ring(JsonElement points)
        {
            var length = points.GetArrayLength();
            if (length < 4 || length > remaining)
                throw new JsonException();
            remaining -= length;
            var coordinates = new Coordinate[length];
            var i = 0;
            foreach (var point in points.EnumerateArray())
            {
                if (point.GetArrayLength() is not (2 or 3))
                    throw new JsonException();
                coordinates[i++] = new(point[0].GetDouble(), point[1].GetDouble());
            }

            return Factory.CreateLinearRing(coordinates);
        }

        Polygon PolygonFrom(JsonElement rings)
        {
            if (rings.GetArrayLength() < 1 || rings.GetArrayLength() > remaining / 4)
                throw new JsonException();
            return Factory.CreatePolygon(Ring(rings[0]), rings.EnumerateArray().Skip(1).Select(Ring).ToArray());
        }

        var coords = value.GetProperty("coordinates");
        Geometry geometry = value.GetProperty("type").GetString() switch
        {
            "Polygon" => PolygonFrom(coords),
            "MultiPolygon" when coords.GetArrayLength() <= MaxVertices / 4 =>
                Factory.CreateMultiPolygon(coords.EnumerateArray().Select(PolygonFrom).ToArray()),
            _ => throw new JsonException()
        };
        if (!ValidFootprint(geometry))
            throw new JsonException();
        return geometry;
    }

    private static bool ValidFootprint(Geometry geometry) =>
        geometry is Polygon or MultiPolygon && Valid(geometry) &&
        Enumerable.Range(0, geometry.NumGeometries).All(i => geometry.GetGeometryN(i).EnvelopeInternal.Width <= 180);

    private static bool Valid(Geometry geometry) =>
        !geometry.IsEmpty && geometry.NumPoints <= MaxVertices &&
        geometry.Coordinates.All(p => p.X is >= -180 and <= 180 && p.Y is >= -90 and <= 90 &&
                                      double.IsNaN(p.Z) && double.IsNaN(p.M)) && geometry.IsValid;

    private static Geometry ReadWkt(string text, CatalogError code)
    {
        if (!string.IsNullOrWhiteSpace(text) && text.Length <= MaxWktLength)
        {
            // The reader accepts a valid prefix. Reject extra statements and
            // recursive geometry collections before parsing external text.
            text = text.Trim();
            var open = text.IndexOf('(');
            if (open > 0 && text[..open].Trim().ToUpperInvariant() is "POINT" or "POLYGON" or "MULTIPOLYGON"
                && HasOneShape(text.AsSpan(open)))
            {
                try
                {
                    return new WKTReader().Read(text);
                }
                catch (Exception ex) when (ex is ParseException or ArgumentException or FormatException)
                {
                    throw new CatalogException(code, "Invalid coordinate or unclosed polygon in WKT.");
                }
            }
        }

        throw new CatalogException(code, "Invalid two-dimensional WKT point or polygon.");
    }

    private static bool HasOneShape(ReadOnlySpan<char> body)
    {
        if (body.IndexOfAnyExcept("(),+-0123456789.eE \t\r\n") >= 0)
            return false;
        var depth = 0;
        for (var i = 0; i < body.Length; i++)
        {
            if (body[i] == '(' && ++depth > 3)
                return false;
            if (body[i] == ')' && --depth == 0)
                return i == body.Length - 1;
        }
        return false;
    }

    private static CatalogException InvalidArea() => new(CatalogError.InvalidQuery,
        "Use longitude, latitude or west, south, east, north in WGS84. Split areas wider than 180 degrees.");
}
