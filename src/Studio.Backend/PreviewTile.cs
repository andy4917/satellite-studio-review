using System.Buffers.Binary;
using Studio.Raster;

namespace Studio.Backend;

/// <summary>Little-endian columns contain either one value for the window or one per cell in row order.</summary>
public sealed record PreviewTile(RasterWindow Window, bool IsExample, byte[] ValuesF64, byte[] SamplesI32,
    byte[]? FitRmseMmF64, byte[] NetworkU8, byte[] SupportU8)
{
    internal static byte[] Numbers(double[] values)
    {
        static long Bits(double value) => BitConverter.DoubleToInt64Bits(double.IsFinite(value) ? value : double.NaN);
        long first = Bits(values[0]);
        int count = 1;
        for (int i = 1; i < values.Length; i++)
            if (Bits(values[i]) != first)
            {
                count = values.Length;
                break;
            }
        var bytes = new byte[checked(count * sizeof(long))];
        for (int i = 0; i < count; i++)
            BinaryPrimitives.WriteInt64LittleEndian(bytes.AsSpan(i * sizeof(long)), Bits(values[i]));
        return bytes;
    }

    internal static byte[] Counts(int[] values)
    {
        int count = values.AsSpan().ContainsAnyExcept(values[0]) ? values.Length : 1;
        var bytes = new byte[checked(count * sizeof(int))];
        for (int i = 0; i < count; i++)
            BinaryPrimitives.WriteInt32LittleEndian(bytes.AsSpan(i * sizeof(int)), values[i]);
        return bytes;
    }

    internal static byte[] Codes<T>(T[] values, Converter<T, byte> code)
    {
        byte first = code(values[0]);
        for (int i = 1; i < values.Length; i++)
            if (code(values[i]) != first)
                return Array.ConvertAll(values, code);
        return [first];
    }
}
