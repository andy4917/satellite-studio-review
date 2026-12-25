using System.Security.Cryptography;
using System.Text.Json;
using Studio.MintPy;
using Studio.Raster;

namespace Studio.Backend;

internal sealed partial class V11Project
{
    private (V11Entry Report, Dataset? Dataset) Probe(Item item, V11Link link, Guid id, V11Files files, CancellationToken token)
    {
        string? label = null;
        V11Entry Result(V11State state, V11Series? series = null) =>
            new(item.Key, item.Origin, item.Scope, label, item.Run, link.Path is not null, state, series);

        try
        {
            string? local = item.Scope == V11Scope.Project ? V11Paths.Relative(Root, item.Location!) : null;
            string? selected = link.Path ?? local;
            string? name = Path.GetFileName(selected ?? item.Location);
            bool supported = item.Hdf5 || Path.GetExtension(name)?.ToLowerInvariant() is ".h5" or ".hdf5" or ".he5";
            if (supported) label = V11Paths.Label(name);
            var refusal = V11Policy.Refusal(_report.Module, item.Scope, supported, link.Path is not null);
            if (refusal.HasValue) return (Result(refusal.Value), null);

            string file = files.Hold(selected!, true, token);
            string? Hold(string? path) => path is null ? null : files.Hold(path, false, token);
            var input = new DatasetInput(file, MaskPath: Hold(link.MaskPath), CoherencePath: Hold(link.CoherencePath),
                CoherenceThreshold: link.CoherenceThreshold, ReadNetwork: link.ReadNetwork);
            if (link.ReadNetwork && MintPyReader.Inspect(file, cancellationToken: token,
                coordinateUnit: Gis.GeoRaster.CoordinateUnit).Component == "los")
            {
                string folder = Path.GetDirectoryName(file)!;
                files.Hold(Path.Combine(folder, "numInvIfgram.h5"), false, token, optional: true);
                files.Hold(Path.Combine(folder, "inputs", "ifgramStack.h5"), false, token, optional: true);
            }

            long finite = 0;
            long[] network = new long[5];
            var data = Datasets.WithScan(id, input, (candidate, scan) =>
            {
                scan(null, block =>
                {
                    token.ThrowIfCancellationRequested();
                    foreach (var state in block.Network) network[(int)state]++;
                    foreach (var value in block.ValuesMeters)
                        if (double.IsFinite(value)) finite++;
                });
                return candidate;
            }, token);

            string version = Convert.ToHexStringLower(SHA256.HashData(JsonSerializer.SerializeToUtf8Bytes(
                new { _report.ProjectVersion, item.Key, data.Input, data.Sources }, StudioJson.Options)));
            var summary = new V11Series(version, data.Grid, data.Dates.Length, data.Dates[0], data.Dates[^1],
                data.Component, data.PositiveDirection, data.SourceUnit, finite, data.Input.ReadNetwork,
                new(network[(int)NetworkStatus.Unknown], network[(int)NetworkStatus.Connected],
                    network[(int)NetworkStatus.Missing], network[(int)NetworkStatus.Disconnected],
                    network[(int)NetworkStatus.NotApplicable]));
            return finite > 0 ? (Result(V11State.Ready, summary), data) : (Result(V11State.NoSamples, summary), null);
        }
        catch (V11Issue issue) { return (Result(issue.State), null); }
        catch (DomainException ex) when (ex.Code == "v11_blocked_path") { return (Result(V11State.BlockedPath), null); }
        catch (Exception ex) when (ex is FileNotFoundException or DirectoryNotFoundException)
        {
            return (Result(V11State.Missing), null);
        }
        catch (Exception ex) when (ex is UnauthorizedAccessException or IOException or DllNotFoundException or EntryPointNotFoundException)
        {
            return (Result(V11State.Unavailable), null);
        }
        catch (Exception ex) when (ex is ArgumentException or InvalidDataException or OverflowException or
            FormatException or RasterInputException or NotSupportedException)
        {
            return (Result(V11State.InvalidSeries), null);
        }
    }

    internal Dataset[] Prepare(V11Import request, V11Files files, CancellationToken token)
    {
        if (!string.Equals(request.ProjectVersion, _report.ProjectVersion, StringComparison.Ordinal))
            throw new DomainException("v11_project_changed", "Inspect the current V11 project record again.");
        if (_report.Module == V11Module.Unsupported)
            throw new DomainException("v11_module", "This project module cannot be imported.");
        if (request.Selections.Length == 0) throw InvalidSelection();
        var keys = new HashSet<string>(StringComparer.Ordinal);
        var ids = new HashSet<Guid>();
        var sources = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        var datasets = new List<Dataset>();
        foreach (var pick in request.Selections)
        {
            token.ThrowIfCancellationRequested();
            if (pick is null || !_items.TryGetValue(pick.Key, out var item) || !keys.Add(pick.Key) ||
                pick.DatasetId == Guid.Empty || !ids.Add(pick.DatasetId)) throw InvalidSelection();
            var link = new V11Link(pick.Key, pick.Path, pick.ReadNetwork, pick.MaskPath, pick.CoherencePath, pick.CoherenceThreshold);
            var (entry, data) = Probe(item, link, pick.DatasetId, files, token);
            bool same = entry.Series is not null && entry.Series.SourceVersion == pick.SourceVersion;
            bool unique = data is not null && sources.Add(data.Input.Path);
            if (!V11Policy.Accept(entry.State, same, unique))
            {
                if (entry.State != V11State.Ready)
                    throw new DomainException("v11_source_unavailable", "A selected entry can no longer be read as a time series.");
                if (!same) throw new DomainException("v11_source_changed", "Review the changed files and selection.");
                throw InvalidSelection();
            }
            datasets.Add(data!);
        }
        return [.. datasets];
    }
}

public sealed partial class Workspace
{
    public static V11Report InspectV11(V11Inspect request, CancellationToken token = default) => V11Project.Inspect(request, token);

    /// <summary>Publish the entire checked set once, without adopting V11 jobs, settings or executable paths.</summary>
    public V11Imported ImportV11(V11Import request, CancellationToken token = default)
    {
        RequireId(request.ProjectId);
        ValidateName(request.Name);
        using var source = V11Project.Open(request.Path, token);
        if (LocalPaths.Within(_projects, source.Root))
            throw new DomainException("v11_overlap", "Choose a workspace outside the original project.");
        using var files = new V11Files();
        var datasets = source.Prepare(request, files, token);
        var imported = request.Selections.Select(p => new V11Mapping(p.Key, p.DatasetId, p.SourceVersion, p.ReadNetwork)).ToArray();

        lock (_writer)
        {
            token.ThrowIfCancellationRequested();
            if (Directory.Exists(ProjectDirectory(request.ProjectId)))
                throw new DomainException("id_conflict", "This project identifier is already in use.");
            string name = request.Name.Normalize();
            if (List(token).Projects.Any(p => string.Equals(p.Name.Normalize(), name, StringComparison.OrdinalIgnoreCase)))
                throw new DomainException("v11_name_conflict", "Choose a different project name.");
            var state = new ProjectState(1, request.ProjectId, request.Name, DateTimeOffset.UtcNow, 1, datasets);
            PublishNew(state, token);
            return new(state.Summary(), imported, source.RequiresRecalculation);
        }
    }
}
