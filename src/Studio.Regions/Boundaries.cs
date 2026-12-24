using System.Globalization;

namespace Studio.Regions;

/// <summary>Cell indices are zero-based in the attached window. Connect interpolates brush centres.</summary>
public sealed record BoundaryStroke(int[] Cells, bool Erase = false, int BrushSize = 1, bool Connect = false);
public sealed record BoundaryBlock(int Block, string Name, int Cells);
public sealed record BoundaryLayer(int[] Labels, BoundaryBlock[] Blocks, int NextId, int Repaired);

public static class Boundaries
{
    public const int Wall = -1;
    private const int Visited = -2;

    /// <summary>Only painted cells seal a region. Unknown and masked cells remain traversable.</summary>
    public static BoundaryLayer Edit(int width, int height, bool[] valid, BoundaryLayer? previous,
        BoundaryStroke[] strokes, bool repair, IReadOnlyDictionary<int, string>? names, CancellationToken token)
    {
        ArgumentNullException.ThrowIfNull(strokes);
        token.ThrowIfCancellationRequested();
        int count = valid.Length;
        if (width < 1 || height < 1 || (long)width * height != count ||
            previous is not null && previous.Labels.Length != count)
            throw new ArgumentException("Boundary dimensions differ from the observation grid.");
        var old = previous?.Blocks.ToDictionary(item => item.Block);
        int next = previous?.NextId ?? 1;
        if (next <= 0 || old?.Values.Any(b => b.Block <= 0 || b.Block >= next || b.Cells <= 0) == true)
            throw new InvalidDataException("Invalid saved boundary identifiers.");
        var labels = new int[count];
        if (previous is not null)
            for (int i = 0; i < count; i++)
            {
                if ((i & 16383) == 0) token.ThrowIfCancellationRequested();
                if (previous.Labels[i] == Wall) labels[i] = Wall;
            }
        foreach (var stroke in strokes)
        {
            token.ThrowIfCancellationRequested();
            if (stroke?.Cells is not { Length: > 0 } || stroke.BrushSize is < 1 or > 31)
                throw new ArgumentException("Choose boundary cells and a brush size from 1 to 31.");
            int last = -1;
            foreach (int cell in stroke.Cells)
            {
                if ((uint)cell >= count) throw new ArgumentOutOfRangeException(nameof(strokes));
                int origin = stroke.Connect && last >= 0 ? last : cell;
                Stroke(labels, width, height, origin, cell, stroke, token);
                last = cell;
            }
        }

        var queue = new int[count];
        int repaired = repair ? Repair(labels, queue, valid, width, height, token) : 0;
        var blocks = new List<BoundaryBlock>();
        int renamed = 0;
        Visit(labels, queue, width, height, true, token, (size, edge) =>
        {
            if (edge) return;
            int n = 0, candidate = 0;
            for (int j = 0; j < size; j++)
            {
                int index = queue[j];
                if (!valid[index]) continue;
                int id = previous?.Labels[index] ?? 0;
                if (n++ == 0) candidate = id;
                else if (candidate != id) candidate = 0;
            }
            if (n == 0) return;
            if (blocks.Count >= 65536)
                throw new InvalidDataException("Select a smaller area. The grid has more than 65,536 closed regions.");
            BoundaryBlock block;
            if (candidate > 0 && old is not null && old.TryGetValue(candidate, out var existing) && existing.Cells == n)
                block = existing;
            else
            {
                if (next == int.MaxValue) throw new InvalidDataException("Start a new boundary series.");
                block = new(next, next.ToString(CultureInfo.InvariantCulture), n);
                next++;
            }
            if (names is not null && names.TryGetValue(block.Block, out string? newName))
            {
                if (string.IsNullOrWhiteSpace(newName) || newName.Trim().Length > 80 || newName.Any(char.IsControl))
                    throw new ArgumentException("Use a nonempty name of up to 80 characters.");
                block = block with { Name = newName.Trim() };
                renamed++;
            }
            blocks.Add(block);
            for (int j = 0; j < size; j++)
            {
                int cell = queue[j];
                if (valid[cell]) labels[cell] = block.Block;
            }
        });
        if (renamed != (names?.Count ?? 0)) throw new ArgumentException("A name refers to a region outside this edit.");
        return new(labels, [.. blocks], next, repaired);
    }

