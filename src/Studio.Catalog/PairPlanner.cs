using NetTopologySuite.Geometries;

namespace Studio.Catalog;

/// <summary>Plan candidate pairs locally from one or more ASF baseline stacks.</summary>
public static class PairPlanner
{
    // Work and memory limits, not recommendations about scientific quality.
    public const int MaxScenes = 2_000;
    public const int MaxPairs = 100_000;

    public static PairPlan Plan(IReadOnlyList<CatalogScene> scenes, PairCriteria criteria,
        CancellationToken cancellationToken = default)
    {
        cancellationToken.ThrowIfCancellationRequested();
        ArgumentNullException.ThrowIfNull(scenes);
        ArgumentNullException.ThrowIfNull(criteria);
        if (scenes.Count > MaxScenes)
            throw new CatalogException(CatalogError.SizeLimit, $"Select at most {MaxScenes} scenes to plan pairs.");
        if (criteria.Channel is not (Polarization.VV or Polarization.VH or Polarization.HH or Polarization.HV)
            || !double.IsFinite(criteria.MaxDays) || criteria.MaxDays <= 0
            || !double.IsFinite(criteria.MaxMetres) || criteria.MaxMetres <= 0)
            throw new CatalogException(CatalogError.InvalidCriteria,
                "Select one Sentinel-1 channel and finite positive limits in days and metres.");

        var excluded = new List<CatalogExclusion>();
        var selected = new List<(CatalogScene Scene, Geometry Footprint)>();
        var seen = new HashSet<string>(StringComparer.Ordinal);
        foreach (var scene in scenes)
        {
            cancellationToken.ThrowIfCancellationRequested();
            if (scene is null || string.IsNullOrWhiteSpace(scene.Id) ||
                string.IsNullOrWhiteSpace(scene.SceneName) || scene.Acquired == default)
                throw new CatalogException(CatalogError.InvalidCriteria, "Missing scene identity or acquisition time.");
            var reason = !seen.Add(scene.Id) ? ExclusionReason.Duplicate : Exclude(scene, criteria.Channel);
            if (reason is not null)
                excluded.Add(new(scene.Id, reason.Value));
            else
                selected.Add((scene, Footprints.FromWkt(scene.FootprintWkt)));
        }

        var ordered = selected.OrderBy(x => x.Scene.Acquired).ThenBy(x => x.Scene.Id, StringComparer.Ordinal).ToArray();
        var graph = ordered.ToDictionary(x => x.Scene.Id, _ => new List<string>(), StringComparer.Ordinal);
        var pairs = new List<PairCandidate>();
        int incompatible = 0, sameDay = 0, temporalLimit = 0, perpendicularLimit = 0, noOverlap = 0;
        for (var i = 0; i < ordered.Length; i++)
        {
            var (a, first) = ordered[i];
            for (var j = i + 1; j < ordered.Length; j++)
            {
                cancellationToken.ThrowIfCancellationRequested();
                var (b, second) = ordered[j];
                if (a.BaselineReference != b.BaselineReference || SceneRules.Incompatible(a, b) is not null)
                {
                    incompatible++;
                    continue;
                }
                if (a.Acquired.UtcDateTime.Date == b.Acquired.UtcDateTime.Date)
                {
                    sameDay++;
                    continue;
                }
                var days = Math.Abs(a.TemporalBaselineDays!.Value - b.TemporalBaselineDays!.Value);
                if (days > criteria.MaxDays)
                {
                    temporalLimit++;
                    continue;
                }
                var metres = Math.Abs(a.PerpendicularBaselineMetres!.Value - b.PerpendicularBaselineMetres!.Value);
                if (metres > criteria.MaxMetres)
                {
                    perpendicularLimit++;
                    continue;
                }
                // A point or shared edge has zero area and fails this optional filter.
                var overlap = first.Relate(second, "2********");
                if (criteria.RequireOverlap && !overlap)
                {
                    noOverlap++;
                    continue;
                }
                if (pairs.Count == MaxPairs)
                    throw new CatalogException(CatalogError.SizeLimit,
                        $"More than {MaxPairs} candidates. Narrow the scene list or pair limits.");
                pairs.Add(new(a.Id, b.Id, days, metres, overlap, criteria.Channel));
                graph[a.Id].Add(b.Id);
                graph[b.Id].Add(a.Id);
            }
        }
        var isolated = graph.Keys.Where(id => graph[id].Count == 0).ToArray();
        return new(pairs, Components(graph, cancellationToken), isolated, excluded,
            new(incompatible, sameDay, temporalLimit, perpendicularLimit, noOverlap));
    }

    private static ExclusionReason? Exclude(CatalogScene scene, Polarization channel)
    {
        if (!SceneRules.IsSentinel(scene.Product))
            return ExclusionReason.UnsupportedProduct;
        if (SceneRules.MissingMetadata(scene) is { } missing)
            return missing;
        if (!SceneRules.Modes(scene.Product, channel).Contains(scene.Polarization))
            return ExclusionReason.PolarizationMismatch;
        return SceneRules.HasBaseline(scene) ? null : ExclusionReason.MissingBaseline;
    }

    private static List<IReadOnlyList<string>> Components(Dictionary<string, List<string>> graph,
        CancellationToken cancellationToken)
    {
        var result = new List<IReadOnlyList<string>>();
        var seen = new HashSet<string>(StringComparer.Ordinal);
        foreach (var root in graph.Keys)
        {
            if (!seen.Add(root))
                continue;
            var component = new List<string> { root };
            for (var i = 0; i < component.Count; i++)
            {
                cancellationToken.ThrowIfCancellationRequested();
                foreach (var next in graph[component[i]])
                    if (seen.Add(next))
                        component.Add(next);
            }
            component.Sort(StringComparer.Ordinal);
            result.Add(component);
        }
        return result;
    }
}
