using System.Globalization;
using System.IO.Compression;
using System.Xml;
using System.Xml.Linq;

namespace Studio.Survey;

internal sealed record SheetRow(string Sheet, int Number, Dictionary<int, object?> Cells, bool Date1904 = false)
{
    public Cell this[int column] => new(Sheet, Number, column, Cells.GetValueOrDefault(column), Date1904);
}

/// <summary>Read only OOXML worksheet values and workbook metadata. No Office automation.</summary>
internal sealed class XlsxImport(ZipArchive archive, Source source)
{
    private static readonly XNamespace Main = "http://schemas.openxmlformats.org/spreadsheetml/2006/main";
    private static readonly XNamespace Rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships";
    private const int MemberLimit = 64 * 1024 * 1024;
    private readonly Dictionary<string, string> _sheets = new(StringComparer.Ordinal);
    private readonly List<string> _strings = [];
    private bool _date1904;

    public static SurveyDocument Read(Stream input, Source source)
    {
        using var archive = new ZipArchive(input, ZipArchiveMode.Read, leaveOpen: true);
        var book = new XlsxImport(archive, source);
        book.ReadDirectory();
        return Workbook.Read(book._sheets.Keys.ToArray(), book.Rows, source);
    }

    private void ReadDirectory()
    {
        var names = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        long bytes = 0;
        foreach (var part in archive.Entries)
        {
            source.Token.ThrowIfCancellationRequested();
            if (!names.Add(part.FullName))
                throw new SurveyInputException("duplicate_part", "Excel 파일 구성 요소가 중복됩니다.");
            if (part.Length > MemberLimit || (bytes += part.Length) > 2L * MemberLimit)
                throw new SurveyInputException("workbook_limit", "통합 문서 크기 제한을 초과했습니다.");
        }
        var links = new Dictionary<string, string>(StringComparer.Ordinal);
        using (var reader = Open("xl/_rels/workbook.xml.rels"))
        {
            while (reader.Read())
            {
                if (reader.NodeType != XmlNodeType.Element || reader.LocalName != "Relationship") continue;
                if (reader.GetAttribute("TargetMode") == "External") continue;
                var target = reader.GetAttribute("Target") ?? "";
                if (target.Contains('\\') || target.Contains(':') || target.Split('/').Contains(".."))
                    throw new SurveyInputException("invalid_target", "외부 시트 경로를 사용할 수 없습니다.");
                if (!links.TryAdd(reader.GetAttribute("Id") ?? "", target.StartsWith('/') ? target[1..] : "xl/" + target))
                    throw new SurveyInputException("duplicate_link", "시트 연결이 중복됩니다.");
            }
        }
        var sheets = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        var targets = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        using (var reader = Open("xl/workbook.xml"))
        {
            while (reader.Read())
            {
                if (reader.NodeType != XmlNodeType.Element || reader.NamespaceURI != Main.NamespaceName) continue;
                if (reader.LocalName == "workbookPr")
                    _date1904 = reader.GetAttribute("date1904")?.ToLowerInvariant() is "1" or "true";
                if (reader.LocalName != "sheet") continue;
                var name = reader.GetAttribute("name") ?? "";
                var id = reader.GetAttribute("id", Rel.NamespaceName);
                if (string.IsNullOrWhiteSpace(name) || !sheets.Add(name))
                    throw new SurveyInputException("sheet_name", "시트 이름이 비어 있거나 중복됩니다.", name);
                if (id is null || !links.TryGetValue(id, out var path) || !path.StartsWith("xl/worksheets/", StringComparison.Ordinal))
                    throw new SurveyInputException("sheet_link", "시트 연결 정보를 찾을 수 없습니다.", name);
                if (!targets.Add(path))
                    throw new SurveyInputException("duplicate_link", "두 시트가 동일한 데이터에 연결되어 있습니다.", name);
                _sheets.Add(name, path);
            }
        }
        if (archive.GetEntry("xl/sharedStrings.xml") is not null)
        {
            using var reader = Open("xl/sharedStrings.xml");
            while (reader.Read())
            {
                if (reader.NodeType != XmlNodeType.Element || reader.LocalName != "si") continue;
                source.Token.ThrowIfCancellationRequested();
                using var subtree = reader.ReadSubtree();
                _strings.Add(RichText(XElement.Load(subtree)));
            }
        }
    }

