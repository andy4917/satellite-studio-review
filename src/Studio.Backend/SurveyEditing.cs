using Studio.MintPy;
using Studio.Science;
using Studio.Survey;

namespace Studio.Backend;

public sealed record SurveyTemplate(Guid ProjectId, Guid JobId, SurveyFormat Format, SurveyPositive InputPositive);
public sealed record SurveySave(Guid ProjectId, Guid JobId, SurveyFormat Format, SurveyPositive InputPositive,
    SurveyStation[] Stations, string? OriginalPath = null, string? OriginalSha256 = null);

public sealed partial class Studies
{
    public Task<JobRecord> StartAsync(SurveyTemplate request) =>
        jobs.SubmitAsync(request.ProjectId, request.JobId, "survey.template", request, context =>
            WriteSurvey(context, request.Format, request.InputPositive, [], template: true));

    public Task<JobRecord> StartAsync(SurveySave request)
    {
        if ((request.OriginalPath is null) != (request.OriginalSha256 is null))
            throw new ArgumentException("When editing a file supply its original path and fingerprint.");
        return jobs.SubmitAsync(request.ProjectId, request.JobId, "survey.save", request, context =>
        {
            using var source = request.OriginalPath is null ? null : File.OpenRead(LocalPaths.Absolute(request.OriginalPath));
            if (source is not null)
            {
                var digest = Convert.ToHexStringLower(System.Security.Cryptography.SHA256.HashData(source));
                if (!string.Equals(digest, request.OriginalSha256, StringComparison.OrdinalIgnoreCase))
                    throw new DomainException("source_changed", "The source survey was changed after inspection.");
            }
            return WriteSurvey(context, request.Format, request.InputPositive, request.Stations, template: false);
        });
    }

    private static Task<IReadOnlyList<string>> WriteSurvey(JobContext context, SurveyFormat format,
        SurveyPositive positive, SurveyStation[] stations, bool template)
    {
        string path = Path.Combine(context.Directory,
            (template ? "template." : "survey.") + format.ToString().ToLowerInvariant());
        context.Progress(new("write", "Writing and checking the new field file.", 35));
        SurveyWriter.Write(path, format, positive.ToString().ToLowerInvariant(), stations, context.Token, template);
        return Task.FromResult<IReadOnlyList<string>>([path]);
    }
}
