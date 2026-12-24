using Studio.Raster;
using Studio.Science;

namespace Studio.Backend;

public enum TerrainMovement { Auto, ColorOnly, Components, SignedLift }
public enum RasterQuantity { Auto, Millimetres, Centimetres, Metres, MillimetresPerYear, CentimetresPerYear, MetresPerYear }

public sealed record TerrainDisplay(double HeightScale = 1, double DisplacementScale = 1,
    TerrainMovement Movement = TerrainMovement.Auto);
public sealed record TerrainMotion(Guid ProjectId, Guid DatasetId, Period Period,
    StudyReference? RelativeTo = null, Guid? EastDatasetId = null);
public sealed record TerrainVelocity(VelocityInput Input, SourceFingerprint[] Sources, int? ConfirmedEpsg = null);
public sealed record TerrainBand(string Path, string SourceVersion, RasterQuantity Quantity = RasterQuantity.Auto);
public sealed record TerrainSettings(TerrainInput Source, RasterWindow? Window = null, TerrainMotion? Motion = null,
    TerrainVelocity? Velocity = null, TerrainBand? Band = null, TerrainSampling Sampling = TerrainSampling.Bilinear,
    int Budget = 16384, TerrainDisplay? Display = null);
public sealed record TerrainRequest(Guid ProjectId, Guid JobId, TerrainSettings Settings);
public sealed record TerrainLookup(Guid ProjectId, Guid JobId, int Index = 0);

public sealed record TerrainOverlay(string Component, string PositiveDirection, string Unit,
    DateOnly? Start, DateOnly? End, Period? Period, StudyReference? RelativeTo,
    Dataset? Input, Dataset? EastInput, string[] SourceVersions, double? CoherenceThreshold = null, int? ConfirmedEpsg = null);
public sealed record TerrainFrame(int Epsg, double OriginXMetres, double OriginYMetres, double MetresPerUnit,
    bool LocalProjection);
public sealed record TerrainStats(int Vertices, int Triangles, int Isolated, int MissingElevations,
    int MissingObservations, int InterruptedPatches, double MinimumHeight, double MaximumHeight,
    double? MinimumValue, double? MaximumValue);
public sealed record TerrainReport(int Schema, TerrainInfo Source, TerrainOverlay? Overlay, RasterGrid Grid,
    RasterWindow Window, TerrainSampling Sampling, int Stride, int SampleRows, int SampleColumns,
    TerrainFrame Frame, TerrainDisplay Display, TerrainStats Stats, int Parts);

/// <summary>Flat xyz and triangle triples. Triangle and isolated vertex references are zero-based global indices.</summary>
public sealed record TerrainPart(int Index, int FirstVertex, int FirstTriangle, int FirstIsolated, int[] Rows,
    int[] Columns, double[] XyzMetres, double[] ElevationMetres, double[]? Values, double[]? EastValues,
    int[] Triangles, int[] Isolated);
public sealed record TerrainMesh(TerrainReport Report, TerrainPart Data);
