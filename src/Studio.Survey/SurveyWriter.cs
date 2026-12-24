using System.Globalization;
using System.IO.Compression;
using System.Text;
using System.Xml;
using System.Xml.Linq;

namespace Studio.Survey;

public enum SurveyFormat { Csv, Xlsx }

/// <summary>Write a new file. Dates are local calendar days and all readings are in millimetres.</summary>
public static class SurveyWriter
{
    private const string Main = "http://schemas.openxmlformats.org/spreadsheetml/2006/main";
    private const string Rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships";
    private const string CsvHeader = "gauge_id,name,site,lon,lat,row,col,installed,plate_note,date,ground_mm,input_positive,is_actual,note";

    public static void Write(string path, SurveyFormat format, string positive, SurveyStation[] stations,
        CancellationToken token, bool template = false)
    {
        token.ThrowIfCancellationRequested();
        if (positive is not ("up" or "down") || !Enum.IsDefined(format))
            throw new ArgumentException("Select a survey format and sign.");
        if (template) stations = [new("P1", "P1", "", null, null, null, null, null, "", [])];
        if (stations.Length is 0 or > 100_000 || stations.Any(s => s is null || string.IsNullOrWhiteSpace(s.Id) ||
            s.Observations.Any(o => o is null || !double.IsFinite(o.ValueMm)) ||
            !template && s.Observations.Count == 0) ||
            stations.Sum(s => (long)s.Observations.Count) > 100_000)
            throw new ArgumentException("Provide up to 100,000 dated readings and at least one per station.");
        if (stations.Select(s => s.Id).Distinct(StringComparer.OrdinalIgnoreCase).Count() != stations.Length)
            throw new SurveyInputException("duplicate_id", "Station identifiers must be unique.");
        if (format == SurveyFormat.Xlsx && stations.Any(s => s.Id.Length > 31 ||
            s.Id.IndexOfAny(['\\', '/', '*', '?', ':', '[', ']']) >= 0 || s.Id.StartsWith('\'') || s.Id.EndsWith('\'') ||
            s.Id is Workbook.Guide or Workbook.Registry or "침하판 목록"))
            throw new SurveyInputException("invalid_id", "Use a valid worksheet name for each station.");
        using (var stream = new FileStream(path, FileMode.CreateNew, FileAccess.Write, FileShare.None))
        {
            if (format == SurveyFormat.Csv)
            {
                using var writer = new StreamWriter(stream, new UTF8Encoding(true));
                writer.WriteLine(CsvHeader);
                foreach (var s in stations)
                    foreach (var o in s.Observations.OrderBy(o => o.Date))
                    {
                        token.ThrowIfCancellationRequested();
                        writer.WriteLine(string.Create(CultureInfo.InvariantCulture,
                            $"{Quote(s.Id)},{Quote(s.Name)},{Quote(s.Site)},{s.Longitude:R},{s.Latitude:R},{s.Row},{s.Column},{s.Installed:yyyy-MM-dd},{Quote(s.Note)},{o.Date:yyyy-MM-dd},{o.ValueMm:R},{positive},{Flag(o.IsActual)},{Quote(o.Note)}"));
                    }
            }
            else WriteWorkbook(stream, positive, stations, token);
        }
        if (template && format == SurveyFormat.Csv) return;
        var read = SurveyReader.Read(path, cancellationToken: token);
        if (!read.SignDeclared || read.InputPositive != positive || read.Stations.Count != stations.Length)
            throw new InvalidDataException("The saved survey differs from the supplied records.");
        for (int i = 0; i < stations.Length; i++)
        {
            var wanted = stations[i];
            var got = read.Stations[i];
            if (got.Id != wanted.Id || got.Name != (wanted.Name.Length == 0 ? wanted.Id : wanted.Name) ||
                got.Site != wanted.Site || got.Longitude != wanted.Longitude || got.Latitude != wanted.Latitude ||
                got.Row != wanted.Row || got.Column != wanted.Column || got.Installed != wanted.Installed ||
                got.Note != wanted.Note || !got.Observations.SequenceEqual(wanted.Observations.OrderBy(o => o.Date)))
                throw new InvalidDataException("Check station names, coordinates, labels and dates before saving.");
        }
    }

    private static string Flag(bool? actual) => actual switch { true => "1", false => "0", _ => "" };

    private static string Quote(string value)
    {
        if (value.TrimStart().FirstOrDefault() is '=' or '+' or '-' or '@' || value.StartsWith('\t'))
            throw new SurveyInputException("csv_formula", "Use an XLSX file to preserve formula-like text as a literal.");
        return "\"" + value.Replace("\"", "\"\"") + "\"";
    }

