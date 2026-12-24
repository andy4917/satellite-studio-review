using System.Text.Json;
using Studio.Raster;
using Studio.Science;

namespace Studio.Backend;

public enum SupportFilter { Changed, Gained, Lost, All }
public sealed record SupportCursor(string QueryId, int Row, int Column);
public sealed record SupportQuery(Guid ProjectId, Guid DatasetId, Period Before, Period After,
    StudyReference? RelativeTo = null, RasterWindow? Area = null, SupportFilter Filter = SupportFilter.Changed,
    StudyPoint? Focus = null, int Limit = 200, SupportCursor? Cursor = null);
public sealed record SupportTransition(CellSupport Before, CellSupport After, int Count);
public sealed record SupportDetails(int Row, int Column, CellSupport Before, CellSupport After,
    int BeforeSamples, int AfterSamples);
public sealed record SupportComparison(string QueryId, RasterWindow Area, int Both, int Gained, int Lost, int Neither,
    SupportTransition[] Transitions, SupportDetails? Focus, SupportDetails[] Cells, SupportCursor? Next);

public sealed partial class Studies
{
    internal static bool ShowChange(SupportFilter filter, CellSupport from, CellSupport to) => filter switch
    {
        SupportFilter.All => true,
        SupportFilter.Changed => from != to,
        SupportFilter.Gained => from != CellSupport.Observed && to == CellSupport.Observed,
        SupportFilter.Lost => from == CellSupport.Observed && to != CellSupport.Observed,
        _ => throw new ArgumentOutOfRangeException(nameof(filter))
    };

    public SupportComparison CompareSupport(SupportQuery query, CancellationToken token)
    {
        var data = store.Find(query.ProjectId, query.DatasetId);
        var area = query.Area ?? new(0, 0, data.Grid.Height, data.Grid.Width);
        var (grid, window) = SelectedGrid(data, area);
        bool Contains(int row, int col) => row >= area.Row && row < area.Row + area.Height &&
            col >= area.Column && col < area.Column + area.Width;
        if (query.Limit is < 1 or > 4096 || query.Focus is { } f && !Contains(f.Row, f.Column))
            throw new ArgumentException("Choose a focus within the area and a page of 1–4096 entries.");
        string id = Hash(JsonSerializer.SerializeToUtf8Bytes(new
        {
            query.ProjectId,
            query.DatasetId,
            query.Before,
            query.After,
            query.RelativeTo,
            area,
            query.Filter,
            data.Input,
            data.Sources
        }, StudioJson.Options));
        if (query.Cursor is { } cursor && (cursor.QueryId != id || !Contains(cursor.Row, cursor.Column)))
            throw new DomainException("cursor_changed", "Restart comparison after changing the source or selection.");
        int skip = query.Cursor is { } last ? (last.Row - area.Row) * area.Width + last.Column - area.Column + 1 : 0;
        MapBuilder Fit(Period period) => new(grid, window, data.Dates, period, stream: true);
        var before = Fit(query.Before);
        var after = Fit(query.After);
        var originalBefore = query.RelativeTo is null ? null : Fit(query.Before);
        var originalAfter = query.RelativeTo is null ? null : Fit(query.After);
        var basis = query.RelativeTo?.Point is null ? Unanchored(data, query.RelativeTo) : null;
        void Reference(RasterSeries cell) => basis = new(data.Dates, data.Component, cell, query.RelativeTo?.Date);
        var reasons = Enum.GetValues<CellSupport>();
        var transitions = new int[reasons.Length, reasons.Length];
        var page = new List<SupportDetails>(query.Limit);
        bool more = false;
        SupportDetails? focus = null;
        int offset = 0;
        Datasets.Scan(data, query.RelativeTo?.Point, Reference, raw =>
        {
            var rawBefore = originalBefore?.Append(raw, token).Values;
            var rawAfter = originalAfter?.Append(raw, token).Values;
            var block = (basis ?? throw new InvalidDataException("Missing reference.")).ApplyToScanBlock(raw, token);
            var a = before.Append(block, token);
            var b = after.Append(block, token);
            for (int i = 0; i < block.Network.Length; i++)
            {
                if ((i & 4095) == 0) token.ThrowIfCancellationRequested();
                var exclusion = block.Exclusions?[i] ?? QualityExclusion.None;
                var network = block.Network[i];
                var from = DescribeCell(double.IsFinite(a.Values[i]), exclusion, network,
                    rawBefore is not null && double.IsFinite(rawBefore[i]), a.Samples[i] > 0);
                var to = DescribeCell(double.IsFinite(b.Values[i]), exclusion, network,
                    rawAfter is not null && double.IsFinite(rawAfter[i]), b.Samples[i] > 0);
                transitions[(int)from, (int)to]++;
                bool show = !more && offset + i >= skip && ShowChange(query.Filter, from, to);
                if (!show && (query.Focus is null || focus is not null)) continue;
                int row = area.Row + (offset + i) / area.Width, col = area.Column + (offset + i) % area.Width;
                bool picked = row == query.Focus?.Row && col == query.Focus?.Column;
                if (!show && !picked) continue;
                var item = new SupportDetails(row, col, from, to, a.Samples[i], b.Samples[i]);
                if (picked) focus = item;
                if (show && page.Count == query.Limit) more = true;
                else if (show) page.Add(item);
            }
            offset += block.Network.Length;
        }, token, null, area);
        before.FinishSummary();
        after.FinishSummary();
        List<SupportTransition> counts = [];
        int both = 0, gained = 0, lost = 0, neither = 0;
        foreach (var from in reasons)
            foreach (var to in reasons)
            {
                int n = transitions[(int)from, (int)to];
                if (n == 0) continue;
                counts.Add(new(from, to, n));
                if (from == CellSupport.Observed && to == CellSupport.Observed) both += n;
                else if (to == CellSupport.Observed) gained += n;
                else if (from == CellSupport.Observed) lost += n;
                else neither += n;
            }
        return new(id, area, both, gained, lost, neither, [.. counts], focus, [.. page],
            more ? new(id, page[^1].Row, page[^1].Column) : null);
    }
}
