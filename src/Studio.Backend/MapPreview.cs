using Studio.Raster;
using Studio.Science;

namespace Studio.Backend;

public enum CellSupport
{
    Observed, MaskExcluded, CoherenceExcluded, NetworkMissing, NetworkDisconnected,
    ReferenceUnavailable, NoObservation, InsufficientObservations
}

public sealed record MapPreview(MapSummary? Summary, RasterGrid Grid, RasterWindow Window, double?[] Values,
    int[] Samples, double?[]? FitRmseMm, NetworkStatus[] Network, CellSupport[] Support, bool IsExample);

public sealed partial class Studies
{
    /// <summary>Match the reviewed basis even when the reference cell lies outside the preview.</summary>
    public MapPreview Preview(DatasetKey key, Period period, RasterWindow window, CancellationToken token,
        StudyReference? relativeTo = null) => PreviewBatch(key, period, [window], token, relativeTo)[0];

    public MapPreview[] PreviewBatch(DatasetKey key, Period period, RasterWindow[] windows,
        CancellationToken token, StudyReference? relativeTo = null) =>
        ReadPreviews(key, period, windows, token, relativeTo, static data => data.Expand());

    public PreviewTile[] PreviewTiles(DatasetKey key, Period period, RasterWindow[] windows,
        CancellationToken token, StudyReference? relativeTo = null) =>
        ReadPreviews(key, period, windows, token, relativeTo, static data => data.Pack());

    private static PreviewData ObserveTile(Dataset dataset, Period period, RasterSeries input,
        RasterWindow window, RasterSeries data, CancellationToken token)
    {
        var map = Displacement.Observe(data, period, token);
        var before = !ReferenceEquals(input, data) && map.Values.Any(double.IsNaN)
            ? Displacement.Observe(input, period, token).Values : null;
        var support = new CellSupport[map.Values.Length];
        for (int i = 0; i < support.Length; i++)
        {
            if ((i & 4095) == 0) token.ThrowIfCancellationRequested();
            support[i] = DescribeCell(double.IsFinite(map.Values[i]), input.Exclusions?[i] ?? QualityExclusion.None,
                input.Network[i], before is not null && double.IsFinite(before[i]), map.Samples[i] != 0);
        }
        return new(map.Summary, data.Grid, window, map.Values, map.Samples, map.FitRmseMm, data.Network, support,
            ExampleData.Matches(SourceDigest(dataset)));
    }

    private sealed record PreviewData(MapSummary? Summary, RasterGrid Grid, RasterWindow Window, double[] Values,
        int[] Samples, double[]? FitRmseMm, NetworkStatus[] Network, CellSupport[] Support, bool IsExample)
    {
        public MapPreview Expand()
        {
            static double? Numeric(double value) => double.IsFinite(value) ? value : null;
            return new(Summary, Grid, Window, Array.ConvertAll(Values, Numeric), Samples,
                FitRmseMm is null ? null : Array.ConvertAll(FitRmseMm, Numeric), Network, Support, IsExample);
        }

        public PreviewTile Pack() => new(Window, IsExample, PreviewTile.Numbers(Values), PreviewTile.Counts(Samples),
            FitRmseMm is null ? null : PreviewTile.Numbers(FitRmseMm),
            PreviewTile.Codes(Network, static x => (byte)x), PreviewTile.Codes(Support, static x => checked((byte)x)));
    }

    private T[] ReadPreviews<T>(DatasetKey key, Period period, RasterWindow[] windows,
        CancellationToken token, StudyReference? relativeTo, Func<PreviewData, T> convert)
    {
        RasterLimits.ValidatePreview(windows);
        var dataset = store.Find(key.ProjectId, key.DatasetId);
        var result = new T[windows.Length];
        VisitWithReference(dataset, relativeTo, windows, (index, input, basis) =>
        {
            var data = ObserveTile(dataset, period, input, windows[index], basis.Apply(input, token), token);
            token.ThrowIfCancellationRequested();
            result[index] = convert(data);
        }, token, captureExclusions: true);
        return result;
    }

    public static CellSupport DescribeCell(bool observed, QualityExclusion excluded, NetworkStatus network,
        bool beforeReference, bool anySamples) => (observed, excluded, network, beforeReference, anySamples) switch
        {
            (true, _, _, _, _) => CellSupport.Observed,
            (_, QualityExclusion.Mask, _, _, _) => CellSupport.MaskExcluded,
            (_, QualityExclusion.Coherence, _, _, _) => CellSupport.CoherenceExcluded,
            (_, _, NetworkStatus.Missing, _, _) => CellSupport.NetworkMissing,
            (_, _, NetworkStatus.Disconnected, _, _) => CellSupport.NetworkDisconnected,
            (_, _, _, true, _) => CellSupport.ReferenceUnavailable,
            (_, _, _, _, true) => CellSupport.InsufficientObservations,
            _ => CellSupport.NoObservation
        };
}
