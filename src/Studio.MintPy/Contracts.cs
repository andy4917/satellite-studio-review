namespace Studio.MintPy;

public sealed record EngineInfo(string PythonVersion, string MintPyVersion, string GdalVersion,
    string ProjVersion, bool CoordinateTransform, bool GeoTiffReadWrite);

public sealed record EngineProgress(string Stage, string Message);

public sealed record EngineResult(
    string Folder, IReadOnlyList<string> Outputs, string LogPath, string EngineVersion);

public sealed record HyP3Inspection(
    bool Ready, int PairCount, IReadOnlyList<string> Dates, string? Orbit,
    int Width, int Height, string Fingerprint, IReadOnlyList<string> Issues, HyP3Details Details);

public sealed record NisarInspection(
    string Kind, int FileCount, IReadOnlyList<string> Dates, int Width, int Height,
    bool TimeSeriesReady, string Fingerprint, NisarDetails Details);

/// <summary>Zero-based location on the inspected common lattice, before selecting the requested area.</summary>
public sealed record ReferencePixel(int Row, int Column)
{
    public static int? Local(int index, int offset, int extent) =>
        offset >= 0 && index >= offset && index - offset < extent ? index - offset : null;
}
public sealed record HyP3Request(
    string InputDirectory, string OutputRoot, string? ExpectedFingerprint = null,
    ReferencePixel? ReferencePixel = null, DateOnly? ReferenceDate = null,
    GeoBounds? Area = null, double MemoryGb = 4, ProcessingStep LastStep = ProcessingStep.Velocity,
    HyP3Settings? Settings = null, IReadOnlyList<AuxiliaryFile>? ResumeFiles = null);

public sealed record GeoBounds(double West, double South, double East, double North);

public sealed record GunwRequest(
    IReadOnlyList<string> Files, string DemFile, GeoBounds Area, string OutputRoot,
    bool EllipsoidConfirmed, bool Ionosphere = false, bool Troposphere = false, bool Tides = false,
    bool DemError = false, string? ExpectedFingerprint = null, string? ExpectedDemSha256 = null,
    double MemoryGb = 4, ProcessingStep LastStep = ProcessingStep.Velocity,
    IReadOnlyList<AuxiliaryFile>? ResumeFiles = null);

public sealed record Sme2Request(
    IReadOnlyList<string> Files, string OutputRoot, GeoBounds? Area = null,
    bool QualityOnly = true, string? ExpectedFingerprint = null);

public sealed class MintPyException(
    string code, string message, int? exitCode = null, string? logPath = null, Exception? inner = null)
    : Exception(message, inner)
{
    public string Code { get; } = code;
    public int? ExitCode { get; } = exitCode;
    public string? LogPath { get; } = logPath;
}
