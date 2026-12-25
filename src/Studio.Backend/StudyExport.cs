using Studio.Raster;
using Studio.Science;

namespace Studio.Backend;

public sealed partial class Studies
{
    public const string ArchiveName = "ground-motion.zip";

    public Task<JobRecord> StartAsync(StudyExport command)
    {
        RequirePlanId(command.PlanId);
        Workspace.RequireId(command.SourceJobId);
        if (command.JobId == command.SourceJobId)
            throw new ArgumentException("An export needs a different job ID.");
        return jobs.SubmitAsync(command.ProjectId, command.JobId, "study.export", command, async context =>
        {
            var token = context.Token;
            context.Progress(new("verify", "Checking the selected result and current source.", 5));
            var source = await jobs.ResultsAsync(command.ProjectId, command.SourceJobId, token);
            var review = await ReviewAsync(source, command.PlanId, token);
            review.RequireCurrent();
            string path = Path.Combine(context.Directory, ArchiveName);
            context.Progress(new("export", "Writing the reviewed data and checking every archive member.", 30));
            var description = StudyText.Describe(review.Plan) +
                "map.csv의 samples와 map-samples.tif는 선택한 날짜 중 값이 있는 날을 셉니다. 결과가 빈 칸은 계산에 쓴 날이 0일입니다.\n" +
                $"지도 작업 번호  {command.SourceJobId:D}\n내보내기 작업 번호  {command.JobId:D}\n";
            await StudyArchive.WriteAsync(jobs, source, path, description,
                review.Plan.Period.Measure == Measure.Velocity, token);
            var job = jobs.Get(command.ProjectId, command.SourceJobId);
            if (!source.Outputs.SequenceEqual(job.Outputs) || job.Status != JobStatus.Successful)
                throw new DomainException("output_changed", "원래 작업 결과가 바뀌었습니다.");
            var saved = await jobs.OpenVerifiedOutputAsync(source, "summary.json", token);
            await using (saved)
            {
                var report = StudioJson.Read<AnalysisReport>(saved);
                var input = report.Inputs.Single();
                if (review.Plan.Evidence != Evidence(input))
                    throw new InvalidDataException("The source report and the exported study do not match.");
                var current = store.Find(command.ProjectId, input.Id);
                if (Evidence(current) != review.Plan.Evidence)
                    throw new DomainException("source_changed", "The registered input changed before export.");
                MintPyReader.VerifySources(current.Sources, token);
            }
            return [path];
        });
    }
}
