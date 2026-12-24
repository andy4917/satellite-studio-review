using System.Buffers;
using System.IO.Pipelines;
using System.Text;

namespace SatSonar.Desktop;

internal static class EngineReplies
{
    internal static int AsciiLength(int prefixLength, long bytes) => checked(prefixLength + (int)bytes);

    internal static bool IsAscii(ReadOnlySequence<byte> data)
    {
        foreach (var segment in data)
            if (!Ascii.IsValid(segment.Span)) return false;
        return true;
    }

    internal static string Decode(ReadOnlySequence<byte> data, string prefix)
    {
        if (!IsAscii(data)) return string.Concat(prefix, Encoding.UTF8.GetString(data));

        // Large JSON frames use escaped ASCII. Decode directly into the final message.
        return string.Create(AsciiLength(prefix.Length, data.Length), (data, prefix), static (destination, state) =>
        {
            state.prefix.AsSpan().CopyTo(destination);
            Encoding.UTF8.GetChars(state.data, destination[state.prefix.Length..]);
        });
    }

    internal static async Task ReadAsync(Stream stream, string prefix, Action<string> receive)
    {
        var reader = PipeReader.Create(stream, new StreamPipeReaderOptions(
            bufferSize: 64 * 1024, minimumReadSize: 4096, leaveOpen: true));
        long scanned = 0;
        try
        {
            while (true)
            {
                var result = await reader.ReadAsync().ConfigureAwait(false);
                var buffer = result.Buffer;
                while (buffer.Slice(scanned).PositionOf((byte)'\n') is { } end)
                {
                    var data = buffer.Slice(0, end);
                    if (data.Length > 0 && data.Slice(data.Length - 1).FirstSpan[0] == '\r')
                        data = data.Slice(0, data.Length - 1);
                    receive(Decode(data, prefix));
                    buffer = buffer.Slice(buffer.GetPosition(1, end));
                    scanned = 0;
                }
                if (result.IsCompleted)
                {
                    if (!buffer.IsEmpty) receive(Decode(buffer, prefix));
                    break;
                }
                // Scan each byte once, including responses spanning many pipe reads.
                scanned = buffer.Length;
                reader.AdvanceTo(buffer.Start, buffer.End);
            }
        }
        finally { await reader.CompleteAsync().ConfigureAwait(false); }
    }
}
