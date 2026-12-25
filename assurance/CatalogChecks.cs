using System.Text.Json;
using Microsoft.Data.Sqlite;
using Studio.Backend;

internal static class CatalogChecks
{
    internal static async Task Run()
    {
        var (text, audit) = await LeanRunner.Run("Catalog.lean");
        string[] required =
        [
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

        string root = Directory.CreateTempSubdirectory("satsonar-catalog-").FullName;
        string db = Path.Combine(root, WorkspaceCatalog.FileName);
        string[] files = ["", Path.Combine(root, "one.json"), Path.Combine(root, "two.json")];
        Guid project = Guid.NewGuid(), job = Guid.NewGuid();
        using var transcript = LeanRunner.Replay(text);
        int count = 0;
        try
        {
            File.WriteAllText(files[1], "1");
            File.WriteAllText(files[2], "2");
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
            Directory.Delete(root);
        }
        Console.WriteLine($"PASS · {required.Length} catalog checks · {count} SQLite transitions and read effects.");
    }
}
