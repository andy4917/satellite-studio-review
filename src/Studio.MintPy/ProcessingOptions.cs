using System.Globalization;
using System.Text;

namespace Studio.MintPy;

public enum ProcessingStep { LoadData, Velocity, HdfEos5 }
public enum InversionMask { None, Coherence, ConnectComponent }
public enum PhaseWeight { Variance, Fisher, Coherence, Uniform }
public enum PhaseUnwrap { None, Bridging, Closure, BridgingClosure }
public enum PhaseRamp { None, Linear, Quadratic }
public enum Atmosphere { None, HeightCorrelation, LocalEra5 }

public sealed record AuxiliaryFile(string Path, string Sha256);
public sealed record HyP3Settings(
    double? PairCoherence = null, bool KeepTree = true,
    InversionMask Mask = InversionMask.None, double MaskThreshold = 0.4, double MinimumTemporalCoherence = 0.7,
    PhaseWeight Weight = PhaseWeight.Variance, int MinimumRedundancy = 1,
    PhaseUnwrap Unwrapping = PhaseUnwrap.None, int MinimumComponentArea = 2500,
    int ClosureSamples = 100, int BridgeRadius = 50,
    Atmosphere Troposphere = Atmosphere.None, int HeightOrder = 1, int HeightLooks = 8, double HeightCorrelation = 0,
    PhaseRamp Deramp = PhaseRamp.None, bool DemError = false, int DemOrder = 2,
    double ReferenceCoherence = 0.85, bool Tides = false,
    AuxiliaryFile? IonosphereStack = null, AuxiliaryFile[]? Weather = null);

public sealed record CoverageArea(int Epsg, double Left, double Bottom, double Right, double Top,
    GeoBounds Geographic);
public sealed record PairEvidence(string Product, string? First, string? Second, double? Baseline);
public sealed record HyP3Details(string GridStatus, CoverageArea? CommonArea, int NetworkComponents,
    int ComponentPairs, bool HasIncidence, bool HasAzimuth, PairEvidence[] Pairs);
public sealed record NisarDetails(string Track, string Frame, string Orbit, CoverageArea Coverage,
    bool HasRecommendedFlags, string[] Corrections);

public sealed partial class MintPyEngine
{
    private static void CheckSettings(double memoryGb, ProcessingStep lastStep)
    {
        if (!double.IsFinite(memoryGb) || memoryGb is < 0.5 or > 64 || !Enum.IsDefined(lastStep))
            throw new ArgumentException("Select 0.5 to 64 GB and a supported final processing step.");
    }

    private static string EndStep(ProcessingStep step) => step switch
    {
        ProcessingStep.LoadData => "load_data",
        ProcessingStep.Velocity => "velocity",
        ProcessingStep.HdfEos5 => "hdfeos5",
        _ => throw new ArgumentException("Unsupported processing step.")
    };

    private static void CheckSettings(HyP3Request job, HyP3Inspection input)
    {
        CheckSettings(job.MemoryGb, job.LastStep);
        if (job.Area is not null) Bounds(job.Area);
        var settings = job.Settings;
        if (settings is null) return;
        static bool Unit(double n) => n >= 0 && n <= 1;
        if (!Unit(settings.PairCoherence ?? 0) || !Unit(settings.MaskThreshold) ||
            !Unit(settings.MinimumTemporalCoherence) || !Unit(settings.HeightCorrelation) ||
            !Unit(settings.ReferenceCoherence) || settings.MinimumRedundancy is < 1 or > 1000 ||
            settings.MinimumComponentArea is < 1 or > 10_000_000 ||
            settings.ClosureSamples is < 2 or > 100_000 || settings.BridgeRadius is < 1 or > 10_000 ||
            settings.HeightOrder is < 1 or > 3 || settings.HeightLooks is < 1 or > 100 ||
            settings.DemOrder is < 1 or > 5)
            throw new ArgumentException("Invalid MintPy thresholds, polynomial order or sample count.");
        if ((settings.Mask == InversionMask.ConnectComponent || settings.Unwrapping != PhaseUnwrap.None) &&
            input.Details?.ComponentPairs != input.PairCount)
            throw new MintPyException("missing_components", "This setting requires connected-component labels for every pair.");
        if (settings.DemError && input.Dates.Count <= settings.DemOrder + 2)
            throw new MintPyException("insufficient_dates", "The selected DEM residual model needs more acquisition dates.");
        if ((settings.Tides || settings.Troposphere != Atmosphere.None || settings.DemError) &&
            input.Details?.HasIncidence != true)
            throw new MintPyException("missing_geometry", "Selected corrections require an incidence layer.");
        if (settings.Tides && input.Details?.HasAzimuth != true)
            throw new MintPyException("missing_geometry", "Tidal correction requires an azimuth layer.");
        if (settings.Troposphere == Atmosphere.LocalEra5)
        {
            if (settings.Weather is not { Length: > 0 } || settings.Weather.Length != input.Dates.Count)
                throw new MintPyException("missing_weather", "Supply one local ERA5 GRIB file for every acquisition.");
            var remaining = input.Dates.ToHashSet(StringComparer.Ordinal);
            foreach (var weather in settings.Weather)
            {
                ArgumentNullException.ThrowIfNull(weather);
                var name = Path.GetFileName(LocalPaths.Absolute(weather.Path));
                var match = System.Text.RegularExpressions.Regex.Match(name, @"^ERA5_(?:[A-Z0-9_]+_)?([0-9]{8})_[0-9]{2}\.grb$");
                if (!match.Success || !remaining.Remove(match.Groups[1].Value))
                    throw new MintPyException("missing_weather", "The ERA5 dates must match the checked acquisition dates.");
            }
        }
        else if (settings.Weather is not null)
            throw new ArgumentException("Weather files require local ERA5 correction.");
    }

