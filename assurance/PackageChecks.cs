using System.Diagnostics;
using System.Globalization;
using System.Runtime.CompilerServices;
using Studio.Backend;

internal static class PackageChecks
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
            ArgumentList = { "env", "lean", "--run", "Package.lean" }
        };
        using var child = Process.Start(command) ?? throw new IOException("Could not start the project transfer model.");
        var stdout = child.StandardOutput.ReadToEndAsync(token);
        var stderr = child.StandardError.ReadToEndAsync(token);
        try { await child.WaitForExitAsync(token); }
        catch { if (!child.HasExited) child.Kill(true); throw; }
        string text = await stdout;
        string audit = await stderr;
        if (child.ExitCode != 0) throw new InvalidDataException(audit + text);
        string[] required =
        [
            "ProjectPackage.selected ProjectPackage.Selection [ProjectPackage.classify] #[propext]",
            "ProjectPackage.conserved ProjectPackage.ByteBudget [ProjectPackage.remaining] #[propext, Classical.choice, Quot.sound]",
            "ProjectPackage.atomic ProjectPackage.Commit [ProjectPackage.publish] #[propext]",
            "ProjectPackage.rejected ProjectPackage.Reject [ProjectPackage.publish] #[propext]",
            "ProjectPackage.noOverwrite ProjectPackage.Preserve [ProjectPackage.replay, ProjectPackage.publish] #[]",
            "ProjectPackage.canRetry ProjectPackage.Retry [ProjectPackage.replay, ProjectPackage.publish] #[]"
        ];
        if (!audit.Replace("\r", "").TrimEnd().Split('\n').SequenceEqual(required))
            throw new InvalidDataException("Unexpected project transfer proof audit. " + audit);
        using var rows = new StringReader(text);
        int count = 0;
        void Check(params long[] actual)
        {
            token.ThrowIfCancellationRequested();
            count++;
            string line = rows.ReadLine() ?? throw new InvalidDataException($"Missing package case {count}.");
            var expected = line.Split(' ').Select(s => long.Parse(s, CultureInfo.InvariantCulture));
            if (!expected.SequenceEqual(actual))
                throw new InvalidDataException($"Package case {count} expected {line}, observed {string.Join(' ', actual)}.");
        }
        foreach (var status in Enum.GetValues<JobStatus>())
            foreach (var download in new[] { false, true })
                foreach (var include in new[] { false, true }) Check((int)Workspace.SelectJob(status, download, include));
        long[] budgets = [-1, 0, 1, 5, 131072, int.MaxValue, 1L << 32, long.MaxValue];
        int[] sizes = [int.MinValue, -1, 0, 1, 3, 5, 131071, 131072, 131073, int.MaxValue];
        foreach (long n in budgets)
            foreach (int r in sizes) Check(n, r, ProjectPackageArchive.Remaining(n, r) ?? -1);

        string root = Path.GetFullPath(Path.Combine(SourceDirectory(), "..", "artifacts", $"package-{Guid.NewGuid():N}"));
        Directory.CreateDirectory(root);
        string staged = Path.Combine(root, "stage"), target = Path.Combine(root, "target");
        try
        {
            foreach (bool directory in new[] { false, true })
                for (int previous = 0; previous < 3; previous++)
                    for (int a = 0; a < 4; a++)
                        for (int b = 0; b < 4; b++)
                            for (int c = 0; c < 4; c++) Trace(directory, previous, [a, b, c]);
            long seed = 73433;
            for (int i = 0; i < 8; i++)
            {
                var actions = new int[128];
                for (int j = 0; j < actions.Length; j++)
                {
                    seed = seed * 48271 % 2147483647;
                    actions[j] = (int)(seed % 4);
                }
                Trace((i & 1) != 0, 0, actions);
            }
        }
        finally { Clear(staged); Clear(target); Directory.Delete(root); }

        if (count != 2276 || rows.ReadLine() != null)
            throw new InvalidDataException("Unexpected project transfer case count.");
        Console.WriteLine($"PASS · project transfer · {required.Length} kernel checks · {count} cases");

        void Trace(bool directory, int previous, int[] actions)
        {
            if (previous != 0) Put(target, previous == 2, previous + 90);
            int next = 0;
            foreach (int action in actions)
            {
                Put(staged, directory, ++next);
                int outcome;
                try
                {
                    Workspace.PublishPackage(staged, target, directory, (action & 1) == 0, new((action & 2) != 0));
                    outcome = 0;
                }
                catch (OperationCanceledException) { outcome = 1; }
                catch (DomainException ex) when (ex.Code == "revision_conflict") { outcome = 2; }
                catch (DomainException ex) when (ex.Code == "id_conflict") { outcome = 3; }
                int current = Read(target), pending = Read(staged);
                if (current != 0 && Directory.Exists(target) != (previous == 0 ? directory : previous == 2) ||
                    pending != 0 && (pending != next || Directory.Exists(staged) != directory))
                    throw new InvalidDataException($"Transfer changed a staged payload or target type in case {count + 1}.");
                Check(action, outcome, current, pending == 0 ? 0 : 1);
                Clear(staged);
            }
            Clear(target);
        }
    }

    private static void Put(string path, bool directory, int payload)
    {
        if (directory)
        {
            Directory.CreateDirectory(path);
            path = Path.Combine(path, "data");
        }
        using var file = new FileStream(path, FileMode.CreateNew, FileAccess.Write);
        file.WriteByte((byte)payload);
    }

    private static int Read(string path)
    {
        if (Directory.Exists(path)) path = Path.Combine(path, "data");
        else if (!File.Exists(path)) return 0;
        return File.ReadAllBytes(path).Single();
    }

    private static void Clear(string path)
    {
        if (!Directory.Exists(path)) { File.Delete(path); return; }
        File.Delete(Path.Combine(path, "data"));
        Directory.Delete(path);
    }

    private static string SourceDirectory([CallerFilePath] string path = "") => Path.GetDirectoryName(path)!;
}
