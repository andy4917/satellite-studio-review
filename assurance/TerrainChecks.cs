using Studio.Backend;
using Studio.Raster;

internal static class TerrainChecks
{
    internal static async Task Run()
    {
        var (text, audit) = await LeanRunner.Run("DemPatch.lean");
        string[] expected =
        [
            "DemPatch.bounded proves DemPatch.Bounds using [DemPatch.bucket, DemPatch.interval, DemPatch.length] with axioms #[propext, Classical.choice, Quot.sound]",
            "DemPatch.preserved proves DemPatch.Contains using [DemPatch.inside, DemPatch.grow] with axioms #[Classical.choice, propext, Quot.sound]",
            "DemPatch.capacity proves DemPatch.ReadLimit using [DemPatch.length, DemPatch.bucket, DemPatch.interval] with axioms #[propext, Quot.sound]",
            "DemPatch.address proves DemPatch.Within using [DemPatch.offset, DemPatch.inside, DemPatch.length] with axioms #[propext, Quot.sound]",
            "DemPatch.boundedWork proves DemPatch.WorkBound using [DemPatch.separate, DemPatch.cost] with axioms #[propext, Quot.sound]",
            "DemPatch.fits proves DemPatch.GatherLimit using [DemPatch.extent, DemPatch.footprint, DemPatch.packed] with axioms #[propext, Quot.sound]"
        ];
        if (!audit.ReplaceLineEndings("\n").TrimEnd().Split('\n').SequenceEqual(expected))
            throw new InvalidDataException($"Unexpected terrain proof audit. {audit}");
        using var rows = LeanRunner.Replay(text);
        int count = 0;
        void Trace((long Y, long X)[] points)
        {
            var patches = new Dictionary<(int, int), TerrainSampler.Patch>();
            for (int i = 0; i < points.Length; i++)
            {
                double y = points[i].Y / 2d, x = points[i].X / 2d;
                var key = TerrainSampler.Patch.Key(y, x);
                if (!patches.TryGetValue(key, out var patch)) patches.Add(key, patch = new());
                int previous = patch.Include(i, y, x);
                var (r, c, h, w) = patch.Area;
                var found = $"{key.Row} {key.Column} {previous + 1} {patch.Head + 1} {r} {c} {h} {w} {(patch.Separate ? "true" : "false")}";
                if (rows.ReadLine() != found) throw new InvalidDataException($"Terrain trace differs at row {count + 1}.");
                count++;
            }
        }

        (long, long)[] edges = [(0, 0), (509, 0), (510, 0), (0, 509), (509, 509), (510, 510), (1020, 1021), (4294967292, 4294967291)];
        foreach (var a in edges)
            foreach (var b in edges)
                foreach (var c in edges) Trace([a, b, c]);
        Trace([(0, 0), (62, 126), (0, 0), (509, 509)]);
        Trace([(0, 0), (64, 126)]);
        long seed = 4917;
        long Next() => (seed = seed * 48271 % 2147483647) % 2150;
        for (int j = 0; j < 16; j++) Trace(Enumerable.Range(0, 512).Select(_ => (Next(), Next())).ToArray());
        if (count != 9734 || rows.ReadLine() != null) throw new InvalidDataException("Terrain trace length mismatch.");
        Samples();
        Corners();
        Sparse();
        Cancellation();
        Console.WriteLine($"PASS · 6 terrain kernel checks · {count} patch decisions agreed with the product.");
    }

    private static void Samples()
    {
        var grid = new RasterGrid(530, 530, 32652, 300000, 4100000, 1, -1);
        var info = Source(grid);
        var buffer = new double[RasterLimits.PreviewCells];
        int reads = 0;
        Memory<double> Plane(RasterWindow area)
        {
            if (!area.Fits(grid.Height, grid.Width) || (long)area.Width * area.Height > buffer.Length)
                throw new InvalidDataException("Terrain request exceeds the source or the read budget.");
            reads++;
            for (int i = 0; i < area.Height * area.Width; i++)
            {
                int r = area.Row + i / area.Width, c = area.Column + i % area.Width;
                buffer[i] = r == 260 || c == 255 ? double.NaN : 8 * r - 4 * c;
            }
            return buffer.AsMemory(0, area.Height * area.Width);
        }
        var win = new RasterWindow(0, 0, 256, 256);
        foreach (var method in new[] { TerrainSampling.Nearest, TerrainSampling.Bilinear })
            foreach (var (step, shift) in new[] { (2.125, -.75), (2, -.5), (1, 254.5), (1, 255d) })
            {
                var target = new RasterGrid(256, 256, grid.Epsg, grid.XFirst + shift, grid.YFirst - shift, step, -step);
                using var sampler = new TerrainSampler(info, new(Plane), target, method);
                reads = 0;
                var data = sampler.Read(win, default);
                if (data.Length != win.Height * win.Width || reads is 0 or > 9)
                    throw new InvalidDataException("Terrain patch reuse mismatch.");
                double Coord(int i)
                {
                    double v = (i + .5) * step + shift - .5;
                    return method == TerrainSampling.Nearest ? Math.Floor(v + .5) : v;
                }
                for (int i = 0; i < data.Length; i++)
                {
                    double y = Coord(i / win.Width), x = Coord(i % win.Width);
                    bool hole = y < 0 || x < 0 || y > 529 || x > 529 || Math.Abs(y - 260) < 1 || Math.Abs(x - 255) < 1;
                    if (hole ? !double.IsNaN(data[i]) : data[i] != 8 * y - 4 * x)
                        throw new InvalidDataException($"Terrain sample differs at cell {i}.");
                }
            }
    }

