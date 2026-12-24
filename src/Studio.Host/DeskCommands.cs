using Studio.Backend;
using Studio.Raster;

namespace Studio.Host;

/// <summary>Short offline commands use the same jobs and receipts as JSON Lines.
/// No command in this path starts a worker, downloads data or opens a window.</summary>
internal static class DeskCommands
{
    private const string Usage = "지원하지 않는 명령입니다. --help에서 사용법을 확인하세요.";

    internal static async Task<int> Execute(string[] args, CancellationToken token, TextWriter output)
    {
        token.ThrowIfCancellationRequested();
        if (args is ["guide" or "find" or "explain-example", ..])
            return await QuickStart.Execute(args, token, output);
        if (args is ["projects", ..]) return await ProjectCommands.Execute(args, token, output);
        if (args is ["v11", ..]) return V11Commands.Execute(args, token, output);
        if (args is ["inspect-velocity", ..])
        {
            var report = VelocityReader.Read(DeskOptions.Velocity(args), token, Gis.GeoRaster.CoordinateUnit);
            output.Write(StudyText.DescribeVelocity(report));
            return 0;
        }
        if (args is ["demo"] or ["demo", _])
        {
            var folder = args.Length == 2 ? DeskOptions.PathOf(args[1]) : Demo.DefaultFolder();
            await Demo.RunAsync(folder, token, output);
            return 0;
        }
        if (args is ["verify", var archive])
        {
            var files = await StudyArchive.VerifyAsync(DeskOptions.PathOf(archive), token);
            output.WriteLine($"검증 완료 · 자료 {files.Length}개의 이름, 크기와 SHA-256이 목록과 일치합니다.");
            return 0;
        }
        if (args is ["compare", ..])
        {
            await DeskComparison.Parse(args).CompareAsync(token, output);
            return 0;
        }
        if (args is ["plan", ..])
        {
            var options = DeskOptions.Parse(args);
            RequireNewFolder(options.Directory);
            var plan = Prepare(options, token);
            output.Write(StudyText.Describe(plan));
            if (!plan.CanRun) return 1;
            output.WriteLine("계산을 시작하려면 PowerShell에서 다음 명령을 실행하세요.");
            output.WriteLine(NextCommand("run", options.Directory));
            return 0;
        }
        if (args is not ([_, _] or [_, _, "--retry"]) ||
            args[0] is not ("run" or "review" or "export") || (args[0] == "review" && args.Length != 2))
            throw new ArgumentException(Usage);
        var root = DeskOptions.PathOf(args[1]);
        // Validate folder identity before opening a session, which creates a workspace lease.
        _ = LocalStudy.Open(root);
        await using var session = new Session(root, null, offline: true);
        using var shutdown = token.Register(session.Jobs.CancelAll);
        var item = LocalStudy.Open(root);
        string? retry = args.Length == 3 ? root : null;
        if (args[0] == "run")
        {
            if (retry != null) item = await item.RetryCandidateAsync(session.Jobs, export: false, token);
            await Run(session, item, token, retry);
        }
        var review = await Review(session, item, token);
        review.RequireCurrent();
        if (args[0] == "export")
        {
            if (retry != null) item = await item.RetryCandidateAsync(session.Jobs, export: true, token);
            string path = await Export(session, item, token, retry);
            output.Write(StudyText.Describe(review.Plan));
            output.WriteLine($"검증한 지도와 좌표가 포함된 ZIP  {path}");
        }
        else
        {
            var completed = session.Jobs.Get(item.Draft.ProjectId, item.RunId);
            output.Write(StudyText.Describe(review.Plan));
            output.WriteLine($"저장한 지도  {session.Jobs.OutputPath(completed, "map.tif")}");
            output.WriteLine("공유 파일을 만들려면 PowerShell에서 다음 명령을 실행하세요.");
            output.WriteLine(NextCommand("export", root));
        }
        return 0;
    }

    private static string NextCommand(string verb, string directory)
    {
        // A portable install is not on PATH. Quote literal PowerShell arguments even for
        // project names containing spaces, dollar signs or apostrophes.
        static string Literal(string value) =>
            "'" + System.Text.RegularExpressions.Regex.Replace(value, @"['\u2018-\u201B]", "$&$&") + "'";
        var assembly = typeof(DeskCommands).Assembly;
        var app = Path.Combine(AppContext.BaseDirectory, assembly.GetName().Name + ".exe");
        var launch = File.Exists(app) ? "& " + Literal(app) : "dotnet " + Literal(assembly.Location);
        return $"{launch} {verb} {Literal(directory)}";
    }

    internal static void RequireNewFolder(string path)
    {
        if (File.Exists(path) || Directory.Exists(path) && Directory.EnumerateFileSystemEntries(path).Any())
            throw new DomainException("folder_in_use", "기존 자료를 보존하려면 비어 있는 새 작업 폴더를 지정하세요.");
    }

    internal static StudyPlan Prepare(DeskOptions options, CancellationToken token)
    {
        if (!File.Exists(options.Input.Path)) throw new FileNotFoundException();
        return LocalStudy.Prepare(options.Directory, options.Input, options.Period, options.Focus, options.RelativeTo, token);
    }

    internal static Task<JobRecord> Run(Session session, LocalStudy item, CancellationToken token,
        string? retry = null) =>
        Complete(session, session.Studies.StartAsync(new StudyRun(item.RunId, item.Draft, item.PlanId)), token,
            record => { if (retry != null) item.LinkAcceptedRetry(retry, record); });

    internal static Task<StudyReview> Review(Session session, LocalStudy item, CancellationToken token)
    {
        item.CheckSelection(session.Jobs.Get(item.Draft.ProjectId, item.RunId));
        return session.Studies.ReviewAsync(new(item.Draft.ProjectId, item.RunId, item.PlanId), token);
    }

    internal static async Task<string> Export(Session session, LocalStudy item, CancellationToken token,
        string? retry = null)
    {
        var export = new StudyExport(item.Draft.ProjectId, item.ExportId, item.RunId, item.PlanId);
        var saved = await Complete(session, session.Studies.StartAsync(export), token,
            record => { if (retry != null) item.LinkAcceptedRetry(retry, record); });
        var archive = session.Jobs.OutputPath(saved, Studies.ArchiveName);
        await StudyArchive.VerifyAsync(archive, token);
        return archive;
    }

    internal static async Task<JobRecord> Complete(Session session, Task<JobRecord> start, CancellationToken token,
        Action<JobRecord>? accepted = null)
    {
        var active = await start;
        accepted?.Invoke(active);
        if (token.IsCancellationRequested) session.Jobs.CancelAll();
        var result = await session.Jobs.WaitAsync(active.ProjectId, active.Id, token);
        if (result.Status != JobStatus.Successful)
            throw new DomainException(result.Error?.Code ?? "failed",
                result.Error?.Message ?? "작업이 완료되지 않았습니다.", result.Error?.Retryable ?? false);
        return await session.Jobs.ResultsAsync(result.ProjectId, result.Id, token);
    }
}
