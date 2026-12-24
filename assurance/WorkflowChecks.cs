using System.Diagnostics;
using System.Runtime.CompilerServices;
using Studio.Backend;
using Studio.Science;

internal static class WorkflowChecks
{
    internal static async Task RunAsync([CallerFilePath] string source = "")
    {
        string folder = Path.GetDirectoryName(source)!;
        var info = new ProcessStartInfo("lake")
        {
            WorkingDirectory = folder,
            CreateNoWindow = true,
            UseShellExecute = false,
            RedirectStandardError = true,
            RedirectStandardOutput = true,
            ArgumentList = { "env", "lean", "--run", "Workflow.lean" }
        };
        using var child = Process.Start(info) ?? throw new IOException("Could not start the workflow model.");
        var stdout = child.StandardOutput.ReadToEndAsync();
        var stderr = child.StandardError.ReadToEndAsync();
        await child.WaitForExitAsync();
        string log = await stderr;
        string text = await stdout;
        string[] expected =
        [
            "Workflow.gap Workflow.BoundedGap [Workflow.interpolate] #[propext, Classical.choice, Quot.sound]",
            "Workflow.screen Workflow.ScreenBounds [Workflow.bin] #[propext, Quot.sound]",
            "Workflow.rerun Workflow.RetryOnly [Workflow.retry] #[propext, Quot.sound]",
            "Workflow.endpoint Workflow.UsedDay [Workflow.day] #[]",
            "Workflow.support Workflow.Movement [Workflow.includeCell] #[propext, Quot.sound, Classical.choice]",
            "Workflow.recoverable Workflow.Reversible [Workflow.transition, Workflow.run] #[]",
            "Workflow.rejection Workflow.FailClosed [Workflow.transition] #[propext]",
            "Workflow.stable Workflow.NoReturn [Workflow.transition, Workflow.run] #[propext]",
            "Workflow.deferUntilUse Workflow.Deferred [Workflow.publish, Workflow.persisted] #[propext]",
            "Workflow.draftSafety Workflow.DraftSafe [Workflow.publish, Workflow.persisted] #[propext]"
        ];
        if (child.ExitCode != 0 || !expected.SequenceEqual(log.ReplaceLineEndings("\n").TrimEnd().Split('\n')))
            throw new InvalidDataException($"Workflow proof audit failed ({child.ExitCode}) {log} {text[..Math.Min(text.Length, 800)]}");
        using var rows = new StringReader(text);
        int count = 0;
        void Check(char kind, params int[] fields)
        {
            string? wanted = rows.ReadLine();
            string actual = kind + " " + string.Join(' ', fields);
            if (wanted != actual) throw new InvalidDataException($"Workflow row {count + 1} expected {wanted}, got {actual}.");
            count++;
        }
        int[] gaps = [int.MinValue, -1, 0, 1, 2, 30, 31, 365, int.MaxValue];
        foreach (int a in gaps)
            foreach (int b in gaps)
                foreach (int n in gaps) Check('I', a, b, n, TimeBracket.CanInterpolate(a, b, n) ? 1 : 0);
        foreach (int bins in new[] { 1, 2, 3, 17, 128, 512 })
            foreach (int size in new[] { 1, 2, 3, 17, 128, 513, 20000000, int.MaxValue })
                foreach (int x in new[] { 0, size / 2, size - 1 })
                    Check('B', x, bins, size, Studies.BinIndex(x, bins, size));
        foreach (var status in Enum.GetValues<JobStatus>())
            foreach (int lost in new[] { 0, 1 }) Check('R', (int)status, lost, Jobs.CanRetry(status, lost == 1) ? 1 : 0);
        for (int a = 0; a < 2; a++)
            for (int b = 0; b < 2; b++)
                for (int c = 0; c < 2; c++)
                    Check('D', a, b, c, (int)Studies.Role(a == 1, b == 1, c == 1));
        foreach (var f in Enum.GetValues<SupportFilter>())
            foreach (var a in Enum.GetValues<CellSupport>())
                foreach (var b in Enum.GetValues<CellSupport>())
                    Check('S', (int)f, (int)a, (int)b, Studies.ShowChange(f, a, b) ? 1 : 0);

        var starts = new[] { false, true };
        foreach (bool keep in starts)
            for (int a = 0; a < 7; a++)
                for (int b = 0; b < 7; b++)
                    for (int c = 0; c < 7; c++) Trace(keep, [a, b, c]);
        long seed = 240418;
        foreach (bool keep in starts)
            Trace(keep, Enumerable.Range(0, 512).Select(_ => (int)((seed = seed * 48271 % 2147483647) % 7)).ToArray());
        if (count != 4229) throw new InvalidDataException("Incomplete workflow replay.");
        for (int a = 0; a < 6; a++)
            for (int b = 0; b < 6; b++)
                for (int c = 0; c < 6; c++) DraftTrace([a, b, c]);
        for (int i = 0; i < 8; i++)
            DraftTrace(Enumerable.Range(0, 128).Select(_ => (int)((seed = seed * 48271 % 2147483647) % 6)).ToArray());
        if (count != 5901 || rows.ReadLine() != null) throw new InvalidDataException("Incomplete draft replay.");
        Console.WriteLine($"PASS · {expected.Length} workflow checks · {count} comparisons including 4754 workspace transitions");

        void DraftTrace(int[] actions)
        {
            var dir = Directory.CreateTempSubdirectory("SatSonarDraft-");
            Guid id = Guid.NewGuid();
            string root = Path.Combine(dir.FullName, "projects", id.ToString("N"));
            string path = Path.Combine(root, "project.json");
            var store = new Workspace(dir.FullName, draftProjects: true);
            var item = new Dataset(Guid.NewGuid(), DateTimeOffset.UtcNow, new("sample"),
                new(1, 1, 4326, 0, 0, 1, -1), [new(2024, 1, 1)], "los", "toward", "m",
                new(null, null, null, null), [new("sample", 1, "test")]);
            bool clean = false;
            int step = 0;
            try
            {
                foreach (int action in actions)
                {
                    int result = 0;
                    string? before = File.Exists(path) ? File.ReadAllText(path) : null;
                    try
                    {
                        switch (action)
                        {
                            case 0: store.Create(id, "sample"); break;
                            case 1: store.CancelInitialAttachment(new(id, 1, item.Id, item.Input)); break;
                            case 2: store.Register(id, 1, item); break;
                            case 3: store.Dispose(); store = new Workspace(dir.FullName, draftProjects: true); break;
                            case 4: store.Create(id, "sample", preserveEmptyOnCancel: true); break;
                            case 5: store.Register(id, 9, item with { Id = Guid.NewGuid() }); break;
                            default: throw new ArgumentOutOfRangeException();
                        }
                    }
                    catch (IOException error) when (error is DirectoryNotFoundException or FileNotFoundException) { result = 1; }
                    catch (DomainException error) when (error.Code == "revision_conflict") { result = 2; }
                    Project? project = null;
                    try { project = store.Open(id); }
                    catch (IOException error) when (error is DirectoryNotFoundException or FileNotFoundException) { }
                    var list = store.List();
                    var deleted = store.Removed();
                    string? after = File.Exists(path) ? File.ReadAllText(path) : null;
                    int state = project is null ? 0 : after is null ? 1 : project.Datasets.Length == 0 ? 2 : 3;
                    if (list.Unreadable.Length + deleted.Unreadable.Length + deleted.Projects.Length != 0 ||
                        list.Projects.Length != (after is null ? 0 : 1) ||
                        project != null && (project.Id != id || project.Revision != (state == 3 ? 2 : 1) ||
                            project.Datasets.Length != (state == 3 ? 1 : 0)) ||
                        after != null && (after != File.ReadAllText(Path.Combine(root, "project.recovery.json")) ||
                            list.Projects[0].DatasetCount != project!.Datasets.Length) ||
                        Directory.EnumerateDirectories(Path.Combine(dir.FullName, "projects")).Count() != list.Projects.Length)
                        throw new InvalidDataException("The draft disagrees with the project list or files.");
                    Check('P', action, result, state, list.Projects.Length, after == before ? 0 : 1);
                    step++;
                }
                clean = true;
            }
            catch (Exception error)
            {
                throw new InvalidDataException($"{error.Message} draft={string.Join(',', actions.Take(step + 1))}, {dir.FullName}", error);
            }
            finally
            {
                store.Dispose();
                if (clean && dir.Parent?.FullName == Path.TrimEndingDirectorySeparator(Path.GetTempPath()) &&
                    !dir.Attributes.HasFlag(FileAttributes.ReparsePoint)) dir.Delete(recursive: true);
            }
        }

        void Trace(bool keep, int[] actions)
        {
            var dir = Directory.CreateTempSubdirectory("SatSonarTrace-");
            Guid id = Guid.NewGuid();
            string root = Path.Combine(dir.FullName, "projects", id.ToString("N"));
            string path = Path.Combine(root, "project.json");
            string backup = Path.Combine(root, "project.recovery.json");
            var store = new Workspace(dir.FullName);
            int step = 0;
            bool clean = false;
            try
            {
                long revision = store.Create(id, "initial", keep).Revision;
                foreach (int action in actions)
                {
                    int outcome = 0;
                    byte[] original = File.ReadAllBytes(path);
                    try
                    {
                        switch (action)
                        {
                            case 0: store.OpenForUser(id); break;
                            case 1: store.CancelInitialAttachment(new(id, 1, Guid.NewGuid(), new("unused"))); break;
                            case 2: store.Delete(new(id, revision)); break;
                            case 3: store.Restore(new(id, revision)); break;
                            case 4: store.Rename(new(id, revision, "edit")); break;
                            case 5: store.Rename(new(id, revision + 1, "stale")); break;
                            case 6: store.Dispose(); store = new Workspace(dir.FullName); break;
                            default: throw new ArgumentOutOfRangeException();
                        }
                    }
                    catch (DomainException ex)
                    {
                        outcome = ex.Code switch { "project_removed" => 1, "not_removed" => 2, "revision_conflict" => 3, _ => -1 };
                    }
                    var visible = store.List();
                    var removed = store.Removed();
                    if (visible.Unreadable.Length + removed.Unreadable.Length != 0 ||
                        visible.Projects.Length + removed.Projects.Length != 1)
                        throw new InvalidDataException("Projection lost or duplicated the project.");
                    var item = visible.Projects.SingleOrDefault() ?? removed.Projects.Single().Project;
                    revision = item.Revision;
                    int kind = visible.Projects.Length != 0 ? 0 : removed.Projects.Single().CancelledImport ? 1 : 2;
                    byte[] current = File.ReadAllBytes(path);
                    if (!current.SequenceEqual(File.ReadAllBytes(backup)) || item.Id != id || item.DatasetCount != 0 ||
                        Directory.EnumerateFiles(root, "*.partial").Any())
                        throw new InvalidDataException("Workspace or checkpoint changed unexpectedly.");
                    Check('T', action, outcome, kind, checked((int)revision), current.SequenceEqual(original) ? 0 : 1);
                    step++;
                }
                clean = true;
            }
            catch (Exception error)
            {
                throw new InvalidDataException($"{error.Message} keep={keep}, trace={string.Join(',', actions.Take(step + 1))}, {dir.FullName}", error);
            }
            finally
            {
                store.Dispose();
                if (clean && dir.Parent?.FullName == Path.TrimEndingDirectorySeparator(Path.GetTempPath()) &&
                    !dir.Attributes.HasFlag(FileAttributes.ReparsePoint)) dir.Delete(recursive: true);
            }
        }
    }
}