    private static TerrainInfo Source(RasterGrid grid) =>
        new(grid, "generated", "GeoTIFF", TerrainProduct.Local, ElevationUnit.Metres, 1, TerrainDatum.Unspecified, null);

    private static void Corners()
    {
        var grid = new RasterGrid(2, 2, 32652, 300000, 4100000, 1, -1);
        var info = Source(grid);
        var block = new double[4];
        double corner = 4;
        Memory<double> Read(RasterWindow w)
        {
            if (!w.Fits(2, 2)) throw new InvalidDataException("Out-of-bounds neighbour.");
            for (int i = 0; i < w.Height * w.Width; i++)
                block[i] = w.Row + i / w.Width == 1 && w.Column + i % w.Width == 1 ? corner : 0;
            return block.AsMemory(0, w.Height * w.Width);
        }
        var target = grid with { XFirst = grid.XFirst + .25, YFirst = grid.YFirst - .5, XStep = .5 };
        using var sampler = new TerrainSampler(info, new(Read), target, TerrainSampling.Bilinear);
        var w = new RasterWindow(0, 0, 1, 2);
        if (!sampler.Read(w, default).SequenceEqual([0d, 1d]))
            throw new InvalidDataException("Bilinear mixed term differs.");
        corner = double.NaN;
        var missing = sampler.Read(w, default);
        if (missing.Length != 2 || missing[0] != 0 || !double.IsNaN(missing[1]))
            throw new InvalidDataException("A zero-weight neighbour invalidated an edge.");
    }

    private static void Sparse()
    {
        var grid = new RasterGrid(32640, 32640, 32652, 300000, 4100000, 1, -1);
        var target = grid with { Height = 256, Width = 256, XStep = 127.5, YStep = -127.5 };
        var output = new double[1024];
        var hits = new HashSet<(int, int)>();
        Memory<double> Gather(ReadOnlyMemory<RasterWindow> windows)
        {
            int count = 0;
            foreach (var w in windows.Span)
            {
                if (!w.Fits(grid.Height, grid.Width) || w.Width != 2 || w.Height != 2 || !hits.Add((w.Row, w.Column)))
                    throw new InvalidDataException("Sparse footprint is invalid or duplicated.");
                for (int i = 0; i < 4; i++) output[count++] = (w.Row + i / 2) * (w.Column + i % 2);
            }
            return output.AsMemory(0, count);
        }
        using var sampler = new TerrainSampler(Source(grid),
            new(_ => throw new InvalidDataException("Sparse read expanded."), Gather, 256, 256), target, TerrainSampling.Bilinear);
        var values = sampler.Read(new(0, 0, 256, 256), default);
        if (values.Length != 65536 || hits.Count != 65536) throw new InvalidDataException("Sparse coverage differs.");
        static double Centre(int index) => (index + .5) * 127.5 - .5;
        for (int i = 0; i < values.Length; i++)
            if (values[i] != Centre(i / 256) * Centre(i % 256))
                throw new InvalidDataException($"Sparse result order differs at cell {i}.");
    }

    private static void Cancellation()
    {
        var grid = new RasterGrid(530, 530, 32652, 300000, 4100000, 1, -1);
        foreach (var target in new[] { grid, grid with { XStep = 2, YStep = -2 } })
        {
            using var stop = new CancellationTokenSource();
            int reads = 0;
            using var sampler = new TerrainSampler(Source(grid),
                new(w => { reads++; stop.Cancel(); return new double[w.Width * w.Height]; }), target, TerrainSampling.Bilinear);
            try { sampler.Read(new(0, 0, 256, 256), stop.Token); }
            catch (OperationCanceledException ex) when (ex.CancellationToken == stop.Token && reads == 1) { continue; }
            throw new InvalidDataException("Terrain sampling ignored cancellation.");
        }
        var area = new RasterWindow(0, 0, 2, 2);
        var surface = new TerrainSurface(grid, area, 4, false, false);
        bool rejected = false;
        try { surface.Collect(new(0, 0, -1, -1), [1], surface.Heights, default); }
        catch (InvalidDataException) { rejected = true; }
        if (!rejected || surface.Heights.Any(double.IsFinite)) throw new InvalidDataException("Invalid terrain strip.");
        using var cancel = new CancellationTokenSource();
        cancel.Cancel();
        try { surface.Build(Source(grid), null, TerrainSampling.Nearest, new(), grid.Epsg, 1, cancel.Token); }
        catch (OperationCanceledException ex) when (ex.CancellationToken == cancel.Token) { return; }
        throw new InvalidDataException("Empty surface ignored cancellation.");
    }
}
