using System.Collections.Concurrent;

namespace Studio.Host;

internal sealed class PendingRequest(string id, CancellationTokenSource source, Func<PendingRequest, Task> run) : IDisposable
{
    private Func<PendingRequest, Task>? _run = run;
    internal string Id { get; } = id;
    internal CancellationToken Token => source.Token;

    internal Task DispatchAsync() => Interlocked.Exchange(ref _run, null)?.Invoke(this) ?? Task.CompletedTask;

    internal bool Retire(ConcurrentDictionary<string, PendingRequest> pending) =>
        pending.TryRemove(new KeyValuePair<string, PendingRequest>(Id, this));

    internal async Task<bool> CancelAsync()
    {
        try { await source.CancelAsync().ConfigureAwait(false); }
        catch (ObjectDisposedException) { return false; }
        // Use the usual cancellation cleanup immediately, even when the worker has not started.
        await DispatchAsync().ConfigureAwait(false);
        return true;
    }

    public void Dispose() => source.Dispose();
}
