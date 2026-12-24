using System.Diagnostics;
using System.Globalization;
using System.Runtime.CompilerServices;
using Studio.Backend;
using Studio.Raster;
using Studio.Regions;

internal static class SpatialChecks
{
    internal static async Task RunAsync(CancellationToken token = default)
    {
        var command = new ProcessStartInfo("lake")
        {
            WorkingDirectory = SourceDirectory(),
            UseShellExecute = false,
            CreateNoWindow = true,
            WindowStyle = ProcessWindowStyle.Hidden,
            RedirectStandardOutput = true,
            RedirectStandardError = true,
            ArgumentList = { "env", "lean", "--run", "Spatial.lean" }
        };
        using var child = Process.Start(command) ?? throw new IOException("Could not start the spatial model.");
        var stdout = child.StandardOutput.ReadToEndAsync(token);
        var stderr = child.StandardError.ReadToEndAsync(token);
        try { await child.WaitForExitAsync(token); }
        catch { if (!child.HasExited) child.Kill(true); throw; }
        string text = await stdout;
        string audit = await stderr;
        if (child.ExitCode != 0) throw new InvalidDataException(audit + text);
        string[] required =
        [
            "Spatial.enclosure Spatial.Enclosure [Spatial.encloses] #[propext]",
            "Spatial.identity Spatial.Identity [Spatial.assign] #[propext, Classical.choice, Quot.sound]",
            "Spatial.tiedRank Spatial.RelativeRank [Spatial.rankTwice] #[Classical.choice, propext, Quot.sound]",
            "Spatial.neighbours Spatial.Neighbour [Spatial.band, Spatial.squared] #[propext]",
            "Spatial.earliest Spatial.Crossing [Spatial.first, Spatial.hit] #[Quot.sound, propext]",
            "Spatial.absent Spatial.NoneBelow [Spatial.first, Spatial.hit] #[propext, Quot.sound]",
            "Spatial.sampled Spatial.SampleBudget [Spatial.search, Spatial.cells] #[propext, Quot.sound]",
            "Spatial.noHole Spatial.SurfaceSupport [Spatial.face] #[propext]",
            "Spatial.rateSafe Spatial.DisplaySafety [Spatial.resolve] #[propext]",
            "Spatial.scales Spatial.IndependentScale [Spatial.adjust] #[Quot.sound, propext]",
            "Spatial.rowCoverage Spatial.RowCoverage [Spatial.extent] #[propext, Classical.choice, Quot.sound]",
            "Spatial.noDroppedCell Spatial.NoDroppedCell [Spatial.skip] #[propext, Quot.sound, Classical.choice]"
        ];
        if (!audit.Replace("\r", "").TrimEnd().Split('\n').SequenceEqual(required))
            throw new InvalidDataException("Unexpected spatial kernel audit. " + audit);
        using var rows = new StringReader(text);
        int count = 0;
        int[] Next(int length)
        {
            token.ThrowIfCancellationRequested();
            count++;
            var line = rows.ReadLine() ?? throw new InvalidDataException($"Missing spatial case {count}.");
            var fields = line.Split(' ');
            if (fields.Length != length) throw new InvalidDataException($"Malformed spatial case {count}: {line}");
            return Array.ConvertAll(fields, v => int.Parse(v, CultureInfo.InvariantCulture));
        }
        void Check(bool pass, string scope)
        {
            if (!pass) throw new InvalidDataException($"Spatial model mismatch in {scope}, case {count}.");
        }
        bool[] valid = Enumerable.Repeat(true, 9).ToArray();
        BoundaryLayer Enclosure(int mask, bool repair, BoundaryLayer? old, BoundaryStroke[] edits)
        {
            int[] row = Next(4);
            var layer = Boundaries.Edit(3, 3, valid, old, edits, repair, null, token);
            int actual = 0;
            for (int i = 0; i < 9; i++) if (layer.Labels[i] == Boundaries.Wall) actual |= 1 << i;
            int expected = row[3] > 0 ? 495 : mask;
            Check(mask == row[0] && Math.Max(0, layer.Labels[4]) == row[1] && layer.NextId == row[2] &&
                layer.Repaired == row[3] && actual == expected &&
                (row[1] == 0 ? layer.Blocks.Length == 0 :
                    layer.Blocks is [{ Cells: 1 }] && layer.Blocks[0].Block == row[1]), "enclosure");
            return layer;
        }
        static BoundaryStroke[] Paint(int mask)
        {
            int[] cells = Enumerable.Range(0, 9).Where(i => (mask & (1 << i)) != 0).ToArray();
            return cells.Length == 0 ? [] : [new(cells)];
        }
        for (int mask = 0; mask < 512; mask++)
            for (int present = 0; present <= 1; present++)
                for (int repair = 0; repair <= 1; repair++)
                {
                    valid[4] = present != 0;
                    Enclosure(mask, repair != 0, null, Paint(mask));
                }
        var initial = Boundaries.Edit(3, 3, valid, null, Paint(495), false, null, token);
        void Trace(int[] actions)
        {
            int mask = 495;
            var state = initial;
            foreach (int action in actions)
            {
                int cell = (action / 2) switch { 0 => 0, 1 => 1, _ => 4 };
                bool erase = action % 2 == 0;
                mask = erase ? mask & ~(1 << cell) : mask | (1 << cell);
                state = Enclosure(mask, false, state, [new([cell], erase)]);
            }
        }
        for (int i = 0; i < 6; i++)
            for (int j = 0; j < 6; j++)
                for (int k = 0; k < 6; k++) Trace([i, j, k]);
        long seed = 84321;
        for (int i = 0; i < 16; i++)
        {
            var trace = new int[256];
            for (int step = 0; step < trace.Length; step++)
            {
                seed = seed * 48271 % 2147483647;
                trace[step] = (int)(seed % 6);
            }
            Trace(trace);
        }

        var grid = new RasterGrid(1, 4, 32652, 500000, 4100000, 10, -10);
        DateOnly[] dates = [new(2024, 1, 1), new(2024, 1, 2)];
        var calendar = new RegionCalendar(dates[0], dates[1], RegionPeriod.Total);
        for (int code = 0; code < 625; code++)
        {
            double[] surface = new double[8];
            var steps = new DistanceStep[4];
            int digits = code;
            for (int i = 0; i < 4; i++, digits /= 5)
            {
                int digit = digits % 5;
                double? value = digit == 4 ? null : digit - 2;
                steps[i] = new(i + 1, 0, 0, 0, 0, value, null, null, null, null);
                surface[4 + i] = value ?? double.NaN;
            }
            var source = new RasterSeries(grid, dates, surface, "los", "m", new NetworkStatus[4], [], new(0, 0, 1, 4));
            foreach (var direction in new[] { RankDirection.Descending, RankDirection.Ascending })
            {
                var row = Next(6);
                Check(row[0] == code && row[1] == surface.Skip(4).Count(double.IsFinite), "rank support");
                RankResult result;
                try
                {
                    result = SpatialRanks.Calculate(grid, [1, 1, 1, 1], null, dates, calendar, direction,
                        RankAggregate.Median, false, action => action(source, 0), (_, _, _) => { },
                        RasterLimits.DefaultBytes, token);
                }
                catch (InvalidDataException) when (row[1] == 0) { continue; }
                Check(row[1] > 0 && result.Intervals[0].ValidCells == row[1], "rank count");
                for (int i = 0; i < 4; i++)
                {
                    int twice = row[i + 2];
                    Check(twice == 0 ? double.IsNaN(result.Summary[i]) && result.Counts[i] == 0 :
                        Math.Abs(result.Summary[i] - 50d * twice / row[1]) < 1e-12 && result.Counts[i] == 1, "ties");
                }
            }
            int[] hit = Next(2);
            Check(hit[0] == code && (DistanceMoran.Crossing(steps, 0) ?? 5) == hit[1] + 1, "first crossing");
        }
        for (int square = 0; square <= 1; square++)
            for (int x = 0; x < 6; x++)
                for (int y = 0; y < 6; y++)
                    for (int inner = 0; inner < 5; inner++)
                        for (int outer = 1; outer <= 6; outer++)
                        {
                            var row = Next(6);
                            var shape = square == 1 ? DistanceShape.Square : DistanceShape.Circle;
                            Check(row[0] == square && row[1] == x && row[2] == y && row[3] == inner &&
                                row[4] == outer && DistanceMoran.Included(x, -y, shape, inner, outer) == (row[5] == 1),
                                "band");
                        }
        void Sample(int height, int width, int budget)
        {
            int[] row = Next(4);
            int stride = TerrainSurface.Stride(height, width, budget);
            Check(row[0] == height && row[1] == width && row[2] == budget && row[3] == stride, "sample budget");
        }
        for (int h = 1; h <= 8; h++)
            for (int w = 1; w <= 8; w++)
                for (int budget = 1; budget <= 16; budget++) Sample(h, w, budget);
        int[] limits = [1, 511, 65536, int.MaxValue];
        foreach (int h in limits)
            foreach (int w in limits)
                foreach (int budget in new[] { 1, 4096, 1000000 }) Sample(h, w, budget);
        for (int mask = 0; mask < 16; mask++)
        {
            int[] row = Next(2);
            bool exists = TerrainSurface.Supported((mask & 1) - 1, (mask & 2) - 1, (mask & 4) - 1, (mask & 8) != 0);
            Check(row[0] == mask && row[1] == (exists ? 1 : 0), "triangle support");
        }

        var east = new Dataset(Guid.Empty, default, new DatasetInput(""), grid, dates, "east", "east", "m", null, []);
        for (int kind = 0; kind < 5; kind++)
            for (int rate = 0; rate <= (kind == 0 ? 0 : 1); rate++)
            {
                string component = kind switch { 1 => "los", 2 => "east", _ => "up" };
                TerrainOverlay? overlay = kind == 0 ? null : new TerrainOverlay(component, component,
                    rate == 1 ? "mm/year" : "mm", null, null, null, null, null, kind == 4 ? east : null, []);
                for (int m = 0; m < 4; m++)
                {
                    int[] row = Next(4);
                    var settings = new TerrainDisplay(Movement: (TerrainMovement)m);
                    int result;
                    try { result = (int)Studies.ResolveDisplay(settings, overlay).Movement; }
                    catch (DomainException ex) when (ex.Code == "terrain_movement_invalid") { result = 4; }
                    Check(row[0] == kind && row[1] == rate && row[2] == m && row[3] == result, "movement units");
                }
            }
        int[] values = [-2, 0, 4], scales = [0, 1, 3];
        for (int m = 1; m <= 3; m++)
            foreach (int z in new[] { -3, 0, 7 })
                foreach (int dx in values)
                    foreach (int dz in values)
                        foreach (int h in scales)
                            foreach (int d in scales)
                            {
                                int[] row = Next(8);
                                var display = new TerrainDisplay(h, d, (TerrainMovement)m);
                                var result = TerrainSurface.Adjust(display, "up", z, dz * 1000, dx * 1000);
                                Check(row[0] == m && row[1] == z && row[2] == dx && row[3] == dz &&
                                    row[4] == h && row[5] == d && row[6] == result.East && row[7] == result.Height,
                                    "terrain and movement scales");
                                if (dz == 0 && display.Movement == TerrainMovement.Components)
                                    Check(TerrainSurface.Adjust(display, "east", z, dx * 1000, 0) == result, "east offset");
                            }
        Check(count == 12680, "boundary, statistics and terrain coverage");
        long random = 19121;
        for (int k = 0; k < 4608; k++)
        {
            random = random * 48271 % 2147483647;
            int cells = k < 512 ? 9 : 64;
            long bits = k < 512 ? k : random * 2147483647 + k;
            int width = cells == 9 ? 3 : 1 << (k % 7);
            int start = (int)((bits / 4) % (cells + 2));
            int end = (int)((bits / 128) % (cells + 2));
            int[] sample = Next(7);
            Check(sample[0] == k && sample[1] == width && sample[4] == start && sample[5] == end, "scan inputs");
            var sectors = new int[cells];
            var groups = new long[cells];
            for (int i = 0; i < cells; i++)
                if ((bits & (1L << i)) != 0)
                {
                    sectors[i] = i + 1;
                    groups[i] = (i + 1L) << 32;
                }
            var bounds = new RasterWindow(sample[2], 0, sample[3] - sample[2], width);
            var whole = new RasterWindow(0, 0, cells / width, width);
            Check((RegionRows.Cover(sectors, width) ?? whole) == bounds &&
                  (RegionRows.Cover(groups, width) ?? whole) == bounds, "selected rows");
            Check(RegionRows.Excluded(sectors, start, end) == (sample[6] == 1) &&
                  RegionRows.Excluded(groups, start, end) == (sample[6] == 1), "no cell skipped");
        }
        Check(!RegionRows.Excluded(new int[1], -1, 0) &&
              !RegionRows.Excluded(new long[1], 1, int.MaxValue), "invalid offsets");
        if (count != 17288 || rows.ReadLine() is not null)
            throw new InvalidDataException("Unexpected spatial model coverage.");
        Console.WriteLine($"PASS · spatial model · {required.Length} kernel checks · {count} cases");
    }

    private static string SourceDirectory([CallerFilePath] string path = "") => Path.GetDirectoryName(path)!;
}
