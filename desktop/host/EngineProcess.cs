using System.Buffers;
using System.ComponentModel;
using System.Diagnostics;
using System.IO.Pipelines;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading.Channels;
using Microsoft.Win32.SafeHandles;

namespace SatSonar.Desktop;

internal sealed record EngineOptions(string Executable, string Workspace, bool Offline, string? Python, int? TimeoutSeconds);

/// <summary>
/// One hidden engine per instance, speaking JSON Lines over its standard streams.
/// A kill-on-close job object ties its lifetime to this process, even after a crash.
/// </summary>
internal sealed class EngineProcess : IAsyncDisposable
{
    private readonly Process _process;
    private readonly SafeFileHandle _job;
    private readonly Channel<string> _outgoing = Channel.CreateUnbounded<string>(new() { SingleReader = true });
    private readonly Queue<string> _diagnostics = new();
    private readonly Task _writer;

    public event Action<string>? Line;
    public event Action<int, string>? Exited;
    public int Id { get; }

    private EngineProcess(Process process, SafeFileHandle job)
    {
        (_process, _job, Id) = (process, job, process.Id);
        _writer = Task.Run(WriteAsync);
    }

    public void Begin() => _ = Task.Run(ReadAsync);

    public static EngineProcess Start(EngineOptions options)
    {
        var info = new ProcessStartInfo(options.Executable)
        {
            UseShellExecute = false,
            CreateNoWindow = true,
            RedirectStandardInput = true,
            RedirectStandardOutput = true,
            RedirectStandardError = true,
            StandardInputEncoding = new UTF8Encoding(false),
            StandardOutputEncoding = new UTF8Encoding(false),
            StandardErrorEncoding = new UTF8Encoding(false),
            WorkingDirectory = Path.GetDirectoryName(options.Executable)!
        };
        info.ArgumentList.Add("--workspace");
        info.ArgumentList.Add(options.Workspace);
        info.ArgumentList.Add("--draft-projects");
        if (options.Python is { Length: > 0 } python)
        {
            info.ArgumentList.Add("--engine");
            info.ArgumentList.Add(python);
            if (options.TimeoutSeconds is int seconds)
            {
                info.ArgumentList.Add("--engine-timeout-seconds");
                info.ArgumentList.Add(seconds.ToString(System.Globalization.CultureInfo.InvariantCulture));
            }
        }
        if (options.Offline) info.ArgumentList.Add("--offline");

        var job = NativeJob.Create();
        Process? process = null;
        try
        {
            process = Process.Start(info) ?? throw new InvalidOperationException("The engine did not start.");
            // Never keep an engine running that could outlive the application.
            if (!NativeJob.AssignProcessToJobObject(job, process.Handle))
                throw new Win32Exception(Marshal.GetLastPInvokeError());
            return new EngineProcess(process, job);
        }
        catch
        {
            try { process?.Kill(entireProcessTree: true); } catch (InvalidOperationException) { }
            process?.Dispose();
            job.Dispose();
            throw;
        }
    }

    public void Send(string line)
    {
        // One request per line. Embedded breaks would split a request in two.
        if (!line.AsSpan().ContainsAny('\r', '\n')) _outgoing.Writer.TryWrite(line);
    }

    private async Task WriteAsync()
    {
        try
        {
            while (await _outgoing.Reader.WaitToReadAsync().ConfigureAwait(false))
            {
                while (_outgoing.Reader.TryRead(out var line))
                {
                    await _process.StandardInput.WriteAsync(line.AsMemory()).ConfigureAwait(false);
                    await _process.StandardInput.WriteAsync('\n').ConfigureAwait(false);
                }
                await _process.StandardInput.FlushAsync().ConfigureAwait(false);
            }
            _process.StandardInput.Close();
        }
        catch (Exception ex) when (ex is IOException or ObjectDisposedException or InvalidOperationException) { }
    }

