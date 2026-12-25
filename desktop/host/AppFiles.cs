using System.Security.Cryptography;
using System.Text.Json;
using System.Text.Json.Nodes;

namespace SatSonar.Desktop;

/// <summary>Locations relative to the executable or the data folder. No path is compiled in.</summary>
internal sealed class AppFiles(string data)
{
    private static readonly string[] ExampleFiles =
    [
        "network/timeseries.h5", "network/numInvIfgram.h5", "network/maskTempCoh.h5",
        "network/temporalCoherence.h5", "network/inputs/ifgramStack.h5", "field.csv"
    ];

    public string Data { get; } = data;
    public string DefaultWorkspace => Path.Combine(Data, "workspace");
    private string SettingsPath => Path.Combine(Data, "SatSonar.settings.json");

    public static string? Engine()
    {
        string? configured = Environment.GetEnvironmentVariable("SATSONAR_ENGINE_PATH");
        if (!string.IsNullOrWhiteSpace(configured))
            return File.Exists(configured) ? Path.GetFullPath(configured) : null;
        return Beside(Path.Combine("engine", "SatSonar.Engine.exe"));
    }

    // Only the app's own folder counts. A same-named program in a parent folder is unrelated and must never start.
    // A development build points at an engine with SATSONAR_ENGINE_PATH.
    private static string? Beside(string relative)
    {
        string path = Path.Combine(AppContext.BaseDirectory, relative);
        return File.Exists(path) ? path : null;
    }

    public static string? ContractDigest()
    {
        if (Beside(Path.Combine("contracts", "studio-v1.schema.json")) is not { } path) return null;
        using var file = File.OpenRead(path);
        return Convert.ToHexStringLower(SHA256.HashData(file));
    }

    public static bool HasExamples() => Beside(Path.Combine("examples", "network", "timeseries.h5")) is not null;

    /// <summary>
    /// Sample projects refer to a copy in the data folder, so they still open after the app folder moves.
    /// A copy is evidence for the projects that use it: it is reused only while every file is untouched,
    /// and is never repaired or replaced. A changed copy stays as it is and a new numbered copy is made.
    /// </summary>
    public string PrepareExamples()
    {
        string first = Beside(Path.Combine("examples", "network", "timeseries.h5"))
            ?? throw new FileNotFoundException("The bundled examples are missing.");
        string source = Directory.GetParent(first)!.Parent!.FullName;
        string root = Path.Combine(Data, "examples");
        var originals = ExampleFiles.ToDictionary(name => name, name => Digest(Path.Combine(source, name)));
        for (int number = 1; ; number++)
        {
            string target = Path.Combine(root, number.ToString(System.Globalization.CultureInfo.InvariantCulture));
            if (Directory.Exists(target))
            {
                if (originals.All(file => Matches(Path.Combine(target, file.Key), file.Value))) return target;
                continue;
            }
            string partial = Path.Combine(root, $".{Guid.NewGuid():N}");
            try
            {
                foreach (string name in ExampleFiles)
                {
                    string to = Path.Combine(partial, name);
                    Directory.CreateDirectory(Path.GetDirectoryName(to)!);
                    File.Copy(Path.Combine(source, name), to);
                }
                Directory.Move(partial, target);
                return target;
            }
            finally { if (Directory.Exists(partial)) Directory.Delete(partial, recursive: true); }
        }
    }

    private static bool Matches(string path, byte[] digest)
    {
        try { return File.Exists(path) && Digest(path).AsSpan().SequenceEqual(digest); }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException) { return false; }
    }

    private static byte[] Digest(string path)
    {
        using var file = File.OpenRead(path);
        return SHA256.HashData(file);
    }

    /// <summary>Copy a published result and confirm the copy before reporting success.</summary>
    public static void SaveCopy(string source, string target, string sha256)
    {
        string partial = $"{target}.{Guid.NewGuid():N}.partial";
        try
        {
            File.Copy(source, partial);
            if (!Convert.ToHexStringLower(Digest(partial)).Equals(sha256, StringComparison.OrdinalIgnoreCase))
                throw new InvalidDataException("The copied file does not match the published result.");
            File.Move(partial, target, overwrite: true);
        }
        finally { File.Delete(partial); }
    }

    public JsonNode LoadSettings()
    {
        try
        {
            if (File.Exists(SettingsPath) && JsonNode.Parse(File.ReadAllText(SettingsPath)) is JsonObject saved) return saved;
        }
        catch (Exception ex) when (ex is JsonException or IOException or UnauthorizedAccessException) { }
        return new JsonObject();
    }

    public void SaveSettings(JsonNode settings)
    {
        string path = SettingsPath;
        string partial = $"{path}.{Guid.NewGuid():N}.partial";
        try
        {
            File.WriteAllText(partial, settings.ToJsonString(new() { WriteIndented = true }));
            if (File.Exists(path)) File.Replace(partial, path, null);
            else File.Move(partial, path);
        }
        finally { File.Delete(partial); }
    }
}
