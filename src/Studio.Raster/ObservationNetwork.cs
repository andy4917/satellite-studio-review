using PureHDF;

namespace Studio.Raster;

/// <summary>Validate an inversion against the kept interferograms, one spatial tile at a time.</summary>
internal static class ObservationNetwork
{
    private readonly record struct Edge(int Plane, int A, int B, double Reference);

    private sealed record Graph(IH5Dataset Phase, IH5Dataset? Quality, double? Threshold,
        HashSet<double> PhaseMissing, HashSet<double> QualityMissing, List<Edge> Edges, int ReferenceRow,
        int ReferenceColumn, bool Connected);

    internal static NetworkStatus[] Read(string folder, SourceFiles files, RasterInfo info,
        RasterMetadata metadata, RasterWindow window, ReadBudget budget, CancellationToken token)
    {
        var states = new NetworkStatus[window.Height * window.Width];
        if (info.Component != "los")
        {
            Array.Fill(states, NetworkStatus.NotApplicable);
            return states;
        }

        string? countPath = files.Optional(Path.Combine(folder, "numInvIfgram.h5"));
        string? stackPath = files.Optional(Path.Combine(folder, "inputs", "ifgramStack.h5"));
        if (countPath is null)
            return states;

        return Hdf.WithFile(countPath, countsFile =>
        {
            var counts = Hdf.Required(countsFile, countsFile.LinkExists("mask") ? "mask" : "numInvIfgram");
            var shape = Hdf.Dimensions(counts, 2);
            var countMetadata = new RasterMetadata(countsFile, counts);
            countMetadata.RequireAligned(shape[0], shape[1], info, "numInvIfgram", checkReference: true);
            budget.CheckChunk(counts);
            var missing = countMetadata.NoData();

            NetworkStatus[] Calculate(Graph? graph)
            {
                int dates = info.Dates.Length;
                var workspace = budget.Reserve(graph?.Edges.Capacity ?? 0, 32, "interferogram edges");
                // Per pixel: count, edge data and conversion buffers, two counters and one forest.
                long bytes = graph is null ? 16 : 48L + dates * sizeof(int);
                int offset = 0;
                foreach (var tile in workspace.Tiles(window, bytes))
                {
                    token.ThrowIfCancellationRequested();
                    var values = Hdf.ReadTile(counts, tile);
                    for (int i = 0; i < values.Length; i++)
                    {
                        double count = values[i];
                        if (!double.IsFinite(count) || count <= 0 || missing.Contains(count))
                            states[offset + i] = NetworkStatus.Missing;
                        else if (count != Math.Truncate(count) || count > int.MaxValue)
                            throw new InvalidDataException("numInvIfgram must contain whole observation counts.");
                        else
                            states[offset + i] = count < dates - 1 ? NetworkStatus.Disconnected : NetworkStatus.Unknown;
                    }
                    if (graph is not null)
                        Evaluate(graph, dates, tile, values, states.AsSpan(offset, values.Length), token);
                    offset += values.Length;
                }
                return states;
            }

            return stackPath is null ? Calculate(null) :
                Hdf.WithFile(stackPath, stack => Calculate(Build(stack, metadata, info, budget, token)));
        });
    }

