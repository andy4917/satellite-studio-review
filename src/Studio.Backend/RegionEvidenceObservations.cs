using Studio.Raster;
using Studio.Regions;

namespace Studio.Backend;

public sealed partial class Studies
{
    private static RegionCalendar CalendarFor(SkaterOptions options, RegionQuantity quantity) =>
        new(options.Start, options.End, options.Period, quantity, options.IncludePartial,
            options.MaxGapDays, options.MinimumSamples);

    private static RegionInterval? CutInterval(RegionReport report, int index)
    {
        var p = report.Options;
        if (p.Objective == CutObjective.Last && index != report.Intervals.Length - 1) return null;
        var span = report.Intervals[index];
        return p.Network == RegionQuantity.Stored && p.Cut != p.Network && index > 0
            ? span with { Start = report.Intervals[index - 1].End } : span;
    }

    private static RegionEvidenceInterval IntervalEvidence(RegionReport report, int index)
    {
        var p = report.Options;
        var cut = CutInterval(report, index);
        return new(index, report.Intervals.Length, report.Intervals[index], CalendarFor(p, p.Network).UnitName(), cut,
            cut == null ? null : CalendarFor(p, p.Cut).UnitName());
    }

    private static SourceState CheckRegionObservations(Dataset? dataset, RegionReport report,
        RegionEvidenceInterval feature, RasterWindow window, ref RegionEvidenceCell[] cells, CancellationToken token)
    {
        if (dataset == null) return SourceState.Unavailable;
        if (SpatialFingerprint(dataset) != report.GridFingerprint) return SourceState.Changed;
        var observations = (RegionEvidenceCell[])cells.Clone();
        try
        {
            var source = SpatialSeries(dataset, report.Conditions, token, window);
            var network = CalendarFor(report.Options, report.Options.Network);
            var cut = CalendarFor(report.Options, report.Options.Cut);
            if (!network.Intervals(source.Dates).SequenceEqual(report.Intervals)) throw EvidenceMismatch();
            source.Scan((strip, offset) =>
            {
                int size = strip.Network.Length;
                bool[] missing = new bool[size];
                double[]? links = null, cuts = null;
                void Scan(Action<RasterSeries, int> visit) => visit(strip, 0);
                for (int i = 0; i < report.Intervals.Length; i++)
                {
                    token.ThrowIfCancellationRequested();
                    var interval = CutInterval(report, i);
                    var x = network.Surface(size, report.Intervals[i], Scan, token);
                    var y = interval == null ? null : network.Quantity == cut.Quantity
                        ? x : cut.Surface(size, interval, Scan, token);
                    if (i == feature.Index) (links, cuts) = (x, y);
                    for (int j = 0; j < size; j++)
                        if (!double.IsFinite(x[j]) || y != null && !double.IsFinite(y[j])) missing[j] = true;
                }
                if (links == null) throw EvidenceMismatch();
                for (int j = 0; j < size; j++)
                {
                    if ((j & 4095) == 0) token.ThrowIfCancellationRequested();
                    ref var cell = ref observations[offset + j];
                    if (cell.Block <= 0) continue;
                    var net = strip.Network[j];
                    var mask = strip.Exclusions?[j] ?? QualityExclusion.None;
                    var support = RegionAvailability(net, mask, missing[j]);
                    if ((cell.Label > 0) != (support == RegionSupport.Included)) throw EvidenceMismatch();
                    cell = cell with
                    {
                        Support = support,
                        Network = net,
                        NetworkValue = double.IsFinite(links[j]) ? links[j] : null,
                        CutValue = cuts != null && double.IsFinite(cuts[j]) ? cuts[j] : null
                    };
                }
            });
        }
        catch (Exception error) when (error is IOException or InvalidDataException or UnauthorizedAccessException or
                                      ArgumentException or OverflowException)
        {
            try { MintPyReader.VerifySources(dataset.Sources, token); }
            catch (SourceChangedException ex) { return File.Exists(ex.Path) ? SourceState.Changed : SourceState.Unavailable; }
            catch (Exception ex) when (ex is IOException or UnauthorizedAccessException) { return SourceState.Unavailable; }
            throw;
        }
        cells = observations;
        return SourceState.Current;
    }

    internal static RegionSupport RegionAvailability(NetworkStatus network, QualityExclusion mask, bool missing) =>
        (network, mask, missing) switch
        {
            (_, QualityExclusion.Mask, _) => RegionSupport.MaskExcluded,
            (_, QualityExclusion.Coherence, _) => RegionSupport.CoherenceExcluded,
            (NetworkStatus.Missing, _, _) => RegionSupport.NetworkMissing,
            (NetworkStatus.Disconnected, _, _) => RegionSupport.NetworkDisconnected,
            (_, _, true) => RegionSupport.MissingFeature,
            _ => RegionSupport.Included
        };
}