    private XmlReader Open(string name)
    {
        var entry = archive.GetEntry(name) ?? throw new SurveyInputException("missing_part", $"파일에 {name}이 없습니다.");
        return XmlReader.Create(entry.Open(), new XmlReaderSettings
        {
            CloseInput = true,
            DtdProcessing = DtdProcessing.Prohibit,
            XmlResolver = null,
            MaxCharactersInDocument = MemberLimit
        });
    }

    private static string RichText(XElement cell) => string.Concat(cell.Descendants(Main + "t").Select(t => t.Value));

    private IEnumerable<SheetRow> Rows(string sheet, bool fieldLayout)
    {
        using var reader = Open(_sheets[sheet]);
        int previous = 0;
        while (reader.Read())
        {
            if (reader.NodeType != XmlNodeType.Element || reader.NamespaceURI != Main.NamespaceName) continue;
            source.Token.ThrowIfCancellationRequested();
            if (reader.LocalName == "mergeCells" && !fieldLayout)
                throw new SurveyInputException("merged_cells", "양식의 병합 셀을 해제하세요.", sheet);
            if (reader.LocalName != "row") continue;
            int number = previous + 1;
            if (reader.GetAttribute("r") is { } raw &&
                (!int.TryParse(raw, NumberStyles.None, CultureInfo.InvariantCulture, out number) ||
                 number <= previous || number > 1_048_576))
                throw new SurveyInputException("row_number", "행 번호가 잘못되었거나 중복됩니다.", sheet, number);
            previous = number;
            using var subtree = reader.ReadSubtree();
            var row = new SheetRow(sheet, number, [], _date1904);
            foreach (var item in XElement.Load(subtree).Elements(Main + "c"))
            {
                var reference = (string?)item.Attribute("r") ?? "";
                int column = Column(reference, sheet, number);
                if (!row.Cells.TryAdd(column, Value(item, row[column], fieldLayout)))
                    throw row[column].Error("duplicate_cell", "셀 주소가 중복됩니다.");
            }
            if (row.Cells.Keys.Any(column => !row[column].Empty)) yield return row;
        }
    }

    private static int Column(string reference, string sheet, int row)
    {
        int index = 0, column = 0;
        while (index < reference.Length && index < 3 && reference[index] is >= 'A' and <= 'Z')
            column = column * 26 + reference[index++] - 'A' + 1;
        if (column is < 1 or > 16384 || reference[index..] != row.ToString(CultureInfo.InvariantCulture))
            throw new SurveyInputException("cell_address", $"잘못된 셀 주소입니다. {reference}", sheet, row);
        return column;
    }

    private object? Value(XElement item, Cell cell, bool fieldLayout)
    {
        var raw = item.Element(Main + "v")?.Value;
        if (item.Element(Main + "f") is not null && (!fieldLayout || string.IsNullOrEmpty(raw)))
            throw cell.Error("formula", "수식 대신 계산된 값을 입력하세요.");
        return (string?)item.Attribute("t") switch
        {
            "inlineStr" => RichText(item),
            "s" => int.TryParse(raw, out int index) && index >= 0 && index < _strings.Count
                ? _strings[index] : throw cell.Error("shared_string", "잘못된 문자열 참조입니다."),
            "str" or "d" => raw,
            "b" => raw == "1",
            "e" => throw cell.Error("cell_error", $"Excel 오류 값입니다. {raw}"),
            "n" or null => string.IsNullOrEmpty(raw) ? null : (cell with { Value = raw }).Number(),
            _ => throw cell.Error("cell_type", "지원하지 않는 셀 유형입니다.")
        };
    }
}
