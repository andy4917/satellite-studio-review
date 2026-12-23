using Studio.Science;

namespace Studio.Backend;

public sealed partial class Studies
{
    private static Comparison?[] MatchCells(Dataset input, IReadOnlyList<Gauge> gauges,
        ComparisonOptions options, StudyReference? basis, bool allowMissing, JobContext context)
    {
        FieldComparison.ValidateOptions(input.Component, options);
        var results = new Comparison?[gauges.Count];
        if (gauges.Count == 0) return results;
        var token = context.Token;
        token.ThrowIfCancellationRequested();
        var reference = basis?.Point is { } p ? Datasets.Read(input, new(p.Row, p.Column, 1, 1), token) : null;
        var transform = new RelativeSeries(input.Dates, input.Component, reference, basis?.Date);
        // Read each distinct pixel once. Multiple gauges can share a pixel, and
        // the output must retain the survey order even if those rows interleave.
        var groups = Enumerable.Range(0, gauges.Count)
            .GroupBy(i => new StudyPoint(gauges[i].Row, gauges[i].Column)).ToArray();
        context.Progress(new("match", "Reading selected survey cells and matching actual dates.", 45));
        Datasets.VisitCells(input, groups.Select(group => group.Key).ToArray(), (location, cell) =>
        {
            var observation = transform.Apply(cell, token);
            foreach (var index in groups[location])
            {
                token.ThrowIfCancellationRequested();
                var gauge = gauges[index];
                var local = gauge with { Row = 0, Column = 0 };
                var match = allowMissing
                    ? FieldComparison.CompareIfSupported(observation, local, options)
                    : FieldComparison.Compare(observation, local, options);
                if (match is not null) results[index] = match with { Row = gauge.Row, Column = gauge.Column };
            }
        }, token);
        return results;
    }
}
