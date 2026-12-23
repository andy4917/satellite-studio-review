using System.Text;
using System.Text.RegularExpressions;
using ExcelDataReader;

namespace Studio.Survey;

/// <summary>Legacy field sheets use one eight-column block per gauge, with cumulative cm in column 7.</summary>
internal static partial class FieldRegister
{
    [GeneratedRegex(@"^관\s*리\s*번\s*호\s*[:：](.*)\z", RegexOptions.Singleline)]
    private static partial Regex Label();

    // Preserve V11 spacing conventions for identifiers such as '3 A - 5'.
    // Free-form names keep their internal spaces when joined to a coordinate CSV.
    [GeneratedRegex(@"^[0-9]+[A-Za-z]-[0-9]+\z")]
    private static partial Regex StationCode();

    private static string Compact(Cell cell) => string.Concat(cell.Text.Where(c => !char.IsWhiteSpace(c)));

    public static SurveyDocument ReadXls(Stream input, Source source)
    {
        Encoding.RegisterProvider(CodePagesEncodingProvider.Instance);
        using var reader = ExcelReaderFactory.CreateBinaryReader(input, new ExcelReaderConfiguration
        {
            FallbackEncoding = Encoding.GetEncoding(949),
            LeaveOpen = true,
            SinglePassMode = true
        });
        var survey = new SurveyBuilder(source);
        do
        {
            source.Token.ThrowIfCancellationRequested();
            ReadSheet(BinaryRows(reader, source.Token), survey);
        } while (reader.NextResult());
        return survey.Finish("landfill_register", "cm", "up");
    }

    private static IEnumerable<SheetRow> BinaryRows(IExcelDataReader reader, CancellationToken token)
    {
        int number = 0;
        while (reader.Read())
        {
            token.ThrowIfCancellationRequested();
            var row = new SheetRow(reader.Name, ++number, []);
            for (int index = 0; index < reader.FieldCount; index++)
            {
                if (reader.GetCellError(index) is { } error)
                    throw row[index + 1].Error("cell_error", $"Excel 오류 값입니다. {error}");
                var value = reader.GetValue(index);
                if (value is not null and not "") row.Cells.Add(index + 1, value);
            }
            if (row.Cells.Count > 0) yield return row;
        }
    }

    public static void ReadSheet(IEnumerable<SheetRow> rows, SurveyBuilder survey)
    {
        var blocks = new Dictionary<int, Block>();
        foreach (var row in rows)
        {
            foreach (var (column, value) in row.Cells)
            {
                if (value is not string text || !text.Contains('관')) continue;
                var label = row[column];
                var match = Label().Match(label.Text);
                if (!match.Success) continue;
                // A note below a recognized header can quote an older identifier.
                if (blocks.TryGetValue(column - 7, out var owner) && owner.Ready) continue;
                if (blocks.Keys.Any(start => start != column && Math.Abs(start - column) < 8))
                    throw label.Error("overlapping_block", "측정점별로 여덟 열씩 겹치지 않게 배치하세요.");
                string id = match.Groups[1].Value.Trim();
                string code = string.Concat(id.Where(c => !char.IsWhiteSpace(c)));
                if (StationCode().IsMatch(code)) id = code;
                if (id.Any(char.IsControl))
                    throw label.Error("invalid_id", "관리번호를 한 줄에 입력하세요.");
                if (blocks.TryGetValue(column, out var previous)) previous.Finish();
                blocks[column] = new Block(label, survey.AddStation(label with { Value = id }));
            }
            foreach (var block in blocks.Values) block.Read(row, survey);
        }
        foreach (var block in blocks.Values) block.Finish();
    }

    private sealed class Block(Cell label, Station station)
    {
        private bool _centimetres;
        public bool Ready { get; private set; }

        public void Read(SheetRow row, SurveyBuilder survey)
        {
            if (row.Number <= label.Row) return;
            int start = label.Column;
            var date = row[start + 1];
            var total = row[start + 6];
            if (!Ready)
            {
                if (row.Number > label.Row + 6) throw HeaderError();
                for (int i = start; i < start + 8; i++)
                    _centimetres |= Compact(row[i]).Contains("침하량(cm)", StringComparison.OrdinalIgnoreCase);
                if (Compact(date) == "일자" && Compact(total) is "누계" or "누적")
                {
                    if (!_centimetres) throw HeaderError();
                    Ready = true;
                }
                return;
            }
            if (date.Empty && total.Empty) return;
            survey.Observe(station, date, total, row[start + 7], centimetres: true);
        }

        public void Finish()
        {
            if (!Ready) throw HeaderError();
            if (station.Records.Count == 0)
                throw label.Error("missing_records", $"{station.Id}에 누적 측정값이 없습니다.");
        }

        private SurveyInputException HeaderError() =>
            label.Error("field_header", $"{station.Id}의 일자와 침하량(cm) 누계 열을 확인하세요.");
    }
}
