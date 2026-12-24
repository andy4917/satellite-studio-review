using Studio.Raster;

namespace Studio.Backend;

public enum V11Module { Insar, Nisar, Moran, Unsupported }
public enum V11Scope { Project, External, Invalid }
public enum V11Origin { Dataset, Result }
public enum V11Run { None, Unlinked, Incomplete, ProcessCompleted }
public enum V11State
{
    Ready, ExternalSelectionRequired, Missing, BlockedPath, Unavailable, InvalidEntry,
    UnsupportedModule, UnsupportedFormat, NotTimeSeries, LinkedStorage, InvalidSeries, NoSamples
}

public sealed record V11Inspect(string Path, V11Link[]? Links = null);
public sealed record V11Link(string Key, string? Path = null, bool ReadNetwork = false,
    string? MaskPath = null, string? CoherencePath = null, double? CoherenceThreshold = null);
public sealed record V11Import(string Path, string ProjectVersion, Guid ProjectId, string Name, V11Selection[] Selections);
public sealed record V11Selection(string Key, Guid DatasetId, string SourceVersion, string? Path = null,
    bool ReadNetwork = false, string? MaskPath = null, string? CoherencePath = null, double? CoherenceThreshold = null);

public sealed record V11Report(string ProjectVersion, string? Name, V11Module Module, V11Entry[] Entries,
    int RunCount, int CompletedProcesses, bool HasSettings, bool RequiresRecalculation);
public sealed record V11Entry(string Key, V11Origin Origin, V11Scope Scope, string? FileName, V11Run Run,
    bool Relinked, V11State State, V11Series? Series);
public sealed record V11Series(string SourceVersion, RasterGrid Grid, int DateCount, DateOnly FirstDate, DateOnly LastDate,
    string Component, string PositiveDirection, string SourceUnit, long FiniteSamples,
    bool ReadNetwork, V11Network Network);
public sealed record V11Network(long Unknown, long Connected, long Missing, long Disconnected, long NotApplicable);
public sealed record V11Mapping(string Key, Guid DatasetId, string SourceVersion, bool ReadNetwork);
public sealed record V11Imported(ProjectSummary Project, V11Mapping[] Imported, bool RequiresRecalculation);

internal static class V11Policy
{
    internal static V11State? Refusal(V11Module module, V11Scope scope, bool supportedFile, bool explicitPath) =>
        (module, scope, supportedFile, explicitPath) switch
        {
            (V11Module.Unsupported, _, _, _) => V11State.UnsupportedModule,
            (_, V11Scope.Invalid, _, _) => V11State.InvalidEntry,
            (_, _, false, _) => V11State.UnsupportedFormat,
            (_, V11Scope.External, _, false) => V11State.ExternalSelectionRequired,
            _ => null
        };

    internal static bool Accept(V11State state, bool sameVersion, bool uniqueSource) =>
        state == V11State.Ready && sameVersion && uniqueSource;
}
