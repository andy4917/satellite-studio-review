using System.Diagnostics;
using System.Globalization;
using System.Runtime.CompilerServices;
using Studio.Backend;
using Studio.Gis;
using Studio.Raster;
using Studio.Science;

// Optional developer check. Not compiled into the product or needed for local diagnostics.
CultureInfo.CurrentCulture = CultureInfo.InvariantCulture;
try
{
    await Compare();
    await SpatialChecks.RunAsync();
    await AcquisitionCheck.Run();
    int science = await ScienceChecks.RunAsync();
    Console.WriteLine($"PASS · 3 science kernel checks · {science} decisions agreed with the product.");
    await PhysicalChecks.Run();
    await PackageChecks.RunAsync();
    int import = await V11Checks.RunAsync();
    Console.WriteLine($"PASS · 3 V11 kernel checks · {import} decisions agreed with the product.");
    await WorkflowChecks.RunAsync();
    await RegionEvidenceChecks.Run();
    return 0;
}
catch (Exception error)
{
    Console.Error.WriteLine($"FAIL · {(error is OperationCanceledException ? "Lean 시간 초과" : error.Message)}");
    return 1;
}

static async Task Compare()
{
    using var deadline = new CancellationTokenSource(TimeSpan.FromSeconds(60));
    var command = new ProcessStartInfo("lake")
    {
        WorkingDirectory = ModelDirectory(),
        UseShellExecute = false,
        CreateNoWindow = true,
        WindowStyle = ProcessWindowStyle.Hidden,
        RedirectStandardOutput = true,
        RedirectStandardError = true,
        ArgumentList = { "env", "lean", "--run", "Model.lean" }
    };
    using var process = Process.Start(command) ?? throw new IOException("Lean could not start.");
    var stdout = process.StandardOutput.ReadToEndAsync();
    var stderr = process.StandardError.ReadToEndAsync();
    try { await process.WaitForExitAsync(deadline.Token); }
    catch { if (!process.HasExited) process.Kill(true); throw; }
    var audit = await stderr;
    if (process.ExitCode != 0) throw new InvalidDataException(audit + await stdout);
    string[] requirements =
    [
        "Desk.support proves Desk.Domain using [Desk.cell, Desk.read, Desk.adjust, Desk.offset, Desk.Available] with axioms #[propext, Quot.sound]",
        "Desk.subtraction proves Desk.Amount using [Desk.read, Desk.adjust, Desk.offset] with axioms #[propext, Quot.sound]",
        "Desk.admission proves Desk.Approval using [Desk.review, Desk.accepts] with axioms #[]",
        "Desk.release proves Desk.Publication using [Desk.finish, Desk.publishes] with axioms #[]",
        "Desk.reasons proves Desk.Attribution using [Desk.explain] with axioms #[]",
        "Desk.bounds proves Desk.Containment using [Desk.within] with axioms #[propext, Classical.choice, Quot.sound]",
        "Desk.extendRow proves Desk.RowExtension using [Desk.adjacent, Desk.within] with axioms #[Quot.sound, propext, Classical.choice]",
        "Desk.excluded proves Desk.NoFit using [Desk.skipFit, Desk.cell, Desk.read, Desk.adjust, Desk.offset] with axioms #[propext, Quot.sound]",
        "Desk.reuse proves Desk.BudgetSafety using [Desk.covers] with axioms #[propext, Quot.sound]",
        "Desk.advance proves Desk.Progress using [Desk.extent] with axioms #[Classical.choice, propext, Quot.sound]",
        "Desk.sameVersion proves Desk.VersionConsistency using [Desk.versionMatches] with axioms #[]",
        "Desk.capacity proves Desk.OutputBudget using [Desk.withinLimit] with axioms #[propext]"
    ];
    var checks = audit.ReplaceLineEndings("\n").TrimEnd().Split('\n');
    if (!checks.SequenceEqual(requirements, StringComparer.Ordinal))
        throw new InvalidDataException($"Kernel review did not match the required declarations. {audit}");

    using var model = new StringReader(await stdout);
    int seen = 0;
    void Match(params object[] fields)
    {
        var actual = string.Join('\t', fields.Select(f => f is bool flag ? (flag ? "1" : "0") : f.ToString()));
        var specification = model.ReadLine();
        if (actual != specification) throw new InvalidDataException($"Mismatch at {seen + 1}\n{actual}\n{specification}");
        seen++;
    }

    DateOnly[] dates = [new(2024, 1, 1), new(2024, 2, 1)];
    RasterSeries Sample(NetworkStatus link, double first, double last) =>
        new(new(1, 1, 32652, 0, 0, 20, -20), dates, [first, last], "los", "m", [link], [], new(0, 0, 1, 1));
    static string Value(double value) => double.IsNaN(value) ? "NA" : value.ToString(CultureInfo.InvariantCulture);
    bool[] flags = [false, true];
    double[] values = [double.NaN, -1, 0, 2];
    var pairs = (from a in values from b in values select (a, b)).ToArray();
    var networks = Enum.GetValues<NetworkStatus>();
    var cells = from source in networks
                from anchor in networks
                from point in flags
                from date in flags
                from left in pairs
                from right in pairs
                select (source, anchor, point, date, left, right);
    foreach (var (source, anchor, point, date, (x, p), (y, r)) in cells)
    {
        var reference = new RelativeSeries(dates, "los", point ? Sample(anchor, r, p) : null, date ? dates[0] : null);
        var original = Sample(source, y, x);
        var adjusted = reference.Apply(original);
        var scan = reference.ApplyToScanBlock(Sample(source, y, x), CancellationToken.None);
        if (!scan.ValuesMeters.SequenceEqual(adjusted.ValuesMeters) ||
            !original.ValuesMeters.SequenceEqual(new[] { y, x }))
            throw new InvalidDataException("Scan and non-mutating reference adjustments differ.");
        var actual = Displacement.Sample(adjusted, 0, 0).Millimetres[1];
        Match("cell", source, anchor, point, date, Value(x), Value(p), Value(y), Value(r), actual is double mm ? Value(mm / 1000) : "NA");
    }
    foreach (var observed in flags)
        foreach (var caution in flags)
            foreach (var source in Enum.GetValues<SourceState>())
                foreach (var same in flags)
                {
                    var state = StudyPolicy.Decide(observed, caution, source, same);
                    Match("study", observed, caution, source, same, state, StudyPolicy.Usable(state));
                }
    foreach (var stop in flags)
        foreach (var fault in new[] { "none", "cancelled", "error" })
            foreach (var outputs in flags)
            {
                var state = Completion.Decide(stop, fault == "none" ? null : new Failure(fault, "", false), outputs);
                Match("finish", stop, fault, outputs, state, state == JobStatus.Successful);
            }
    var reasons = from visible in flags
                  from gate in Enum.GetValues<QualityExclusion>()
                  from link in networks
                  from raw in flags
                  from samples in flags
                  select (visible, gate, link, raw, samples);
    foreach (var (visible, gate, link, raw, samples) in reasons)
        Match("reason", visible, gate, link, raw, samples, Studies.DescribeCell(visible, gate, link, raw, samples));

    int[] positions = [int.MinValue, -1, 0, 1, 2, 3, 4, 5, int.MaxValue - 1, int.MaxValue];
    foreach (var start in positions)
        foreach (var length in positions)
            foreach (var limit in positions)
                Match("axis", start, length, limit, RasterWindow.FitsAxis(start, length, limit));

    foreach (int column in positions)
        foreach (int width in new[] { 1, 2, 4096 })
            foreach (int x in positions)
                foreach (int row in new[] { 0, 1 })
                    foreach (int height in new[] { 1, 2 })
                        Match("row", row, column, height, width, x,
                            new RasterWindow(row, column, height, width).CanAppendCell(0, x));
    foreach (var gate in Enum.GetValues<QualityExclusion>())
        foreach (var link in networks)
        {
            double x = gate == QualityExclusion.None ? 0 : double.NaN;
            var series = Sample(link, x, x) with { Exclusions = [gate] };
            var map = Displacement.Observe(series, new(Measure.Velocity, MinimumSamples: 2));
            bool skipped = map.Summary is null;
            if (map.Samples[0] != (skipped ? 0 : 2) || !map.Values[0].Equals(skipped ? double.NaN : 0) ||
                !map.FitRmseMm![0].Equals(skipped ? double.NaN : 0))
                throw new InvalidDataException("Unexpected support, rate or residual.");
            Match("skip", gate, link, skipped);
        }

    void Budgets(IEnumerable<long> limits)
    {
        ReadBudget? previous = null;
        foreach (long room in limits)
        {
            var current = new ReadBudget(room);
            bool hit = current.Covers(previous);
            if (!hit) previous = current;
            Match("budget", room, hit, previous!.Value.Bytes);
        }
    }
    long[] limits = [0, 1, RasterLimits.DefaultBytes, long.MaxValue];
    foreach (long a in limits)
        foreach (long b in limits)
            foreach (long c in limits)
                Budgets([a, b, c]);
    long budgetSeed = 102721;
    for (int i = 0; i < 32; i++)
    {
        var trace = new long[128];
        for (int j = 0; j < trace.Length; j++)
        {
            budgetSeed = budgetSeed * 48271 % int.MaxValue;
            trace[j] = budgetSeed % (RasterLimits.DefaultBytes + 1);
        }
        Budgets(trace);
    }

    void Walk(int start, int size, int limit, int edge)
    {
        long seed = 1219827;
        int end = checked(start + size);
        for (int pos = start; pos < end;)
        {
            seed = seed * 48271 % int.MaxValue;
            int cap = limit == 0 ? (int)(seed % 31) + 1 : limit;
            int align = edge == 0 ? (int)(seed / 31 % 37) + 1 : edge;
            int n = ReadBudget.Extent(pos, end - pos, cap, align);
            int next = checked(pos + n);
            Match("tile", pos, end - pos, cap, align, n, next, end - next);
            pos = next;
        }
    }
    for (int size = 1; size <= 6; size++)
        foreach (int start in new[] { 0, 3, int.MaxValue - size })
            for (int cap = 1; cap <= 4; cap++)
                for (int align = 1; align <= 4; align++)
                    Walk(start, size, cap, align);
    Walk(int.MaxValue - 65536, 65536, 0, 0);

    string[] versions = ["a", "A", "aa"];
    void Version(int wanted, int actual)
    {
        var expected = wanted == 0 ? null : versions[wanted - 1];
        Match("version", wanted == 0 ? "NA" : (wanted - 1).ToString(), actual,
            TiffVersion.Matches(expected, versions[actual]));
    }
    for (int wanted = 0; wanted <= versions.Length; wanted++)
        for (int actual = 0; actual < versions.Length; actual++)
            Version(wanted, actual);
    long versionSeed = 1207009;
    for (int i = 0; i < 4096; i++)
    {
        versionSeed = versionSeed * 48271 % int.MaxValue;
        Version((int)versionSeed % 4, (int)versionSeed / 4 % 3);
    }

    foreach (bool velocity in flags)
        foreach (int n in new[] { 1, 18512789, 18512790, 18512791, 20000000, 25565280, 25565281, 25565282, int.MaxValue })
        {
            var grid = new RasterGrid(1, n, 32652, 400000, 4100000, 0.01, -0.01);
            bool fits = true;
            try { MapBuilder.CheckCapacity(grid, velocity ? Measure.Velocity : Measure.Change); }
            catch (MapCapacityException) { fits = false; }
            Match("capacity", velocity, n, fits);
        }
    if (model.ReadLine() != null) throw new InvalidDataException("Unexpected model output.");
    Console.WriteLine($"PASS · {requirements.Length} kernel checks · {seen} decisions agreed with the product.");
}

static string ModelDirectory([CallerFilePath] string path = "") => Path.GetDirectoryName(path)!;
