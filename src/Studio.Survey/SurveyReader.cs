using System.Security.Cryptography;

namespace Studio.Survey;

/// <summary>Read a local settlement survey without evaluating spreadsheet formulas.</summary>
public static class SurveyReader
{
    public static SurveyDocument Read(string path, string? inputPositive = null, int maxRows = 100_000,
                                      CancellationToken cancellationToken = default)
    {
        using var input = Open(path, maxRows, cancellationToken);
        if (inputPositive is not null and not ("up" or "down"))
            throw new SurveyInputException("invalid_sign", "입력 부호는 up 또는 down이어야 합니다.");
        var source = new Source(input.Name, Hash(input, cancellationToken), inputPositive, maxRows, cancellationToken);
        try
        {
            return Path.GetExtension(input.Name).ToLowerInvariant() switch
            {
                ".csv" => CsvImport.Read(input, source),
                ".xlsx" => XlsxImport.Read(input, source),
                ".xls" => FieldRegister.ReadXls(input, source),
                _ => throw new SurveyInputException("unsupported_format", "CSV, XLSX 또는 XLS 파일을 선택하세요.")
            };
        }
        catch (Exception ex) when (ex is InvalidDataException or System.Xml.XmlException or
                                   ExcelDataReader.Exceptions.ExcelReaderException)
        {
            throw new SurveyInputException("invalid_workbook", "통합 문서의 형식을 확인하세요.", inner: ex);
        }
    }

    public static IReadOnlyList<SurveyCoordinate> ReadCoordinates(
        string path, int maxRows = 100_000, CancellationToken cancellationToken = default)
    {
        using var input = Open(path, maxRows, cancellationToken);
        if (!Path.GetExtension(input.Name).Equals(".csv", StringComparison.OrdinalIgnoreCase))
            throw new SurveyInputException("unsupported_format", "좌표 매핑 CSV 파일을 선택하세요.");
        return CsvImport.ReadCoordinates(input, maxRows, cancellationToken);
    }

    private static FileStream Open(string path, int maxRows, CancellationToken token)
    {
        token.ThrowIfCancellationRequested();
        ArgumentException.ThrowIfNullOrWhiteSpace(path);
        ArgumentOutOfRangeException.ThrowIfNegativeOrZero(maxRows);
        var full = Path.GetFullPath(path);
        if (full.StartsWith(@"\\") || full.StartsWith("//"))
            throw new ArgumentException("로컬 파일을 선택하세요.", nameof(path));
        var input = new FileStream(full, FileMode.Open, FileAccess.Read, FileShare.Read);
        if (input.Length <= 128 * 1024 * 1024) return input;
        input.Dispose();
        throw new SurveyInputException("file_limit", "128 MiB를 넘는 자료는 나누어 가져오세요.");
    }

    private static string Hash(FileStream input, CancellationToken token)
    {
        // Hold the same read-only handle, denying writes through the entire import.
        using var hash = IncrementalHash.CreateHash(HashAlgorithmName.SHA256);
        var bytes = new byte[65536];
        int count;
        while ((count = input.Read(bytes)) > 0)
        {
            token.ThrowIfCancellationRequested();
            hash.AppendData(bytes, 0, count);
        }
        input.Position = 0;
        return Convert.ToHexStringLower(hash.GetHashAndReset());
    }
}

internal sealed record Source(string Path, string Sha256, string? Positive, int MaxRows, CancellationToken Token);
