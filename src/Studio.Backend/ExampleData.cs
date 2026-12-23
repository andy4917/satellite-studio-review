using System.Security.Cryptography;

namespace Studio.Backend;

/// <summary>Identify the supplied example by content, even when opened through another path.</summary>
public static class ExampleData
{
    private static readonly Lazy<string> Source = new(() =>
    {
        using var series = Open("timeseries.h5");
        return Convert.ToHexStringLower(SHA256.HashData(series));
    });

    public static Stream Open(string name) =>
        typeof(ExampleData).Assembly.GetManifestResourceStream("Demo." + Path.GetFileName(name))
        ?? throw new InvalidDataException("합성 예제 자료를 찾을 수 없습니다.");

    internal static bool Matches(string fingerprint) =>
        StringComparer.OrdinalIgnoreCase.Equals(Source.Value, fingerprint);
}
