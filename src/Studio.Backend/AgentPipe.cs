using System.Buffers.Binary;
using System.IO.Pipes;
using System.Security.Cryptography;
using System.Text.Json;

namespace Studio.Backend;

/// <summary>A single local peer can read precomputed sections. The pipe cannot carry commands, paths or arguments.</summary>
internal sealed class AgentPipe : IAsyncDisposable
{
    internal static string[] ToolNames => ["satsonar_datasets", "satsonar_studies", "satsonar_series"];
    internal const string EnvironmentKey = "SATSONAR_MCP_GRANT";
    internal static string Name(Guid id) => "satsonar-" + id.ToString("N");

    private readonly Guid _id = Guid.NewGuid();
    private readonly byte[] _key = RandomNumberGenerator.GetBytes(32);
    private readonly Workspace _store;
    private readonly AgentScope _scope;
    private readonly DateTimeOffset _expires;
    private readonly NamedPipeServerStream _listener;
    private readonly CancellationTokenSource _stop = new();
    private readonly Dictionary<byte, byte[]> _frames = [];
    private Task _loop = Task.CompletedTask;
    private volatile bool _connected;
    private int _read;

    internal AgentPipe(Workspace store, AgentScope scope, AgentSnapshot snapshot)
    {
        _store = store;
        _scope = scope;
        _expires = DateTimeOffset.UtcNow.AddMinutes(scope.Minutes);
        var names = ToolNames;
        if (snapshot.Datasets.Length > 0) _frames[1] = Encode(snapshot.Datasets);
        if (snapshot.Studies.Length > 0) _frames[2] = Encode(snapshot.Studies);
        if (snapshot.Series.Length > 0) _frames[3] = Encode(snapshot.Series);
        _frames[0] = Encode(_frames.Keys.Select(k => names[k - 1]).ToArray());
        _listener = new NamedPipeServerStream(Name(_id), PipeDirection.InOut, 1, PipeTransmissionMode.Byte,
            PipeOptions.CurrentUserOnly | PipeOptions.Asynchronous | PipeOptions.FirstPipeInstance);
    }

    private static byte[] Encode<T>(T value) => JsonSerializer.SerializeToUtf8Bytes(value, StudioJson.Options);

    internal AgentGrant Open()
    {
        _stop.CancelAfter(TimeSpan.FromMinutes(_scope.Minutes));
        _loop = ServeAsync(_stop.Token);
        return new("SatSonar.Engine.exe", ["--mcp"], EnvironmentKey, $"{_id:N}.{Convert.ToHexStringLower(_key)}",
            _expires, _scope.Client);
    }

    internal AgentStatus Status()
    {
        if (_loop.IsCompleted || !Valid()) return new(false, false, null, null, null, 0);
        return new(true, _connected, _scope.Client, _scope.ProjectId, _expires, Volatile.Read(ref _read));
    }

    private bool Valid()
    {
        if (_stop.IsCancellationRequested) return false;
        try
        {
            if (DateTimeOffset.UtcNow < _expires && _store.Open(_scope.ProjectId).Revision == _scope.ExpectedRevision)
                return true;
        }
        catch (Exception ex) when (ex is IOException or InvalidDataException or UnauthorizedAccessException or DomainException) { }
        Stop();
        return false;
    }

    public void Stop() => _stop.Cancel();

    public async ValueTask DisposeAsync()
    {
        Stop();
        try { await _loop.ConfigureAwait(false); }
        finally { _stop.Dispose(); }
    }

    private async Task ServeAsync(CancellationToken stop)
    {
        try
        {
            while (!stop.IsCancellationRequested)
            {
                await _listener.WaitForConnectionAsync(stop).ConfigureAwait(false);
                try { await RespondAsync(stop).ConfigureAwait(false); }
                catch (OperationCanceledException) when (!stop.IsCancellationRequested) { }
                catch (IOException) { }
                finally
                {
                    _connected = false;
                    if (_listener.IsConnected) _listener.Disconnect();
                }
            }
        }
        catch (OperationCanceledException) when (stop.IsCancellationRequested) { }
        finally
        {
            _listener.Dispose();
            CryptographicOperations.ZeroMemory(_key);
            foreach (byte[] frame in _frames.Values) CryptographicOperations.ZeroMemory(frame);
        }
    }

