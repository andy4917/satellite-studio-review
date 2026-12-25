using System.Text.Json;
using Microsoft.Data.Sqlite;
using Studio.Backend;

internal static class CatalogChecks
{
    private static void CheckHistory(StringReader transcript)
    {
        int tested = 0;
        void Check(params int[] sizes)
        {
            int visited = 0;
            static (Guid, string) Entry(int i, int j) =>
                (new Guid(i + 1, (short)j, 0, 0, 0, 0, 0, 0, 0, 0, 0), $"{i}/{j}");
            IEnumerable<(Guid, string)> Read(int i)
            {
                for (int j = 0; j < sizes[i]; j++)
                {
                    visited++;
                    yield return Entry(i, j);
                }
            }
            var result = Jobs.SmallHistory(sizes.Length, Read);
            var actual = $"H {sizes.Length} {sizes.Sum()} {(result is null ? 0 : 1)} {visited}";
            if (transcript.ReadLine() != actual) throw new InvalidDataException($"catalog_history_bounds {tested}: {actual}");
            if (result is not null)
            {
                if (result.Length != sizes.Length) throw new InvalidDataException("catalog_project_count");
                for (int i = 0; i < sizes.Length; i++)
                    if (!result[i].SequenceEqual(Enumerable.Range(0, sizes[i]).Select(j => Entry(i, j))))
                        throw new InvalidDataException("catalog_folder_order");
            }
            tested++;
        }

        int[] sizes = [0, 1, 127, 128, 255, 256, 257];
        Check();
        foreach (int a in sizes)
        {
            Check(a);
            foreach (int b in sizes)
            {
                Check(a, b);
                foreach (int c in sizes) Check(a, b, c);
            }
        }
        foreach (int n in new[] { 63, 64, 65 })
        {
            Check(new int[n]);
            Check(Enumerable.Repeat(1, n).ToArray());
        }
        long seed = 4917;
        int Next() => (int)(seed = seed * 48271 % 2147483647);
        for (int run = 0; run < 512; run++)
        {
            int[] counts = new int[Next() % 70];
            for (int i = 0; i < counts.Length; i++)
            {
                int data = Next();
                counts[i] = data % 41 == 0 ? 257 : data % 9;
            }
            Check(counts);
        }
        if (tested != 918) throw new InvalidDataException("catalog_history_length");
    }

    private static void CheckWaiting(Workspace workspace)
    {
        using var stop = CancellationTokenSource.CreateLinkedTokenSource(LeanRunner.Cancellation);
        Task? waiting = null;
        try
        {
            workspace.Indexed(IndexScope.All, true, LeanRunner.Cancellation, held =>
            {
                if (held is null) throw new InvalidOperationException("catalog_not_acquired");
                waiting = Task.Run(() =>
                {
                    try
                    {
                        stop.CancelAfter(50);
                        workspace.Indexed(IndexScope.Projects, true, stop.Token, _ => true);
                        throw new InvalidOperationException("catalog_wait_ignored");
                    }
                    catch (OperationCanceledException e) when (e.CancellationToken == stop.Token) { }
                });
                if (!waiting.Wait(TimeSpan.FromSeconds(10))) throw new TimeoutException("catalog_wait_stalled");
                return true;
            });
        }
        finally { waiting?.GetAwaiter().GetResult(); }
        LeanRunner.Cancellation.ThrowIfCancellationRequested();
    }

