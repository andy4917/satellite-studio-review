using System.Globalization;
using Studio.Backend;
using Studio.Science;

namespace Studio.Host;

internal sealed record DeskComparison(string Directory, SurveyFile File, SurveyPositive Sign,
    double? Incidence, bool ZeroHorizontal, bool SameReference, int MinimumPairs)
{
    internal static DeskComparison Parse(string[] args)
    {
        if (args is not ["compare", var folder, var source, ..])
            throw new ArgumentException("compare <작업 폴더> <현장 파일> --positive down|up");
        string? coordinates = null;
        SurveyPositive? sign = null;
        double? incidence = null;
        int? minimum = null;
        bool zero = false, same = false;
        for (int i = 3; i < args.Length; i++)
        {
            switch (args[i])
            {
                case "--assume-zero-horizontal" when !zero: zero = true; break;
                case "--same-reference" when !same: same = true; break;
                case "--coordinates" when coordinates is null && i + 1 < args.Length:
                    coordinates = DeskOptions.PathOf(args[++i]); break;
                case "--positive" when sign is null && i + 1 < args.Length:
                    sign = args[++i] switch
                    {
                        "down" => SurveyPositive.Down,
                        "up" => SurveyPositive.Up,
                        _ => throw new ArgumentException("양수의 방향을 down 또는 up으로 지정하세요.")
                    };
                    break;
                case "--incidence" when incidence is null && i + 1 < args.Length:
                    if (!double.TryParse(args[++i], NumberStyles.Float, CultureInfo.InvariantCulture, out double angle) ||
                        !double.IsFinite(angle) || angle is <= 0 or >= 90)
                        throw new ArgumentException("입사각은 0°보다 크고 90°보다 작은 값이어야 합니다.");
                    incidence = angle;
                    break;
                case "--minimum" when minimum is null && i + 1 < args.Length:
                    if (!int.TryParse(args[++i], NumberStyles.None, CultureInfo.InvariantCulture, out int count) || count < 2)
                        throw new ArgumentException("공통 관측일 수는 2 이상이어야 합니다.");
                    minimum = count;
                    break;
                default: throw new ArgumentException("중복되거나 올바르지 않은 대조 조건입니다. --help를 확인하세요.");
            }
        }
        if (!sign.HasValue)
            throw new ArgumentException("현장 계측의 양수가 하강이면 --positive down, 상승이면 --positive up을 지정하세요.");
        return new(DeskOptions.PathOf(folder), new(DeskOptions.PathOf(source), sign, coordinates), sign.Value,
            incidence, zero, same, minimum ?? new ComparisonOptions(sign.Value).MinimumPairs);
    }

    internal async Task CompareAsync(CancellationToken token, TextWriter output)
    {
        _ = LocalStudy.Open(Directory);
        await using var session = new Session(Directory, null, offline: true);
        using var shutdown = token.Register(session.Jobs.CancelAll);
        var item = LocalStudy.Open(Directory);
        item.CheckSelection(session.Jobs.Get(item.Draft.ProjectId, item.RunId));
        var inspection = Studies.InspectSurvey(File, token);
        var request = new StudyComparison(item.Draft.ProjectId, Guid.NewGuid(), item.RunId, item.PlanId, File,
            inspection.Document.SourceSha256, Sign, inspection.CoordinatesSha256, Incidence, ZeroHorizontal, SameReference,
            MinimumPairs);
        var saved = await DeskCommands.Complete(session, session.Studies.StartAsync(request), token);
        var field = await session.Jobs.ReadReportAsync<FieldReport>(saved.ProjectId, saved.Id, "comparison.json", token);
        var basis = await session.Jobs.ReadReportAsync<ComparisonBasis>(saved.ProjectId, saved.Id, "basis.json", token);
        output.WriteLine(FormattableString.Invariant(
            $"현장 대조  {basis.Start:yyyy-MM-dd} ~ {basis.End:yyyy-MM-dd} · 측점 {field.Stations.Length}곳 · 제외 {field.Excluded.Length}곳"));
        output.WriteLine("측점별 첫 공통 실측일에서 시작하며 하강을 양수로 환산했습니다.");
        if (Incidence.HasValue)
            output.WriteLine(FormattableString.Invariant($"시선 방향 변위를 입사각 {Incidence}°, 수평 이동 0 가정으로 환산했습니다."));
        if (basis.RelativeTo?.Point is { } reference)
            output.WriteLine($"등록한 격자의 행 {reference.Row}, 열 {reference.Column}을 공통 기준점으로 사용했습니다.");
        if (basis.ExcludedDates.Length > 0)
            output.WriteLine($"검토에서 제외한 관측일 {basis.ExcludedDates.Length}개를 대조에서도 제외했습니다.");
        foreach (var station in field.Stations)
        {
            string label = string.Concat(station.Id.Select(ch => char.IsControl(ch) ? ' ' : ch));
            output.WriteLine(FormattableString.Invariant(
                $"{label} · 공통 관측일 {station.Pairs.Length}개 · RMSE {station.RmseMm:G8} mm · 평균 차이 {station.BiasMm:G8} mm"));
        }
        output.WriteLine($"시점별 대조표  {session.Jobs.OutputPath(saved, "comparison.csv")}");
    }
}