    private async Task RespondAsync(CancellationToken stop)
    {
        bool authenticated;
        var candidate = new byte[_key.Length];
        try
        {
            using var deadline = CancellationTokenSource.CreateLinkedTokenSource(stop);
            deadline.CancelAfter(TimeSpan.FromSeconds(5));
            await _listener.ReadExactlyAsync(candidate, deadline.Token).ConfigureAwait(false);
            authenticated = CryptographicOperations.FixedTimeEquals(_key, candidate);
        }
        finally { CryptographicOperations.ZeroMemory(candidate); }

        if (!authenticated) return;
        var code = new byte[1];
        var length = new byte[4];
        while (!stop.IsCancellationRequested)
        {
            await _listener.ReadExactlyAsync(code, stop).ConfigureAwait(false);
            bool included = _frames.TryGetValue(code[0], out var bytes);
            if (!AgentPolicy.MayRead(authenticated, !stop.IsCancellationRequested, Valid(), included)) return;
            _connected = true;
            BinaryPrimitives.WriteInt32LittleEndian(length, bytes!.Length);
            await _listener.WriteAsync(length, stop).ConfigureAwait(false);
            await _listener.WriteAsync(bytes, stop).ConfigureAwait(false);
            if (code[0] != 0) Interlocked.Increment(ref _read);
        }
    }
}

/// <summary>Local desktop relay. The only input beyond the grant is a predefined section number.</summary>
public sealed class AgentRelay : IDisposable
{
    private readonly NamedPipeClientStream _client;
    private readonly byte[] _key;

    public AgentRelay(string? grant)
    {
        if (grant is null || grant.Length != 97 || grant[32] != '.' ||
            !Guid.TryParseExact(grant.AsSpan(0, 32), "N", out var id) ||
            grant[33..].Any(c => !Uri.IsHexDigit(c)))
            throw new DomainException("agent_grant", "Approve a project snapshot in SatSonar before connecting.");
        _key = Convert.FromHexString(grant.AsSpan(33));
        _client = new NamedPipeClientStream(".", AgentPipe.Name(id), PipeDirection.InOut,
            PipeOptions.CurrentUserOnly | PipeOptions.Asynchronous, System.Security.Principal.TokenImpersonationLevel.Identification);
    }

    public static string EnvironmentName => AgentPipe.EnvironmentKey;

    public async Task<JsonElement> ReadAsync(string? name, CancellationToken token)
    {
        int channel = name is null ? 0 : Array.IndexOf(AgentPipe.ToolNames, name) + 1;
        if (name is not null && channel == 0) throw new ArgumentException("Unknown snapshot section.");
        using var deadline = CancellationTokenSource.CreateLinkedTokenSource(token);
        deadline.CancelAfter(TimeSpan.FromSeconds(10));
        if (!_client.IsConnected)
        {
            await _client.ConnectAsync(3000, deadline.Token).ConfigureAwait(false);
            await _client.WriteAsync(_key, deadline.Token).ConfigureAwait(false);
            CryptographicOperations.ZeroMemory(_key);
        }
        await _client.WriteAsync(new byte[] { (byte)channel }, deadline.Token).ConfigureAwait(false);
        byte[] length = new byte[4];
        await _client.ReadExactlyAsync(length, deadline.Token).ConfigureAwait(false);
        int size = BinaryPrimitives.ReadInt32LittleEndian(length);
        if (size <= 0 || size > 2 * 1024 * 1024) throw new InvalidDataException("Invalid agent reply.");
        byte[] data = new byte[size];
        await _client.ReadExactlyAsync(data, deadline.Token).ConfigureAwait(false);
        using var json = JsonDocument.Parse(data);
        return json.RootElement.Clone();
    }

    public void Dispose()
    {
        CryptographicOperations.ZeroMemory(_key);
        _client.Dispose();
    }
}
