using System.Security.Cryptography;
using System.Text.Json;
using Studio.MintPy;
using Studio.Science;

namespace Studio.Backend;

/// <summary>Immutable selection for a folder-based workflow. The job journal remains
/// the single authority for progress and outcomes, including interrupted runs.</summary>
public sealed record LocalStudy(int Schema, StudyDraft Draft, string PlanId, Guid RunId, Guid ExportId)
{
    private const string FileName = "case.json";

    public static LocalStudy Open(string directory)
    {
        var path = Path.Combine(LocalPaths.Absolute(directory), FileName);
        var study = StudioJson.Read<LocalStudy>(path);
        if (study.Schema != 1 || study.RunId == study.ExportId)
            throw new InvalidDataException("이 작업 폴더의 버전과 작업 번호를 확인하세요.");
        Workspace.RequireId(study.Draft.ProjectId);
        Workspace.RequireId(study.Draft.DatasetId);
        Workspace.RequireId(study.RunId);
        Workspace.RequireId(study.ExportId);
        return study;
    }

    public static StudyPlan Prepare(string directory, DatasetInput input, Period period, StudyPoint? focus,
        StudyReference? basis, CancellationToken token)
    {
        var root = LocalPaths.Absolute(directory);
        var draft = new StudyDraft(Guid.NewGuid(), Guid.NewGuid(), period, basis, focus);
        var (data, plan) = Datasets.WithScan(draft.DatasetId, input,
            (dataset, run) => (dataset, Studies.Plan(draft, dataset, token, run)), token);
        token.ThrowIfCancellationRequested();
        if (!plan.CanRun) return plan;
        // Do not create a project, directory or lock until all scientific choices are valid.
        using var store = new Workspace(root);
        // Another plan may have finished during the scan. Recheck under the workspace lease.
        if (Path.Exists(Path.Combine(root, FileName)) || Directory.EnumerateFileSystemEntries(Path.Combine(root, "projects")).Any())
            throw new DomainException("folder_in_use", "다른 작업에서 이미 사용한 폴더입니다. 새 작업 폴더를 지정하세요.");
        var project = store.Create(draft.ProjectId, "지표 변화 검토");
        store.Register(draft.ProjectId, project.Revision, data);
        var item = new LocalStudy(1, draft, plan.PlanId, Guid.NewGuid(), Guid.NewGuid());
        StudioJson.Save(Path.Combine(root, FileName), item, replace: false);
        return plan;
    }

    public void CheckSelection(JobRecord saved)
    {
        var expected = JsonSerializer.SerializeToElement(new StudyRun(RunId, Draft, PlanId), StudioJson.Options);
        if (saved.Process != "study.run" || saved.ProjectId != Draft.ProjectId || saved.Id != RunId ||
            !JsonElement.DeepEquals(expected, saved.Parameters))
            throw new DomainException("plan_changed", "저장된 조건과 작업 폴더의 선택이 다릅니다. 원래 조건을 확인하세요.");
    }

    // A new attempt always gets its own directory. Losing one output must not erase the old record.
    public async Task<LocalStudy> RetryCandidateAsync(Jobs jobs, bool export, CancellationToken token)
    {
        var previous = jobs.Get(Draft.ProjectId, export ? ExportId : RunId);
        if (!export) CheckSelection(previous);
        else if (previous.Process != "study.export" ||
            !JsonElement.DeepEquals(previous.Parameters, JsonSerializer.SerializeToElement(
                new StudyExport(Draft.ProjectId, ExportId, RunId, PlanId), StudioJson.Options)))
            throw new DomainException("plan_changed", "이전 내보내기와 다른 조건입니다.");
        token.ThrowIfCancellationRequested();
        if (previous.Status is JobStatus.Failed or JobStatus.Dismissed)
            return NextAttempt(export);
        if (previous.Status == JobStatus.Successful)
        {
            try { await jobs.VerifyFilesAsync(previous, token).ConfigureAwait(false); }
            catch (Exception e) when (e is FileNotFoundException or DirectoryNotFoundException or
                                      DomainException { Code: "output_changed" })
            {
                token.ThrowIfCancellationRequested();
                return NextAttempt(export);
            }
        }
        throw new DomainException("retry_unavailable", "실패·취소된 작업이나 결과 파일이 사라지거나 변경된 작업만 다시 시도할 수 있습니다.");
    }

    private LocalStudy NextAttempt(bool export)
    {
        return export ? this with { ExportId = Next(ExportId) } :
            this with { RunId = Next(RunId), ExportId = Next(ExportId) };

        // If the host stops after accepting a retry but before replacing case.json,
        // the same retry key recovers the accepted job instead of starting a duplicate.
        static Guid Next(Guid id) => new(SHA256.HashData(id.ToByteArray()).AsSpan(0, 16));
    }

    public void LinkAcceptedRetry(string directory, JobRecord record)
    {
        var previous = Open(directory);
        bool export = previous.RunId == RunId;
        var expected = previous.NextAttempt(export);
        if (!JsonElement.DeepEquals(JsonSerializer.SerializeToElement(this, StudioJson.Options),
            JsonSerializer.SerializeToElement(expected, StudioJson.Options)))
            throw new InvalidDataException("The retry does not match the previous selection.");
        if (!export)
            CheckSelection(record);
        else if (record.ProjectId != Draft.ProjectId || record.Id != ExportId || record.Process != "study.export" ||
            !JsonElement.DeepEquals(record.Parameters, JsonSerializer.SerializeToElement(
                new StudyExport(Draft.ProjectId, ExportId, RunId, PlanId), StudioJson.Options)))
            throw new InvalidDataException("The accepted job is not this export retry.");
        StudioJson.Save(Path.Combine(LocalPaths.Absolute(directory), FileName), this);
    }
}
