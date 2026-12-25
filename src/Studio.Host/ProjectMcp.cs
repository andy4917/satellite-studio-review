using System.Text;
using System.Text.Json;
using Studio.Backend;

namespace Studio.Host;

/// <summary>Read-only MCP stdio transport. This mode does not start an engine session or open a workspace.</summary>
internal sealed class ProjectMcp(AgentRelay relay)
{
    private const string Modern = "2026-07-28";
    private const string VersionKey = "io.modelcontextprotocol/protocolVersion";
    private const string ServerKey = "io.modelcontextprotocol/serverInfo";
    private static readonly string[] Legacy = ["2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05"];
    private static readonly string[] Supported = [Modern, .. Legacy];
    private static readonly object Identity = new { name = "SatSonar", version = typeof(ProjectMcp).Assembly.GetName().Version!.ToString(3) };
    private static readonly object Capabilities = new { tools = new { listChanged = false } };
    private bool _initialized;
    private bool _ready;

    internal static async Task<int> RunAsync(TextReader input, TextWriter output, CancellationToken token)
    {
        string? grant = Environment.GetEnvironmentVariable(AgentRelay.EnvironmentName);
        Environment.SetEnvironmentVariable(AgentRelay.EnvironmentName, null);
        try
        {
            using var pipe = new AgentRelay(grant);
            var host = new ProjectMcp(pipe);
            using var messages = Lines(input).GetEnumerator();
            while (await Task.Run(messages.MoveNext, token).WaitAsync(token).ConfigureAwait(false))
            {
                object? response;
                try
                {
                    response = messages.Current is { } line ? await host.ReplyAsync(line, token).ConfigureAwait(false)
                        : Error(null, -32600, "Request too large");
                }
                catch (JsonException) { response = Error(null, -32700, "Parse error"); }
                if (response is null) continue;
                await output.WriteAsync(JsonSerializer.Serialize(response) + "\n").ConfigureAwait(false);
                await output.FlushAsync(token).ConfigureAwait(false);
            }
            return 0;
        }
        catch (OperationCanceledException) when (token.IsCancellationRequested) { return 130; }
        catch (Exception e) when (e is DomainException or IOException or TimeoutException or OperationCanceledException
            or UnauthorizedAccessException or InvalidDataException or InvalidOperationException)
        {
            Console.Error.WriteLine("agent_disconnected");
            return 1;
        }
    }

    private static IEnumerable<string?> Lines(TextReader input)
    {
        const int max = 128 * 1024;
        var buffer = new StringBuilder();
        int value;
        while ((value = input.Read()) >= 0)
        {
            if (value != '\n')
            {
                if (buffer.Length <= max) buffer.Append((char)value);
                continue;
            }
            yield return buffer.Length > max ? null : buffer.ToString();
            buffer.Clear();
        }
        if (buffer.Length != 0) yield return buffer.Length > max ? null : buffer.ToString();
    }

