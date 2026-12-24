using System.Collections;

namespace Studio.Catalog;

public sealed record SearchRectangle(double West, double South, double East, double North);

public static class SavedSearch
{
    public static SearchRectangle? Validate(CatalogQuery query)
    {
        _ = new CatalogSelection(query, null);
        var area = Footprints.SearchArea(query.Area);
        if (area.Dimension != NetTopologySuite.Geometries.Dimension.Surface ||
            !area.EqualsTopologically(area.Envelope)) return null;
        var bounds = area.EnvelopeInternal;
        return new(bounds.MinX, bounds.MinY, bounds.MaxX, bounds.MaxY);
    }
}

public sealed record SbasRequest(CatalogQuery Query, CatalogScene Reference, PairCriteria Criteria);

public sealed record SbasResult(Guid StackId, CatalogQuery Query, string ReferenceId, PairCriteria Criteria,
    CatalogResult Stack, PairPlan Network);

public sealed record SbasPair(Guid StackId, string ReferenceId, string SecondaryId);

/// <summary>Only pairs in a stack retrieved from ASF during this session can enter a remote order.</summary>
public sealed class SbasStacks
{
    private sealed record Stack(Dictionary<string, int> Ids, CatalogScene[] Scenes, BitArray Allowed, Polarization Channel);

    private readonly Dictionary<Guid, Stack> _stacks = [];
    private readonly Queue<Guid> _recent = [];
    private readonly Lock _lock = new();

    public async Task<SbasResult> ReadAsync(AsfCatalogClient catalog, SbasRequest request, CancellationToken token)
    {
        ArgumentNullException.ThrowIfNull(request);
        ArgumentNullException.ThrowIfNull(request.Reference);
        _ = PairPlanner.Plan([], request.Criteria, token);
        var stack = await catalog.StackAsync(request.Query, request.Reference, token).ConfigureAwait(false);
        if (!stack.Scenes.Any(scene => scene.Id == request.Reference.Id &&
            scene.SceneName == request.Reference.SceneName && scene.Acquired == request.Reference.Acquired &&
            scene.TemporalBaselineDays == 0 && scene.PerpendicularBaselineMetres == 0))
            throw new CatalogException(CatalogError.InvalidResponse,
                "The requested reference is absent or inconsistent in the returned baseline stack.");
        var plan = PairPlanner.Plan(stack.Scenes, request.Criteria, token);
        var id = Guid.NewGuid();
        // Keep only order metadata and the directed overlap matrix, not the WKT footprint of every scene.
        var rows = stack.Scenes.Select(scene => scene with
        {
            FootprintWkt = "",
            Platform = null,
            FileName = null,
            CollectionName = null
        }).ToArray();
        var ids = new Dictionary<string, int>(rows.Length, StringComparer.Ordinal);
        for (int i = 0; i < rows.Length; i++) ids.Add(rows[i].Id, i);
        var allowed = new BitArray(checked(rows.Length * rows.Length));
        foreach (var pair in plan.Pairs)
            if (pair.Overlap) allowed[ids[pair.ReferenceId] * rows.Length + ids[pair.SecondaryId]] = true;
        lock (_lock)
        {
            token.ThrowIfCancellationRequested();
            // At most 15 adjacent bursts form one HyP3 job. Keep their stacks plus the next selection.
            if (_recent.Count == 16) _stacks.Remove(_recent.Dequeue());
            _stacks.Add(id, new(ids, rows, allowed, request.Criteria.Channel));
            _recent.Enqueue(id);
        }
        return new(id, request.Query, request.Reference.Id, request.Criteria, stack, plan);
    }

    internal (CatalogScene First, CatalogScene Second, Polarization Channel) Resolve(SbasPair pair, CancellationToken token)
    {
        ArgumentNullException.ThrowIfNull(pair);
        token.ThrowIfCancellationRequested();
        Stack? stack;
        lock (_lock) _stacks.TryGetValue(pair.StackId, out stack);
        if (stack is null || !stack.Ids.TryGetValue(pair.ReferenceId, out var a)
            || !stack.Ids.TryGetValue(pair.SecondaryId, out var b))
            throw new CatalogException(CatalogError.InvalidCriteria, "Reopen the baseline stack for these scenes.");
        if (!stack.Allowed[a * stack.Scenes.Length + b] ||
            stack.Channel is not (Polarization.VV or Polarization.HH) || stack.Scenes[a].BeamMode != "IW")
            throw new CatalogException(CatalogError.InvalidCriteria,
                "Order an overlapping, chronological IW pair in the selected VV or HH network.");
        return (stack.Scenes[a], stack.Scenes[b], stack.Channel);
    }
}
