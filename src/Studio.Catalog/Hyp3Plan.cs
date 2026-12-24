using System.Globalization;
using System.Security.Cryptography;
using System.Text.Json;
using System.Text.RegularExpressions;

namespace Studio.Catalog;

public sealed record Hyp3Selection(SbasPair[] Pairs);

public sealed record Hyp3Options(string Looks = "20x4", bool ApplyWaterMask = false, bool IncludeGeometry = false,
    bool IncludeLosDisplacement = false, bool IncludeDisplacementMaps = false,
    bool IncludeWrappedPhase = false, decimal PhaseFilter = 0.6m);

/// <summary>One native HyP3 request. An ordered burst mosaic occupies one slot in the batch.</summary>
public sealed record Hyp3Plan(string JobType, string[] Reference, string[] Secondary, Hyp3Options Options)
{
    public const string Slc = "INSAR_GAMMA";
    public const string Burst = "INSAR_ISCE_BURST";
    public const string Mosaic = "INSAR_ISCE_MULTI_BURST";

    public static Hyp3Plan[] Build(SbasStacks stacks, Hyp3Selection[] jobs, Hyp3Options options,
        CancellationToken token)
    {
        ArgumentNullException.ThrowIfNull(jobs);
        ArgumentNullException.ThrowIfNull(options);
        if (jobs.Length is 0 or > 200)
            throw Invalid("Choose between 1 and 200 jobs per HyP3 request.");
        if (options.Looks is not ("20x4" or "10x2" or "5x1") || options.PhaseFilter is < 0 or > 1)
            throw Invalid("Check multilooking and the phase filter.");
        var selected = new HashSet<(string, string)>();
        var result = new List<Hyp3Plan>();
        foreach (var job in jobs)
        {
            token.ThrowIfCancellationRequested();
            if (job?.Pairs is null || job.Pairs.Length is 0 or > 15)
                throw Invalid("Choose one SLC pair or up to 15 adjacent burst pairs.");
            var group = job.Pairs.Select(p => stacks.Resolve(p, token)).ToArray();
            var first = group[0];
            bool slc = first.First.Product == CatalogProduct.Sentinel1Slc;
            if (slc && (group.Length != 1 || options.Looks == "5x1"))
                throw Invalid("Full-scene InSAR uses one pair and either 20x4 or 10x2 looks.");
            if (!slc && (options.IncludeGeometry || options.IncludeLosDisplacement || options.IncludeDisplacementMaps
                    || options.IncludeWrappedPhase || options.PhaseFilter != 0.6m))
                throw Invalid("These full-scene processing switches are unavailable for burst processing.");
            foreach (var (a, b, channel) in group)
            {
                if (channel != first.Channel || a.RelativeOrbit != first.First.RelativeOrbit ||
                    a.Direction != first.First.Direction || a.Product != first.First.Product ||
                    Math.Abs((a.Acquired - first.First.Acquired).TotalSeconds) > 90 ||
                    Math.Abs((b.Acquired - first.Second.Acquired).TotalSeconds) > 90)
                    throw Invalid("All bursts in a mosaic must refer to the same two passes.");
                CheckGranule(a, channel);
                CheckGranule(b, channel);
                if (!selected.Add((a.SceneName, b.SceneName)))
                    throw Invalid("A selected pair appears in more than one job.");
            }
            if (group.Length > 1)
            {
                Array.Sort(group, (x, y) => string.CompareOrdinal(x.First.SceneName, y.First.SceneName));
                foreach (var swath in group.GroupBy(item => item.First.SceneName[10..13]))
                {
                    int? last = null;
                    foreach (var item in swath)
                    {
                        int id = int.Parse(item.First.SceneName.AsSpan(3, 6), CultureInfo.InvariantCulture);
                        if (last is { } previous && id != previous + 1)
                            throw Invalid("Burst IDs in each subswath must be consecutive.");
                        last = id;
                    }
                }
            }
            result.Add(new(slc ? Slc : group.Length == 1 ? Burst : Mosaic,
                group.Select(item => item.First.SceneName).ToArray(),
                group.Select(item => item.Second.SceneName).ToArray(), options));
        }
        return result.ToArray();
    }

