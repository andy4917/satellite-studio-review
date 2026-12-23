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
    public const int MaxPreviewWindows = 8;

    /// <summary>Match the reviewed basis even when the reference cell lies outside the preview.</summary>
    public MapPreview Preview(DatasetKey key, Period period, RasterWindow window, CancellationToken token,
        StudyReference? relativeTo = null) => PreviewBatch(key, period, [window], token, relativeTo)[0];

    /// <summary>Read visible tiles under a single set of source leases. Nothing is returned until
    /// every selection and the final source fingerprints have been checked.</summary>
    public MapPreview[] PreviewBatch(DatasetKey key, Period period, RasterWindow[] windows,
        CancellationToken token, StudyReference? relativeTo = null)
    {
        ArgumentNullException.ThrowIfNull(windows);
        if (windows.Length is < 1 or > MaxPreviewWindows)
            throw new ArgumentException($"한 번에 1~{MaxPreviewWindows}개 영역을 요청하세요.");
        if (windows.Any(w => w is null || (long)w.Width * w.Height > MaxPreviewCells))
            throw new ArgumentException($"각 영역에서 최대 {MaxPreviewCells}칸을 선택하세요.");
        var dataset = store.Find(key.ProjectId, key.DatasetId);
        var result = new MapPreview[windows.Length];
        VisitWithReference(dataset, relativeTo, windows, (index, input, basis) =>
            result[index] = BuildPreview(dataset, period, input, windows[index], basis, token),
            token, captureExclusions: true);
        return result;
    }

    private static MapPreview BuildPreview(Dataset dataset, Period period, RasterSeries input,
        RasterWindow window, RelativeSeries basis, CancellationToken token)
    {
        var data = basis.Apply(input, token);
        var map = Displacement.Observe(data, period, token);
        // A missing reference is causal only if the unadjusted fit actually had a value.
        var before = !ReferenceEquals(input, data) && map.Values.Any(double.IsNaN)
            ? Displacement.Observe(input, period, token).Values : null;
        var support = new CellSupport[map.Values.Length];
        for (int i = 0; i < support.Length; i++)
        {
            if ((i & 4095) == 0) token.ThrowIfCancellationRequested();
            support[i] = DescribeCell(double.IsFinite(map.Values[i]), input.Exclusions?[i] ?? QualityExclusion.None,
                input.Network[i], before is not null && double.IsFinite(before[i]), map.Samples[i] != 0);
        }
        static double? Numeric(double value) => double.IsFinite(value) ? value : null;
        return new(map.Summary, data.Grid, window, Array.ConvertAll(map.Values, Numeric), map.Samples,
            map.FitRmseMm is null ? null : Array.ConvertAll(map.FitRmseMm, Numeric), data.Network, support,
            ExampleData.Matches(SourceDigest(dataset)));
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
