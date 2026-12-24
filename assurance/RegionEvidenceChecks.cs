using System.Diagnostics;
using System.Runtime.CompilerServices;
using Studio.Backend;
using Studio.Raster;
using Studio.Regions;

internal static class RegionEvidenceChecks
{
    public static async Task Run()
    {
        await CompareModel();
        var scratch = Directory.CreateTempSubdirectory("SatSonar-region-");
        try
        {
            await CheckExample(scratch.FullName);
        }
        finally
        {
            scratch.Delete(recursive: true);
        }
        Console.WriteLine("PASS · 3 region evidence proofs · 6880 decisions · 8 example cells with four- and eight-way neighbours");
    }

    private static async Task CheckExample(string root)
    {
        string Source(string name) => Path.Combine(root, name);
        Directory.CreateDirectory(Source("inputs"));
        foreach (var name in new[] { "timeseries.h5", "numInvIfgram.h5", "inputs/ifgramStack.h5" })
        {
            using var embedded = ExampleData.Open(name);
            using var file = File.Create(Source(name));
            embedded.CopyTo(file);
        }

        using var workspace = new Workspace(Source("results"));
        await using var jobs = new Jobs(workspace);
        var studies = new Studies(workspace, jobs);
        Guid project = Guid.NewGuid(), dataset = Guid.NewGuid();
        string series = Source("timeseries.h5");
        new Datasets(workspace).Import(new(project, "Fixture", dataset, new(series)), default);
        async Task<RegionEvidenceQuery> Partition(Adjacency adjacency, int k)
        {
            var options = new SkaterOptions(new(2024, 1, 1), new(2024, 2, 6), Period: RegionPeriod.Total,
                Network: RegionQuantity.Change, Cut: RegionQuantity.Change, Adjacency: adjacency);
            var job = await studies.StartAsync(new RegionRequest(project, Guid.NewGuid(), dataset, options, K: k));
            var completed = await jobs.WaitAsync(project, job.Id);
            if (completed.Status != JobStatus.Successful) throw new InvalidDataException(completed.Error?.Code);
            return new(project, job.Id, new(0, 0, 2, 4));
        }

        var query = await Partition(Adjacency.Rook, 3);
        var full = await studies.RegionEvidenceAsync(query, default);
        if (full.Source != SourceState.Current || full.Total is not
            {
                Included: 5, Excluded: 3, Groups: 3,
                InitialComponents: 2, Singletons: 2, MinimumGroupCells: 1
            } ||
            full.Total.Blocks is not [{ KMin: 2, KMax: 5, K: 3 }] || full.WindowIsolated != 1 ||
            !full.Cells.Select(c => c.Label).SequenceEqual([1001L, 0, 0, 1002, 0, 1003, 1002, 1002]) ||
            full.Cells[0] is not { Singleton: true, Isolated: true } ||
            full.Cells[5] is not { Singleton: true, Isolated: false, Neighbours: 1, GroupNeighbours: 0 } ||
            full.Cells[1].Support != RegionSupport.NetworkDisconnected ||
            full.Cells[2].Support != RegionSupport.NetworkMissing ||
            full.Cells[4].Support != RegionSupport.NetworkDisconnected ||
            full.Cells[6].Network != NetworkStatus.Unknown ||
            !full.Groups[1].Members.SequenceEqual([3, 6, 7]))
            throw new InvalidDataException("Unexpected support or membership in the two-row example.");

        double?[] millimetres = [0, null, null, -30, null, -100, -50, -30];
        double sse = 0;
        foreach (var group in full.Groups)
        {
            var samples = group.Members.Select(i => millimetres[i]!.Value).ToArray();
            var mean = samples.Average();
            sse += samples.Sum(v => (v - mean) * (v - mean));
            if (Math.Abs(mean - group.NetworkMean * 1000) > 1e-10) throw new InvalidDataException("Unexpected group mean.");
        }
        if (Math.Abs(sse - full.Total.Sse * 1_000_000) > 1e-9) throw new InvalidDataException("Unexpected partition SSE.");
        var queen = await Partition(Adjacency.Queen, 1);
        var diagonal = await studies.RegionEvidenceAsync(queen, default);
        if (diagonal.Total.InitialComponents != 1 || diagonal.Cells[0].Neighbours != 1 || diagonal.WindowIsolated != 0)
            throw new InvalidDataException("The diagonal link was not preserved.");
        foreach (var (request, expected) in new[] { (query, full), (queen, diagonal) })
            for (int i = 0; i < expected.Cells.Length; i++)
            {
                var tile = await studies.RegionEvidenceAsync(request with { Window = new(i / 4, i % 4, 1, 1) }, default);
                if (tile.Cells.Single() != expected.Cells[i] || tile.Cells[0].NetworkValue != millimetres[i] * .001)
                    throw new InvalidDataException($"Single cell {i} differs from the original grid.");
            }

        foreach (var state in new[] { SourceState.Changed, SourceState.Unavailable })
        {
            if (state == SourceState.Changed) File.AppendAllText(series, "changed");
            else File.Move(series, Source("unavailable.h5"));
            var saved = await studies.RegionEvidenceAsync(query, default);
            if (saved.Source != state || !saved.Cells.Select(c => c.Label).SequenceEqual(full.Cells.Select(c => c.Label)) ||
                saved.Cells.Any(c => c.NetworkValue.HasValue || c.CutValue.HasValue || c.Network.HasValue))
                throw new InvalidDataException("Unverified live data appeared in a saved partition.");
        }
        File.AppendAllText(jobs.OutputPath(jobs.Get(project, query.JobId), "regions.tif"), "changed");
        try { await studies.RegionEvidenceAsync(query, default); }
        catch (DomainException e) when (e.Code == "output_changed") { return; }
        throw new InvalidDataException("The damaged label grid was accepted.");
    }

