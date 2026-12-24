using System.Buffers;
using System.Buffers.Binary;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using Microsoft.Win32.SafeHandles;

namespace Studio.Gis;

internal static class TiffVersion
{
    private const int FileIdInfo = 18;
    private const uint ReadFileUsnData = 0x000900eb;

    internal static bool Matches(string? expected, string current) =>
        expected is null || string.Equals(expected, current, StringComparison.Ordinal);

    internal static FileStream? Companion(string path) =>
        File.Exists(path) ? File.Open(path, FileMode.Open, FileAccess.Read, FileShare.Read) : null;

    internal static string Read(FileStream file, FileStream? mask, FileStream? auxiliary, CancellationToken token)
    {
        using var hash = IncrementalHash.CreateHash(HashAlgorithmName.SHA256);
        Add(file);
        Add(mask);
        Add(auxiliary);
        return Convert.ToHexStringLower(hash.GetHashAndReset());

        void Add(FileStream? stream)
        {
            token.ThrowIfCancellationRequested();
            if (stream is null) hash.AppendData([0]);
            else if (!TryAppendVersion(stream.SafeFileHandle, hash))
            {
                hash.AppendData([2]);
                hash.AppendData(ContentHash(stream, token));
            }
        }
    }

    // File IDs distinguish replacements. The per-file USN also changes after in-place edits.
    // An absent journal, zero USN or unrecognized record requires a full content check.
    private static bool TryAppendVersion(SafeFileHandle file, IncrementalHash hash)
    {
        var id = new byte[24];
        var record = new byte[1024];
        if (!OperatingSystem.IsWindows() ||
            !GetFileInformationByHandleEx(file, FileIdInfo, id, id.Length) ||
            !DeviceIoControl(file, ReadFileUsnData, 0, 0, record, record.Length, out int size, 0) || size < 8)
            return false;
        int offset = BinaryPrimitives.ReadUInt16LittleEndian(record.AsSpan(4)) switch
        {
            2 => 24,
            3 => 40,
            _ => -1
        };
        if (offset < 0 || size < offset + sizeof(long)) return false;
        var usn = record.AsSpan(offset, sizeof(long));
        if (BinaryPrimitives.ReadInt64LittleEndian(usn) <= 0) return false;
        hash.AppendData([1]);
        hash.AppendData(id);
        hash.AppendData(usn);
        return true;
    }

    private static byte[] ContentHash(FileStream stream, CancellationToken token)
    {
        using var hash = IncrementalHash.CreateHash(HashAlgorithmName.SHA256);
        var buffer = ArrayPool<byte>.Shared.Rent(256 * 1024);
        try
        {
            int count;
            while ((count = stream.Read(buffer)) > 0)
            {
                token.ThrowIfCancellationRequested();
                hash.AppendData(buffer, 0, count);
            }
            return hash.GetHashAndReset();
        }
        finally { ArrayPool<byte>.Shared.Return(buffer, clearArray: true); }
    }

    [DllImport("kernel32.dll", ExactSpelling = true)]
    private static extern bool GetFileInformationByHandleEx(SafeFileHandle file, int infoClass,
        [Out] byte[] data, int size);

    [DllImport("kernel32.dll", ExactSpelling = true)]
    private static extern bool DeviceIoControl(SafeFileHandle file, uint code, nint input, int inputSize,
        [Out] byte[] output, int outputSize, out int returned, nint overlapped);
}
