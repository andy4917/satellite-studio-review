using System.Diagnostics;
using System.Globalization;
using System.Runtime.CompilerServices;
using Studio.Raster;
using Studio.Science;

internal static class PhysicalChecks
{
    public static async Task Run([CallerFilePath] string source = "")
    {
        using var process = Process.Start(new ProcessStartInfo("lake")
        {
            ArgumentList = { "env", "lean", "--run", "Physical.lean" },
            WorkingDirectory = Path.GetDirectoryName(source)!,
            CreateNoWindow = true,
            UseShellExecute = false,
            RedirectStandardOutput = true,
            RedirectStandardError = true
        }) ?? throw new IOException("Lean could not start.");
        var output = process.StandardOutput.ReadToEndAsync();
        var audit = process.StandardError.ReadToEndAsync();
        using var deadline = new CancellationTokenSource(TimeSpan.FromSeconds(60));
        try { await process.WaitForExitAsync(deadline.Token); }
        catch { if (!process.HasExited) process.Kill(true); throw; }
        if (process.ExitCode != 0) throw new InvalidDataException(await audit + await output);

        string[] required =
        [
            "Physical.unpack proves Physical.RawDomain using [Physical.decode] with axioms #[propext, Quot.sound]",
            "Physical.capacity proves Physical.Allocation using [Physical.limit] with axioms #[propext, Quot.sound, Classical.choice]",
            "Physical.order proves Physical.ReferenceLast using [Physical.epoch] with axioms #[Classical.choice, propext, Quot.sound]"
        ];
        if (!(await audit).ReplaceLineEndings("\n").TrimEnd().Split('\n').SequenceEqual(required))
            throw new InvalidDataException("Physical kernel review failed: " + await audit);

        using var rows = new StringReader(await output);
        int count = 0;
        void Match(FormattableString value)
        {
            var actual = FormattableString.Invariant(value);
            var expected = rows.ReadLine();
            if (expected != actual) throw new InvalidDataException($"Physical comparison {count}: {expected} != {actual}");
            count++;
        }
        int[] values = [short.MinValue, -3, -1, 0, 1, 2, short.MaxValue];
        foreach (int raw in values)
            foreach (int marker in values)
                foreach (int factor in new[] { -5, -1, 1, 2, 1000 })
                    foreach (int offset in values)
                    {
                        double decoded = new PhysicalSamples([marker], factor, offset).Decode(raw);
                        string result = double.IsNaN(decoded) ? "NA" : decoded.ToString("R", CultureInfo.InvariantCulture);
                        Match($"D {raw} {marker} {factor} {offset} {result}");
                    }
        foreach (int days in new[] { 0, 1, 2, 3, 40, 3652059, 41943040, int.MaxValue })
            Match($"B {days} {Decomposition.MaximumCells(days)}");

        void CheckDates(int n, int reference)
        {
            var dates = Enumerable.Range(0, n).Select(DateOnly.FromDayNumber).ToArray();
            var grid = new RasterGrid(1, 3, 32652, 500000, 4000000, 20, -20);
            RasterSeries Track(double[] samples) => new(grid, dates, samples, "los", "m",
                [NetworkStatus.Connected, NetworkStatus.Connected, NetworkStatus.Missing], [], new(0, 0, 1, 3));
            var raw = dates.SelectMany(d => new double[] { 3 * d.DayNumber + 19, 2 * d.DayNumber + 11, 5 }).ToArray();
            var descending = Track([.. raw]);
            var ascending = Track(new double[raw.Length]);
            var basis = new RelativeSeries(dates, "los", null, dates[reference]);
            var adjusted = basis.ApplyToScanBlock(Track([.. raw]), default);
            if (!adjusted.ValuesMeters.SequenceEqual(basis.Apply(descending).ValuesMeters))
                throw new InvalidDataException("In-place adjustment changed the reference plane too early.");
            var solution = Decomposition.Solve(ascending, descending,
                new(new(0, 0), new(90, 90), 0, 1, dates[reference], true, Margin: 0));
            if (!descending.ValuesMeters.SequenceEqual(raw) || solution.ValidObservations != 2 * n ||
                !solution.East.Dates.SequenceEqual(dates))
                throw new InvalidDataException("The solve changed its source or lost a common observation.");
            int step = 0;
            foreach (int t in Enumerable.Range(0, n).Where(i => i != reference).Append(reference))
            {
                if (RelativeSeries.Epoch(step, n - 1, reference) != t || RelativeSeries.Epoch(step, n - 1, null) != step)
                    throw new InvalidDataException("Wrong reference plane order.");
                int j = 3 * t;
                var east = solution.East.ValuesMeters;
                var up = solution.Up.ValuesMeters;
                if (east[j + 1] != 0 || up[j] != 0 || up[j + 1] != 0 ||
                    !double.IsNaN(east[j + 2]) || !double.IsNaN(up[j + 2]))
                    throw new InvalidDataException("Incorrect reference or missing value in a derived plane.");
                Match($"E {n} {reference} {step++} {t} {(east[j] == 0 ? 0 : east[j])}");
            }
        }
        for (int n = 2; n <= 12; n++)
            for (int r = 0; r < n; r++)
                CheckDates(n, r);
        long seed = 429810;
        int Next() => (int)(seed = seed * 48271 % 2147483647);
        for (int sample = 0; sample < 32; sample++)
        {
            int n = 256 + Next() % 257;
            CheckDates(n, Next() % n);
        }
        if (count != 14402 || rows.ReadLine() is not null) throw new InvalidDataException("Incomplete physical model trace.");
        Console.WriteLine($"PASS · {required.Length} physical model checks · {count} comparisons");
    }
}
