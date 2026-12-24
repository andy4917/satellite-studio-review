namespace Studio.Regions;

/// <summary>Block-local node numbers follow row-major cell order. Removing one tree edge adds one group.</summary>
internal sealed class SkaterForest
{
    private readonly List<int> _nodes;
    private readonly int _degree;
    private readonly int[]? _offsets;
    private int ValueIndex(int cell) => _offsets?[cell] ?? cell;
    private readonly int[] _neighbours;
    private readonly byte[] _sizes;
    private readonly int[] _parent, _order, _group, _subtreeSize;
    private readonly double[] _sum, _difference;

    internal SkaterForest(List<int> nodes, Adjacency adjacency, int[]? offsets)
    {
        _nodes = nodes;
        _offsets = offsets;
        _degree = adjacency == Adjacency.Queen ? 8 : 4;
        if (nodes.Count > Array.MaxLength / _degree)
            throw new InvalidDataException("Sector exceeds the adjacency array limit. Select a smaller grid.");
        _neighbours = new int[nodes.Count * _degree];
        _sizes = new byte[nodes.Count];
        _parent = new int[nodes.Count];
        _order = new int[nodes.Count];
        _group = new int[nodes.Count];
        _subtreeSize = new int[nodes.Count];
        _sum = new double[nodes.Count];
        _difference = new double[nodes.Count];
    }

    private readonly record struct Edge(double Cost, int A, int B) : IComparable<Edge>
    {
        public int CompareTo(Edge other)
        {
            int byCost = Cost.CompareTo(other.Cost);
            return byCost != 0 ? byCost : A != other.A ? A.CompareTo(other.A) : B.CompareTo(other.B);
        }
    }

    internal int Build(int width, int block, int[] sectors, int[] positions,
        double[][] features, CancellationToken token)
    {
        var edges = new Edge[_nodes.Count * (_degree / 2)];
        int added = 0;
        void Add(int i, int cell)
        {
            if (sectors[cell] != block || positions[cell] < 0) return;
            double norm = 0;
            foreach (var feature in features)
            {
                double delta = feature[ValueIndex(_nodes[i])] - feature[ValueIndex(cell)];
                norm += delta * delta;
            }
            if (!double.IsFinite(norm))
                throw new InvalidDataException("SKATER feature distance overflowed. Check input units and values.");
            edges[added++] = new Edge(Math.Sqrt(norm), i, positions[cell]);
        }
        for (int i = 0; i < _nodes.Count; i++)
        {
            if ((i & 1023) == 0) token.ThrowIfCancellationRequested();
            int cell = _nodes[i], column = cell % width;
            if (column + 1 < width) Add(i, cell + 1);
            if (cell >= sectors.Length - width) continue;
            Add(i, cell + width);
            if (_degree == 8)
            {
                if (column > 0) Add(i, cell + width - 1);
                if (column + 1 < width) Add(i, cell + width + 1);
            }
        }

        // Kruskal includes zero-distance edges. A gap or another sector never
        // contributes an edge, so disconnected islands remain separate trees.
        Array.Sort(edges, 0, added);
        token.ThrowIfCancellationRequested();
        Array.Fill(_parent, -1);
        int components = _nodes.Count;
        for (int i = 0; i < added && components > 1; i++)
        {
            if ((i & 4095) == 0) token.ThrowIfCancellationRequested();
            var edge = edges[i];
            int left = Root(edge.A), right = Root(edge.B);
            if (left == right) continue;
            if (_parent[left] > _parent[right]) (left, right) = (right, left);
            _parent[left] += _parent[right];
            _parent[right] = left;
            _neighbours[edge.A * _degree + _sizes[edge.A]++] = edge.B;
            _neighbours[edge.B * _degree + _sizes[edge.B]++] = edge.A;
            components--;
        }
        return components;
    }

    private int Root(int node)
    {
        while (_parent[node] >= 0) node = _parent[node];
        return node;
    }

