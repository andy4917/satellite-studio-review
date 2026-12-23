using Studio.Gis;
using Studio.Raster;

namespace Studio.Slope;

/// <summary>Only reads the selected cells. ValuesMeters is already normalized by Studio.Raster.</summary>
internal sealed class MotionSource
{
    private readonly RasterSeries source;
    private readonly RasterSeries? east;
    private readonly SlopeOptions options;
    private readonly int referenceOffset;
    internal DateOnly ReferenceDate { get; }

    internal MotionSource(RasterSeries source, RasterSeries? east, SlopeOptions options)
    {
        this.source = source;
        this.east = east;
        this.options = options;
        CheckSeries(source);
        if (source.Dates.Length > SlopeAnalysis.MaxDates)
            throw new ArgumentOutOfRangeException(nameof(source), $"Select at most {SlopeAnalysis.MaxDates} dates.");
        for (int i = 1; i < source.Dates.Length; i++)
            if (source.Dates[i] <= source.Dates[i - 1])
                throw new ArgumentException("Acquisition dates must be unique and strictly increasing.", nameof(source));
        ReferenceDate = options.ReferenceDate ?? source.Dates[0];
        var index = Array.IndexOf(source.Dates, ReferenceDate);
        if (index < 0)
            throw new ArgumentException("The reference date must be an acquisition date.", nameof(options));
        referenceOffset = index * source.Network.Length;

        if (source.Component == "los")
        {
            if (east is not null || !options.AssumeVertical ||
                options.IncidenceDegrees.HasValue == (options.IncidenceGridDegrees is not null))
                throw new ArgumentException(
                    "LOS requires explicit zero horizontal motion and exactly one incidence angle or angle grid.", nameof(options));
            if (options.IncidenceDegrees is double degrees && Cosine(degrees) is null)
                throw new ArgumentOutOfRangeException(nameof(options), "Incidence from vertical must be in [0, 90) degrees with cosine >= 0.001.");
            if (options.IncidenceGridDegrees is { } angles && angles.Length != source.Network.Length)
                throw new ArgumentException("The incidence grid must match the entire returned raster.", nameof(options));
        }
        else if (source.Component != "up" || options.AssumeVertical || options.IncidenceDegrees is not null ||
            options.IncidenceGridDegrees is not null)
            throw new ArgumentException("Select up displacement or explicit LOS conversion. East alone has no height.", nameof(source));

        if (east is not null)
        {
            CheckSeries(east);
            if (east.Component != "east" || east.Grid != source.Grid || east.Window != source.Window ||
                east.Reference != source.Reference || !east.Dates.AsSpan().SequenceEqual(source.Dates))
                throw new ArgumentException("Paired east displacement must match the grid, window, dates and reference.", nameof(east));
        }
        var bytes = Bytes(source) + (east is null ? 0 : Bytes(east)) +
            (options.IncidenceGridDegrees?.LongLength ?? 0) * sizeof(double);
        if (bytes > SlopeAnalysis.MaxSourceBytes)
            throw new ArgumentOutOfRangeException(nameof(source), "The combined motion and incidence arrays exceed 512 MiB.");
    }

    private static long Bytes(RasterSeries series) =>
        series.ValuesMeters.LongLength * sizeof(double) + series.Network.LongLength + series.Dates.LongLength * sizeof(int);

    private static void CheckSeries(RasterSeries series)
    {
        ArgumentNullException.ThrowIfNull(series);
        if (series.Grid is not { Height: > 0, Width: > 0 } g ||
            series.Window is not { Row: >= 0, Column: >= 0 } w ||
            w.Height != g.Height || w.Width != g.Width ||
            w.Row > int.MaxValue - w.Height || w.Column > int.MaxValue - w.Width ||
            series.Dates is not { Length: > 0 } || series.Network is null || series.ValuesMeters is null ||
            series.Network.LongLength != (long)g.Width * g.Height ||
            series.ValuesMeters.LongLength != series.Network.LongLength * series.Dates.Length)
            throw new ArgumentException("Expected a matching raster window, network and date-by-row-by-column displacement cube.", nameof(series));
        if (series.SourceUnit is not ("m" or "cm" or "mm"))
            throw new ArgumentException("Source units must identify cumulative displacement in m, cm or mm.", nameof(series));
    }

    private static double? Cosine(double? degrees)
    {
        if (degrees is not (>= 0 and < 90)) return null;
        var cosine = Math.Cos(degrees.Value * (Math.PI / 180));
        return cosine >= 1e-3 ? cosine : null;
    }

    private static bool Supported(NetworkStatus status) => status switch
    {
        NetworkStatus.Connected or NetworkStatus.NotApplicable or NetworkStatus.Unknown => true,
        NetworkStatus.Missing or NetworkStatus.Disconnected => false,
        _ => throw new ArgumentException("Unrecognised network status.")
    };

    internal readonly record struct Observation(
        int CellIndex, double? IncidenceDegrees, double Cosine, double Up, double East, bool HasReference);

    internal Observation At(RasterCell cell)
    {
        int index = cell.Row * source.Grid.Width + cell.Column;
        double? angle = options.IncidenceDegrees ?? options.IncidenceGridDegrees?[index];
        double? cosine = source.Component == "los" ? Cosine(angle) : 1;
        bool available = Supported(source.Network[index]);
        if (east is not null) available &= Supported(east.Network[index]);
        double up = source.ValuesMeters[referenceOffset + index];
        double e = east?.ValuesMeters[referenceOffset + index] ?? 0;
        available &= cosine.HasValue && double.IsFinite(up) && double.IsFinite(e);
        return new(index, cosine.HasValue ? angle : null, cosine ?? 1, up, e, available);
    }

    internal SlopeSample? Sample(Observation reference, int epoch, XY eastAxis, SlopeVector baseline)
    {
        if (!reference.HasReference) return null;
        int i = epoch * source.Network.Length + reference.CellIndex;
        double up = source.ValuesMeters[i];
        double e = east?.ValuesMeters[i] ?? 0;
        if (!double.IsFinite(up) || !double.IsFinite(e)) return null;

        // Cumulative observations are differenced exactly once, without accumulating earlier changes.
        double dx = (e - reference.East) * eastAxis.X;
        double dy = (e - reference.East) * eastAxis.Y;
        double dz = (up - reference.Up) / reference.Cosine;
        var position = new SlopeVector(baseline.AlongMeters + dx, baseline.TransverseMeters + dy, baseline.UpMeters + dz);
        if (!double.IsFinite(position.AlongMeters) || !double.IsFinite(position.TransverseMeters) || !double.IsFinite(position.UpMeters))
            throw new InvalidDataException("The displacement exceeds the finite metric range.");
        return new(new(dx, dy, dz), position);
    }
}