    private static void WriteWorkbook(Stream output, string positive, SurveyStation[] stations, CancellationToken token)
    {
        using var archive = new ZipArchive(output, ZipArchiveMode.Create, leaveOpen: true);
        XNamespace main = Main, rel = Rel;
        XNamespace pkg = "http://schemas.openxmlformats.org/package/2006/relationships";
        XNamespace types = "http://schemas.openxmlformats.org/package/2006/content-types";
        void Part(string name, XElement xml)
        {
            using var stream = archive.CreateEntry(name).Open();
            xml.Save(stream);
        }
        XElement Link(int n, string kind, string target) =>
            new(pkg + "Relationship", new XAttribute("Id", $"rId{n}"), new XAttribute("Target", target),
                new XAttribute("Type", $"{Rel}/{kind}"));
        const string mime = "application/vnd.openxmlformats-officedocument.spreadsheetml.";
        XElement Content(string path, string kind) =>
            new(types + "Override", new XAttribute("PartName", path), new XAttribute("ContentType", mime + kind + "+xml"));
        var contents = new XElement(types + "Types",
            new XElement(types + "Default", new XAttribute("Extension", "rels"),
                new XAttribute("ContentType", "application/vnd.openxmlformats-package.relationships+xml")),
            new XElement(types + "Default", new XAttribute("Extension", "xml"), new XAttribute("ContentType", "application/xml")),
            Content("/xl/workbook.xml", "sheet.main"));
        var sheets = new XElement(main + "sheets");
        var links = new XElement(pkg + "Relationships");
        Part("_rels/.rels", new(pkg + "Relationships", Link(1, "officeDocument", "xl/workbook.xml")));
        int index = 0;
        void Sheet(string name, IEnumerable<object?[]> rows)
        {
            token.ThrowIfCancellationRequested();
            int id = ++index;
            string target = $"worksheets/sheet{id}.xml";
            contents.Add(Content("/xl/" + target, "worksheet"));
            links.Add(Link(id, "worksheet", target));
            sheets.Add(new XElement(main + "sheet", new XAttribute("name", name),
                new XAttribute("sheetId", id), new XAttribute(rel + "id", $"rId{id}")));
            using var stream = archive.CreateEntry("xl/" + target).Open();
            using var xml = XmlWriter.Create(stream, new XmlWriterSettings { Encoding = new UTF8Encoding(false) });
            xml.WriteStartElement("worksheet", Main);
            xml.WriteStartElement("sheetData", Main);
            int row = 0;
            foreach (var fields in rows)
            {
                token.ThrowIfCancellationRequested();
                xml.WriteStartElement("row", Main);
                string number = (++row).ToString(CultureInfo.InvariantCulture);
                xml.WriteAttributeString("r", number);
                for (int c = 0; c < fields.Length; c++)
                {
                    if (fields[c] is not { } value || value is "") continue;
                    xml.WriteStartElement("c", Main);
                    xml.WriteAttributeString("r", (char)('A' + c) + number);
                    if (value is double or int)
                        xml.WriteElementString("v", Main, Convert.ToString(value, CultureInfo.InvariantCulture));
                    else
                    {
                        xml.WriteAttributeString("t", "inlineStr");
                        xml.WriteStartElement("is", Main);
                        var text = value is DateOnly day ? day.ToString("yyyy-MM-dd", CultureInfo.InvariantCulture) : value.ToString();
                        if (text?.Length > 32_767) throw new SurveyInputException("cell_limit", "Text exceeds an Excel cell.");
                        xml.WriteElementString("t", Main, text);
                        xml.WriteEndElement();
                    }
                    xml.WriteEndElement();
                }
                xml.WriteEndElement();
            }
            xml.WriteEndElement();
            xml.WriteEndElement();
        }
        Sheet(Workbook.Guide, [["입력 부호", positive], ["누적침하량 단위", "mm"], ["좌표계", "EPSG:4326"]]);
        bool cells = stations.Any(s => s.Row.HasValue || s.Column.HasValue);
        object?[] labels = cells ? [.. Workbook.StationColumns, .. Workbook.SourceCell] : Workbook.StationColumns;
        Sheet(Workbook.Registry, stations.Select(s => new object?[] { s.Id, s.Name, s.Site, s.Longitude,
            s.Latitude, s.Installed, s.Note, s.Row, s.Column }).Prepend(labels));
        foreach (var s in stations)
        {
            bool flags = s.Observations.Any(o => o.IsActual != true);
            object?[] header = flags ? [.. Workbook.MeasurementColumns, .. Workbook.ObservedFlag] : Workbook.MeasurementColumns;
            Sheet(s.Id, s.Observations.OrderBy(o => o.Date)
                .Select(o => new object?[] { o.Date, o.ValueMm, o.Note, flags ? Flag(o.IsActual) : null }).Prepend(header));
        }
        Part("xl/workbook.xml", new(main + "workbook", new XAttribute(XNamespace.Xmlns + "r", rel), sheets));
        Part("xl/_rels/workbook.xml.rels", links);
        Part("[Content_Types].xml", contents);
    }
}