    private static void Stroke(int[] labels, int w, int h, int start, int end, BoundaryStroke stroke, CancellationToken token)
    {
        int x = start % w, y = start / w, tx = end % w, ty = end / w;
        int dx = Math.Abs(tx - x), dy = -Math.Abs(ty - y), sx = x < tx ? 1 : -1, sy = y < ty ? 1 : -1;
        long error = dx + (long)dy;
        int before = (stroke.BrushSize - 1) / 2, after = stroke.BrushSize / 2;
        while (true)
        {
            token.ThrowIfCancellationRequested();
            int left = Math.Max(0, x - before);
            int right = x + Math.Min(w - 1 - x, after);
            int bottom = y + Math.Min(h - 1 - y, after);
            for (int row = Math.Max(0, y - before); row <= bottom; row++)
                labels.AsSpan(row * w + left, right - left + 1).Fill(stroke.Erase ? 0 : Wall);
            if (x == tx && y == ty) break;
            long twice = 2 * error;
            if (twice >= dy) { error += dy; x += sx; }
            if (twice <= dx) { error += dx; y += sy; }
        }
    }

    private static int Repair(int[] labels, int[] queue, bool[] valid, int width, int height, CancellationToken token)
    {
        const byte enclosed = 1, usable = 2, add = 4;
        var state = new byte[labels.Length];
        Visit(labels, queue, width, height, false, token, (n, edge) =>
        {
            if (!edge)
                for (int i = 0; i < n; i++)
                {
                    int j = queue[i];
                    state[j] = valid[j] ? usable : enclosed;
                }
        });
        Visit(labels, queue, width, height, true, token, (n, _) =>
        {
            bool found = false;
            for (int i = 0; !found && i < n; i++) found = state[queue[i]] == usable;
            if (found)
                for (int i = 0; i < n; i++)
                    if (state[queue[i]] == enclosed) state[queue[i]] = usable;
        });

        void Seal(int a, int b)
        {
            if (labels[a] == Wall || labels[b] == Wall) return;
            if (state[a] == usable && state[b] == 0) state[b] = add;
            if (state[b] == usable && state[a] == 0) state[a] = add;
        }
        for (int i = 0; i < labels.Length - width; i++)
        {
            if ((i & 8191) == 0) token.ThrowIfCancellationRequested();
            if (i % width == width - 1) continue;
            int bottom = i + width;
            if (labels[i] == Wall && labels[bottom + 1] == Wall) Seal(i + 1, bottom);
            if (labels[i + 1] == Wall && labels[bottom] == Wall) Seal(i, bottom + 1);
        }
        int added = 0;
        for (int i = 0; i < labels.Length; i++)
            if (state[i] == add) { labels[i] = Wall; added++; }
        return added;
    }

    private static void Visit(int[] labels, int[] queue, int w, int h, bool diagonal, CancellationToken token,
        Action<int, bool> consume)
    {
        int tail = 0;
        void Add(int i)
        {
            if (labels[i] != 0) return;
            labels[i] = Visited;
            queue[tail++] = i;
        }
        for (int i = 0; i < labels.Length; i++)
        {
            if ((i & 8191) == 0) token.ThrowIfCancellationRequested();
            if (labels[i] != 0) continue;
            tail = 0;
            Add(i);
            bool edge = false;
            for (int head = 0; head < tail; head++)
            {
                if ((head & 8191) == 0) token.ThrowIfCancellationRequested();
                int cell = queue[head], x = cell % w, y = cell / w;
                bool left = x > 0, right = x < w - 1, top = y > 0, bottom = y < h - 1;
                edge |= !left || !right || !top || !bottom;
                if (left) Add(cell - 1);
                if (right) Add(cell + 1);
                if (top) Add(cell - w);
                if (bottom) Add(cell + w);
                if (!diagonal) continue;
                if (top && left) Add(cell - w - 1);
                if (top && right) Add(cell - w + 1);
                if (bottom && left) Add(cell + w - 1);
                if (bottom && right) Add(cell + w + 1);
            }
            consume(tail, edge);
        }
        for (int i = 0; i < labels.Length; i++)
            if (labels[i] == Visited) labels[i] = 0;
        token.ThrowIfCancellationRequested();
    }
}
