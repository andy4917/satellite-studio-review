namespace Studio.MintPy;

/// <summary>
/// Bind a trusted local Windows installation once. Project files cannot select
/// an interpreter, command line, script or MintPy configuration.
/// </summary>
public sealed partial class MintPyEngine
{
    public const int DefaultTimeoutSeconds = 4 * 60 * 60;
    public const int MaxTimeoutSeconds = (int)((uint.MaxValue - 1) / 1000);
    private readonly string _python;
    private readonly TimeSpan _timeout;

    public MintPyEngine(string pythonExecutable, TimeSpan? timeout = null)
    {
        _timeout = timeout ?? TimeSpan.FromSeconds(DefaultTimeoutSeconds);
        if (_timeout <= TimeSpan.Zero || _timeout.TotalMilliseconds > uint.MaxValue - 1)
            throw new ArgumentOutOfRangeException(nameof(timeout));
        _python = LocalPaths.Python(pythonExecutable);
    }

    public Task<EngineInfo> ProbeAsync(IProgress<EngineProgress>? progress = null,
                                       CancellationToken cancellationToken = default) =>
        WithDeadlineAsync(token => Worker.InvokeAsync<EngineInfo>(
            _python, Operation.Probe, new { }, null, progress, token), cancellationToken);

    private async Task<T> WithDeadlineAsync<T>(Func<CancellationToken, Task<T>> action,
                                                CancellationToken cancellationToken)
    {
        cancellationToken.ThrowIfCancellationRequested();
        using var deadline = new CancellationTokenSource(_timeout);
        using var linked = CancellationTokenSource.CreateLinkedTokenSource(cancellationToken, deadline.Token);
        try
        {
            return await action(linked.Token).ConfigureAwait(false);
        }
        catch (OperationCanceledException ex) when (deadline.IsCancellationRequested && !cancellationToken.IsCancellationRequested)
        {
            throw new TimeoutException($"The MintPy operation exceeded {_timeout}.", ex);
        }
    }
}
