using PureHDF;

namespace Studio.Raster;

/// <summary>Bounds decoded arrays and temporary tiles, not the runtime's process working set.</summary>
internal readonly record struct ReadBudget(long Bytes)
{
    internal bool Covers(ReadBudget? verified) => verified is { } prior && prior.Bytes <= Bytes;

    internal ReadBudget Reserve(long count, long itemSize, string purpose)
    {
        if (count < 0 || count > Array.MaxLength || itemSize <= 0 || count > Bytes / itemSize)
            throw new InvalidDataException($"Raster memory limit exceeded for {purpose}. Select a smaller window.");
        return new ReadBudget(Bytes - count * itemSize);
    }

    internal long CheckChunk(IH5Dataset data)
    {
        if (data.Layout.Class != H5DataLayoutClass.Chunked)
            return 0;
        long bytes = data.Type.Size;
        foreach (var dimension in data.Layout.Chunks)
        {
            if (dimension is 0 or > int.MaxValue || bytes <= 0 || bytes > Bytes / (long)dimension)
                throw new InvalidDataException($"A decompressed {data.Name} chunk exceeds the raster memory limit.");
            bytes *= (long)dimension;
        }
        return bytes;
    }

    internal int Capacity(long bytesPerPixel)
    {
        int capacity = (int)Math.Min(262144, Bytes / bytesPerPixel);
        return capacity > 0 ? capacity :
            throw new InvalidDataException("Raster memory limit exceeded for a single working pixel.");
    }

    internal int ScanCapacity(int dates)
    {
        long perCell = sizeof(double) * (long)dates + sizeof(byte) + sizeof(bool);
        long target = Math.Min(Bytes / 2, Math.Max(RasterLimits.BlockBytes, perCell));
        return new ReadBudget(target).Capacity(perCell);
    }

    // Stop at the last whole chunk that fits. A smaller budget must still make
    // progress inside a chunk, even for a non-zero source origin.
    internal static int Extent(int start, int remaining, int limit, int alignment)
    {
        if (remaining <= limit) return remaining;
        int tail = (start + limit) % alignment;
        return tail < limit ? limit - tail : limit;
    }

    internal IEnumerable<RasterWindow> Tiles(RasterWindow window, long bytesPerPixel) =>
        Tiles(window, Capacity(bytesPerPixel), 1, 1);

    /// <summary>Every tile is a contiguous run in the output, even for a very wide grid.</summary>
    internal static IEnumerable<RasterWindow> Tiles(RasterWindow window, int capacity,
        int rowAlignment, int columnAlignment)
    {
        int width = Math.Min(window.Width, capacity);
        int height = Math.Max(1, capacity / width);
        for (int row = 0; row < window.Height;)
        {
            int rows = Extent(window.Row + row, window.Height - row, height, rowAlignment);
            for (int column = 0; column < window.Width;)
            {
                int columns = Extent(window.Column + column, window.Width - column, width, columnAlignment);
                yield return new RasterWindow(window.Row + row, window.Column + column, rows, columns);
                column += columns;
            }
            row += rows;
        }
    }

    /// <summary>One spatial chunk at a time, clipped to the requested footprint.
    /// Unlike output blocks, these rectangles can have a gap between rows.</summary>
    internal static IEnumerable<RasterWindow> ChunkTiles(RasterWindow window, int capacity,
        int chunkRows, int chunkColumns)
    {
        int width = Math.Min(capacity, Math.Min(chunkColumns, window.Width));
        int height = Math.Min(chunkRows, capacity / width);
        int bottom = window.Row + window.Height, right = window.Column + window.Width;
        for (int row = window.Row; row < bottom;)
        {
            int rows = Math.Min(height, Math.Min(bottom - row, chunkRows - row % chunkRows));
            for (int col = window.Column; col < right;)
            {
                int columns = Math.Min(width, Math.Min(right - col, chunkColumns - col % chunkColumns));
                yield return new RasterWindow(row, col, rows, columns);
                col += columns;
            }
            row += rows;
        }
    }
}