    internal static async Task Run()
    {
        var (text, audit) = await LeanRunner.Run("Catalog.lean");
        string[] required =
        [
            "WorkspaceIndex.bounded WorkspaceIndex.BoundedHistory WorkspaceIndex.history WorkspaceIndex.remaining Classical.choice Quot.sound propext",
            "WorkspaceIndex.noInversion WorkspaceIndex.Ordered WorkspaceIndex.useIndex",
            "WorkspaceIndex.rollback WorkspaceIndex.NoCommit WorkspaceIndex.publish",
            "WorkspaceIndex.projectOnly WorkspaceIndex.KeepJobs WorkspaceIndex.publish WorkspaceIndex.refresh",
            "WorkspaceIndex.jobOnly WorkspaceIndex.KeepProjects WorkspaceIndex.publish WorkspaceIndex.refresh",
            "WorkspaceIndex.exact WorkspaceIndex.FullScan WorkspaceIndex.publish WorkspaceIndex.refresh",
            "WorkspaceIndex.reuse WorkspaceIndex.Current WorkspaceIndex.hit Classical.choice Quot.sound propext",
            "WorkspaceIndex.repeatScan WorkspaceIndex.Idempotent WorkspaceIndex.refresh"
        ];
        var proofs = audit.ReplaceLineEndings("\n").TrimEnd().Split('\n');
        if (proofs.Length != required.Length) throw new InvalidDataException("catalog_proof_count");
        for (var i = 0; i < proofs.Length; i++)
        {
            var found = proofs[i].Split(' ');
            var expected = required[i].Split(' ');
            var names = expected.TakeWhile(s => s.StartsWith("WorkspaceIndex.", StringComparison.Ordinal)).Count();
            if (!found.Take(names).SequenceEqual(expected.Take(names)) ||
                !found.Skip(names).Order().SequenceEqual(expected.Skip(names).Order()))
                throw new InvalidDataException($"catalog_proof_audit {proofs[i]}");
        }

        using var transcript = LeanRunner.Replay(text);
        CheckHistory(transcript);
        foreach (var large in new[] { false, true })
            foreach (var writing in new[] { false, true })
            {
                var use = Workspace.UseIndex(large, writing);
                if (transcript.ReadLine() != $"{(large ? 1 : 0)} {(writing ? 1 : 0)} {(use ? 1 : 0)}")
                    throw new InvalidDataException("catalog_lock_order");
            }

        string root = Directory.CreateTempSubdirectory("satsonar-catalog-").FullName;
        string db = Path.Combine(root, WorkspaceCatalog.FileName);
        string[] files = ["", Path.Combine(root, "one.json"), Path.Combine(root, "two.json")];
        Guid project = Guid.NewGuid(), job = Guid.NewGuid();
        int count = 0;
        try
        {
            File.WriteAllText(files[1], "1");
            File.WriteAllText(files[2], "2");
            using (var workspace = new Workspace(root)) CheckWaiting(workspace);
            using (var initial = WorkspaceCatalog.Open(root)) initial.Finish(IndexScope.All);
            using var reader = new SqliteConnection(new SqliteConnectionStringBuilder
            {
                DataSource = db,
                Mode = SqliteOpenMode.ReadOnly,
                Pooling = false
            }.ToString());
            reader.Open();
            using var rows = reader.CreateCommand();
            rows.CommandText = "SELECT item,payload FROM records";

            void Check(params int[] trace)
            {
                using (var reset = WorkspaceCatalog.Open(root)) reset.Finish(IndexScope.All);
                foreach (int action in trace)
                {
                    var scope = action < 3 ? IndexScope.Projects : action < 6 ? IndexScope.Jobs : IndexScope.All;
                    int decoded = 0;
                    CatalogReport result;
                    using (var catalog = WorkspaceCatalog.Open(root))
                    {
                        void Visit(Guid id, int source)
                        {
                            var value = catalog.Read(project, id, files[source], file =>
                            {
                                decoded++;
                                return StudioJson.Read<int>(file);
                            });
                            if (value != source) throw new InvalidDataException("catalog_stale_payload");
                        }

                        if (action is 1 or 2 or 6 or 8) Visit(Guid.Empty, action is 1 or 6 ? 1 : 2);
                        if (action is 4 or 5 or 6 or 8) Visit(job, action is 4 or 8 ? 1 : 2);
                        result = catalog.Report();
                        if (action != 8) catalog.Finish(scope);
                    }

                    var values = new Dictionary<Guid, int>();
                    using (var data = rows.ExecuteReader())
                    {
                        while (data.Read())
                        {
                            var key = new Guid((byte[])data[0]);
                            if (key != Guid.Empty && key != job) throw new InvalidDataException("catalog_unexpected_key");
                            values.Add(key, JsonSerializer.Deserialize<int>((byte[])data[1]));
                        }
                    }
                    var actual = $"{action} {values.GetValueOrDefault(Guid.Empty)} {values.GetValueOrDefault(job)} {result.Reused} {decoded}";
                    if (result.Refreshed != decoded || transcript.ReadLine() != actual)
                        throw new InvalidDataException($"catalog_trace_mismatch {count + 1}: {actual}");
                    count++;
                }
            }

            for (int a = 0; a < 9; a++)
            {
                Check(a);
                for (int b = 0; b < 9; b++)
                {
                    Check(a, b);
                    for (int c = 0; c < 9; c++) Check(a, b, c);
                }
            }
            long seed = 4917;
            for (int i = 0; i < 2; i++)
            {
                var actions = new int[512];
                for (int j = 0; j < actions.Length; j++)
                {
                    seed = seed * 48271 % 2147483647;
                    actions[j] = (int)(seed % 9);
                }
                Check(actions);
            }
            if (count != 3382 || transcript.ReadLine() is not null) throw new InvalidDataException("catalog_trace_length");
        }
        finally
        {
            File.Delete(files[1]);
            File.Delete(files[2]);
            File.Delete(db);
            File.Delete(Path.Combine(root, ".studio.lock"));
            string projects = Path.Combine(root, "projects");
            if (Directory.Exists(projects)) Directory.Delete(projects);
            Directory.Delete(root);
        }
        Console.WriteLine($"PASS · {required.Length} catalog checks · {count} SQLite transitions, 918 history scans, 4 lock decisions and wait cancellation.");
    }
}