    private async Task<object?> ReplyAsync(string line, CancellationToken token)
    {
        using var document = JsonDocument.Parse(line, new JsonDocumentOptions { AllowDuplicateProperties = false, MaxDepth = 24 });
        var request = document.RootElement;
        if (request.ValueKind != JsonValueKind.Object || Field(request, "jsonrpc") != "2.0" ||
            Field(request, "method") is not { } method)
            return Error(null, -32600, "Invalid request");
        bool hasId = request.TryGetProperty("id", out var id);
        bool hasParams = request.TryGetProperty("params", out var args);
        if (!hasId)
        {
            if (method == "notifications/initialized" && _initialized) _ready = true;
            return null;
        }
        if (id.ValueKind != JsonValueKind.String && (id.ValueKind != JsonValueKind.Number || !id.TryGetInt64(out _)))
            return Error(null, -32600, "Invalid request ID");
        object? key = id.Clone();
        if (hasParams && args.ValueKind != JsonValueKind.Object) return Error(key, -32602, "Invalid parameters");
        var meta = Property(args, "_meta");
        string? version = Field(meta, VersionKey);
        bool modern = version != null;
        bool legacyInit = method == "initialize" && !modern;
        if (modern && version != Modern)
            return Error(key, -32022, "Unsupported protocol version", new { supported = Supported, requested = version });
        if (modern && (!ClientInfo(Property(meta, "io.modelcontextprotocol/clientInfo")) ||
            Property(meta, "io.modelcontextprotocol/clientCapabilities").ValueKind != JsonValueKind.Object))
            return Error(key, -32602, "Invalid request metadata");
        if (legacyInit)
        {
            if (_initialized || Field(args, "protocolVersion") is null || !ClientInfo(Property(args, "clientInfo"))
                || Property(args, "capabilities").ValueKind != JsonValueKind.Object)
                return Error(key, -32602, "Invalid initialization");
        }
        else if (!modern && !_ready && method != "ping")
            return Error(key, -32002, "Initialize this client first");

        var permit = await relay.ReadAsync(null, token).ConfigureAwait(false);
        var names = permit.EnumerateArray().Select(n => n.GetString()!).ToArray();
        if (legacyInit)
        {
            _initialized = true;
            string? requested = Field(args, "protocolVersion");
            return Success(key, new
            {
                protocolVersion = Legacy.Contains(requested) ? requested : Legacy[0],
                capabilities = Capabilities,
                serverInfo = Identity
            });
        }

        var result = new Dictionary<string, object>();
        if (modern) result["resultType"] = "complete";
        switch (method)
        {
            case "server/discover" when modern:
                result["supportedVersions"] = Supported;
                result["capabilities"] = Capabilities;
                result["_meta"] = new Dictionary<string, object> { [ServerKey] = Identity };
                break;
            case "ping": break;
            case "tools/list":
                if (Property(args, "cursor").ValueKind != JsonValueKind.Undefined)
                    return Error(key, -32602, "No further page is available");
                result["tools"] = names.Select(Describe).ToArray();
                break;
            case "tools/call":
                string? tool = Field(args, "name");
                var input = Property(args, "arguments");
                if (tool is null || !names.Contains(tool, StringComparer.Ordinal) ||
                    input.ValueKind != JsonValueKind.Undefined &&
                    (input.ValueKind != JsonValueKind.Object || input.EnumerateObject().Any()))
                    return Error(key, -32602, "Select an approved tool with no arguments");
                var section = await relay.ReadAsync(tool, token).ConfigureAwait(false);
                result["content"] = new[] { new { type = "text", text = section.GetRawText() } };
                result["isError"] = false;
                break;
            default:
                return Error(key, -32601, "Method not found");
        }
        return Success(key, result);
    }

    private static bool ClientInfo(JsonElement value) =>
        !string.IsNullOrWhiteSpace(Field(value, "name")) && !string.IsNullOrWhiteSpace(Field(value, "version"));

    private static JsonElement Property(JsonElement args, string name) =>
        args.ValueKind == JsonValueKind.Object && args.TryGetProperty(name, out var item) ? item : default;

    private static string? Field(JsonElement args, string name) =>
        Property(args, name) is { ValueKind: JsonValueKind.String } value ? value.GetString() : null;

    private static object Describe(string name) => new
    {
        name,
        description = name switch
        {
            "satsonar_datasets" => "Selected dataset dimensions, observation coverage and measurement direction.",
            "satsonar_studies" => "Verified map statistics from the approved project snapshot.",
            "satsonar_series" => "Approved point samples in millimetres on the included observation dates.",
            _ => throw new InvalidDataException("Unknown snapshot section.")
        },
        inputSchema = new { type = "object", properties = new { }, additionalProperties = false },
        annotations = new { readOnlyHint = true, destructiveHint = false, idempotentHint = true, openWorldHint = false }
    };

    private static object Success(object? id, object result) => new { jsonrpc = "2.0", id, result };
    private static object Error(object? id, int code, string message, object? data = null) =>
        new { jsonrpc = "2.0", id, error = new { code, message, data } };
}
