namespace Studio.Survey;

internal static class Workbook
{
    internal const string Guide = "작성안내";
    internal const string Registry = "실측값 데이터 목록";
    private const string LegacyRegistry = "침하판 목록";
    internal static readonly string[] StationColumns = ["실측값 데이터 ID", "표시명", "현장명", "경도", "위도", "설치일", "비고"];
    internal static readonly string[] MeasurementColumns = ["측정일", "누적침하량(mm)", "비고"];
    internal static readonly string[] SourceCell = ["원본 행", "원본 열"];
    internal static readonly string[] ObservedFlag = ["실측 여부"];

    public static SurveyDocument Read(string[] sheets, Func<string, bool, IEnumerable<SheetRow>> rows, Source source)
    {
        var survey = new SurveyBuilder(source);
        var registry = sheets.Contains(Registry) ? Registry : LegacyRegistry;
        if (!sheets.Contains(registry))
        {
            foreach (var sheet in sheets) FieldRegister.ReadSheet(rows(sheet, true), survey);
            return survey.Finish("landfill_register", "cm", "up");
        }

        var remaining = new HashSet<string>(sheets, StringComparer.Ordinal);
        remaining.Remove(registry);
        if (remaining.Remove(Guide)) ReadGuide(rows(Guide, false), survey);
        foreach (var (row, withCell) in Table(registry, rows(registry, false), StationColumns, SourceCell))
        {
            var id = row[1];
            if (id.Text.Length is < 1 or > 31 || id.Text.IndexOfAny(['\\', '/', '*', '?', ':', '[', ']']) >= 0 ||
                id.Text.StartsWith('\'') || id.Text.EndsWith('\''))
                throw id.Error("invalid_id", "측정점 ID는 시트 이름으로 사용할 수 있는 1~31자여야 합니다.");
            var station = survey.AddStation(id);
            if (!remaining.Remove(id.Text))
                throw id.Error("missing_sheet", $"ID와 같은 이름의 측정 시트가 필요합니다. {id.Text}");
            station.SetMetadata(row[2], row[3], row[4], row[5], row[6], row[7]);
            if (withCell) station.SetCell(row[8], row[9]);
            foreach (var (record, withFlag) in Table(id.Text, rows(id.Text, false), MeasurementColumns, ObservedFlag))
                survey.Observe(station, record[1], record[2], record[3],
                    withFlag ? CsvImport.Observed(record[4]) : true);
        }
        if (remaining.Count > 0)
            throw new SurveyInputException("extra_sheet", "목록에 등록되지 않은 시트가 있습니다.", remaining.First());
        return survey.Finish("v5_template");
    }

    private static void ReadGuide(IEnumerable<SheetRow> rows, SurveyBuilder survey)
    {
        bool declared = false;
        foreach (var row in rows)
        {
            if (row[1].Text == "입력 부호")
            {
                if (declared) throw row[1].Error("duplicate_sign", "입력 부호 행이 중복됩니다.");
                survey.DeclareSign(row[2]);
                declared = true;
            }
            if (row[1].Text == "누적침하량 단위" && row[2].Text != "mm")
                throw row[2].Error("invalid_unit", "표준 양식의 측정값 단위는 mm입니다.");
            if (row[1].Text == "좌표계" && row[2].Text != "EPSG:4326")
                throw row[2].Error("invalid_crs", "표준 양식에는 WGS 84 경도와 위도를 입력하세요.");
        }
    }

    private static IEnumerable<(SheetRow, bool)> Table(string sheet, IEnumerable<SheetRow> rows,
        string[] headers, string[] extension)
    {
        bool first = true;
        bool extended = false;
        foreach (var row in rows)
        {
            if (first && !row[headers.Length + 1].Empty)
            {
                extended = true;
                headers = [.. headers, .. extension];
            }
            foreach (int column in row.Cells.Keys)
                if (column > headers.Length && !row[column].Empty)
                    throw row[column].Error("extra_cells", "양식에 없는 열에 값이 있습니다.");
            if (!first)
            {
                yield return (row, extended);
                continue;
            }
            for (var i = 0; i < headers.Length; i++)
            {
                var cell = row[i + 1];
                if (row.Number != 1 || (cell.Text != headers[i] &&
                    !(headers[0] == StationColumns[0] && i == 0 && cell.Text == "침하판 ID")))
                    throw cell.Error("invalid_header", $"첫 행의 열 제목은 '{headers[i]}'이어야 합니다.");
            }
            first = false;
        }
        if (first) throw new SurveyInputException("missing_header", "첫 행에 열 제목이 필요합니다.", sheet, 1);
    }
}
