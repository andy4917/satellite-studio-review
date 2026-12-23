namespace Studio.Catalog;

internal static class SceneRules
{
    internal static bool IsSentinel(CatalogProduct product) =>
        product is CatalogProduct.Sentinel1Slc or CatalogProduct.Sentinel1Burst;

    internal static (string Dataset, string Level) Product(CatalogProduct product) => product switch
    {
        CatalogProduct.Sentinel1Slc => ("SENTINEL-1", "SLC"),
        CatalogProduct.Sentinel1Burst => ("SLC-BURST", "BURST"),
        CatalogProduct.NisarGunw => ("NISAR", "GUNW"),
        CatalogProduct.NisarSme2 => ("NISAR", "SME2"),
        _ => throw new CatalogException(CatalogError.UnsupportedProduct, "Unsupported ASF product.")
    };

    internal static string[] Modes(CatalogProduct product, Polarization? selection)
    {
        if (selection is null)
            return [];
        if (!IsSentinel(product))
            throw new CatalogException(CatalogError.InvalidQuery,
                "NISAR main- and side-band polarization filters are different from Sentinel-1 channels.");

        // ASF matches complete SLC polarization modes, but distributes one channel per burst.
        bool burst = product == CatalogProduct.Sentinel1Burst;
        var channel = selection.Value.ToString();
        return selection.Value switch
        {
            Polarization.VV or Polarization.VH => burst ? [channel] : [channel, "VV+VH"],
            Polarization.HH or Polarization.HV => burst ? [channel] : [channel, "HH+HV"],
            Polarization.VV_VH => burst ? ["VV", "VH"] : ["VV+VH"],
            Polarization.HH_HV => burst ? ["HH", "HV"] : ["HH+HV"],
            _ => throw new CatalogException(CatalogError.InvalidQuery, "Unknown Sentinel-1 polarization.")
        };
    }

    internal static ExclusionReason? MissingMetadata(CatalogScene scene)
    {
        if (scene.RelativeOrbit is not > 0)
            return ExclusionReason.DifferentTrack;
        if (scene.Direction is not { } direction || !Enum.IsDefined(direction))
            return ExclusionReason.DifferentDirection;
        if (string.IsNullOrWhiteSpace(scene.BeamMode))
            return ExclusionReason.DifferentBeamMode;
        if (scene.Product == CatalogProduct.Sentinel1Burst && string.IsNullOrWhiteSpace(scene.FullBurstId))
            return ExclusionReason.DifferentBurst;
        if (scene.Polarization is not ("VV" or "VH" or "HH" or "HV") &&
            !(scene.Product == CatalogProduct.Sentinel1Slc && scene.Polarization is "VV+VH" or "HH+HV"))
            return ExclusionReason.PolarizationMismatch;
        return null;
    }

    internal static ExclusionReason? Incompatible(CatalogScene seed, CatalogScene candidate)
    {
        if (candidate.Product != seed.Product)
            return ExclusionReason.UnsupportedProduct;
        if (candidate.RelativeOrbit != seed.RelativeOrbit)
            return ExclusionReason.DifferentTrack;
        if (candidate.Direction != seed.Direction)
            return ExclusionReason.DifferentDirection;
        if (candidate.BeamMode != seed.BeamMode)
            return ExclusionReason.DifferentBeamMode;
        if (seed.Product == CatalogProduct.Sentinel1Burst && candidate.FullBurstId != seed.FullBurstId)
            return ExclusionReason.DifferentBurst;
        return null;
    }

    internal static bool HasBaseline(CatalogScene scene) =>
        !string.IsNullOrWhiteSpace(scene.BaselineReference) &&
        scene.TemporalBaselineDays is { } days && double.IsFinite(days) &&
        scene.PerpendicularBaselineMetres is { } metres && double.IsFinite(metres);
}
