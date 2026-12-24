using System.Diagnostics;
using System.Globalization;
using System.Runtime.CompilerServices;
using Studio.Backend;

internal static class V11Checks
{
    public static async Task<int> RunAsync()
    {
        var command = new ProcessStartInfo("lake")
        {
            WorkingDirectory = ModelDirectory(),
            UseShellExecute = false,
            CreateNoWindow = true,
            WindowStyle = ProcessWindowStyle.Hidden,
            RedirectStandardOutput = true,
            RedirectStandardError = true,
            ArgumentList = { "env", "lean", "--run", "V11.lean" }
        };
        using var process = Process.Start(command) ?? throw new IOException("The migration checker did not start.");
        using var limit = new CancellationTokenSource(TimeSpan.FromSeconds(60));
        var stdout = process.StandardOutput.ReadToEndAsync();
        var stderr = process.StandardError.ReadToEndAsync();
        try { await process.WaitForExitAsync(limit.Token); }
        catch { if (!process.HasExited) process.Kill(true); throw; }
        string output = await stdout, audit = await stderr;
        string[] laws =
        [
            "V11Model.access proves V11Model.AccessLaw using [V11Model.refusal] with axioms #[]",
            "V11Model.selection proves V11Model.SelectionLaw using [V11Model.accept] with axioms #[]",
            "V11Model.batch proves V11Model.BatchLaw using [V11Model.eligible, V11Model.selection, V11Model.accept] with axioms #[propext, Quot.sound]"
        ];
        if (process.ExitCode != 0 || !audit.ReplaceLineEndings("\n").TrimEnd().Split('\n').SequenceEqual(laws))
            throw new InvalidDataException($"V11 model review failed ({process.ExitCode}): {audit}\n{output[..Math.Min(output.Length, 512)]}");

        using var rows = new StringReader(output);
        int count = 0;
        void Match(params object[] fields)
        {
            var actual = string.Join('\t', fields.Select(value =>
                value is bool b ? (b ? "1" : "0") : Convert.ToString(value, CultureInfo.InvariantCulture)));
            var expected = rows.ReadLine();
            if (actual != expected)
                throw new InvalidDataException($"V11 step {count}: expected {expected}, observed {actual}.");
            count++;
        }

        bool[] bits = [false, true];
        foreach (var module in Enum.GetValues<V11Module>())
            foreach (var scope in Enum.GetValues<V11Scope>())
                foreach (bool supported in bits)
                    foreach (bool linked in bits)
                    {
                        var reason = V11Policy.Refusal(module, scope, supported, linked);
                        Match("access", module, scope, supported, linked, reason?.ToString() ?? "inspect");
                    }
        var states = Enum.GetValues<V11State>();
        foreach (var state in states)
            foreach (bool current in bits)
                foreach (bool unique in bits)
                    Match("selection", state, current, unique, V11Policy.Accept(state, current, unique));

        var batch = new List<(V11State State, bool Current, bool Unique)>();
        bool Eligible() => batch.Count > 0 && batch.All(e => V11Policy.Accept(e.State, e.Current, e.Unique));
        Match("batch", Eligible());
        long seed = 112211;
        for (int i = 0; i < 4096; i++)
        {
            seed = seed * 48271 % 2147483647;
            if (seed % 8 == 0) batch.Clear();
            var state = seed % 5 == 0 ? states[(seed / 5) % states.Length] : V11State.Ready;
            bool current = seed % 7 != 0, unique = seed % 11 != 0;
            batch.Add((state, current, unique));
            Match("batch", state, current, unique, batch.Count, Eligible());
        }
        if (count != 4193 || rows.ReadLine() is not null)
            throw new InvalidDataException("V11 trace is incomplete or has extra evidence.");
        return count;
    }

    private static string ModelDirectory([CallerFilePath] string path = "") => Path.GetDirectoryName(path)!;
}
