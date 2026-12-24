using System.Diagnostics;
using System.Globalization;
using System.Runtime.CompilerServices;
using Studio.Backend;
using Studio.MintPy;
using Studio.Raster;

internal static class ScienceChecks
{
    public static async Task<int> RunAsync()
    {
        using var limit = new CancellationTokenSource(TimeSpan.FromSeconds(60));
        var command = new ProcessStartInfo("lake")
        {
            WorkingDirectory = ModelDirectory(),
            UseShellExecute = false,
            CreateNoWindow = true,
            WindowStyle = ProcessWindowStyle.Hidden,
            RedirectStandardOutput = true,
            RedirectStandardError = true,
            ArgumentList = { "env", "lean", "--run", "Science.lean" }
        };
        using var process = Process.Start(command) ?? throw new IOException("The science checker did not start.");
        var stdout = process.StandardOutput.ReadToEndAsync();
        var stderr = process.StandardError.ReadToEndAsync();
        try { await process.WaitForExitAsync(limit.Token); }
        catch { if (!process.HasExited) process.Kill(true); throw; }
        string output = await stdout, audit = await stderr;
        string[] laws =
        [
            "ScienceModel.policy proves ScienceModel.QualityPolicy using [ScienceModel.classify, ScienceModel.available] with axioms #[]",
            "ScienceModel.resume proves ScienceModel.Continuation using [ScienceModel.checkpoint] with axioms #[]",
            "ScienceModel.coordinates proves ScienceModel.ExactCoordinates using [ScienceModel.rebase] with axioms #[propext, Classical.choice, Quot.sound]"
        ];
        if (process.ExitCode != 0 || !audit.ReplaceLineEndings("\n").TrimEnd().Split('\n').SequenceEqual(laws))
            throw new InvalidDataException($"Scientific model review failed ({process.ExitCode}): {audit}\n{output[..Math.Min(output.Length, 512)]}");

        using var rows = new StringReader(output);
        int count = 0;
        void Match(params object?[] fields)
        {
            var expected = rows.ReadLine();
            var actual = string.Join('\t', fields.Select(f => f switch
            {
                bool b => b ? "1" : "0",
                null => "NA",
                _ => Convert.ToString(f, CultureInfo.InvariantCulture)
            }));
            if (expected != actual)
                throw new InvalidDataException($"Science step {count}: expected {expected}, observed {actual}.");
            count++;
        }

        bool[] bits = [false, true];
        foreach (bool inside in bits)
            foreach (bool measured in bits)
                foreach (bool? retrieval in new bool?[] { null, false, true })
                    foreach (bool surface in bits)
                        foreach (bool filter in bits)
                        {
                            var quality = SoilReader.Classify(inside, measured, retrieval, surface);
                            Match("quality", inside, measured, retrieval, surface, filter, quality, SoilReader.Available(quality, filter));
                        }
        foreach (var status in Enum.GetValues<JobStatus>())
            foreach (bool processor in bits)
                foreach (bool loaded in bits)
                    foreach (bool same in bits)
                        Match("checkpoint", status, processor, loaded, same, EngineRuns.Checkpoint(status, processor, loaded, same));

        int[] edges = [int.MinValue, -1, 0, 1, 2, 3, 254, 255, 256, 257, int.MaxValue - 1, int.MaxValue];
        void Check(int index, int offset, int extent) =>
            Match("location", index, offset, extent, ReferencePixel.Local(index, offset, extent));
        foreach (int index in edges)
            foreach (int offset in edges)
                foreach (int length in edges) Check(index, offset, length);

        long seed = 1225;
        int Next() => (int)(seed = seed * 48271 % 2147483647);
        for (int sample = 0; sample < 4096; sample++) Check(Next(), Next(), Next());
        if (count != 5912 || rows.ReadLine() is not null)
            throw new InvalidDataException("Scientific model evidence is incomplete or has extra data.");
        return count;
    }

    private static string ModelDirectory([CallerFilePath] string path = "") => Path.GetDirectoryName(path)!;
}