    private static void CheckGranule(CatalogScene scene, Polarization channel)
    {
        string name = scene.SceneName;
        if (scene.Product == CatalogProduct.Sentinel1Slc)
        {
            if (name.Length != 67 || !Regex.IsMatch(name, @"^S1[ABCD]_IW_SLC__1S[SD][VH]_[0-9]{8}T[0-9]{6}_[0-9]{8}T[0-9]{6}_[0-9]{6}_[0-9A-F]{6}_[0-9A-F]{4}\z")
                || name[15] != channel.ToString()[0])
                throw Invalid("The SLC granule or channel is not supported by HyP3.");
        }
        else if (name.Length != 43 || !Regex.IsMatch(name, @"^S1_[0-9]{6}_IW[123]_[0-9]{8}T[0-9]{6}_(VV|HH)_[0-9A-F]{4}-BURST\z")
            || name[30..32] != channel.ToString()
            || scene.FullBurstId is not { } full || full.IndexOf('_') is not (>= 1 and <= 3)
            || !int.TryParse(full.AsSpan(0, full.IndexOf('_')), NumberStyles.None, CultureInfo.InvariantCulture, out int orbit)
            || scene.RelativeOrbit != orbit || full[(full.IndexOf('_') + 1)..] != name[3..13])
            throw Invalid("The burst granule does not match its channel or full burst ID.");
    }

    private static CatalogException Invalid(string message) => new(CatalogError.InvalidCriteria, message);

    public Dictionary<string, object> Parameters()
    {
        var value = new Dictionary<string, object>
        {
            ["looks"] = Options.Looks,
            ["apply_water_mask"] = Options.ApplyWaterMask
        };
        if (JobType == Mosaic)
        {
            value["reference"] = Reference;
            value["secondary"] = Secondary;
        }
        else
        {
            value["granules"] = new[] { Reference[0], Secondary[0] };
            if (JobType == Slc)
            {
                value["include_look_vectors"] = Options.IncludeGeometry;
                value["include_inc_map"] = Options.IncludeGeometry;
                value["include_dem"] = Options.IncludeGeometry;
                value["include_los_displacement"] = Options.IncludeLosDisplacement;
                value["include_displacement_maps"] = Options.IncludeDisplacementMaps;
                value["include_wrapped_phase"] = Options.IncludeWrappedPhase;
                value["phase_filter_parameter"] = Options.PhaseFilter;
            }
        }
        return value;
    }

    public string Identity() => Identity(JobType, JsonSerializer.SerializeToElement(Parameters()));

    public static string Identity(string type, JsonElement parameters)
    {
        string[] Names(string key) => parameters.GetProperty(key).EnumerateArray()
            .Select(p => p.GetString() ?? throw new JsonException()).Order(StringComparer.Ordinal).ToArray();
        var names = type == Mosaic ? Names("reference").Concat(Names("secondary")).Order(StringComparer.Ordinal).ToArray()
            : Names("granules");
        var looks = parameters.TryGetProperty("looks", out var l) ? l.GetString() : "20x4";
        bool Flag(string key) => parameters.TryGetProperty(key, out var f) && f.GetBoolean();
        var phase = parameters.TryGetProperty("phase_filter_parameter", out var v) ? v.GetDecimal() : 0.6m;
        var canonical = new
        {
            type,
            names,
            looks,
            water = Flag("apply_water_mask"),
            dem = Flag("include_dem"),
            incidence = Flag("include_inc_map"),
            vectors = Flag("include_look_vectors"),
            los = Flag("include_los_displacement"),
            displacement = Flag("include_displacement_maps"),
            wrapped = Flag("include_wrapped_phase"),
            phase = phase.ToString("G29", CultureInfo.InvariantCulture)
        };
        return Convert.ToHexStringLower(SHA256.HashData(JsonSerializer.SerializeToUtf8Bytes(canonical)));
    }

    public decimal Cost(JsonElement table)
    {
        var definition = table.GetProperty(JobType);
        if (definition.TryGetProperty("cost", out var cost)) return CostValue(cost);
        var current = definition.GetProperty("cost_table");
        var keys = definition.GetProperty("cost_parameters");
        if (keys.GetArrayLength() == 0) throw new JsonException();
        foreach (var k in keys.EnumerateArray())
        {
            var key = k.GetString() switch
            {
                "looks" => Options.Looks,
                "reference" when JobType == Mosaic => Reference.Length.ToString(CultureInfo.InvariantCulture),
                _ => throw new CatalogException(CatalogError.InvalidResponse, "A new cost factor requires review.")
            };
            current = current.GetProperty(key);
        }
        return CostValue(current);
    }

    private static decimal CostValue(JsonElement value) =>
        value.TryGetDecimal(out var cost) && cost >= 0 ? cost : throw new JsonException();
}