    internal static async Task ReadRepliesAsync(Stream stream, Action<string> receive)
    {
        var reader = PipeReader.Create(stream, new StreamPipeReaderOptions(
            bufferSize: 64 * 1024, minimumReadSize: 4096, leaveOpen: true));
        long scanned = 0;
        try
        {
            while (true)
            {
                var result = await reader.ReadAsync().ConfigureAwait(false);
                var buffer = result.Buffer;
                while (buffer.Slice(scanned).PositionOf((byte)'\n') is { } end)
                {
                    var data = buffer.Slice(0, end);
                    if (data.Length > 0 && data.Slice(data.Length - 1).FirstSpan[0] == '\r')
                        data = data.Slice(0, data.Length - 1);
                    receive(Encoding.UTF8.GetString(data));
                    buffer = buffer.Slice(buffer.GetPosition(1, end));
                    scanned = 0;
                }
                if (result.IsCompleted)
                {
                    if (!buffer.IsEmpty) receive(Encoding.UTF8.GetString(buffer));
                    break;
                }
                // Scan each byte once, including responses spanning many pipe reads.
                scanned = buffer.Length;
                reader.AdvanceTo(buffer.Start, buffer.End);
            }
        }
        finally { await reader.CompleteAsync().ConfigureAwait(false); }
    }

    private async Task ReadAsync()
    {
        var errors = Task.Run(async () =>
        {
            while (await _process.StandardError.ReadLineAsync().ConfigureAwait(false) is { } line)
                lock (_diagnostics)
                {
                    _diagnostics.Enqueue(line);
                    while (_diagnostics.Count > 20) _diagnostics.Dequeue();
                }
        });
        await ReadRepliesAsync(_process.StandardOutput.BaseStream, line => Line?.Invoke(line)).ConfigureAwait(false);
        await errors.ConfigureAwait(false);
        await _process.WaitForExitAsync().ConfigureAwait(false);
        string detail;
        lock (_diagnostics) detail = string.Join('\n', _diagnostics);
        Exited?.Invoke(_process.ExitCode, detail);
    }

    /// <summary>End of input lets the engine record its state. The job object is the fallback.</summary>
    public async Task StopAsync(TimeSpan patience)
    {
        _outgoing.Writer.TryComplete();
        using var limit = new CancellationTokenSource(patience);
        try { await _process.WaitForExitAsync(limit.Token).ConfigureAwait(false); }
        catch (OperationCanceledException) { }
        _job.Dispose();
        try { await _process.WaitForExitAsync(new CancellationTokenSource(TimeSpan.FromSeconds(5)).Token).ConfigureAwait(false); }
        catch (OperationCanceledException) { }
    }

    public async ValueTask DisposeAsync()
    {
        _outgoing.Writer.TryComplete();
        _job.Dispose();
        await _writer.ConfigureAwait(false);
        _process.Dispose();
    }
}

internal static partial class NativeJob
{
    private const int ExtendedLimitInformation = 9;
    private const uint KillOnJobClose = 0x2000;

    [StructLayout(LayoutKind.Sequential)]
    private struct BasicLimits
    {
        public long PerProcessUserTimeLimit, PerJobUserTimeLimit;
        public uint LimitFlags;
        public nuint MinimumWorkingSetSize, MaximumWorkingSetSize;
        public uint ActiveProcessLimit;
        public nuint Affinity;
        public uint PriorityClass, SchedulingClass;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct IoCounters { public ulong A, B, C, D, E, F; }

    [StructLayout(LayoutKind.Sequential)]
    private struct ExtendedLimits
    {
        public BasicLimits Basic;
        public IoCounters Io;
        public nuint ProcessMemoryLimit, JobMemoryLimit, PeakProcessMemoryUsed, PeakJobMemoryUsed;
    }

    [LibraryImport("kernel32.dll", EntryPoint = "CreateJobObjectW", SetLastError = true)]
    private static partial SafeFileHandle CreateJobObject(nint attributes, nint name);

    [LibraryImport("kernel32.dll", SetLastError = true)]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static partial bool SetInformationJobObject(SafeFileHandle job, int kind, ref ExtendedLimits info, int length);

    [LibraryImport("kernel32.dll", SetLastError = true)]
    [return: MarshalAs(UnmanagedType.Bool)]
    internal static partial bool AssignProcessToJobObject(SafeFileHandle job, nint process);

    internal static SafeFileHandle Create()
    {
        var job = CreateJobObject(0, 0);
        if (job.IsInvalid) throw new Win32Exception(Marshal.GetLastPInvokeError());
        var limits = new ExtendedLimits { Basic = new() { LimitFlags = KillOnJobClose } };
        if (!SetInformationJobObject(job, ExtendedLimitInformation, ref limits, Marshal.SizeOf<ExtendedLimits>()))
        {
            int error = Marshal.GetLastPInvokeError();
            job.Dispose();
            throw new Win32Exception(error);
        }
        return job;
    }
}
