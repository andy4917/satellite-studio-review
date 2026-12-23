using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using Studio.Backend;
using Studio.Science;

namespace Studio.Host;

/// <summary>All synthetic case choices live here. No demo angle, date or location
/// supplies a default for a user's dataset.</summary>
internal static class Demo
{
    private sealed record Receipt(int Schema, bool Synthetic, Guid ProjectId, Guid StudyJobId, Guid FieldJobId,
        Guid ExportJobId, string PlanId, int Valid, int Invalid, double LastLosMm, double VelocityMmPerYear,
        int CommonDays, double FieldRmseMm, string Archive, string ArchiveSha256);

    internal static string DefaultFolder() => DeskOptions.PathOf(Path.Combine(
        Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
        "GroundMotionDesk", "Examples", Guid.NewGuid().ToString("N")));

    internal static async Task RunAsync(string directory, CancellationToken token, TextWriter log)
    {
        DeskCommands.RequireNewFolder(directory);
        var data = Path.Combine(directory, "자료");
        Directory.CreateDirectory(Path.Combine(data, "inputs"));
        foreach (string name in new[] { "timeseries.h5", "numInvIfgram.h5", "inputs/ifgramStack.h5", "field.csv" })
        {
            token.ThrowIfCancellationRequested();
            using var input = typeof(Demo).Assembly.GetManifestResourceStream("Demo." + Path.GetFileName(name))
                ?? throw new InvalidDataException("예제 자료를 찾을 수 없습니다.");
            await using var output = File.Open(Path.Combine(data, name), FileMode.CreateNew, FileAccess.Write, FileShare.None);
            await input.CopyToAsync(output, token);
        }

        var plan = DeskCommands.Prepare(new(directory, new(Path.Combine(data, "timeseries.h5")),
            new(Measure.Velocity), new(0, 3), null), token);
        if (!plan.CanRun) throw new InvalidDataException("예제에 사용할 관측값이 없습니다.");
        Guid fieldId = Guid.NewGuid();
        await using (var session = new Session(directory, null, offline: true))
        {
            using var shutdown = token.Register(session.Jobs.CancelAll);
            var item = LocalStudy.Open(directory);
            await DeskCommands.Run(session, item, token);
            var survey = new SurveyFile(Path.Combine(data, "field.csv"));
            var inspection = Studies.InspectSurvey(survey, token);
            var comparison = new StudyComparison(item.Draft.ProjectId, fieldId, item.RunId, item.PlanId, survey,
                inspection.Document.SourceSha256, SurveyPositive.Down, IncidenceDegrees: 60, AssumeZeroHorizontal: true);
            await DeskCommands.Complete(session, session.Studies.StartAsync(comparison), token);
        }

        await using var reopened = new Session(directory, null, offline: true);
        using var stopping = token.Register(reopened.Jobs.CancelAll);
        var saved = LocalStudy.Open(directory);
        var review = await DeskCommands.Review(reopened, saved, token);
        review.RequireCurrent();
        var report = await reopened.Jobs.ReadReportAsync<FieldReport>(saved.Draft.ProjectId, fieldId, "comparison.json", token);
        var station = report.Stations.Single();
        var p = review.Plan;
        var last = p.Focus?.Series.Millimetres[^1];
        if (p.Focus?.Value is not double velocity || last is not double los)
            throw new InvalidDataException("예제의 선택 지점에 관측값이 없습니다.");

        var archive = await DeskCommands.Export(reopened, saved, token);
        var export = await reopened.Jobs.ResultsAsync(saved.Draft.ProjectId, saved.ExportId, token);
        await using var zip = await reopened.Jobs.OpenVerifiedOutputAsync(export, Studies.ArchiveName, token);
        var hash = Convert.ToHexStringLower(await SHA256.HashDataAsync(zip, token));
        var receipt = new Receipt(1, true, saved.Draft.ProjectId, saved.RunId, fieldId, saved.ExportId,
            p.PlanId, p.Valid, p.Invalid, los, velocity, station.Pairs.Length, station.RmseMm,
            Path.GetRelativePath(directory, archive), hash);
        var summary = "합성 자료로 계산한 예제입니다. 실제 현장 측정값이 아닙니다.\n\n" +
            StudyText.Describe(p) +
            FormattableString.Invariant($"\n마지막 날의 시선 방향 변위  {los:G8} mm\n") +
            FormattableString.Invariant($"현장 대조에만 예제의 입사각 {report.Options.IncidenceDegrees}°와 수평 이동 0을 가정했습니다. 보간값 {report.Source?.InterpolatedSkipped}건을 제외했습니다.\n") +
            FormattableString.Invariant($"현장 대조  공통 관측일 {station.Pairs.Length}개 · RMSE {station.RmseMm:G8} mm\n") +
            $"지도 공유 파일  {receipt.Archive}\nSHA-256  {hash}\n";
        WriteNew("결과 안내.txt", Encoding.UTF8.GetBytes(summary));
        WriteNew("example-receipt.json", JsonSerializer.SerializeToUtf8Bytes(receipt, StudioJson.Options));
        log.WriteLine(summary);
        log.WriteLine($"예제 작업 폴더  {directory}");

        void WriteNew(string name, byte[] bytes)
        {
            token.ThrowIfCancellationRequested();
            using var stream = File.Open(Path.Combine(directory, name), FileMode.CreateNew, FileAccess.Write, FileShare.None);
            stream.Write(bytes);
            stream.Flush(flushToDisk: true);
        }
    }
}