    private static void WriteSettings(StringBuilder config, HyP3Request job)
    {
        var c = job.Settings ?? new();
        void Set(string key, object value) => config.Append("mintpy.").Append(key).Append(" = ")
            .AppendLine(value is bool b ? (b ? "yes" : "no") : Convert.ToString(value, CultureInfo.InvariantCulture));
        Set("compute.maxMemory", job.MemoryGb);
        Set("save.hdfEos5", job.LastStep == ProcessingStep.HdfEos5);
        Set("save.kmz", false);
        Set("network.coherenceBased", c.PairCoherence.HasValue);
        if (c.PairCoherence is double threshold) Set("network.minCoherence", threshold);
        Set("network.keepMinSpanTree", c.KeepTree);
        Set("networkInversion.maskDataset", c.Mask switch
        {
            InversionMask.None => "no",
            InversionMask.Coherence => "coherence",
            InversionMask.ConnectComponent => "connectComponent",
            _ => throw new ArgumentException("Invalid mask selection.")
        });
        Set("networkInversion.maskThreshold", c.MaskThreshold);
        Set("networkInversion.minTempCoh", c.MinimumTemporalCoherence);
        Set("networkInversion.minRedundancy", c.MinimumRedundancy);
        Set("networkInversion.weightFunc", c.Weight switch
        {
            PhaseWeight.Variance => "var",
            PhaseWeight.Fisher => "fim",
            PhaseWeight.Coherence => "coh",
            PhaseWeight.Uniform => "no",
            _ => throw new ArgumentException("Invalid phase weights.")
        });
        Set("unwrapError.method", c.Unwrapping switch
        {
            PhaseUnwrap.None => "no",
            PhaseUnwrap.Bridging => "bridging",
            PhaseUnwrap.Closure => "phase_closure",
            PhaseUnwrap.BridgingClosure => "bridging+phase_closure",
            _ => throw new ArgumentException("Invalid unwrapping method.")
        });
        Set("unwrapError.connCompMinArea", c.MinimumComponentArea);
        Set("unwrapError.numSample", c.ClosureSamples);
        Set("unwrapError.bridgePtsRadius", c.BridgeRadius);
        Set("troposphericDelay.method", c.Troposphere switch
        {
            Atmosphere.None => "no",
            Atmosphere.HeightCorrelation => "height_correlation",
            Atmosphere.LocalEra5 => "pyaps",
            _ => throw new ArgumentException("Invalid tropospheric correction.")
        });
        if (c.Troposphere == Atmosphere.LocalEra5)
        {
            Set("troposphericDelay.weatherModel", "ERA5");
            Set("troposphericDelay.weatherDir", "weather");
        }
        Set("troposphericDelay.polyOrder", c.HeightOrder);
        Set("troposphericDelay.looks", c.HeightLooks);
        Set("troposphericDelay.minCorrelation", c.HeightCorrelation);
        Set("deramp", c.Deramp switch
        {
            PhaseRamp.None => "no",
            PhaseRamp.Linear => "linear",
            PhaseRamp.Quadratic => "quadratic",
            _ => throw new ArgumentException("Invalid phase ramp.")
        });
        Set("topographicResidual", c.DemError);
        Set("topographicResidual.polyOrder", c.DemOrder);
        Set("ionosphericDelay.method", c.IonosphereStack is null ? "no" : "split_spectrum");
        Set("reference.minCoherence", c.ReferenceCoherence);
        Set("solidEarthTides", c.Tides);
    }
}
