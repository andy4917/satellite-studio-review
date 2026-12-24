using System.Diagnostics;
using System.Text;
using System.Text.Json;

namespace Studio.MintPy;

public sealed record EngineInstall(Guid InstallationId, bool AllowDownload);
public sealed record InstallationQuery(bool LastVerified = false);
public sealed record InstallationState(
    Guid? InstallationId, string Stage, DateTimeOffset? StartedUtc, DateTimeOffset? FinishedUtc,
    long ReceivedBytes, long TotalBytes, string? Package, string? PythonPath, string? LogPath,
    EngineInfo? Probe, string? Error);

/// <summary>A dedicated installation is selectable only after the independent worker probe succeeds.</summary>
public static class EngineInstaller
{
    private static string Root => LocalPaths.Absolute(Path.Combine(
        Environment.GetEnvironmentVariable("LOCALAPPDATA") ?? Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
        "SatSonar", "Engines"));

    private static FileStream LockStore(string root) =>
        new(LocalPaths.Absolute(Path.Combine(root, "install.lock")), FileMode.OpenOrCreate, FileAccess.ReadWrite, FileShare.None);

    // On Windows ReplaceFile can briefly leave the record absent or exclusively held.
    private static T WithStatusLock<T>(Func<T> body)
    {
        using var gate = new Mutex(false, "SatSonar.EngineStatus",
            new NamedWaitHandleOptions { CurrentUserOnly = true, CurrentSessionOnly = false });
        try
        {
            if (!gate.WaitOne(TimeSpan.FromSeconds(5))) throw new IOException("Engine status is busy.");
        }
        catch (AbandonedMutexException) { }
        try { return body(); }
        finally { gate.ReleaseMutex(); }
    }

