using System.ComponentModel;
using System.Diagnostics;
using System.Text;
using System.Text.Json;

namespace Studio.MintPy;

internal enum Operation { Probe, InspectHyP3, InspectNisar, RunHyP3, RunSme2, RunGunw }

internal static class Worker
{
    private static readonly JsonSerializerOptions Json = new(JsonSerializerDefaults.Web)
    {
        RespectRequiredConstructorParameters = true,
        RespectNullableAnnotations = true
    };

    public static async Task<T> InvokeAsync<T>(string python, Operation operation, object request, string? logPath,
        IProgress<EngineProgress>? progress, CancellationToken token)
    {
        token.ThrowIfCancellationRequested();
        var tempRoot = LocalPaths.Absolute(Path.GetTempPath());
        var scratch = Directory.CreateTempSubdirectory("studio-mintpy-");
        try
        {
            await File.WriteAllBytesAsync(Path.Combine(scratch.FullName, "request.json"),
                JsonSerializer.SerializeToUtf8Bytes(request, Json), token).ConfigureAwait(false);
            var start = StartInfo(python, operation, scratch.FullName);
            await ExecuteAsync(start, operation.ToString(), logPath, progress, token).ConfigureAwait(false);
            var resultPath = Path.Combine(scratch.FullName, "response.json");
            if (!File.Exists(resultPath))
                throw new MintPyException("invalid_response", "The engine did not complete its handoff.", 0, logPath);
            try
            {
                await using var file = File.OpenRead(resultPath);
                return await JsonSerializer.DeserializeAsync<T>(file, Json, token).ConfigureAwait(false)
                    ?? throw new JsonException("Empty response.");
            }
            catch (JsonException ex)
            {
                throw new MintPyException("invalid_response", "Invalid scientific engine response.", 0, logPath, ex);
            }
        }
        finally
        {
            // Only the newly allocated private process directory is disposable.
            if (scratch.Exists && !scratch.Attributes.HasFlag(FileAttributes.ReparsePoint) &&
                scratch.Parent?.FullName == tempRoot)
                scratch.Delete(recursive: true);
        }
    }

    private static ProcessStartInfo StartInfo(string python, Operation operation, string scratch)
    {
        var script = Path.Combine(AppContext.BaseDirectory, "Python", "worker.py");
        if (!File.Exists(script))
            throw new MintPyException("bridge_missing", "The bundled MintPy adapter is missing.");

        var start = new ProcessStartInfo(python)
        {
            WorkingDirectory = scratch,
            UseShellExecute = false,
            CreateNoWindow = true,
            WindowStyle = ProcessWindowStyle.Hidden,
            RedirectStandardInput = true,
            RedirectStandardOutput = true,
            RedirectStandardError = true,
            StandardOutputEncoding = Encoding.UTF8,
            StandardErrorEncoding = Encoding.UTF8,
            ArgumentList = { "-I", "-B", "-u", "-X", "utf8", script, operation.ToString() }
        };

        // No inherited credentials, Python hooks, user site, DLL directories or proxy settings.
        var root = Path.GetDirectoryName(python)!;
        var windows = Environment.GetFolderPath(Environment.SpecialFolder.Windows);
        var env = start.Environment;
        env.Clear();
        env["SystemRoot"] = env["WINDIR"] = windows;
        env["PATH"] = string.Join(Path.PathSeparator, root, Path.Combine(root, "Library", "bin"),
            Path.Combine(root, "Scripts"), Environment.SystemDirectory, windows);
        env["TEMP"] = env["TMP"] = env["USERPROFILE"] = env["HOME"] = scratch;
        env["APPDATA"] = env["LOCALAPPDATA"] = env["MPLCONFIGDIR"] = env["NUMBA_CACHE_DIR"] = scratch;
        env["PROJ_DATA"] = Path.Combine(root, "Library", "share", "proj");
        env["GDAL_DATA"] = Path.Combine(root, "Library", "share", "gdal");
        env["PROJ_NETWORK"] = "OFF";
        env["GDAL_PAM_ENABLED"] = "NO";
        env["GDAL_CACHEMAX"] = "64";
        env["MPLBACKEND"] = "Agg";
        env["QT_QPA_PLATFORM"] = "offscreen";
        return start;
    }

    internal static async Task ExecuteAsync(ProcessStartInfo start, string stage, string? logPath,
        IProgress<EngineProgress>? progress, CancellationToken token)
    {
        using var log = logPath is null ? null : new StreamWriter(logPath, append: true) { AutoFlush = true };
        var sync = new Lock();
        var lastLine = "";
        Exception? writeError = null;

        async Task DrainAsync(StreamReader stream)
        {
            while (await stream.ReadLineAsync().ConfigureAwait(false) is { } line)
            {
                lock (sync)
                {
                    if (writeError is not null) continue;
                    if (!string.IsNullOrWhiteSpace(line)) lastLine = line;
                    try
                    {
                        log?.WriteLine(line);
                        progress?.Report(new EngineProgress(stage, line));
                    }
                    catch (Exception ex)
                    {
                        // Continue draining both pipes so a full buffer never strands the process.
                        writeError = ex;
                    }
                }
            }
        }

        WorkerLifetime Launch()
        {
            try { return new WorkerLifetime(start); }
            catch (Win32Exception ex)
            {
                throw new MintPyException("start_failed", ex.Message, logPath: logPath, inner: ex);
            }
        }

        progress?.Report(new EngineProgress(stage, "Starting local scientific engine."));
        token.ThrowIfCancellationRequested();
        using var lifetime = Launch();
        var process = lifetime.Process;
        var done = Task.WhenAll(DrainAsync(lifetime.Output), DrainAsync(lifetime.Error),
                                process.WaitForExitAsync());
        try
        {
            await done.WaitAsync(token).ConfigureAwait(false);
        }
        catch (OperationCanceledException)
        {
            try
            {
                lifetime.Stop();
                await done.WaitAsync(TimeSpan.FromSeconds(10)).ConfigureAwait(false);
            }
            catch (Exception ex)
            {
                throw new MintPyException("cleanup_failed", "Engine termination could not be confirmed.",
                    logPath: logPath, inner: ex);
            }
            throw;
        }
        if (writeError is not null)
            throw new MintPyException("log_failed", writeError.Message, process.ExitCode, logPath, writeError);
        if (process.ExitCode != 0)
            throw new MintPyException("engine_failed", $"MintPy returned {process.ExitCode}. {lastLine}",
                process.ExitCode, logPath);
    }
}
