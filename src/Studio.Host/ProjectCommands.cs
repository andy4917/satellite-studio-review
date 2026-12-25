using System.Globalization;
using System.Text.Json;
using Studio.Backend;

namespace Studio.Host;

internal static class ProjectCommands
{
    internal static async Task<int> Execute(string[] args, CancellationToken token, TextWriter output)
    {
        string root = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
            "SatSonar", "workspace");
        if (args is [.., "--workspace", var folder])
        {
            root = DeskOptions.PathOf(folder);
            args = args[..^2];
        }
        if (!Directory.Exists(root) && args is not ["projects", "unpack", _, _])
            throw new DirectoryNotFoundException();
        await using var session = new Session(DeskOptions.PathOf(root), null, offline: true);
        using var stop = token.Register(session.Jobs.CancelAll);
        Workspace store = session.Workspace;
        static Guid Id(string input) => Guid.TryParse(input, out var id) && id != Guid.Empty
            ? id : throw new ArgumentException("목록에서 확인한 식별자가 필요합니다.");
        static long Revision(string input) => long.TryParse(input, NumberStyles.None, CultureInfo.InvariantCulture, out var rev)
            && rev > 0 ? rev : throw new ArgumentException("목록에서 확인한 버전 번호가 필요합니다.");
        void ListItem(ProjectSummary item) => output.WriteLine($"{item.Id:D}  {item.Revision}  {item.Name}  (자료 {item.DatasetCount}개)");
        void Show(Project project) => ListItem(new(project.Id, project.Name, project.CreatedUtc, project.Revision, project.Datasets.Length));
        void Package(ProjectPackageInfo info)
        {
            ListItem(info.Project);
            output.WriteLine($"작업 {info.Jobs}개 · 결과 파일 {info.Outputs}개 · 원본 {info.Sources}개");
            output.WriteLine($"제외한 다운로드 {info.OmittedDownloads.Length}건 · 제외한 로그 {info.OmittedLogs}개");
            output.WriteLine("작업 경로와 관측값이 남을 수 있습니다. 신뢰할 수 있는 PC에서만 여세요.");
            output.WriteLine(info.Path);
            output.WriteLine(info.Sha256);
        }
        int Unreadable(Guid[] ids)
        {
            foreach (var id in ids) output.WriteLine($"[unreadable] {id:D}");
            return ids.Length == 0 ? 0 : 1;
        }
        switch (args)
        {
            case ["projects"] or ["projects", "list"]:
                var index = store.List(token);
                foreach (var item in index.Projects) ListItem(item);
                if (index.Projects.Length == 0) output.WriteLine("표시할 프로젝트가 없습니다.");
                return Unreadable(index.Unreadable);
            case ["projects", "index"]:
                var report = session.Jobs.RefreshIndex(token);
                output.WriteLine($"SQLite · 프로젝트 {report.Projects}개 · 작업 {report.Jobs}개");
                output.WriteLine($"재사용 {report.Reused}개 · 갱신 {report.Refreshed}개 · 읽지 못함 {report.Unreadable}개");
                return report.Unreadable == 0 ? 0 : 1;
            case ["projects", "recent"]:
                var recent = session.Jobs.Recent(new(), token);
                foreach (var work in recent.Jobs)
                    output.WriteLine($"{work.ActivityUtc:u}  {work.ProjectName}  {work.Process}  {work.Status}  {work.ProjectId:D}  {work.JobId:D}{MapContext(work)}");
                if (recent.Projects.Any(p => p.UnreadableJobs > 0))
                {
                    output.WriteLine("[unreadable] 일부 작업 기록을 읽지 못했습니다.");
                    return 1;
                }
                return Unreadable(recent.UnreadableProjects);
            case ["projects", "removed"]:
                var hidden = store.Removed(token);
                foreach (var item in hidden.Projects) ListItem(item.Project);
                if (hidden.Projects.Length == 0) output.WriteLine("복원할 프로젝트가 없습니다.");
                return Unreadable(hidden.Unreadable);
            case ["projects", "remove", var project, var rev]:
                var change = new ProjectChange(Id(project), Revision(rev));
                var removed = session.Jobs.WhileIdle(change.ProjectId, () => store.Delete(change));
                output.WriteLine("목록에서 제거했습니다. 원본과 결과는 보존됩니다.");
                ListItem(removed);
                output.WriteLine($"복원 인수  projects restore {removed.Id:D} {removed.Revision}");
                break;
            case ["projects", "restore", var project, var rev]:
                Show(store.Restore(new(Id(project), Revision(rev))));
                break;
            case ["projects", "copy", var project, var rev, var name]:
                Show(store.Copy(new(Id(project), Revision(rev), Guid.NewGuid(), name), token));
                break;
            case ["projects", "rename", var project, var rev, var name]:
                Show(store.Rename(new(Id(project), Revision(rev), name)));
                break;
            case ["projects", "inputs", var project]:
                var current = store.Open(Id(project));
                Show(current);
                foreach (var item in current.Datasets)
                    output.WriteLine($"{item.Id:D}  {Path.GetFileName(item.Input.Path)}  {item.Dates.FirstOrDefault():yyyy-MM-dd} – {item.Dates.LastOrDefault():yyyy-MM-dd}");
                break;
            case ["projects", "relink", var project, var rev, var dataset, var path]:
                Show(session.Datasets.Relink(new(Id(project), Revision(rev), Id(dataset), DeskOptions.PathOf(path)), token));
                break;
            case ["projects", "retry", var project, var source]:
                var job = await JobRetries.StartAsync(session, new(Id(project), Id(source), Guid.NewGuid()), token);
                var done = await session.Jobs.WaitAsync(job.ProjectId, job.Id, token);
                if (done.Status != JobStatus.Successful)
                    throw new DomainException(done.Error?.Code ?? "job_failed", done.Error?.Message ?? "계산을 완료하지 못했습니다.");
                await session.Jobs.ResultsAsync(job.ProjectId, job.Id, token);
                output.WriteLine($"저장 완료  {done.Id:D}");
                break;
            case ["projects", "inspect", var path]:
                Package(await store.InspectPackageAsync(DeskOptions.PathOf(path), token));
                break;
            case ["projects", "pack", var project, var rev, ..] when args.Length == 4 ||
                args is [_, _, _, _, "--include-sources"]:
                Package(await store.PackageAsync(session.Jobs, new(Id(project), Revision(rev), args.Length == 5), token));
                break;
            case ["projects", "unpack", var path, var sha]:
                Show(await store.UnpackAsync(session.Jobs, new(DeskOptions.PathOf(path), sha), token));
                break;
            case ["projects", "explain", var project, var jobId]:
                var lookup = new StudyLookup(Id(project), Id(jobId));
                var review = await session.Studies.ReviewAsync(lookup, token);
                review.RequireCurrent();
                var record = session.Jobs.Get(lookup.ProjectId, lookup.JobId);
                var study = record.Parameters.Deserialize<StudyRun>(StudioJson.ReadOptions)!.Draft;
                var point = study.Focus ?? throw new DomainException("no_focus", "저장할 때 선택한 칸이 없습니다.");
                var reading = session.Studies.Reading(new(study.ProjectId, study.DatasetId, point, study.Period, study.RelativeTo), token);
                output.WriteLine($"{point.Row}행 {point.Column}열  ·  {StudyText.Direction(reading.Component)}");
                output.WriteLine(Basis(study.RelativeTo));
                if (reading.IsExample) output.WriteLine("가상 자료입니다. 실제 현장 계측과 구분하세요.");
                if (reading.Network == Studio.Raster.NetworkStatus.Unknown) output.WriteLine("관측망 연결 여부를 확인할 수 없습니다.");
                if (reading.Value is null) output.WriteLine(Reason(reading.Support));
                output.WriteLine($"유효 관측 {reading.ObservedCount}개 · 계산에 사용 {reading.UsedCount}개");
                if (reading.ElapsedDays is int elapsed) output.WriteLine($"사용 기간 {elapsed}일");
                foreach (var day in reading.Observations)
                {
                    string role = day.Used ? "사용" : day.Role switch
                    {
                        DayRole.OutsidePeriod => "기간 밖",
                        DayRole.BetweenEndpoints => "중간 관측",
                        DayRole.Excluded => "직접 제외",
                        _ => "계산에 쓰이지 않음"
                    };
                    string amount = day.Millimetres is double x ? x.ToString("G12", CultureInfo.InvariantCulture) + " mm" : Reason(day.Support);
                    output.WriteLine($"{day.Date:yyyy-MM-dd}  {amount}  {role}");
                }
                if (reading.Value is double value) output.WriteLine(FormattableString.Invariant($"{value:G12} {reading.Unit}"));
                if (reading.FitRmseMm is double error)
                    output.WriteLine(FormattableString.Invariant($"연간 환산값입니다. 관측값과 직선의 차이(RMSE)는 {error:F2} mm입니다."));
                break;
            default: throw new ArgumentException("projects 명령과 인수를 확인하세요. --help에서 사용법을 볼 수 있습니다.");
        }
        return 0;
    }

    private static string MapContext(RecentJob job)
    {
        if (job.Process != "study.run" || job.Period is not { } period) return "";
        var epoch = period.Measure == Studio.Science.Measure.Epoch;
        var last = epoch ? period.End ?? period.Start : period.End;
        var end = last?.ToString("yyyy-MM-dd", CultureInfo.InvariantCulture) ?? "마지막 관측일";
        var start = period.Start?.ToString("yyyy-MM-dd", CultureInfo.InvariantCulture) ?? "첫 관측일";
        var dates = epoch ? end : $"{start} – {end}";
        var focus = job.Focus is { } p ? $"선택 {p.Row}행 {p.Column}열" : "선택점 없음";
        return $"  {StudyText.MeasureName(period.Measure)} {dates}  ·  {focus}  ·  {Basis(job.RelativeTo)}";
    }

    private static string Basis(StudyReference? reference)
    {
        string point = reference?.Point is { } p ? $"{p.Row}행 {p.Column}열" : "원본";
        string date = reference?.Date?.ToString("yyyy-MM-dd", CultureInfo.InvariantCulture) ?? "원본";
        return $"기준점 {point}  ·  기준일 {date}";
    }

    private static string Reason(CellSupport reason) => reason switch
    {
        CellSupport.MaskExcluded => "마스크 밖",
        CellSupport.CoherenceExcluded => "시간적 일관성 기준 미달",
        CellSupport.NetworkMissing => "간섭쌍 없음",
        CellSupport.NetworkDisconnected => "관측망 끊김",
        CellSupport.ReferenceUnavailable => "기준 관측 없음",
        CellSupport.InsufficientObservations => "관측 수 부족",
        _ => "관측 없음"
    };
}
