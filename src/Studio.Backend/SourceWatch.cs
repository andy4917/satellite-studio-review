using Studio.Gis;
using Studio.MintPy;
using Studio.Raster;

namespace Studio.Backend;

public sealed record WatchInput(DatasetKey? Dataset = null, ScalarBand? Band = null, VelocityInput? Velocity = null,
    SourceFingerprint[]? Sources = null, int WaitMilliseconds = 0);
public sealed record WatchResult(SourceState State, bool Notified);

public sealed partial class Studies
{
    /// <summary>Observe changes without keeping a file locked between checks. Notifications only trigger verification.</summary>
    public async Task<WatchResult> WatchAsync(WatchInput request, SemaphoreSlim reader, CancellationToken token)
    {
        if (request.WaitMilliseconds is < 0 or > 60_000 ||
            (request.Dataset is null ? 0 : 1) + (request.Velocity is null ? 0 : 1) + (request.Band is null ? 0 : 1) != 1 ||
            (request.Velocity is null) != (request.Sources is null))
            throw new ArgumentException("Select one checked source and a wait of up to 60 seconds.");
        string[] files;
        Action verify;
        if (request.Dataset is { } key)
        {
            var snapshot = store.Find(key.ProjectId, key.DatasetId);
            files = snapshot.Sources.Select(s => LocalPaths.Absolute(s.Path)).ToArray();
            verify = () =>
            {
                var active = store.Find(key.ProjectId, key.DatasetId);
                if (!active.Sources.SequenceEqual(snapshot.Sources)) throw new SourceChangedException(snapshot.Input.Path);
                MintPyReader.VerifySources(snapshot.Sources, token);
            };
        }
        else if (request.Velocity is { } selection)
        {
            var input = LocalRate(selection);
            files = new[] { input.Path, input.MaskPath, input.CoherencePath }.OfType<string>().ToArray();
            verify = () => VelocityReader.Visit(input, request.Sources!, (_, _) => { }, token, GeoRaster.CoordinateUnit);
        }
        else
        {
            var band = request.Band!;
            if (string.IsNullOrWhiteSpace(band.SourceVersion)) throw new ArgumentException("Inspect the band first.");
            var path = LocalPaths.Absolute(band.Path);
            files = Path.GetExtension(path).ToLowerInvariant() is ".tif" or ".tiff"
                ? [path, path + ".msk", path + ".aux.xml"] : [path];
            verify = () => ScalarBands.Inspect(band, token);
        }

        async Task<SourceState> State()
        {
            await reader.WaitAsync(token).ConfigureAwait(false);
            try { verify(); return SourceState.Current; }
            catch (SourceChangedException e) { return File.Exists(e.Path) ? SourceState.Changed : SourceState.Unavailable; }
            catch (InvalidDataException) { return SourceState.Changed; }
            catch (Exception ex) when (ex is UnauthorizedAccessException or IOException)
            {
                return SourceState.Unavailable;
            }
            finally { reader.Release(); }
        }

        if (request.WaitMilliseconds == 0) return new(await State(), false);
        List<FileSystemWatcher> watchers = [];
        var changed = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
        try
        {
            foreach (var file in files.Distinct(StringComparer.OrdinalIgnoreCase))
            {
                string path = file;
                string? parent = Path.GetDirectoryName(path);
                while (!Directory.Exists(parent) && parent is not null)
                {
                    path = parent;
                    parent = Path.GetDirectoryName(path);
                }
                if (parent is null) return new(SourceState.Unavailable, false);
                try
                {
                    var watcher = new FileSystemWatcher(parent, Path.GetFileName(path))
                    {
                        NotifyFilter = NotifyFilters.FileName | NotifyFilters.DirectoryName | NotifyFilters.LastWrite |
                            NotifyFilters.Size | NotifyFilters.Attributes
                    };
                    watchers.Add(watcher);
                    watcher.Changed += (_, _) => changed.TrySetResult();
                    watcher.Created += (_, _) => changed.TrySetResult();
                    watcher.Deleted += (_, _) => changed.TrySetResult();
                    watcher.Renamed += (_, _) => changed.TrySetResult();
                    watcher.Error += (_, _) => changed.TrySetResult();
                    watcher.EnableRaisingEvents = true;
                }
                catch (Exception e) when (e is IOException or UnauthorizedAccessException)
                {
                    return new(SourceState.Unavailable, false);
                }
            }
            var initial = await State();
            if (initial != SourceState.Current) return new(initial, changed.Task.IsCompleted);
            bool notified = true;
            try { await changed.Task.WaitAsync(TimeSpan.FromMilliseconds(request.WaitMilliseconds), token); }
            catch (TimeoutException) { notified = false; }
            return new(await State(), notified);
        }
        finally
        {
            foreach (var watcher in watchers) watcher.Dispose();
        }
    }
}
