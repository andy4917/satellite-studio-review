using System.Text.Json;
using Studio.Backend;

namespace Studio.Host;

internal sealed record Request(int Version, string Id, string Method, JsonElement Params);

internal sealed class Protocol(Session session, Stream output)
{
    private static readonly byte[] Newline = System.Text.Encoding.UTF8.GetBytes(Environment.NewLine);
    internal const int MaxLineLength = 8 * 1024 * 1024;
    internal const int MaxPending = 16;
    private readonly Lock _outputLock = new();
    private readonly HashSet<(Guid Project, Guid Job)> _submitted = [];
    private int _errors;

    public async Task<int> Serve(TextReader input, bool batch, CancellationToken shutdown)
    {
        List<Task> active = [];
        using var registration = shutdown.Register(session.Jobs.CancelAll);
        using var lines = Lines(input).GetEnumerator();
        while (await ReadNext(lines, shutdown).ConfigureAwait(false))
        {
            string? line = lines.Current;
            if (shutdown.IsCancellationRequested) break;
            Request? request = null;
            try
            {
                if (line is null) throw new DomainException("too_large", "Reduce the request to 8 Mi characters.");
                request = JsonSerializer.Deserialize<Request>(line, StudioJson.Options) ?? throw new JsonException();
                if (request.Version != Operations.Version)
                    throw new DomainException("unsupported_version", "Use protocol version 1.");
                if (request.Id.Length is 0 or > 96 || request.Id.Any(c => char.IsWhiteSpace(c) || char.IsControl(c)) ||
                    request.Params.ValueKind != JsonValueKind.Object)
                    throw new DomainException("invalid_request", "Supply a short unique ID and one parameter object.");
                if (request.Method == "request.cancel" &&
                    request.Params.Deserialize<CancelRequest>(StudioJson.ReadOptions)?.RequestId == request.Id)
                    throw new DomainException("invalid_request", "A cancellation must target another request.");
            }
            catch (Exception ex) when (ex is JsonException or DomainException)
            {
                Error(request, Failure.From(ex));
                continue;
            }

            if (!Operations.Methods.TryGetValue(request.Method, out var definition))
            {
                Error(request, new("unknown_method", "No such method. See system.describe.", false));
                continue;
            }
            // One inline control path stays available even if all 16 request
            // slots are waiting for the job that the caller needs to stop.
            bool control = request.Method is "request.cancel" or "job.dismiss";
            if (!control && session.Pending.Count >= MaxPending)
            {
                Error(request, new("busy", "Too many outstanding requests.", true));
                continue;
            }
            var source = CancellationTokenSource.CreateLinkedTokenSource(shutdown);
            var pending = new PendingRequest(request.Id, source, current => Execute(request, definition, current, batch));
            if (!session.Pending.TryAdd(request.Id, pending))
            {
                pending.Dispose();
                Error(request, new("duplicate_request", "Request ID still active.", false));
                continue;
            }
            if (batch || control)
                await pending.DispatchAsync().ConfigureAwait(false);
            else
            {
                active.RemoveAll(t => t.IsCompletedSuccessfully);
                active.Add(Task.Run(pending.DispatchAsync));
            }
        }

        await Task.WhenAll(active).ConfigureAwait(false);
        if (shutdown.IsCancellationRequested) return 130;
        if (batch)
        {
            foreach (var (projectId, jobId) in _submitted)
            {
                if ((await session.Jobs.WaitAsync(projectId, jobId, shutdown)).Status != JobStatus.Successful)
                    return 1;
                await session.Jobs.ResultsAsync(projectId, jobId, shutdown);
            }
        }
        return batch && _errors > 0 ? 1 : 0;
    }

    // Console.In can block synchronously on an idle Windows pipe even for ReadAsync.
    private static async Task<bool> ReadNext(IEnumerator<string?> lines, CancellationToken shutdown)
    {
        try { return await Task.Run(lines.MoveNext, shutdown).WaitAsync(shutdown).ConfigureAwait(false); }
        catch (OperationCanceledException) when (shutdown.IsCancellationRequested) { return false; }
    }

    private async Task Execute(Request request, Operation operation, PendingRequest pending, bool batch)
    {
        bool acquired = false;
        try
        {
            if (operation.ReadsRaster)
            {
                await session.Reader.WaitAsync(pending.Token).ConfigureAwait(false);
                acquired = true;
            }
            pending.Token.ThrowIfCancellationRequested();
            object result = await operation.Handle(session, request.Params, pending.Token).ConfigureAwait(false);
            if (batch && result is JobRecord job && (job.Process == request.Method || request.Method == "job.retry"))
                _submitted.Add((job.ProjectId, job.Id));
            if (result is JobRecord { Status: JobStatus.Failed or JobStatus.Dismissed })
                Interlocked.Increment(ref _errors);
            Write(new { version = Operations.Version, request.Id, request.Method, ok = true, result }, pending);
        }
        catch (Exception ex)
        {
            if (ex is OperationCanceledException && request.Method == "dataset.attach")
            {
                try
                {
                    if (request.Params.Deserialize<AttachDataset>(StudioJson.ReadOptions) is { } attach)
                        session.Workspace.CancelInitialAttachment(attach);
                }
                catch (JsonException) { }
                catch (Exception cleanup)
                {
                    Error(request, Failure.From(cleanup), pending);
                    return;
                }
            }
            var failure = Failure.From(ex);
            if (failure.Code == "internal_error")
                Console.Error.WriteLine($"[{request.Id}] {request.Method}: {ex.GetType().Name}");
            Error(request, failure, pending);
        }
        finally
        {
            if (acquired) session.Reader.Release();
            pending.Retire(session.Pending);
            pending.Dispose();
        }
    }

    private void Error(Request? request, Failure error, PendingRequest? pending = null)
    {
        Interlocked.Increment(ref _errors);
        Write(new { version = Operations.Version, id = request?.Id, method = request?.Method, ok = false, error }, pending);
    }

    private void Write<T>(T message, PendingRequest? pending)
    {
        using var json = new ReplyBuffer();
        using (var writer = new Utf8JsonWriter(json))
            JsonSerializer.Serialize(writer, message, StudioJson.Options);
        lock (_outputLock)
        {
            // A client can reuse the ID as soon as it sees the reply.
            pending?.Retire(session.Pending);
            json.CopyTo(output);
            output.Write(Newline);
            output.Flush();
        }
    }

    // Discard an oversized record through the next LF, then accept the next complete request.
    private static IEnumerable<string?> Lines(TextReader input)
    {
        var buffer = new System.Text.StringBuilder();
        int ch;
        while ((ch = input.Read()) >= 0)
        {
            if (ch == '\n')
            {
                if (buffer.Length != 0 && buffer[^1] == '\r') buffer.Length--;
                yield return buffer.Length > MaxLineLength ? null : buffer.ToString();
                buffer.Clear();
            }
            // Keep a possible CRLF terminator plus one character to detect overflow.
            else if (buffer.Length < MaxLineLength + 2) buffer.Append((char)ch);
        }
        if (buffer.Length != 0) yield return buffer.Length > MaxLineLength ? null : buffer.ToString();
    }
}
