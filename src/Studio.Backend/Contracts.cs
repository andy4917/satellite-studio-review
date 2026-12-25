using System.Text.Json;
using System.Text.Json.Serialization;
using Studio.Catalog;
using Studio.MintPy;
using Studio.Raster;
using Studio.Science;

namespace Studio.Backend;

public static class StudioJson
{
    internal const int MaxMetadataBytes = 32 * 1024 * 1024;

    public static readonly JsonSerializerOptions Options = new(JsonSerializerDefaults.General)
    {
        PropertyNamingPolicy = JsonNamingPolicy.CamelCase,
        AllowDuplicateProperties = false,
        UnmappedMemberHandling = JsonUnmappedMemberHandling.Disallow,
        RespectRequiredConstructorParameters = true,
        RespectNullableAnnotations = true,
        MaxDepth = 48,
        Converters = { new JsonStringEnumConverter(JsonNamingPolicy.CamelCase, allowIntegerValues: false) }
    };

    // The built-in enum reader also accepts mixed case and comma-separated names.
    // Requests and stored records must use exactly one token from the published schema.
    public static readonly JsonSerializerOptions ReadOptions = StrictReader();

    private static JsonSerializerOptions StrictReader()
    {
        var reader = new JsonSerializerOptions(Options);
        reader.Converters.Insert(0, new ExactEnumFactory());
        return reader;
    }

    private sealed class ExactEnumFactory : JsonConverterFactory
    {
        public override bool CanConvert(Type type) => type.IsEnum;
        public override JsonConverter CreateConverter(Type type, JsonSerializerOptions options) =>
            (JsonConverter)Activator.CreateInstance(typeof(ExactEnum<>).MakeGenericType(type))!;
    }

    private sealed class ExactEnum<T> : JsonConverter<T> where T : struct, Enum
    {
        private static readonly Dictionary<string, T> Values = Enum.GetValues<T>()
            .ToDictionary(value => JsonNamingPolicy.CamelCase.ConvertName(value.ToString()), StringComparer.Ordinal);

        public override T Read(ref Utf8JsonReader reader, Type type, JsonSerializerOptions options) =>
            reader.TokenType == JsonTokenType.String && Values.TryGetValue(reader.GetString()!, out var value)
                ? value : throw new JsonException($"Invalid {typeof(T).Name}.");

        public override void Write(Utf8JsonWriter writer, T value, JsonSerializerOptions options) =>
            JsonSerializer.Serialize(writer, value, Options);
    }

    public static T Read<T>(string path)
    {
        Workspace.RequireRegularFile(path);
        using var file = File.OpenRead(path);
        return Read<T>(file);
    }

    internal static T Read<T>(FileStream file)
    {
        if (file.Length > MaxMetadataBytes) throw new InvalidDataException("Metadata exceeds 32 MiB.");
        try
        {
            return JsonSerializer.Deserialize<T>(file, ReadOptions) ?? throw new InvalidDataException("Empty metadata.");
        }
        catch (JsonException ex)
        {
            throw new InvalidDataException("Unsupported or incomplete metadata: " + Path.GetFileName(file.Name), ex);
        }
    }

    internal static void Save<T>(string path, T value, bool replace = true, CancellationToken token = default)
    {
        string temp = Path.Combine(Path.GetDirectoryName(path)!, $".{Guid.NewGuid():N}.partial");
        try
        {
            using (var file = new FileStream(temp, FileMode.CreateNew, FileAccess.Write, FileShare.None))
            {
                JsonSerializer.Serialize(file, value, Options);
                if (file.Length > MaxMetadataBytes) throw new InvalidDataException("Metadata exceeds 32 MiB.");
                file.Flush(flushToDisk: true);
            }
            Commit(() => File.Move(temp, path, overwrite: replace), token);
        }
        finally
        {
            File.Delete(temp);
        }
    }

    // A transient Windows sharing violation can also block a first publish of a staged directory.
    internal static void Commit(Action publish, CancellationToken token)
    {
        ReadOnlySpan<int> delays = [10, 25, 60, 125, 250];
        for (int attempt = 0; ; attempt++)
        {
            token.ThrowIfCancellationRequested();
            try { publish(); return; }
            catch (Exception ex) when (OperatingSystem.IsWindows() && attempt < delays.Length
                && ex is IOException or UnauthorizedAccessException && (ex.HResult & 0xffff) is 5 or 32 or 33)
            {
                if (token.CanBeCanceled) token.WaitHandle.WaitOne(delays[attempt]);
                else Thread.Sleep(delays[attempt]);
            }
        }
    }
}

public sealed class DomainException(string code, string message, bool retryable = false) : Exception(message)
{
    public string Code { get; } = code;
    public bool Retryable { get; } = retryable;
}

public sealed record Failure(string Code, string Message, bool Retryable, int? ExitCode = null)
{
    public static Failure From(Exception error) => error switch
    {
        DomainException d => new(d.Code, d.Message, d.Retryable),
        SourceChangedException => new("source_changed", error.Message, false),
        RasterInputException raster => new(raster.Code, raster.Message, false),
        MapCapacityException => new("map_cell_limit", error.Message, false),
        UnauthorizedAccessException => new("permission_denied", "Access denied. Check the selected file or workspace.", false),
        DirectoryNotFoundException or FileNotFoundException => new("not_found", "The selected file or record is missing.", false),
        InvalidDataException => new("invalid_data", error.Message, false),
        Survey.SurveyInputException s => new("survey_" + s.Code, s.Message, false),
        ArgumentException or FormatException or OverflowException => new("invalid_argument", error.Message, false),
        JsonException => new("invalid_request", "Check required properties, types and protocol version.", false),
        OperationCanceledException => new("cancelled", "The operation was cancelled.", false),
        TimeoutException => new("timeout", error.Message, true),
        MintPyException m => new("engine_" + m.Code, m.Message, false, m.ExitCode),
        CatalogException c => new("catalog_" + JsonNamingPolicy.SnakeCaseLower.ConvertName(c.Code.ToString()),
            c.Message, c.Code is CatalogError.Timeout or CatalogError.NetworkError || (int?)c.StatusCode is 429 or >= 500),
        IOException => new("io_error", "Unable to read or write the selected file. Check access and available space.", true),
        _ => new("internal_error", "An unexpected backend error occurred. Check the diagnostic log.", false)
    };
}