    internal SkaterBlock Partition(int block, int k, int initial, long[]? labels, double[][] cuts,
        bool split, bool annual, CancellationToken token)
    {
        var roots = new int[k];
        var sizes = new int[k];
        Traverse(roots, sizes, token);
        var total = new double[k];
        var sse = new double[k];
        Array.Clear(_difference);
        if (labels != null)
            for (int i = 0; i < _nodes.Count; i++)
                labels[_nodes[i]] = block * 1000L + _group[i] + 1;
        foreach (var feature in cuts)
        {
            token.ThrowIfCancellationRequested();
            Array.Clear(total);
            for (int i = 0; i < _nodes.Count; i++)
            {
                int g = _group[i];
                // Center before summing to preserve exact zero for constant histories.
                _sum[i] = feature[ValueIndex(_nodes[i])] - feature[ValueIndex(_nodes[roots[g]])];
                total[g] += _sum[i];
            }
            for (int i = 0; i < _nodes.Count; i++)
            {
                int g = _group[i];
                double deviation = _sum[i] - total[g] / sizes[g];
                sse[g] += deviation * deviation;
            }
            if (!split) continue;
            for (int position = _nodes.Count - 1; position >= 0; position--)
            {
                int i = _order[position], parent = _parent[i];
                if (parent < 0) continue;
                int g = _group[i], left = _subtreeSize[i], right = sizes[g] - left;
                double delta = _sum[i] / left - (total[g] - _sum[i]) / right;
                _difference[i] += delta * delta;
                _sum[parent] += _sum[i];
            }
        }
        if (!double.IsFinite(sse.Sum()))
            throw new InvalidDataException("SKATER group SSE overflowed. Check the displacement units and magnitudes.");
        if (split) CutBest(sizes, annual, token);
        return new SkaterBlock(block, k, _nodes.Count, initial, sse.Sum(), sizes, sse);
    }

    private void Traverse(int[] roots, int[] sizes, CancellationToken token)
    {
        Array.Fill(_parent, -2);
        int head = 0, tail = 0, groups = 0;
        for (int seed = 0; seed < _nodes.Count; seed++)
        {
            if (_parent[seed] != -2) continue;
            int g = groups++;
            roots[g] = seed;
            _parent[seed] = -1;
            _order[tail++] = seed;
            while (head < tail)
            {
                if ((head & 4095) == 0) token.ThrowIfCancellationRequested();
                int i = _order[head++];
                sizes[g]++;
                _group[i] = g;
                for (int j = 0; j < _sizes[i]; j++)
                {
                    int adjacent = _neighbours[i * _degree + j];
                    if (_parent[adjacent] != -2) continue;
                    _parent[adjacent] = i;
                    _order[tail++] = adjacent;
                }
            }
        }
        if (groups != sizes.Length)
            throw new InvalidOperationException("The spanning forest does not match the selected group count.");
        Array.Fill(_subtreeSize, 1);
        for (int position = _nodes.Count - 1; position >= 0; position--)
        {
            int node = _order[position];
            if (_parent[node] >= 0) _subtreeSize[_parent[node]] += _subtreeSize[node];
        }
    }

    private void CutBest(int[] sizes, bool annual, CancellationToken token)
    {
        double best = -1;
        (int Group, int A, int B) choice = default;
        for (int i = 0; i < _nodes.Count; i++)
        {
            if ((i & 4095) == 0) token.ThrowIfCancellationRequested();
            int parent = _parent[i];
            if (parent < 0) continue;
            int n = sizes[_group[i]], left = _subtreeSize[i];
            double gain = (double)left * (n - left) / n * _difference[i];
            if (!double.IsFinite(gain))
                throw new InvalidDataException("Cannot determine a finite SSE cut. Check displacement values.");
            // The V11 sweep breaks global ties by the first group, then the edge.
            // The historical annual method compares edge indices across groups.
            var key = (annual ? 0 : _group[i], Math.Min(i, parent), Math.Max(i, parent));
            if (gain > best || (gain == best && key.CompareTo(choice) < 0))
            {
                best = gain;
                choice = key;
            }
        }
        if (best < 0) throw new InvalidOperationException("No edge can split this spanning forest.");
        Remove(choice.A, choice.B);
        Remove(choice.B, choice.A);
    }

    private void Remove(int node, int other)
    {
        int start = node * _degree;
        int slot = Array.IndexOf(_neighbours, other, start, _sizes[node]);
        if (slot < 0) throw new InvalidOperationException("The requested cut is absent from the spanning forest.");
        _neighbours[slot] = _neighbours[start + --_sizes[node]];
    }
}