    private static async Task CompareModel([CallerFilePath] string file = "")
    {
        using var process = Process.Start(new ProcessStartInfo("lake")
        {
            ArgumentList = { "env", "lean", "--run", "RegionEvidence.lean" },
            WorkingDirectory = Path.GetDirectoryName(file)!,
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
        string[] targets =
        [
            "RegionEvidenceModel.neighbourhood proves RegionEvidenceModel.Geometry using [RegionEvidenceModel.adjacent] with axioms #[propext, Classical.choice, Quot.sound]",
            "RegionEvidenceModel.symmetry proves RegionEvidenceModel.Symmetric using [RegionEvidenceModel.adjacent] with axioms #[propext, Classical.choice, Quot.sound]",
            "RegionEvidenceModel.support proves RegionEvidenceModel.Eligibility using [RegionEvidenceModel.reason] with axioms #[propext, Quot.sound]"
        ];
        if (!(await audit).ReplaceLineEndings("\n").TrimEnd().Split('\n').SequenceEqual(targets))
            throw new InvalidDataException("Region kernel review failed: " + await audit);

        using var rows = new StringReader(await output);
        int seen = 0;
        void Match(FormattableString expected)
        {
            string value = FormattableString.Invariant(expected);
            if (rows.ReadLine() != value) throw new InvalidDataException($"Region decision {seen + 1} differs from {value}.");
            seen++;
        }
        static string Bool(bool value) => value ? "true" : "false";
        void Neighbours(bool q, int dy, int dx, int a, int b) =>
            Match($"N {Bool(q)} {dy} {dx} {a} {b} {Bool(Studies.RegionNeighbour(q, dy, dx, a, b))}");
        int[] limits = [int.MinValue, -2, -1, 0, 1, 2, int.MaxValue];
        bool[] flags = [false, true];
        foreach (bool q in flags)
            foreach (int dy in limits)
                foreach (int dx in limits)
                    foreach (int own in limits)
                        foreach (int other in limits)
                            Neighbours(q, dy, dx, own, other);
        foreach (var n in Enum.GetValues<NetworkStatus>())
            foreach (var e in Enum.GetValues<QualityExclusion>())
                foreach (bool gap in flags)
                {
                    string value = Studies.RegionAvailability(n, e, gap) switch
                    {
                        RegionSupport.Included => "included",
                        RegionSupport.MaskExcluded => "mask",
                        RegionSupport.CoherenceExcluded => "coherence",
                        RegionSupport.NetworkMissing => "missing",
                        RegionSupport.NetworkDisconnected => "disconnected",
                        RegionSupport.MissingFeature => "incomplete",
                        _ => throw new InvalidDataException("Unsupported availability result.")
                    };
                    Match($"S {(int)n} {(int)e} {Bool(gap)} {value}");
                }
        long seed = 4917;
        int Next() => (int)(seed = seed * 48271 % 2147483647);
        for (int i = 0; i < 2048; i++)
        {
            int block = Next(), v = Next();
            Neighbours((v & 1) != 0, v % 7 - 3, v % 5 - 2, block, (v & 32) != 0 ? block : v);
        }
        if (seen != 6880 || rows.ReadLine() != null) throw new InvalidDataException("Incomplete neighbourhood trace.");
    }
}
