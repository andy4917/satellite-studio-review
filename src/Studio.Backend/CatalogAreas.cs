using Studio.Catalog;

namespace Studio.Backend;

public sealed record SaveCatalogArea(Guid AreaId, string Name, CatalogQuery Query, long ExpectedRevision = 0);
public sealed record CatalogAreaKey(Guid AreaId, long Revision);
public sealed record CatalogArea(Guid AreaId, long Revision, string Name, CatalogQuery Query, SearchRectangle? Rectangle);

/// <summary>Workspace-local selections include the filters that produced each search.</summary>
public sealed class CatalogAreas(string workspace)
{
    private sealed record CatalogIndex(long Generation, CatalogArea[] Areas);

    private readonly Lock _gate = new();
    private readonly string _path = Path.Combine(Path.GetFullPath(workspace), "catalog-areas.json");

    public CatalogArea[] List()
    {
        lock (_gate) return Read().Areas;
    }

    private CatalogIndex Read()
    {
        if (!File.Exists(_path)) return new(0, []);
        var index = StudioJson.Read<CatalogIndex>(_path);
        var items = index.Areas;
        if (index.Generation < 0 || items.Any(area => area is null || area.AreaId == Guid.Empty ||
                area.Revision < 1 || area.Revision > index.Generation || !ValidName(area.Name) ||
                SavedSearch.Validate(area.Query) != area.Rectangle) ||
            items.Select(area => area.AreaId).Distinct().Count() != items.Length)
            throw new InvalidDataException("Inconsistent saved search history.");
        return index;
    }

    public CatalogArea Save(SaveCatalogArea request)
    {
        Workspace.RequireId(request.AreaId);
        if (!ValidName(request.Name))
            throw new ArgumentException("Provide a short name without control characters or surrounding spaces.");
        var rectangle = SavedSearch.Validate(request.Query);
        lock (_gate)
        {
            var history = Read();
            var all = history.Areas.ToList();
            var index = all.FindIndex(area => area.AreaId == request.AreaId);
            if ((index < 0 ? 0 : all[index].Revision) != request.ExpectedRevision) throw Changed();
            var saved = new CatalogArea(request.AreaId, checked(history.Generation + 1),
                request.Name, request.Query, rectangle);
            if (index < 0) all.Add(saved);
            else all[index] = saved;
            StudioJson.Save(_path, new CatalogIndex(saved.Revision, all.ToArray()));
            return saved;
        }
    }

    public CatalogArea Get(CatalogAreaKey key)
    {
        Workspace.RequireId(key.AreaId);
        var saved = List().SingleOrDefault(area => area.AreaId == key.AreaId)
            ?? throw new DomainException("not_found", "No such saved search.");
        return saved.Revision == key.Revision ? saved : throw Changed();
    }

    public CatalogArea Remove(CatalogAreaKey key)
    {
        lock (_gate)
        {
            var found = Get(key);
            var history = Read();
            StudioJson.Save(_path, history with { Areas = history.Areas.Where(area => area.AreaId != key.AreaId).ToArray() });
            return found;
        }
    }

    private static bool ValidName(string name) =>
        !string.IsNullOrWhiteSpace(name) && name.Length <= 100 && name.Trim() == name && !name.Any(char.IsControl);

    private static DomainException Changed() =>
        new("revision_conflict", "Reload the saved search before changing or applying it.", true);
}
