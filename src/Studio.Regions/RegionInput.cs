using System.Buffers.Binary;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using Studio.Raster;

namespace Studio.Regions;

/// <summary>Estimated allocation budget for derived buffers. The caller owns the input raster.</summary>
internal readonly record struct RegionBudget(long Bytes)
{
    internal RegionBudget Take(long count, long itemSize, string purpose)
    {
        if (count < 0 || itemSize <= 0 || count > Bytes / itemSize)
            throw new InvalidDataException(
                $"Memory limit exceeded for {purpose}. Reduce the selected grid, periods, radii or maximum k.");
        return new RegionBudget(Bytes - count * itemSize);
    }
}

internal static class RegionInput
{
    internal static int Validate(RasterSeries series, long maxBytes, CancellationToken token)
    {
        token.ThrowIfCancellationRequested();
        ArgumentNullException.ThrowIfNull(series);
        ArgumentOutOfRangeException.ThrowIfNegativeOrZero(maxBytes);
        var g = series.Grid;
        var w = series.Window;
        if (g.Height < 1 || g.Width < 1 || w.Height != g.Height || w.Width != g.Width ||
            w.Row < 0 || w.Column < 0 || w.Row > int.MaxValue - w.Height || w.Column > int.MaxValue - w.Width ||
            g.Epsg <= 0 || g.XStep == 0 || g.YStep == 0 || !double.IsFinite(g.XFirst + g.Width * g.XStep) ||
            !double.IsFinite(g.YFirst + g.Height * g.YStep))
            throw new InvalidDataException("Use a valid source grid and matching native raster window.");
        long cells = (long)g.Height * g.Width;
        if (series.Dates.Length < 2 || cells != series.Network.Length ||
            cells * series.Dates.Length != series.ValuesMeters.Length)
            throw new InvalidDataException("Expected at least two dated displacement planes and a matching status grid.");
        for (int i = 1; i < series.Dates.Length; i++)
            if (series.Dates[i] <= series.Dates[i - 1])
                throw new InvalidDataException("Use unique acquisition dates in chronological order.");
        if (series.Component is not ("los" or "east" or "up"))
            throw new InvalidDataException("A displacement component is required.");
        return (int)cells;
    }

    internal static bool Usable(RasterSeries series, int cell) => series.Network[cell] switch
    {
        NetworkStatus.Missing or NetworkStatus.Disconnected => false,
        NetworkStatus.Connected or NetworkStatus.Unknown or NetworkStatus.NotApplicable => true,
        _ => throw new InvalidDataException("Invalid observation network status.")
    };

    internal static string Fingerprint(RasterSeries series, CancellationToken token)
    {
        using var digest = IncrementalHash.CreateHash(HashAlgorithmName.SHA256);
        void Include(string text)
        {
            byte[] bytes = Encoding.UTF8.GetBytes(text);
            Span<byte> length = stackalloc byte[4];
            BinaryPrimitives.WriteInt32LittleEndian(length, bytes.Length);
            digest.AppendData(length);
            digest.AppendData(bytes);
        }
        var g = series.Grid;
        Include(FormattableString.Invariant($"Studio.Regions/1|{g.Height}|{g.Width}|{g.Epsg}|{g.XFirst:R}|{g.YFirst:R}|{g.XStep:R}|{g.YStep:R}"));
        Include(FormattableString.Invariant($"{series.Window.Row}|{series.Window.Column}|{series.Component}|{series.SourceUnit}"));
        var reference = series.Reference;
        Include(FormattableString.Invariant($"{reference?.Date?.DayNumber}|{reference?.Row}|{reference?.Column}|{reference?.OrbitDirection}"));
        foreach (var file in series.Sources)
        {
            Include(file.Path);
            Include(file.Sha256 ?? "absent");
        }
        foreach (var date in series.Dates)
            Include(date.ToString("yyyyMMdd", System.Globalization.CultureInfo.InvariantCulture));
        digest.AppendData(MemoryMarshal.AsBytes(series.Network.AsSpan()));
        for (int offset = 0; offset < series.ValuesMeters.Length;)
        {
            token.ThrowIfCancellationRequested();
            int count = Math.Min(131072, series.ValuesMeters.Length - offset);
            digest.AppendData(MemoryMarshal.AsBytes(series.ValuesMeters.AsSpan(offset, count)));
            offset += count;
        }
        return Convert.ToHexStringLower(digest.GetHashAndReset());
    }
}
