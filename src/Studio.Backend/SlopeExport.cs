using System.Globalization;
using System.Xml;
using Studio.Slope;

namespace Studio.Backend;

public sealed record ProfileQuery(Guid ProjectId, Guid JobId, int Strip, DateOnly Date);
public sealed record ExportProfile(Guid ProjectId, Guid JobId, Guid SourceJobId, int Strip, DateOnly Date);
public sealed record ProfileObservation(int Strip, DateOnly ReferenceDate, SlopeNode[] Centerline, SlopeEpoch Epoch);

public sealed partial class Studies
{
    public async Task<ProfileObservation> FrameAsync(ProfileQuery request, CancellationToken token)
    {
        var source = jobs.Get(request.ProjectId, request.JobId);
        if (source.Process != "analysis.slope")
            throw new DomainException("wrong_result", "Select an existing slope profile.");
        var report = await jobs.ReadReportAsync<SlopeReport>(request.ProjectId, request.JobId, "slope.json", token);
        return SelectFrame(report.Result, request.Strip, request.Date);
    }

    private static ProfileObservation SelectFrame(SlopeResult result, int strip, DateOnly date)
    {
        if ((uint)strip >= result.Strips.Length || result.Strips[strip].Index != strip)
            throw new ArgumentOutOfRangeException(nameof(strip));
        var section = result.Strips[strip];
        var epoch = section.Epochs.SingleOrDefault(e => e.Date == date)
            ?? throw new DomainException("missing_epoch", "Choose an observation date from this profile.");
        if (section.Centerline.Length != epoch.Samples.Length)
            throw new InvalidDataException("The saved profile and geometry do not match.");
        return new(strip, result.ReferenceDate, section.Centerline, epoch);
    }

    public Task<JobRecord> StartAsync(ExportProfile request)
    {
        if (request.JobId == request.SourceJobId) throw new ArgumentException("Choose a fresh export identifier.");
        return jobs.SubmitAsync(request.ProjectId, request.JobId, "slope.export", request, async context =>
        {
            var token = context.Token;
            var report = await jobs.ReadReportAsync<SlopeReport>(request.ProjectId, request.SourceJobId, "slope.json", token);
            var frame = SelectFrame(report.Result, request.Strip, request.Date);
            string csv = Path.Combine(context.Directory, "profiles.csv");
            using (var writer = CsvFile(csv))
            {
                writer.WriteLine("strip,reference,date,position,source_row,source_column,incidence_deg,along_m,transverse_m,up_m,delta_up_m,relative_height_change_m,angle_change_deg");
                foreach (var strip in report.Result.Strips)
                    foreach (var epoch in strip.Epochs)
                    {
                        token.ThrowIfCancellationRequested();
                        for (int i = 0; i < strip.Centerline.Length; i++)
                        {
                            var node = strip.Centerline[i];
                            var sample = epoch.Samples[i];
                            var pt = sample?.Position;
                            var metrics = epoch.Metrics;
                            writer.WriteLine(string.Create(CultureInfo.InvariantCulture,
                                $"{strip.Index},{report.Result.ReferenceDate:yyyy-MM-dd},{epoch.Date:yyyy-MM-dd},{i},{node.SourceCell.Row},{node.SourceCell.Column},{node.IncidenceDegrees:R},{pt?.AlongMeters:R},{pt?.TransverseMeters:R},{pt?.UpMeters:R},{sample?.Displacement.UpMeters:R},{metrics?.HeightChangeMeters:R},{metrics?.AngleChangeDegrees:R}"));
                        }
                    }
            }
            string svg = Path.Combine(context.Directory, "profile.svg");
            WriteSection(svg, frame, token);
            return [csv, svg];
        });
    }

    private static void WriteSection(string path, ProfileObservation frame, CancellationToken token)
    {
        const string ns = "http://www.w3.org/2000/svg";
        using var file = new FileStream(path, FileMode.CreateNew, FileAccess.Write, FileShare.None);
        using var xml = XmlWriter.Create(file);
        var nodes = frame.Centerline;
        var samples = frame.Epoch.Samples;
        var points = nodes.Select(n => n.Baseline).Concat(samples.OfType<SlopeSample>().Select(s => s.Position)).ToArray();
        double xmin = points.Min(p => p.AlongMeters), xmax = points.Max(p => p.AlongMeters);
        double ymin = points.Min(p => p.UpMeters), ymax = points.Max(p => p.UpMeters);
        double scale = Math.Min(880 / (xmax - xmin), 370 / (ymax - ymin));
        if (!double.IsFinite(scale) || scale <= 0) throw new InvalidDataException("Invalid section scale.");
        string Location(SlopeVector p) => FormattableString.Invariant(
            $"{40 + scale * (p.AlongMeters - xmin):0.####},{445 - scale * (p.UpMeters - ymin):0.####}");
        xml.WriteStartElement("svg", ns);
        xml.WriteAttributeString("viewBox", "0 0 960 510");
        xml.WriteAttributeString("font-family", "sans-serif");
        void Caption(int y, string text)
        {
            xml.WriteStartElement("text", ns);
            xml.WriteAttributeString("x", "40");
            xml.WriteAttributeString("y", y.ToString(CultureInfo.InvariantCulture));
            xml.WriteString(text);
            xml.WriteEndElement();
        }
        void Line(string color, string pathData)
        {
            xml.WriteStartElement("path", ns);
            xml.WriteAttributeString("stroke", color);
            xml.WriteAttributeString("stroke-width", "2");
            xml.WriteAttributeString("fill", "none");
            xml.WriteAttributeString("d", pathData);
            xml.WriteEndElement();
        }
        Caption(30, FormattableString.Invariant(
            $"Section {frame.Strip}    {frame.Epoch.Date:yyyy-MM-dd}    Reference {frame.ReferenceDate:yyyy-MM-dd}    Missing {samples.Count(s => s is null)}"));
        Caption(55, FormattableString.Invariant($"Along {xmin:0.####} to {xmax:0.####} m    Height {ymin:0.####} to {ymax:0.####} m    Equal scale"));
        Line("#888888", "M" + string.Join(" L", nodes.Select(n => Location(n.Baseline))));
        SlopeVector? previous = null;
        foreach (var sample in samples)
        {
            token.ThrowIfCancellationRequested();
            if (sample is null) { previous = null; continue; }
            var point = sample.Position;
            if (previous is { } prior) Line("#145574", "M" + Location(prior) + " L" + Location(point));
            var xy = Location(point).Split(',');
            xml.WriteStartElement("circle", ns);
            xml.WriteAttributeString("cx", xy[0]);
            xml.WriteAttributeString("cy", xy[1]);
            xml.WriteAttributeString("fill", "#145574");
            xml.WriteAttributeString("r", "3");
            xml.WriteEndElement();
            previous = point;
        }
        Caption(487, frame.Epoch.Metrics is { } m ? FormattableString.Invariant(
            $"Change in height difference {m.HeightChangeMeters * 1000:+0.####;-0.####;0} mm    Angle change {m.AngleChangeDegrees:+0.######;-0.######;0} deg") :
            "Missing endpoint. Height and angle changes are unavailable.");
        xml.WriteEndElement();
    }
}
