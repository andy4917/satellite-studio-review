using System.Diagnostics;
using System.Runtime.CompilerServices;
using Studio.Backend;

internal static class AcquisitionCheck
{
    public static async Task Run([CallerFilePath] string source = "")
    {
        using var process = Process.Start(new ProcessStartInfo("lake")
        {
            ArgumentList = { "env", "lean", "--run", "Acquisition.lean" },
            WorkingDirectory = Path.GetDirectoryName(source)!,
            UseShellExecute = false,
            CreateNoWindow = true,
            WindowStyle = ProcessWindowStyle.Hidden,
            RedirectStandardOutput = true,
            RedirectStandardError = true
        }) ?? throw new IOException("Could not start the acquisition model.");
        using var deadline = new CancellationTokenSource(TimeSpan.FromSeconds(60));
        var model = process.StandardOutput.ReadToEndAsync();
        var audit = process.StandardError.ReadToEndAsync();
        try { await process.WaitForExitAsync(deadline.Token); }
        catch { if (!process.HasExited) process.Kill(true); throw; }
        if (process.ExitCode != 0) throw new InvalidDataException(await audit + await model);
        string[] required =
        [
            "Orders.approval proves Orders.Approval using [Orders.mayPost] with axioms #[propext]",
            "Orders.reservation proves Orders.Reservation using [Orders.resolve, Orders.reserved] with axioms #[propext]",
            "Orders.recovery proves Orders.Recovery using [Orders.resolve, Orders.reserved, Orders.mayPost] with axioms #[]",
            "Orders.byteRange proves Orders.ByteRange using [Orders.canAppend] with axioms #[propext, Quot.sound]",
            "Orders.shareScope proves Orders.ShareScope using [Orders.grant, Orders.disclose] with axioms #[propext]"
        ];
        if (!(await audit).ReplaceLineEndings("\n").TrimEnd().Split('\n').SequenceEqual(required))
            throw new InvalidDataException("Acquisition kernel audit failed: " + await audit);

        using var traces = new StringReader(await model);
        int seen = 0;
        void Match(FormattableString value)
        {
            var actual = FormattableString.Invariant(value);
            var expected = traces.ReadLine();
            if (expected != actual) throw new InvalidDataException($"Acquisition step {seen + 1}: {expected} != {actual}");
            seen++;
        }
        static bool Bit(int n, int mask) => (n & mask) != 0;
        static int Flag(bool b) => b ? 1 : 0;
        for (int i = 0; i < 64; i++)
            Match($"A {i} {Flag(Hyp3Consent.MayPost(Bit(i, 1), Bit(i, 2), Bit(i, 4), Bit(i, 8), Bit(i, 16), Bit(i, 32)))}");

        void Replay(Hyp3Submission state, ReadOnlySpan<int> events)
        {
            foreach (int e in events)
            {
                var next = Hyp3Consent.Resolve(state, Bit(e, 1), Bit(e, 2));
                Match($"R {(int)state} {e} {(int)next} {Flag(Hyp3Consent.Reserved(next, Bit(e, 4)))}");
                state = next;
            }
        }

        long seed = 7093451;
        int[] path = new int[256];
        foreach (var state in Enum.GetValues<Hyp3Submission>())
        {
            for (int a = 0; a < 8; a++)
                for (int b = 0; b < 8; b++)
                    for (int c = 0; c < 8; c++)
                        Replay(state, [a, b, c]);
            for (int run = 0; run < 12; run++)
            {
                for (int j = 0; j < path.Length; j++)
                {
                    seed = seed * 48271 % int.MaxValue;
                    path[j] = (int)(seed % 8);
                }
                Replay(state, path);
            }
        }

        long[] bounds = [long.MinValue, -1, 0, 1, 2, 3, long.MaxValue - 1, long.MaxValue];
        foreach (long kept in bounds)
            foreach (long size in bounds)
                foreach (long first in new long[] { kept, 0, 1 })
                    foreach (long last in size == long.MinValue ? new long[] { size, 0, 1 } : [size, size - 1, 0, 1])
                        foreach (long total in new long[] { size, 0 })
                            foreach (bool same in new[] { false, true })
                                Match($"B {kept} {size} {first} {last} {total} {Flag(same)} {Flag(TransferPolicy.CanAppend(kept, size, first, last, total, same))}");

        for (int i = 0; i < 512; i++)
        {
            bool approved = AgentPolicy.MayGrant(Bit(i, 1), Bit(i, 2), Bit(i, 4), Bit(i, 8), Bit(i, 16));
            bool read = AgentPolicy.MayRead(Bit(i, 32), Bit(i, 64) && approved, Bit(i, 128), Bit(i, 256));
            Match($"C {i} {Flag(approved)} {Flag(read)}");
        }

        if (traces.ReadLine() != null || seen != 17376) throw new InvalidDataException("Incomplete acquisition trace.");
        Console.WriteLine($"PASS · {required.Length} acquisition kernel checks · {seen} decisions agreed with the product.");
    }
}
