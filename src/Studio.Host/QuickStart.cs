using System.Globalization;
using Studio.Backend;
using Studio.MintPy;
using Studio.Science;

namespace Studio.Host;

internal sealed record SampleFact(Measure Measure, double Value, string Unit, DateOnly[] UsedDates,
    int ElapsedDays, double? FitRmseMm);
internal sealed record SampleReading(bool IsExample, string Component, string PositiveDirection,
    StudyPoint Point, ObservationDay[] PeriodObservations, SampleFact Change, SampleFact Velocity,
    int SharedCells, int ChangeOnly, int VelocityOnly, int Unsupported);

internal static class QuickStart
{
    private static GuideLanguage Language(string? code) => code switch
    {
        "ko" => GuideLanguage.Ko,
        "en" => GuideLanguage.En,
        "ja" => GuideLanguage.Ja,
        null => CultureInfo.CurrentUICulture.TwoLetterISOLanguageName switch
        {
            "ja" => GuideLanguage.Ja,
            "en" => GuideLanguage.En,
            _ => GuideLanguage.Ko
        },
        _ => throw new ArgumentException("Use ko, en or ja.")
    };

    internal static async Task<int> Execute(string[] args, CancellationToken token, TextWriter output)
    {
        int count = args[0] == "find" ? 2 : 1;
        if (args.Length < count || args.Length > count + 1)
            throw new ArgumentException("guide [ko|en|ja] · find <term> [ko|en|ja] · explain-example [ko|en|ja]");
        var language = Language(args.Length > count ? args[count] : null);
        if (args[0] == "guide") output.WriteLine(Guides.Guide(language).Markdown);
        else if (args[0] == "find")
        {
            var matches = Guides.Search(args[1], language, offline: true, configured: false);
            foreach (var row in matches)
            {
                var requirement = row.Requirement switch
                {
                    TaskRequirement.Engine => T("별도 분석 환경", "analysis environment", "専用の解析環境"),
                    TaskRequirement.Network => T("온라인", "online", "オンライン"),
                    TaskRequirement.Account => T("온라인 계정", "online account", "オンラインアカウント"),
                    TaskRequirement.Approval => T("별도 승인", "explicit approval", "個別の承認"),
                    _ => T("로컬", "local", "ローカル")
                };
                output.WriteLine($"{row.Title}  ·  {requirement}  ·  {row.Method}");
            }
            if (matches.Length == 0)
            {
                output.WriteLine(T("일치하는 작업이 없습니다.", "No matching task.", "該当する機能がありません。"));
                return 1;
            }
        }
        else
        {
            var sample = await SampleAsync(token);
            var a = sample.Change;
            var b = sample.Velocity;
            output.WriteLine(T("가상 자료 · 위성 시선방향", "Simulated observations · line of sight", "サンプル · 衛星視線方向"));
            output.WriteLine(T($"위치  {sample.Point.Row}행 {sample.Point.Column}열", $"Row {sample.Point.Row}, column {sample.Point.Column}",
                $"{sample.Point.Row} 行 {sample.Point.Column} 列"));
            foreach (var day in sample.PeriodObservations)
                output.WriteLine(FormattableString.Invariant($"{day.Date:yyyy-MM-dd}  {day.Millimetres:+0.##;-0.##;0} mm"));
            output.WriteLine(T($"기간 변화 · {a.ElapsedDays}일 경과, 양 끝 {a.UsedDates.Length}개",
                $"Change · {a.ElapsedDays} elapsed days, {a.UsedDates.Length} endpoints",
                $"期間変化 · {a.ElapsedDays} 日間、両端の {a.UsedDates.Length} 件") + FormattableString.Invariant($"  {a.Value:F2} mm"));
            output.WriteLine(T($"연간 환산 속도 · 관측 {b.UsedDates.Length}개",
                $"Annualized rate · {b.UsedDates.Length} observations", $"年間速度 · 観測 {b.UsedDates.Length} 件") +
                FormattableString.Invariant($"  {b.Value:F2} mm/year   RMSE {b.FitRmseMm:F2} mm"));
            output.WriteLine(T("이는 위성에서 멀어지는 방향입니다. 관측만으로 수직 침하를 단정할 수 없습니다.",
                "The point moved away from the satellite. A single line of sight cannot establish vertical settlement.",
                "衛星から遠ざかる方向です。この観測だけでは鉛直沈下と判断できません。"));
        }
        return 0;
        string T(string ko, string en, string ja) => language switch
        {
            GuideLanguage.Ja => ja,
            GuideLanguage.En => en,
            _ => ko
        };
    }

    internal static async Task<SampleReading> SampleAsync(CancellationToken token)
    {
        var directory = Directory.CreateTempSubdirectory("SatSonarExample-");
        try
        {
            string root = LocalPaths.Absolute(directory.FullName);
            string files = await Demo.ExtractAsync(root, token);
            using var store = new Workspace(root);
            await using var jobs = new Jobs(store);
            var studies = new Studies(store, jobs);
            Guid project = Guid.NewGuid(), dataset = Guid.NewGuid();
            var example = new Datasets(store).Import(new(project, "Sample", dataset, new(Path.Combine(files, "timeseries.h5"))), token);
            var point = new StudyPoint(1, 2);
            var rate = studies.Reading(new(project, dataset, point, new(Measure.Velocity)), token);
            var change = studies.Reading(new(project, dataset, point, new(Measure.Change)), token);
            var coverage = studies.CompareSupport(new(project, dataset, rate.Period, change.Period), token);
            if (!rate.IsExample || !change.IsExample || example.Datasets.Length != 1 || change.Value is not < 0 ||
                change.Component != "los" || rate.Component != "los")
                throw new InvalidDataException("The bundled example no longer matches this interpretation.");
            return new(true, rate.Component, rate.PositiveDirection, point, change.Observations,
                Fact(change), Fact(rate), coverage.Both, coverage.Gained, coverage.Lost, coverage.Neither);
        }
        finally
        {
            if (!directory.Attributes.HasFlag(FileAttributes.ReparsePoint) &&
                directory.Parent?.FullName == Path.TrimEndingDirectorySeparator(Path.GetTempPath()))
                directory.Delete(recursive: true);
        }

        static SampleFact Fact(ReadingDetails details) =>
            new(details.Period.Measure, details.Value ?? throw new InvalidDataException("Missing example value."),
                details.Unit, details.Observations.Where(d => d.Used).Select(d => d.Date).ToArray(),
                details.ElapsedDays!.Value, details.FitRmseMm);
    }
}
