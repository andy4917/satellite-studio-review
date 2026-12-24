using System.Collections.Concurrent;
using Studio.Backend;
using Studio.Catalog;
using Studio.MintPy;

namespace Studio.Host;

internal sealed class Session : IAsyncDisposable
{
    private readonly HttpClient _http = new(new HttpClientHandler
    {
        AllowAutoRedirect = false,
        UseCookies = false,
        UseDefaultCredentials = false
    });

    public Workspace Workspace { get; }
    public Jobs Jobs { get; }
    public Studies Studies { get; }
    public Datasets Datasets { get; }
    public EngineRuns Engines { get; }
    public CatalogAreas Areas { get; }
    public SbasStacks Stacks { get; } = new();
    public Hyp3Orders Orders { get; }
    public AgentShares Agents { get; }
    public bool EngineConfigured { get; }
    public int EngineTimeoutSeconds { get; }
    public bool Offline { get; }
    public ConcurrentDictionary<string, CancellationTokenSource> Pending { get; } = new(StringComparer.Ordinal);
    public SemaphoreSlim Reader { get; } = new(1, 1);

    public Session(string directory, string? engine, bool offline, int? timeoutSeconds = null, bool draftProjects = false)
    {
        EngineTimeoutSeconds = timeoutSeconds ?? MintPyEngine.DefaultTimeoutSeconds;
        var adapter = engine is null ? null : new MintPyEngine(engine, TimeSpan.FromSeconds(EngineTimeoutSeconds));
        EngineConfigured = adapter != null;
        Offline = offline;
        Workspace = new Workspace(directory, draftProjects);
        Jobs = new Jobs(Workspace);
        Datasets = new Datasets(Workspace);
        Studies = new Studies(Workspace, Jobs);
        Agents = new AgentShares(Workspace, Studies);
        Engines = new EngineRuns(Jobs, adapter);
        Areas = new CatalogAreas(directory);
        Orders = new Hyp3Orders(directory, Workspace, Jobs, _http, Stacks, offline);
    }

    public AsfCatalogClient Catalog() => Offline
        ? throw new DomainException("offline", "ASF is disabled for this session.")
        : new AsfCatalogClient(_http);

    public async ValueTask DisposeAsync()
    {
        try
        {
            try { await Agents.DisposeAsync().ConfigureAwait(false); }
            finally { await Jobs.DisposeAsync().ConfigureAwait(false); }
        }
        finally
        {
            Orders.Dispose();
            Reader.Dispose();
            Workspace.Dispose();
            _http.Dispose();
        }
    }
}