    public static InstallationState Status(bool lastVerified = false) => WithStatusLock<InstallationState>(() =>
    {
        var root = Root;
        var path = LocalPaths.Absolute(Path.Combine(root, lastVerified ? "verified.json" : "installation.json"));
        if (!File.Exists(path)) return new(null, "idle", null, null, 0, Distribution.TotalBytes, null, null, null, null, null);
        InstallationState state;
        try
        {
            using var file = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.Read | FileShare.Delete);
            if (file.Length > 16 * 1024) throw new InvalidDataException("Invalid engine installation record.");
            state = JsonSerializer.Deserialize<InstallationState>(file) ?? throw new InvalidDataException("Missing install state.");
        }
        catch (JsonException ex) { throw new InvalidDataException("Invalid engine installation record.", ex); }

        if (state.InstallationId is not Guid id || id == Guid.Empty ||
            state.LogPath != Path.Combine(root, $"{id:N}.log") ||
            (state.PythonPath is not null && state.PythonPath != PythonPath(root, id)))
            throw new InvalidDataException("Unexpected engine installation location.");
        if (state.Stage == "ready" && (state.PythonPath is null || !File.Exists(LocalPaths.Absolute(state.PythonPath))))
            return state with { Stage = "missing", PythonPath = null, Probe = null, Error = "engine_missing" };
        if (state.FinishedUtc is not null) return state;
        try
        {
            using var test = LockStore(root);
            return state with { Stage = "interrupted", Error = "interrupted" };
        }
        catch (IOException ex) when ((ex.HResult & 0xffff) is 32 or 33) { return state; }
    });

    private static string PythonPath(string root, Guid id) => Path.Combine(root, $"{id:N}", "python.exe");

    public static async Task<InstallationState> InstallAsync(EngineInstall request, bool offline, CancellationToken token)
    {
        ArgumentNullException.ThrowIfNull(request);
        if (request.InstallationId == Guid.Empty) throw new ArgumentException("Supply an installation ID.");
        if (!OperatingSystem.IsWindowsVersionAtLeast(10) || !Environment.Is64BitOperatingSystem)
            throw new PlatformNotSupportedException("The dedicated engine requires Windows 10 x64 or newer.");
        if (offline && request.AllowDownload)
            throw new MintPyException("offline", "Downloading packages is disabled in an offline session.");
        token.ThrowIfCancellationRequested();
        var root = Root;
        Directory.CreateDirectory(root);
        FileStream gate;
        try { gate = LockStore(root); }
        catch (IOException ex) when ((ex.HResult & 0xffff) is 32 or 33)
        {
            throw new MintPyException("install_busy", "Another installation is already running.");
        }
        using (gate) return await InstallCoreAsync(root, request, token).ConfigureAwait(false);
    }

    private static async Task<InstallationState> InstallCoreAsync(string root, EngineInstall request, CancellationToken token)
    {
        var id = request.InstallationId;
        var log = LocalPaths.Absolute(Path.Combine(root, $"{id:N}.log"));
        var python = LocalPaths.Absolute(PythonPath(root, id));
        var target = Path.GetDirectoryName(python)!;
        if (Path.Exists(log) || Path.Exists(target))
            throw new MintPyException("installation_exists", "Choose a new ID to retry an installation.");
        using (File.Open(log, FileMode.CreateNew, FileAccess.Write, FileShare.None)) { }

        var state = new InstallationState(id, "preparing", DateTimeOffset.UtcNow, null, 0, Distribution.TotalBytes,
            null, null, log, null, null);
        var timer = Stopwatch.StartNew();
        var path = LocalPaths.Absolute(Path.Combine(root, "installation.json"));
        void Save(string destination)
        {
            string pending = Path.Combine(root, $"{Guid.NewGuid():N}.pending");
            try
            {
                File.WriteAllBytes(pending, JsonSerializer.SerializeToUtf8Bytes(state));
                WithStatusLock(() =>
                {
                    if (File.Exists(destination)) File.Replace(pending, destination, null);
                    else File.Move(pending, destination);
                    return state;
                });
            }
            finally { File.Delete(pending); }
            timer.Restart();
        }
        void Stage(string stage)
        {
            state = state with { Stage = stage, Package = null };
            Save(path);
            File.AppendAllText(log, $"{DateTimeOffset.UtcNow:O} {stage}\n");
        }

        string? scratch = null;
        bool success = false;
        try
        {
            Stage("preparing");
            if (new DriveInfo(Path.GetPathRoot(root)!).AvailableFreeSpace < Distribution.TotalBytes * 5)
                throw new MintPyException("disk_space", "Not enough free space to download and expand the engine packages.");
            LocalPaths.Absolute(Path.GetTempPath());
            scratch = LocalPaths.Absolute(Directory.CreateTempSubdirectory("ss-engine-").FullName);
            var cache = LocalPaths.Absolute(Path.Combine(root, "packages"));
            using var distribution = new Distribution();
            Stage("packages");
            await distribution.PrepareAsync(cache, request.AllowDownload, (done, name) =>
            {
                state = state with { ReceivedBytes = done, Package = name };
                if (timer.ElapsedMilliseconds >= 250) Save(path);
            }, token).ConfigureAwait(false);
            distribution.WriteLists(scratch);

            Stage("environment");
            var mambaRoot = Path.Combine(scratch, "mamba");
            await RunAsync(distribution.Bootstrap, scratch, log, state.Stage,
                ["create", "--no-rc", "--no-env", "--root-prefix", mambaRoot, "--prefix", target, "--offline",
                 "--yes", "--no-pyc", "--always-copy", "--safety-checks", "enabled", "--file", "environment.txt"], token)
                .ConfigureAwait(false);

            Stage("mintpy");
            await RunAsync(python, scratch, log, state.Stage,
                ["-I", "-B", "-u", "-X", "utf8", "-m", "pip", "--isolated", "--disable-pip-version-check",
                 "--no-input", "install", "--no-index", "--no-warn-script-location", "--no-compile", "--no-deps", "--require-hashes",
                 "--only-binary=:all:", "-r", "wheels.txt"], token).ConfigureAwait(false);

            Stage("checking");
            var info = await new MintPyEngine(python).ProbeAsync(cancellationToken: token).ConfigureAwait(false);
            token.ThrowIfCancellationRequested();
            state = state with { PythonPath = python, Probe = info, FinishedUtc = DateTimeOffset.UtcNow };
            Stage("ready");
            Save(LocalPaths.Absolute(Path.Combine(root, "verified.json")));
            success = true;
            return state;
        }
        catch (Exception ex)
        {
            var failedStage = state.Stage;
            state = state with
            {
                Error = ex switch
                {
                    OperationCanceledException => "cancelled",
                    MintPyException m => "engine_" + m.Code,
                    TimeoutException => "timeout",
                    _ => "install_failed"
                },
                FinishedUtc = DateTimeOffset.UtcNow,
                Probe = null,
                PythonPath = null
            };
            File.AppendAllText(log, $"{failedStage} {state.Package} {state.Error}\n");
            Stage(ex is OperationCanceledException ? "cancelled" : "failed");
            throw;
        }
        finally
        {
            if (scratch is not null) Cleanup(scratch, log);
            if (!success) Cleanup(target, log);
        }
    }

    private static void Cleanup(string path, string log)
    {
        try
        {
            if (Directory.Exists(path)) Directory.Delete(LocalPaths.Absolute(path), recursive: true);
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or ArgumentException)
        {
            File.AppendAllText(log, $"cleanup pending: {Path.GetFileName(path)}\n");
        }
    }

    private static async Task RunAsync(string executable, string scratch, string log, string stage,
        string[] args, CancellationToken token)
    {
        var windows = Environment.GetFolderPath(Environment.SpecialFolder.Windows);
        var start = new ProcessStartInfo(executable)
        {
            WorkingDirectory = scratch,
            UseShellExecute = false,
            CreateNoWindow = true,
            WindowStyle = ProcessWindowStyle.Hidden,
            RedirectStandardInput = true,
            RedirectStandardOutput = true,
            RedirectStandardError = true,
            StandardOutputEncoding = Encoding.UTF8,
            StandardErrorEncoding = Encoding.UTF8
        };
        foreach (var arg in args) start.ArgumentList.Add(arg);
        var env = start.Environment;
        env.Clear();
        env["SystemRoot"] = env["WINDIR"] = windows;
        env["PATH"] = string.Join(Path.PathSeparator, Path.GetDirectoryName(executable),
            Path.Combine(Path.GetDirectoryName(executable)!, "Library", "bin"), Environment.SystemDirectory, windows);
        env["COMSPEC"] = Path.Combine(Environment.SystemDirectory, "cmd.exe");
        env["TEMP"] = env["TMP"] = env["USERPROFILE"] = env["HOME"] = scratch;
        env["APPDATA"] = env["LOCALAPPDATA"] = scratch;
        using var linked = CancellationTokenSource.CreateLinkedTokenSource(token);
        linked.CancelAfter(TimeSpan.FromHours(1));
        try { await Worker.ExecuteAsync(start, stage, log, null, linked.Token).ConfigureAwait(false); }
        catch (MintPyException ex) when (ex.Code == "engine_failed")
        {
            throw new MintPyException("install_failed", $"Installation stopped during {stage}. Check the installation log.",
                ex.ExitCode, log, ex);
        }
        catch (OperationCanceledException) when (!token.IsCancellationRequested)
        {
            throw new TimeoutException($"Engine installation took too long during {stage}.");
        }
    }
}
