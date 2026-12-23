using System.Diagnostics;

namespace Studio.Regions;

internal sealed record CoverSolution(int[] Stations, int LowerBound, bool MinimumProven, bool TimedOut);

/// <summary>
/// Unit-cost set cover over a finite set of eligible cell centres. A feasible
/// incumbent is kept independently of the time-limited branch-and-bound search.
/// </summary>
internal sealed class FiniteCover
{
    private readonly CoverageMatrix _matrix;
    private readonly CancellationToken _token;
    private readonly int[] _hits, _gain;
    private readonly bool[] _excluded, _marked;
    private readonly List<int> _selected = [];
    private int _remaining;

    internal FiniteCover(CoverageMatrix matrix, int[] fixedSites, CancellationToken token)
    {
        _matrix = matrix;
        _token = token;
        _remaining = matrix.Count;
        _hits = new int[matrix.Count];
        _gain = new int[matrix.Count];
        _excluded = new bool[matrix.Count];
        _marked = new bool[matrix.Count];
        for (int i = 0; i < matrix.Count; i++) _gain[i] = matrix.Row(i).Length;
        foreach (int site in fixedSites) Include(site);
    }

    internal CoverSolution Solve(double seconds)
    {
        _token.ThrowIfCancellationRequested();
        if (_remaining == 0)
            return new CoverSolution([.. _selected], _selected.Count, true, false);
        int fixedCount = _selected.Count;
        int[] best = GreedyCover(fixedCount);
        double timeLimitTicks = Math.Floor(seconds * Stopwatch.Frequency);
        var timer = Stopwatch.StartNew();
        var (target, lower) = Bound();
        if (target < 0 || lower > best.Length)
            throw new InvalidOperationException("Coverage bound conflicts with a feasible plan.");
        if (lower == best.Length)
            return new CoverSolution(best, lower, true, false);

        // An explicit stack avoids recursion depth limits. At every branch,
        // cover one uncovered target. Excluding already explored candidates
        // partitions all possible covers without discarding a feasible subset.
        var stack = new Frame[_matrix.Count + 1];
        var exclusions = new int[_matrix.Count];
        int depth = 0, excluded = 0;
        stack[0] = new Frame(target, 0);
        while (depth >= 0)
        {
            _token.ThrowIfCancellationRequested();
            if (timer.ElapsedTicks >= timeLimitTicks)
                return new CoverSolution(best, lower, false, true);
            ref var frame = ref stack[depth];
            if (frame.Chosen >= 0)
            {
                UndoLast();
                _excluded[frame.Chosen] = true;
                exclusions[excluded++] = frame.Chosen;
                frame.Chosen = -1;
            }
            int candidate = BestCandidate(frame.Target);
            if (candidate < 0)
            {
                while (excluded > frame.FirstExclusion)
                    _excluded[exclusions[--excluded]] = false;
                depth--;
                continue;
            }

            frame.Chosen = candidate;
            Include(candidate);
            if (_remaining == 0)
            {
                if (_selected.Count < best.Length) best = [.. _selected];
                if (best.Length == lower) return new CoverSolution(best, lower, true, false);
                continue;
            }
            if (_selected.Count + 1 >= best.Length) continue;
            var (next, bound) = Bound();
            if (next >= 0 && bound < best.Length)
                stack[++depth] = new Frame(next, excluded);
        }
        return new CoverSolution(best, best.Length, true, false);
    }

    private struct Frame(int target, int firstExclusion)
    {
        internal readonly int Target = target;
        internal readonly int FirstExclusion = firstExclusion;
        internal int Chosen = -1;
    }

    private int[] GreedyCover(int fixedCount)
    {
        // Gains only decrease while adding stations. Refresh stale priorities
        // when they reach the head, keeping just one entry per candidate.
        var queue = new PriorityQueue<int, (int NegativeGain, int Site)>(_matrix.Count);
        for (int site = 0; site < _matrix.Count; site++)
            if (_gain[site] > 0) queue.Enqueue(site, (-_gain[site], site));
        while (_remaining > 0)
        {
            _token.ThrowIfCancellationRequested();
            if (!queue.TryDequeue(out int site, out var previous))
                throw new InvalidDataException("A target cannot be covered. Increase the radius or check group membership.");
            if (_gain[site] == 0) continue;
            if (-_gain[site] != previous.NegativeGain)
                queue.Enqueue(site, (-_gain[site], site));
            else
                Include(site);
        }
        var retained = new List<int>();
        for (int i = _selected.Count - 1; i >= fixedCount; i--)
        {
            _token.ThrowIfCancellationRequested();
            int site = _selected[i];
            bool necessary = false;
            foreach (int target in _matrix.Row(site))
                if (_hits[target] == 1)
                {
                    necessary = true;
                    break;
                }
            if (necessary)
                retained.Add(site);
            else
                foreach (int target in _matrix.Row(site)) _hits[target]--;
        }

        // Rebuild exactly the fixed-only state before the exhaustive search.
        _selected.RemoveRange(fixedCount, _selected.Count - fixedCount);
        Array.Clear(_hits);
        _remaining = _matrix.Count;
        for (int i = 0; i < _matrix.Count; i++) _gain[i] = _matrix.Row(i).Length;
        foreach (int site in _selected) Update(site, 1);
        return [.. _selected, .. retained];
    }

    private void Include(int site)
    {
        _selected.Add(site);
        Update(site, 1);
    }

    private void UndoLast()
    {
        int site = _selected[^1];
        _selected.RemoveAt(_selected.Count - 1);
        Update(site, -1);
    }

    private void Update(int site, int amount)
    {
        foreach (int target in _matrix.Row(site))
        {
            if ((target & 1023) == 0) _token.ThrowIfCancellationRequested();
            _hits[target] += amount;
            if (_hits[target] != (amount > 0 ? 1 : 0)) continue;
            _remaining -= amount;
            foreach (int candidate in _matrix.Row(target)) _gain[candidate] -= amount;
        }
    }

    private int BestCandidate(int target)
    {
        int best = -1;
        foreach (int site in _matrix.Row(target))
            if (!_excluded[site] && (best < 0 || _gain[site] > _gain[best] ||
                (_gain[site] == _gain[best] && site < best)))
                best = site;
        return best;
    }

    private (int Target, int LowerBound) Bound()
    {
        // Targets with disjoint sets of possible stations require distinct
        // visits. The capacity bound also applies when all sets overlap.
        Array.Clear(_marked);
        int target = -1, fewest = int.MaxValue, maxGain = 0, disjoint = 0;
        for (int i = 0; i < _matrix.Count; i++)
        {
            if ((i & 255) == 0) _token.ThrowIfCancellationRequested();
            if (!_excluded[i]) maxGain = Math.Max(maxGain, _gain[i]);
            if (_hits[i] != 0) continue;
            int available = 0;
            bool overlaps = false;
            foreach (int site in _matrix.Row(i))
            {
                if (_excluded[site]) continue;
                available++;
                overlaps |= _marked[site];
            }
            if (available == 0) return (-1, int.MaxValue);
            if (available < fewest)
            {
                fewest = available;
                target = i;
            }
            if (overlaps) continue;
            disjoint++;
            foreach (int site in _matrix.Row(i)) _marked[site] = true;
        }
        if (maxGain == 0) return (-1, int.MaxValue);
        int capacity = 1 + (_remaining - 1) / maxGain;
        return (target, _selected.Count + Math.Max(disjoint, capacity));
    }
}
