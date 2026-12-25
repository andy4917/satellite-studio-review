using PureHDF;
using Studio.Raster;

internal static class PlaneChecks
{
    internal static async Task Run()
    {
        var (text, audit) = await LeanRunner.Run("Plane.lean");
        string[] expected =
        [
            "PlaneBlock.buffer PlaneBlock.Capacity PlaneBlock.grow Classical.choice propext Quot.sound",
            "PlaneBlock.address PlaneBlock.Bounded PlaneBlock.offset propext",
            "PlaneBlock.unique PlaneBlock.Injective PlaneBlock.offset propext Quot.sound Classical.choice",
            "PlaneBlock.clipped PlaneBlock.Intersection PlaneBlock.left PlaneBlock.right propext Quot.sound Classical.choice"
        ];
        var proofs = audit.ReplaceLineEndings("\n").TrimEnd().Split('\n');
        if (proofs.Length != expected.Length) throw new InvalidDataException($"Unexpected plane proof count. {audit}");
        for (int i = 0; i < proofs.Length; i++)
        {
            var found = proofs[i].Split(' ');
            var required = expected[i].Split(' ');
            int names = Array.FindIndex(required, name => !name.StartsWith("PlaneBlock.", StringComparison.Ordinal));
            if (!found.Take(names).SequenceEqual(required.Take(names)) ||
                !found.Skip(names).Order().SequenceEqual(required.Skip(names).Order()))
                throw new InvalidDataException($"Unexpected plane proof audit. {proofs[i]}");
        }

        using var transcript = LeanRunner.Replay(text);
        int count = 0;
        void Compare(string result)
        {
            if (transcript.ReadLine() != result)
                throw new InvalidDataException($"Plane trace diverged at {count + 1}, product emitted {result}.");
            count++;
        }

        void Play(int limit, IEnumerable<int> sizes)
        {
            int previous = 0;
            foreach (int n in sizes)
            {
                int size = Hdf.PlaneBuffer.Grow(previous, n, limit);
                Compare($"{previous} {n} {size}");
                previous = size;
            }
        }

        void Window(RasterWindow area, int rows, int columns)
        {
            bool[] covered = new bool[area.Width * area.Height];
            foreach (var (row, column, index, length) in Hdf.PlaneBuffer.Runs(area, rows, columns, default))
            {
                Compare($"{row} {column} {index} {length}");
                for (int i = index; i < index + length; i++)
                {
                    if (covered[i] || row != area.Row + i / area.Width || column + (i - index) != area.Column + i % area.Width)
                        throw new InvalidDataException($"Duplicated or misplaced raster cell {i}.");
                    covered[i] = true;
                }
            }
            if (covered.Contains(false)) throw new InvalidDataException("Skipped a raster cell.");
        }

        int[] sizes = [1, 2, 3, 65535, 65536, 65537, 262144];
        foreach (int a in sizes)
            foreach (int b in sizes)
                foreach (int c in sizes) Play(262144, [a, b, c]);
        long seed = 4917;
        int Next() => (int)(seed = seed * 48271 % 2147483647);
        foreach (int limit in new[] { 1, 16, 255, 65535, 65536, 65537, 131072, 262144 })
            Play(limit, Enumerable.Range(0, 512).Select(_ => 1 + Next() % limit));
        for (int y = 0; y < 2; y++)
            for (int x = 0; x < 2; x++)
                for (int h = 1; h <= 4; h++)
                    for (int w = 1; w <= 4; w++)
                        for (int r = 1; r <= 4; r++)
                            for (int c = 1; c <= 4; c++) Window(new(y, x, h, w), r, c);
        Window(new(2147483643, 2147483640, 4, 7), 3, 5);
        for (int i = 0; i < 1024; i++)
        {
            int y = Next(), x = Next();
            Window(new(y % 8190, x % 8190, 1 + y % 7, 1 + x % 13), 1 + y % 17, 1 + x % 23);
        }
        if (count != 17676 || transcript.ReadLine() != null) throw new InvalidDataException("Plane trace length mismatch.");
        NativeBlocks();
        using var stop = new CancellationTokenSource();
        using var rows = Hdf.PlaneBuffer.Runs(new(1, 2, 100, 200), 64, 64, stop.Token).GetEnumerator();
        if (!rows.MoveNext()) throw new InvalidDataException("Missing raster block.");
        stop.Cancel();
        try { rows.MoveNext(); }
        catch (OperationCanceledException ex) when (ex.CancellationToken == stop.Token)
        {
            Console.WriteLine($"PASS · {expected.Length} raster plane kernel checks · {count} decisions, coverage and cancellation.");
            return;
        }
        throw new InvalidDataException("Raster traversal ignored cancellation.");
    }

    private static void NativeBlocks()
    {
        string path = Path.Combine(Path.GetTempPath(), $"{Guid.NewGuid():N}.h5");
        try
        {
            double[,] field = new double[4, 6];
            for (int i = 0; i < field.Length; i++) field[i / 6, i % 6] = i - 7;
            field[3, 4] = double.NaN;
            new H5File
            {
                Attributes = new()
                {
                    ["FILE_TYPE"] = "velocity",
                    ["UNIT"] = "cm/year",
                    ["EPSG"] = 32652,
                    ["X_FIRST"] = 400000,
                    ["Y_FIRST"] = 4100000,
                    ["X_STEP"] = 20,
                    ["Y_STEP"] = -20
                },
                ["velocity"] = new H5Dataset(field, [2, 2])
            }.Write(path);
            var input = new VelocityInput(path);
            var summary = VelocityReader.Read(input);
            RasterWindow area = new(1, 1, 3, 5);
            if (summary.NumericCells != 23 || summary.ZeroCells != 1 || summary.NoDataCells != 1)
                throw new InvalidDataException("Lost a valid zero or missing rate.");
            RasterWindow[] windows = [area, new(0, 0, 1, 1), area];
            var independent = VelocityReader.ReadWindows(input, summary.Sources, windows);
            VelocityReader.VisitValues(input, summary.Sources, (_, read) =>
            {
                foreach (var tile in independent)
                {
                    var w = tile.Window;
                    var samples = read(w).Span;
                    if (samples.Length != w.Height * w.Width) throw new InvalidDataException("Invalid rate count.");
                    for (int i = 0; i < samples.Length; i++)
                    {
                        double expected = 10 * field[w.Row + i / w.Width, w.Column + i % w.Width];
                        if (!expected.Equals(samples[i]) || !expected.Equals(tile.Values[i] ?? double.NaN))
                            throw new InvalidDataException($"Wrong rate at {w} index {i}.");
                    }
                }
            });
        }
        finally { File.Delete(path); }
    }
}
