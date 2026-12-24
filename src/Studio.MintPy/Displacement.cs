namespace Studio.MintPy;

public sealed partial class MintPyEngine
{
    private static readonly string[] RequiredProducts = ["timeseries.h5", "velocity.h5", "validation.json"];
    private static readonly string[] OptionalProducts =
    [
        "temporalCoherence.h5", "maskTempCoh.h5", "numInvIfgram.h5",
        "corrections.json", "correction_velocity_change.tif", "displacement.he5",
        "timeseries_before_corrections.h5", "timeseries_before_dem_error.h5", "demErr.h5",
        "ion.h5", "inputs/ERA5.h5", "inputs/SET.h5"
    ];

    public static bool IsDisplacementProduct(string path) =>
        RequiredProducts.Contains(path, StringComparer.Ordinal) || OptionalProducts.Contains(path, StringComparer.Ordinal);

    private sealed record Displacement(string EngineVersion, int Width, int Height, string[] Dates,
        bool Loaded, bool HasVelocity, bool HasTimeSeries, int? RefRow, int? RefColumn, string? RefDate,
        int RowOffset, int ColumnOffset);

    private string OutputRoot(string path, string? inputDirectory = null)
    {
        var output = LocalPaths.Absolute(path);
        if (LocalPaths.Within(output, Path.GetDirectoryName(_python)!))
            throw new ArgumentException("The output root cannot be inside the engine installation.");
        if (inputDirectory is not null && LocalPaths.Within(output, inputDirectory))
            throw new ArgumentException("Choose an output root outside the input directory.");
        return output;
    }

    private static EngineResult DisplacementResult(RunFiles run, Displacement data,
        IReadOnlyList<string> dates, int? width = null, int? height = null)
    {
        if (!data.HasVelocity || !data.HasTimeSeries || data.Width <= 0 || data.Height <= 0 ||
            (width.HasValue && width.Value != data.Width) || (height.HasValue && height.Value != data.Height) ||
            !dates.Select(day => day.Replace("-", "")).SequenceEqual(data.Dates))
            throw new MintPyException("invalid_output",
                "MintPy did not return finite displacement on the requested acquisition dates and grid.", 0, run.LogPath);
        return run.Result(data.EngineVersion, RequiredProducts, OptionalProducts);
    }
}
