using System.Buffers;
using System.Globalization;
using System.Text;
using System.Text.Json;
using SatSonar.Desktop;

internal static class WireChecks
{
    internal static async Task Run()
    {
        var (text, log) = await LeanRunner.Run("Wire.lean");
        string[] required =
        [
            "Wire.classification proves Wire.Direct using [Wire.ascii] with axioms #[propext, Quot.sound, Classical.choice]",
            "Wire.intact proves Wire.PreservesMessage using [Wire.ascii, Wire.frame, Wire.directWrite] with axioms #[propext, Quot.sound, Classical.choice]",
            "Wire.space proves Wire.CheckedLength using [Wire.capacity] with axioms #[propext]"
        ];
        if (!log.ReplaceLineEndings("\n").TrimEnd().Split('\n').SequenceEqual(required))
            throw new InvalidDataException($"Unexpected framing proof audit. {log}");
        using var rows = LeanRunner.Replay(text);
        int count = 0;
        void Match(string actual)
        {
            if (rows.ReadLine() != actual) throw new InvalidDataException($"Wire trace differs at row {count + 1}.");
            count++;
        }

        foreach (int header in new[] { 0, 1, 12, int.MaxValue })
            foreach (long bytes in new long[] { 0, 1, 2147483635, 2147483646, 2147483647, 2147483648, 4294967296 })
            {
                int length;
                try { length = EngineReplies.AsciiLength(header, bytes); }
                catch (OverflowException) { Match("overflow"); continue; }
                Match(length.ToString(CultureInfo.InvariantCulture));
            }
        void Test(string prefix, string body)
        {
            var bytes = Encoding.UTF8.GetBytes(body);
            var first = new Segment(ReadOnlyMemory<byte>.Empty);
            var last = first;
            for (int i = 0; i < bytes.Length; i++)
                last = last.Add(bytes.AsMemory(i, 1));
            var data = new ReadOnlySequence<byte>(first, 0, last, last.Memory.Length);
            string actual = EngineReplies.Decode(data, prefix);
            Match((EngineReplies.IsAscii(data) ? "A " : "U ") + string.Join(' ', actual.Select(c => (int)c)));
        }

        string[] alphabet = ["", "\0", "A", "\x7f", "\\u007F", "\u00e9", "\uac00", "\U0001F6F0"];
        foreach (string tag in new[] { "L1\t", "L2147483647\t" })
            foreach (string a in alphabet)
                foreach (string b in alphabet)
                    foreach (string c in alphabet)
                        Test(tag, a + b + c);
        long seed = 4917;
        for (int run = 0; run < 128; run++)
        {
            var body = new StringBuilder();
            for (int i = 0; i < 128; i++)
            {
                seed = seed * 48271 % 2147483647;
                body.Append(alphabet[seed % alphabet.Length]);
            }
            Test("L6\t", body.ToString());
        }
        if (count != 1180 || rows.ReadLine() != null) throw new InvalidDataException("Incomplete wire trace.");

        string[] lines = ["", "한글\t\U0001F6F0", "{\"x\":1}", new('7', 65537), "", "end"];
        var raw = Encoding.UTF8.GetBytes(string.Join("\r\n", lines[..3]) + "\n" + string.Join("\n", lines[3..]));
        int total = 0;
        foreach (int piece in new[] { 1, 3, 4093, 65536 })
        {
            var seen = new List<string>();
            await using var stream = new Split(raw, piece);
            await EngineReplies.ReadAsync(stream, "L2\t", seen.Add);
            total += seen.Count;
            if (!seen.SequenceEqual(lines.Select(line => "L2\t" + line)))
                throw new InvalidDataException($"Message order, prefix or framing changed at fragment size {piece}.");
        }
        if (total != 24) throw new InvalidDataException("Unexpected split reply count.");
        await Framing();
        Console.WriteLine($"PASS · {required.Length} wire proofs · {count} decisions, 24 split messages and boundary checks");
    }

    private static async Task Framing()
    {
        const string head = "{\"version\":1,\"id\":\"boundary\",\"ok\":true,\"result\":\"";
        static string At(int boundary, string tail) => head + new string('x', boundary - head.Length) + tail + "\"}";
        string ordered = "{\"id\":\"series\",\"ok\":true,\"result\":[" +
            string.Join(',', Enumerable.Range(0, 40000)) + "]}";
        string[] messages = [At(4095, "한"), At(65535, "\U0001F6F0"), At(4095, "\\uAC00"), ordered];
        foreach (int boundary in new[] { 4096, 65536 })
        {
            var end = At(boundary - 3, "");
            foreach (string body in messages.Append(end))
            {
                byte[] bytes = Encoding.UTF8.GetBytes(body + "\r\n" + ordered);
                var replies = new List<string>();
                await using var input = new Split(bytes, boundary);
                await EngineReplies.ReadAsync(input, "L17\t", replies.Add);
                if (!replies.SequenceEqual(["L17\t" + body, "L17\t" + ordered]))
                    throw new InvalidDataException($"Changed response at byte boundary {boundary}.");
            }
        }

        byte[] partial = [.. Encoding.UTF8.GetBytes(head), 0xf0, 0x9f];
        var incomplete = new List<string>();
        await using var shortRead = new Split(partial, 3);
        await EngineReplies.ReadAsync(shortRead, "L9\t", incomplete.Add);
        if (incomplete.Count != 1 || incomplete[0] != "L9\t" + Encoding.UTF8.GetString(partial))
            throw new InvalidDataException("Unexpected end-of-stream handling.");
        try { using var json = JsonDocument.Parse(incomplete[0].AsMemory(3)); }
        catch (JsonException) { return; }
        throw new InvalidDataException("Truncated JSON accepted.");
    }

    private sealed class Segment : ReadOnlySequenceSegment<byte>
    {
        internal Segment(ReadOnlyMemory<byte> bytes) => Memory = bytes;
        internal Segment Add(ReadOnlyMemory<byte> bytes)
        {
            var next = new Segment(bytes) { RunningIndex = RunningIndex + Memory.Length };
            Next = next;
            return next;
        }
    }

    private sealed class Split(byte[] data, int size) : MemoryStream(data)
    {
        public override ValueTask<int> ReadAsync(Memory<byte> buffer, CancellationToken token = default) =>
            base.ReadAsync(buffer[..Math.Min(buffer.Length, size)], token);
    }
}
