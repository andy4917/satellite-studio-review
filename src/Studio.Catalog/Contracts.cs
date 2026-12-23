using System.Net;
using System.Text.Json.Serialization;

namespace Studio.Catalog;

public enum CatalogProduct { Sentinel1Slc, Sentinel1Burst, NisarGunw, NisarSme2 }
public enum OrbitDirection { Ascending, Descending }
public enum Polarization { VV, VH, HH, HV, VV_VH, HH_HV }

/// <summary>WGS84 longitude, latitude in degrees. Start and End are inclusive UTC dates.</summary>
public sealed record CatalogQuery(
    [property: JsonRequired] CatalogProduct Product,
    string Area,
    DateOnly Start,
    DateOnly End,
    int Limit = 500,
    int? RelativeOrbit = null,
    OrbitDirection? Direction = null,
    Polarization? Polarization = null);

/// <summary>Only stack responses carry baselines tied to a common ASF reference scene.</summary>
public sealed record CatalogScene(
    string Id,
    string SceneName,
    [property: JsonRequired] CatalogProduct Product,
    DateTimeOffset Acquired,
    int? RelativeOrbit,
    OrbitDirection? Direction,
    string? Polarization,
    string? BeamMode,
    string FootprintWkt,
    int? Frame = null,
    string? FullBurstId = null,
    double? TemporalBaselineDays = null,
    double? PerpendicularBaselineMetres = null,
    string? BaselineReference = null,
    long? SizeBytes = null,
    string? Platform = null,
    string? FileName = null,
    string? CollectionName = null);

public enum ExclusionReason
{
    Duplicate, OutsideDates, OutsideArea, DifferentTrack, DifferentDirection,
    DifferentBeamMode, DifferentBurst, PolarizationMismatch, MissingBaseline, UnsupportedProduct
}

public sealed record CatalogExclusion(string Id, ExclusionReason Reason);

/// <summary>Limited means the response hit a cap and may not include all matching observations.</summary>
public sealed record CatalogResult(
    IReadOnlyList<CatalogScene> Scenes,
    IReadOnlyList<CatalogExclusion> Excluded,
    bool Limited,
    int ProviderCount);

public sealed record PairCriteria(
    [property: JsonRequired] Polarization Channel, double MaxDays, double MaxMetres, bool RequireOverlap = false);

/// <summary>Metadata-based candidate only. No processing has been submitted or authorized.</summary>
public sealed record PairCandidate(
    string ReferenceId, string SecondaryId, double Days, double Metres, bool Overlap, Polarization Channel);

public sealed record PairRejections(
    int Incompatible, int SameDay, int TemporalLimit, int PerpendicularLimit, int NoOverlap);

public sealed record PairPlan(
    IReadOnlyList<PairCandidate> Pairs,
    IReadOnlyList<IReadOnlyList<string>> Components,
    IReadOnlyList<string> Isolated,
    IReadOnlyList<CatalogExclusion> Excluded,
    PairRejections Rejected)
{
    /// <summary>Connectivity of the selected channel's usable scenes, including isolated nodes.</summary>
    public bool IsConnected => Pairs.Count > 0 && Components.Count == 1;
}

public enum CatalogError
{
    InvalidQuery, UnsupportedProduct, InvalidCriteria, InvalidResponse,
    SizeLimit, HttpError, NetworkError, Timeout
}

public sealed class CatalogException(
    CatalogError code, string message, HttpStatusCode? statusCode = null) : Exception(message)
{
    public CatalogError Code { get; } = code;
    public HttpStatusCode? StatusCode { get; } = statusCode;
}
