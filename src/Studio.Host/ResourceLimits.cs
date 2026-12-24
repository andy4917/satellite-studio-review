using Studio.Backend;
using Studio.Gis;
using Studio.MintPy;
using Studio.Raster;
using Studio.Regions;
using Studio.Science;
using Studio.Slope;

namespace Studio.Host;

/// <summary>Discover resource limits from the same definitions enforced by each module.</summary>
internal sealed record ResourceLimits(
    int EngineTimeoutSeconds, int MaximumEngineTimeoutSeconds,
    int RequestCharacters, int PendingRequests, int QueuedJobs,
    long RasterArrayBytes, long TargetBlockBytes, int PreviewCells, int PreviewWindows, int GeoTiffWindowCells,
    int ProfilePoints, int ProfileSamples,
    int VelocityMapCells, int DisplacementMapCells, int SlopeCells, int SlopeSamples, int SlopeDates,
    int RegionMaxK)
{
    internal static ResourceLimits Read(Session session) => new(
        session.EngineTimeoutSeconds, MintPyEngine.MaxTimeoutSeconds,
        Protocol.MaxLineLength, Protocol.MaxPending, Jobs.MaxQueued,
        RasterLimits.DefaultBytes, RasterLimits.BlockBytes, RasterLimits.PreviewCells, RasterLimits.PreviewWindows, GeoRaster.MaxWindowPixels,
        Datasets.MaximumProfilePoints, Datasets.MaximumProfileSamples,
        MapBuilder.MaxCells(Measure.Velocity), MapBuilder.MaxCells(Measure.Change),
        SlopeAnalysis.MaxSelectedCells, SlopeAnalysis.MaxSamples, SlopeAnalysis.MaxDates, Skater.MaximumK);
}
