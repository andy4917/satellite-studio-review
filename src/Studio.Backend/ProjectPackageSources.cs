using System.Text;
using Studio.Raster;
using static Studio.Backend.ProjectPackageArchive;

namespace Studio.Backend;

public sealed partial class Workspace
{
    private sealed record PackageSource(string Original, Artifact Member);

    // Only registered raster roles can contribute files. Never enumerate a source directory.
    private static PackageSource[] PackageSources(ProjectState state, string? rebase, out ProjectState mapped)
    {
        var files = new Dictionary<string, PackageSource>(StringComparer.Ordinal);
        var datasets = new List<Dataset>();
        foreach (var data in state.Datasets)
        {
            var input = data.Input;
            var grid = data.Grid;
            if (grid.Height <= 0 || grid.Width <= 0 || grid.Epsg <= 0 || grid.XStep == 0 || grid.YStep == 0 ||
                data.Dates.Length == 0 || data.Dates.Zip(data.Dates.Skip(1)).Any(p => p.First >= p.Second) ||
                data.Component is not ("los" or "east" or "up") ||
                data.PositiveDirection != (data.Component == "los" ? "toward-satellite" : data.Component) ||
                string.IsNullOrWhiteSpace(input.Dataset) ||
                input.Window is { } w && (w.Width != grid.Width || w.Height != grid.Height || w.Column < 0 || w.Row < 0) ||
                (input.CoherencePath == null) != (input.CoherenceThreshold == null))
                throw Invalid();
            var roles = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
            void AddRole(string path, string name)
            {
                if (!Path.IsPathFullyQualified(path) || path.StartsWith(@"\\") || path.StartsWith("//") ||
                    path.Any(char.IsControl) || OperatingSystem.IsWindows() && path.AsSpan(2).Contains(':') ||
                    Path.GetFullPath(path) != path) throw Invalid();
                roles.TryAdd(path, name);
            }
            AddRole(input.Path, "timeseries.h5");
            if (input.MaskPath is { } mask) AddRole(mask, "mask.h5");
            if (input.CoherencePath is { } coherence) AddRole(coherence, "temporalCoherence.h5");
            int required = roles.Count;
            if (data.Component == "los")
            {
                string folder = Path.GetDirectoryName(input.Path) ?? throw Invalid();
                // Data ingested without network checks have no implicit companion paths.
                string count = Path.Combine(folder, "numInvIfgram.h5");
                string stack = Path.Combine(folder, "inputs", "ifgramStack.h5");
                if (data.Sources.Length > required || roles.ContainsKey(count)) roles[count] = "numInvIfgram.h5";
                if (data.Sources.Length > required || roles.ContainsKey(stack)) roles[stack] = "inputs/ifgramStack.h5";
            }
            if (!roles.Keys.SequenceEqual(data.Sources.Select(s => s.Path), StringComparer.OrdinalIgnoreCase))
                throw Invalid();
            for (int i = 0; i < data.Sources.Length; i++)
            {
                var s = data.Sources[i];
                if (s.Size == null && s.Sha256 == null && i >= required) continue;
                if (s.Size is not > 0 || s.Sha256 is not { Length: 64 } || !s.Sha256.All(char.IsAsciiHexDigitLower))
                    throw Invalid();
            }

            // Different crops may refer to the same files. Keep optional absent network layers in the identity.
            string identity = string.Join('|', data.Sources.Select(s => roles[s.Path] + ":" + (s.Sha256 ?? "-")));
            string prefix = "sources/" + Digest(Encoding.UTF8.GetBytes(identity)) + "/";
            string Local(string path) => rebase == null ? path :
                Path.Combine(rebase, (prefix + roles[path]).Replace('/', Path.DirectorySeparatorChar));
            foreach (var source in data.Sources)
            {
                if (source.Size is not { } size) continue;
                string key = prefix + roles[source.Path];
                var entry = new Artifact(key, size, source.Sha256!);
                if (!files.TryAdd(key, new(source.Path, entry)) && files[key].Member != entry) throw Invalid();
            }
            if (rebase == null) continue;
            var moved = data with
            {
                Input = input with
                {
                    Path = Local(input.Path),
                    MaskPath = input.MaskPath == null ? null : Local(input.MaskPath),
                    CoherencePath = input.CoherencePath == null ? null : Local(input.CoherencePath)
                },
                Sources = data.Sources.Select(s => s with { Path = Local(s.Path) }).ToArray()
            };
            if (Studies.Evidence(moved) != Studies.Evidence(data)) throw Invalid();
            datasets.Add(moved);
        }
        mapped = rebase == null ? state : state with { Datasets = [.. datasets] };
        return [.. files.Values];
    }

    private static void CheckPackageSources(ProjectState state, CancellationToken token)
    {
        foreach (var dataset in state.Datasets)
        {
            token.ThrowIfCancellationRequested();
            Datasets.WithScan(dataset.Id, dataset.Input, (candidate, _) =>
            {
                if (candidate.Grid != dataset.Grid || !dataset.Dates.SequenceEqual(candidate.Dates) ||
                    dataset.Reference != candidate.Reference || dataset.Component != candidate.Component ||
                    dataset.PositiveDirection != candidate.PositiveDirection || dataset.SourceUnit != candidate.SourceUnit ||
                    !dataset.Sources.SequenceEqual(candidate.Sources))
                    throw new DomainException("source_changed", "A registered observation or companion file has changed.");
                return true;
            }, token);
        }
    }
}
