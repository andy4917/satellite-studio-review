using System.Globalization;
using NetTopologySuite.Geometries;

namespace Studio.Catalog;

/// <summary>Request construction and the corresponding local filters, including unfiltered baseline stacks.</summary>
internal sealed class CatalogSelection
{
    private const int MaxResults = 10_000;
    private readonly CatalogQuery query;
    private readonly Geometry area;
    private readonly string[] modes;
    internal CatalogScene? Reference { get; }
    internal Uri Uri { get; }
    internal int Limit => Reference is null ? query.Limit : MaxResults;
    internal CatalogProduct Product => query.Product;

    internal CatalogSelection(CatalogQuery query, CatalogScene? reference)
    {
        ArgumentNullException.ThrowIfNull(query);
        if (query.Start == default || query.End < query.Start || query.Limit is < 1 or > MaxResults
            || query.RelativeOrbit is <= 0 || (query.Direction is { } direction && !Enum.IsDefined(direction)))
            throw new CatalogException(CatalogError.InvalidQuery,
                $"Check the UTC date range, positive orbit, direction and limit (1–{MaxResults}).");

        this.query = query;
        Reference = reference;
        var (dataset, level) = SceneRules.Product(query.Product);
        area = Footprints.SearchArea(query.Area);
        modes = SceneRules.Modes(query.Product, query.Polarization);
        var parameters = new Dictionary<string, string>
        {
            ["output"] = "geojson",
            ["maxResults"] = Limit.ToString(CultureInfo.InvariantCulture)
        };
        if (reference is null)
        {
            parameters["dataset"] = dataset;
            parameters["processingLevel"] = level;
            parameters["intersectsWith"] = area.AsText();
            parameters["start"] = query.Start.ToString("yyyy-MM-dd", CultureInfo.InvariantCulture) + "T00:00:00Z";
            parameters["end"] = query.End.ToString("yyyy-MM-dd", CultureInfo.InvariantCulture) + "T23:59:59Z";
            if (query.RelativeOrbit.HasValue)
                parameters["relativeOrbit"] = query.RelativeOrbit.Value.ToString(CultureInfo.InvariantCulture);
            if (query.Direction.HasValue)
                parameters["flightDirection"] = query.Direction.Value.ToString().ToUpperInvariant();
            if (modes.Length > 0)
                parameters["polarization"] = string.Join(',', modes);
        }
        else
        {
            if (!SceneRules.IsSentinel(query.Product))
                throw new CatalogException(CatalogError.UnsupportedProduct,
                    "Only Sentinel-1 SLC or burst scenes support this baseline search.");
            if (reference.Product != query.Product || string.IsNullOrWhiteSpace(reference.SceneName)
                || reference.SceneName.Length > 250 || reference.SceneName.Any(c => !char.IsAsciiLetterOrDigit(c)
                    && c is not ('_' or '-' or '.'))
                || SceneRules.MissingMetadata(reference) is not null
                || OutsideQuery(reference, Footprints.FromWkt(reference.FootprintWkt)) is not null)
                throw new CatalogException(CatalogError.InvalidQuery, "Choose a matching reference from this search.");
            // The baseline endpoint does not support search date or AOI filters.
            parameters["reference"] = reference.SceneName;
        }
        var endpoint = reference is null ? "param" : "baseline";
        var encoded = string.Join('&', parameters.Select(p => p.Key + "=" + Uri.EscapeDataString(p.Value)));
        if (encoded.Length > 8_000)
            throw new CatalogException(CatalogError.SizeLimit, "The encoded search area exceeds the URL size limit.");
        Uri = new Uri($"https://api.daac.asf.alaska.edu/services/search/{endpoint}?{encoded}");
    }

    internal ExclusionReason? Exclude(CatalogScene scene, Geometry footprint)
    {
        if (OutsideQuery(scene, footprint) is { } reason)
            return reason;
        if (Reference is null)
            return null;
        if ((SceneRules.MissingMetadata(scene) ?? SceneRules.Incompatible(Reference, scene)) is { } mismatch)
            return mismatch;
        if (!Reference.Polarization!.Split('+').Intersect(scene.Polarization!.Split('+')).Any())
            return ExclusionReason.PolarizationMismatch;
        return SceneRules.HasBaseline(scene) ? null : ExclusionReason.MissingBaseline;
    }

    private ExclusionReason? OutsideQuery(CatalogScene scene, Geometry footprint)
    {
        var day = DateOnly.FromDateTime(scene.Acquired.UtcDateTime);
        if (day < query.Start || day > query.End)
            return ExclusionReason.OutsideDates;
        if (query.RelativeOrbit is not null && scene.RelativeOrbit != query.RelativeOrbit)
            return ExclusionReason.DifferentTrack;
        if (query.Direction is not null && scene.Direction != query.Direction)
            return ExclusionReason.DifferentDirection;
        if (modes.Length > 0 && !modes.Contains(scene.Polarization))
            return ExclusionReason.PolarizationMismatch;
        return area.Intersects(footprint) ? null : ExclusionReason.OutsideArea;
    }
}
