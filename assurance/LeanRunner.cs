using System.Diagnostics;
using System.Globalization;
using System.Runtime.CompilerServices;
using System.Text;

internal static class LeanRunner
{
    private static readonly CancellationTokenSource Stop = new();
    private static TimeSpan _timeout = Timeout.InfiniteTimeSpan;
    private static string _model = "";
    internal static string Stage { get; private set; } = "arguments";
    internal static CancellationToken Cancellation => Stop.Token;

    internal static void Configure(string[] arguments)
    {
        if (arguments.Length != 0)
        {
            if (arguments is not ["--model-timeout-seconds", var value] ||
                !int.TryParse(value, NumberStyles.None, CultureInfo.InvariantCulture, out int seconds) ||
                seconds <= 0 || seconds > (uint.MaxValue - 1) / 1000)
                throw new ArgumentException("invalid_model_timeout");
            _timeout = TimeSpan.FromSeconds(seconds);
        }
        Console.CancelKeyPress += (_, e) => { e.Cancel = true; Stop.Cancel(); };
    }

    internal static async Task<(string Output, string Audit)> Run(string model, CancellationToken token = default,
        [CallerFilePath] string source = "")
    {
        _model = model;
        Stage = model + "/start";
        using var timeout = new CancellationTokenSource(_timeout);
        using var stop = CancellationTokenSource.CreateLinkedTokenSource(token, Stop.Token, timeout.Token);
        stop.Token.ThrowIfCancellationRequested();
        var clock = Stopwatch.StartNew();
        using var child = Process.Start(new ProcessStartInfo("lake")
        {
            WorkingDirectory = Path.GetDirectoryName(source)!,
            ArgumentList = { "env", "lean", "-j2", "--run", model },
            UseShellExecute = false,
            CreateNoWindow = true,
            WindowStyle = ProcessWindowStyle.Hidden,
            RedirectStandardOutput = true,
            RedirectStandardError = true
        }) ?? throw new IOException("model_start_failed");
        Console.WriteLine($"CHECK {model} pid={child.Id}");
        var output = new Capture(clock);
        var audit = new Capture(clock);
        var stdout = output.Drain(child.StandardOutput.BaseStream);
        var stderr = audit.Drain(child.StandardError.BaseStream);
        var finished = Task.WhenAll(child.WaitForExitAsync(), stdout, stderr);
        Stage = model + "/run";
        try
        {
            await finished.WaitAsync(stop.Token);
            stop.Token.ThrowIfCancellationRequested();
        }
        catch (OperationCanceledException) when (stop.IsCancellationRequested)
        {
            if (!child.HasExited)
            {
                try { child.Kill(entireProcessTree: true); }
                catch (InvalidOperationException) when (child.HasExited) { }
            }
            await finished;
            Stage = model + (output.HasData || audit.HasData ? "/output" : "/startup");
            if (token.IsCancellationRequested || Stop.IsCancellationRequested) throw;
            throw new TimeoutException("model_timeout");
        }
        finally
        {
            Console.WriteLine($"TRACE {model} elapsed_ms={clock.ElapsedMilliseconds} out={output} err={audit}");
        }
        Stage = model + "/exit";
        var encoding = new UTF8Encoding(false, child.ExitCode == 0);
        string text = encoding.GetString((await stdout).Span);
        string log = encoding.GetString((await stderr).Span);
        if (child.ExitCode != 0)
        {
            string diagnostic = log + "\n" + text;
            throw new InvalidDataException($"model_exit_{child.ExitCode} {diagnostic[..Math.Min(4096, diagnostic.Length)]}");
        }
        Stage = model + "/audit";
        return (text, log);
    }

    internal static StringReader Replay(string text)
    {
        Stage = _model + "/replay";
        return new TraceReader(text);
    }

    private sealed class TraceReader(string text) : StringReader(text)
    {
        public override string? ReadLine()
        {
            Cancellation.ThrowIfCancellationRequested();
            return base.ReadLine();
        }
    }

    private sealed class Capture(Stopwatch clock)
    {
        private long _first = -1;
        private long _bytes;

        internal bool HasData => _bytes != 0;

        internal async Task<ReadOnlyMemory<byte>> Drain(Stream stream)
        {
            using var bytes = new MemoryStream();
            var buffer = new byte[32768];
            while (await stream.ReadAsync(buffer) is > 0 and var count)
            {
                if (_first < 0) _first = clock.ElapsedMilliseconds;
                bytes.Write(buffer, 0, count);
                _bytes += count;
            }
            return bytes.GetBuffer().AsMemory(0, checked((int)bytes.Length));
        }

        public override string ToString() => $"{_bytes}B@{_first}ms";
    }
}
