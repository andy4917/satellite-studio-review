using System.Text.Json;
using System.Text.Json.Nodes;
using System.Text.Json.Schema;
using Studio.Backend;
using Studio.Slope;

namespace Studio.Host;

/// <summary>One draft 2020-12 document validates requests, replies and failures.</summary>
internal static class Schema
{
    public static string Export()
    {
        var types = new JsonObject();
        var envelopes = new JsonArray();
        var options = StudioJson.Options;
        options.MakeReadOnly(populateMissingResolver: true);
        var exporter = new JsonSchemaExporterOptions
        {
            TreatNullObliviousAsNonNullable = true,
            TransformSchemaNode = (context, node) =>
            {
                // Array element nullability is lost at runtime. A valid slope may still have missing interior samples.
                if (context.TypeInfo.Type == typeof(SlopeSample[]))
                    node["items"]!["type"] = new JsonArray("object", "null");
                return node;
            }
        };

        JsonObject Reference(Type type)
        {
            string key = type.IsArray ? type.GetElementType()!.Name + "List" : type.Name;
            if (!types.ContainsKey(key))
            {
                var contract = options.GetJsonSchemaAsNode(type, exporter);
                QualifyReferences(contract, "#/$defs/" + key);
                types[key] = contract;
            }
            return new JsonObject { ["$ref"] = "#/$defs/" + key };
        }

        foreach (var (name, definition) in Operations.Methods.OrderBy(entry => entry.Key, StringComparer.Ordinal))
        {
            envelopes.Add(Envelope(name, "params", Reference(definition.Input)));
            envelopes.Add(Envelope(name, "result", Reference(definition.Output)));
        }
        envelopes.Add(Envelope(null, "error", Reference(typeof(Failure))));
        var root = new JsonObject
        {
            ["$schema"] = "https://json-schema.org/draft/2020-12/schema",
            ["title"] = $"SatSonar local API v{Operations.Version}",
            ["$defs"] = types,
            ["oneOf"] = envelopes
        };
        return root.ToJsonString(new JsonSerializerOptions { WriteIndented = true });
    }

    private static JsonObject Envelope(string? method, string member, JsonObject payload)
    {
        var fields = new JsonObject
        {
            ["version"] = new JsonObject { ["const"] = Operations.Version },
            ["id"] = method is null
                ? new JsonObject { ["type"] = new JsonArray("string", "null") }
                : new JsonObject { ["type"] = "string", ["minLength"] = 1, ["maxLength"] = 96, ["pattern"] = @"^\S+$" },
            ["method"] = method is null
                ? new JsonObject { ["type"] = new JsonArray("string", "null") }
                : new JsonObject { ["const"] = method }
        };
        if (member != "params") fields["ok"] = new JsonObject { ["const"] = member == "result" };
        fields[member] = payload;
        return new JsonObject
        {
            ["type"] = "object",
            ["additionalProperties"] = false,
            ["required"] = new JsonArray(fields.Select(p => (JsonNode?)JsonValue.Create(p.Key)).ToArray()),
            ["properties"] = fields
        };
    }

    private static void QualifyReferences(JsonNode? node, string prefix)
    {
        if (node is JsonObject obj)
        {
            if (obj["$ref"] is JsonValue value && value.GetValue<string>() is { } address && address.StartsWith('#'))
                obj["$ref"] = prefix + address[1..];
            foreach (var property in obj) QualifyReferences(property.Value, prefix);
        }
        else if (node is JsonArray array)
            foreach (var child in array) QualifyReferences(child, prefix);
    }
}