    private static Graph? Build(IH5Group stack, RasterMetadata metadata, RasterInfo info,
        ReadBudget budget, CancellationToken token)
    {
        if (info.Reference is not { Row: int row, Column: int column } || info.Dates.Length < 2)
            return null;
        string phaseName = metadata.Get("mintpy.networkInversion.obsDatasetName") ?? "unwrapPhase";
        string qualityName = metadata.Get("mintpy.networkInversion.maskDataset") ?? "";
        if (qualityName.ToLowerInvariant() is "no" or "none" or "false" or "0")
            qualityName = "";
        if (!phaseName.StartsWith("unwrapPhase", StringComparison.Ordinal) ||
            qualityName is not ("" or "coherence" or "connectComponent") ||
            !stack.LinkExists(phaseName) || !stack.LinkExists("date") || !stack.LinkExists("dropIfgram") ||
            (qualityName.Length > 0 && !stack.LinkExists(qualityName)))
            return null;

        var phase = Hdf.Required(stack, phaseName);
        var pairs = Hdf.Required(stack, "date");
        var keep = Hdf.Required(stack, "dropIfgram");
        var shape = Hdf.Dimensions(phase, 3);
        int planes = shape[0];
        var phaseMetadata = new RasterMetadata(stack, phase);
        phaseMetadata.RequireAligned(shape[1], shape[2], info, "ifgramStack", checkReference: true);
        if (!Hdf.Dimensions(pairs, 2).SequenceEqual([planes, 2]) ||
            Hdf.Dimensions(keep, 1)[0] != planes)
            return null;
        budget.CheckChunk(phase);
        budget.CheckChunk(keep);
        budget.Reserve(planes, 256, "interferogram metadata");
        var quality = qualityName.Length > 0 ? Hdf.Required(stack, qualityName) : null;
        RasterMetadata? qualityMetadata = null;
        if (quality is not null)
        {
            if (!Hdf.Dimensions(quality, 3).SequenceEqual(shape))
                throw new InvalidDataException("Interferogram quality planes must match the phase grid.");
            qualityMetadata = new RasterMetadata(stack, quality);
            qualityMetadata.RequireAligned(shape[1], shape[2], info, qualityName, checkReference: true);
            budget.CheckChunk(quality);
        }
        double? threshold = null;
        if (qualityName == "coherence")
        {
            // A processing default is not evidence of the threshold used in an imported stack.
            const string key = "mintpy.networkInversion.maskThreshold";
            string? declared = metadata.Get(key) ?? phaseMetadata.Get(key);
            if (declared is not null && !declared.Equals("auto", StringComparison.OrdinalIgnoreCase))
                threshold = RasterMetadata.Number(declared, "maskThreshold");
        }
        if (threshold is < 0 or > 1)
            throw new InvalidDataException("Interferogram coherence threshold must be in [0, 1].");

        var names = Hdf.Strings(pairs, budget);
        var flags = Hdf.Numbers(keep, [0], [(ulong)planes]);
        var reference = Hdf.Numbers(phase, [0, (ulong)row, (ulong)column], [(ulong)planes, 1, 1]);
        var present = new bool[info.Dates.Length];
        var forest = new int[info.Dates.Length];
        Array.Fill(forest, -1);
        int components = forest.Length;
        var edges = new List<Edge>(planes);
        var phaseMissing = phaseMetadata.NoData();
        for (int i = 0; i < planes; i++)
        {
            token.ThrowIfCancellationRequested();
            if (flags[i] == 0)
                continue;
            if (flags[i] != 1 || !double.IsFinite(reference[i]) || phaseMissing.Contains(reference[i]))
                return null;
            int a = Array.BinarySearch(info.Dates, RasterMetadata.ParseDate(names[2 * i]));
            int b = Array.BinarySearch(info.Dates, RasterMetadata.ParseDate(names[2 * i + 1]));
            if (a < 0 || b < 0 || a == b)
                return null;
            present[a] = present[b] = true;
            if (Join(forest, a, b)) components--;
            edges.Add(new Edge(i, a, b, reference[i]));
        }
        if (!present.All(seen => seen))
            return null;
        return new Graph(phase, quality, threshold, phaseMissing,
            qualityMetadata?.NoData() ?? [], edges, row, column, components == 1);
    }

    private static void Evaluate(Graph graph, int dates, RasterWindow tile, double[] counts,
        Span<NetworkStatus> states, CancellationToken token)
    {
        // A pixel can only lose edges from the kept network. Even the reference
        // has no relative time series across two disconnected components.
        if (!graph.Connected)
        {
            states.Replace(NetworkStatus.Unknown, NetworkStatus.Disconnected);
            return;
        }
        if (graph.Quality is { Name: "coherence" } && graph.Threshold is null) return;
        int row = graph.ReferenceRow - tile.Row, column = graph.ReferenceColumn - tile.Column;
        if (row >= 0 && row < tile.Height && column >= 0 && column < tile.Width)
        {
            int cell = row * tile.Width + column;
            if (states[cell] == NetworkStatus.Unknown)
                states[cell] = NetworkStatus.Connected;
        }
        if (!states.Contains(NetworkStatus.Unknown))
            return;

        var observed = new int[counts.Length];
        var merges = new int[counts.Length];
        var parents = new int[checked(counts.Length * dates)];
        Array.Fill(parents, -1);
        foreach (var edge in graph.Edges)
        {
            token.ThrowIfCancellationRequested();
            var phase = Hdf.ReadTile(graph.Phase, tile, edge.Plane);
            var quality = graph.Quality is null ? null : Hdf.ReadTile(graph.Quality, tile, edge.Plane);
            for (int i = 0; i < counts.Length; i++)
            {
                if (states[i] != NetworkStatus.Unknown)
                    continue;
                double value = phase[i];
                // MintPy removes original zero phase and exact zero after spatial referencing.
                if (!double.IsFinite(value) || value == 0 || value == edge.Reference ||
                    graph.PhaseMissing.Contains(value))
                    continue;
                if (quality is not null)
                {
                    double q = quality[i];
                    if (!double.IsFinite(q) || graph.QualityMissing.Contains(q) ||
                        (graph.Threshold.HasValue ? q < graph.Threshold.Value : q == 0))
                        continue;
                }
                observed[i]++;
                int start = i * dates;
                if (merges[i] < dates - 1 && Join(parents, start + edge.A, start + edge.B))
                    merges[i]++;
            }
        }
        for (int i = 0; i < counts.Length; i++)
            if (states[i] == NetworkStatus.Unknown && counts[i] == observed[i])
                states[i] = merges[i] == dates - 1 ? NetworkStatus.Connected : NetworkStatus.Disconnected;
    }

    // Negative entries store the size of a root. Union by size bounds tree depth.
    private static bool Join(int[] parents, int a, int b)
    {
        while (parents[a] >= 0) a = parents[a];
        while (parents[b] >= 0) b = parents[b];
        if (a == b)
            return false;
        if (parents[a] > parents[b]) (a, b) = (b, a);
        parents[a] += parents[b];
        parents[b] = a;
        return true;
    }
}
