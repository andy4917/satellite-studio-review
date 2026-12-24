using System.Buffers;

namespace Studio.Host;

/// <summary>Prepare a complete JSON line before writing any bytes to the shared protocol stream.</summary>
internal sealed class ReplyBuffer : IBufferWriter<byte>, IDisposable
{
    private readonly List<(byte[] Buffer, int Count)> _filled = [];
    private byte[]? _last;
    private int _used;

    public void Advance(int count)
    {
        if (count < 0 || _last is null || count > _last.Length - _used) throw new ArgumentOutOfRangeException(nameof(count));
        _used += count;
    }

    public Memory<byte> GetMemory(int sizeHint = 0)
    {
        ArgumentOutOfRangeException.ThrowIfNegative(sizeHint);
        int needed = Math.Max(1, sizeHint);
        if (_last is null || _last.Length - _used < needed)
        {
            var next = ArrayPool<byte>.Shared.Rent(Math.Max(needed, _last is null ? 4096 : 65536));
            if (_last is not null) _filled.Add((_last, _used));
            _last = next;
            _used = 0;
        }
        return _last.AsMemory(_used);
    }

    public Span<byte> GetSpan(int sizeHint = 0) => GetMemory(sizeHint).Span;

    public void CopyTo(Stream stream)
    {
        foreach (var (buffer, count) in _filled) stream.Write(buffer, 0, count);
        if (_last is not null) stream.Write(_last, 0, _used);
    }

    public void Dispose()
    {
        foreach (var (buffer, _) in _filled) ArrayPool<byte>.Shared.Return(buffer, clearArray: true);
        _filled.Clear();
        if (_last is not null) ArrayPool<byte>.Shared.Return(_last, clearArray: true);
        _last = null;
        _used = 0;
    }
}
