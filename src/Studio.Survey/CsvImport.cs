using System.Text;
using Microsoft.VisualBasic.FileIO;

namespace Studio.Survey;

internal sealed class CsvImport
{
    private readonly TextFieldParser _parser;
    private readonly Dictionary<string, int> _headers = new(StringComparer.Ordinal);
    private string[] _fields = [];
    private int _row;

    private CsvImport(TextFieldParser parser)
    {
        _parser = parser;
        parser.SetDelimiters(",");
        parser.TrimWhiteSpace = false;
        parser.HasFieldsEnclosedInQuotes = true;
        var header = parser.ReadFields() ?? throw new SurveyInputException("empty_csv", "CSV에 열 제목이 없습니다.");
        for (var i = 0; i < header.Length; i++)
        {
            var key = header[i].Trim().TrimStart('\uFEFF');
            if (key.Length == 0 || !_headers.TryAdd(key, i))
                throw new SurveyInputException("invalid_header", "빈 열 제목 또는 중복된 열 제목입니다.", "CSV", 1, i + 1);
        }
        Require("gauge_id");
    }

    public static SurveyDocument Read(Stream input, Source source) => Parse(input, source.Token, csv =>
    {
        csv.Require("date", "ground_mm");
        csv.RequirePair("lon", "lat");
        csv.RequirePair("row", "col");
        var units = csv._headers.Keys.Where(key => key.ToLowerInvariant() is "unit" or "ground_unit" or "단위").ToArray();
        var survey = new SurveyBuilder(source);
        while (csv.Next(source.Token))
        {
            foreach (var name in units)
            {
                var unit = csv[name];
                if (!unit.Empty && unit.Text.ToLowerInvariant() is not
                    ("mm" or "millimeter" or "millimeters" or "millimetre" or "millimetres" or "㎜" or "밀리미터"))
                    throw unit.Error("unit_conflict", $"ground_mm은 밀리미터 단위입니다. {name} 열의 단위와 값을 확인하세요.");
            }
            var station = survey.AddStation(csv["gauge_id"], repeated: true);
            if (!csv["input_positive"].Empty) survey.DeclareSign(csv["input_positive"]);
            station.SetMetadata(csv["name"], csv["site"], csv["lon"], csv["lat"], csv["installed"], csv["plate_note"]);
            station.SetCell(csv["row"], csv["col"]);
            var flag = csv["is_actual"];
            bool? actual = flag.Text.ToLowerInvariant() switch
            {
                "1" or "true" or "yes" => true,
                "0" or "false" or "no" => false,
                "" => null,
                _ => throw flag.Error("invalid_flag", "is_actual에는 1(관측), 0(보간) 또는 공란을 입력하세요.")
            };
            survey.Observe(station, csv["date"], csv["ground_mm"],
                           csv._headers.ContainsKey("note") ? csv["note"] : csv["비고"], actual);
        }
        return survey.Finish("csv");
    });

    public static IReadOnlyList<SurveyCoordinate> ReadCoordinates(Stream input, int maxRows, CancellationToken token) =>
        Parse(input, token, csv =>
        {
            csv.RequirePair("lon", "lat");
            csv.RequirePair("x_utm52n", "y_utm52n");
            if (!csv._headers.ContainsKey("lon") && !csv._headers.ContainsKey("x_utm52n"))
                throw new SurveyInputException("missing_header", "lon, lat 또는 x_utm52n, y_utm52n 열이 필요합니다.", "CSV", 1);
            var records = new List<SurveyCoordinate>();
            var ids = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            while (csv.Next(token))
            {
                var id = csv["gauge_id"];
                if (id.Empty || !ids.Add(id.Text))
                    throw id.Error("mapping_id", "좌표 매핑 ID가 비었거나 중복되었습니다.");
                if (records.Count == maxRows) throw id.Error("row_limit", "좌표 행 제한을 초과했습니다.");
                records.Add(csv.Coordinate(id));
            }
            if (records.Count == 0) throw new SurveyInputException("empty_mapping", "좌표 매핑 자료가 없습니다.");
            return records.AsReadOnly();
        });

    private SurveyCoordinate Coordinate(Cell id)
    {
        // A mapping can mix coordinate systems across stations. Validate every
        // populated pair before asking the user to resolve an ambiguous row.
        var (lon, lat) = Cell.Coordinates(this["lon"], this["lat"]);
        var x = this["x_utm52n"];
        var y = this["y_utm52n"];
        if (x.Empty != y.Empty)
            throw (x.Empty ? x : y).Error("partial_coordinates", "x_utm52n과 y_utm52n을 함께 입력하세요.");
        if (!x.Empty)
        {
            double easting = x.Number(), northing = y.Number();
            if (lon.HasValue)
                throw x.Error("ambiguous_coordinates",
                    $"{id.Text}에 좌표가 두 쌍 있습니다. 경위도 또는 UTM 52N 중 한 쌍만 남기세요.");
            return new(id.Text, easting, northing, "EPSG:32652");
        }
        if (lon is null || lat is null)
            throw id.Error("missing_coordinates", "좌표 매핑에는 경위도 또는 UTM 52N 좌표가 필요합니다.");
        return new(id.Text, lon.Value, lat.Value, "EPSG:4326");
    }

    private static T Parse<T>(Stream input, CancellationToken token, Func<CsvImport, T> read)
    {
        T Decode(Encoding encoding)
        {
            using var parser = new TextFieldParser(input, encoding, detectEncoding: false, leaveOpen: true);
            try
            {
                return read(new CsvImport(parser));
            }
            catch (MalformedLineException error)
            {
                throw new SurveyInputException("invalid_csv", "CSV 따옴표와 구분자를 확인하세요.",
                    "CSV", (int)error.LineNumber, inner: error);
            }
            catch (SurveyInputException error) when (error.Row is > 0)
            {
                // TextFieldParser skips blank lines within ReadFields. Its LineNumber
                // beforehand can therefore refer to an earlier blank line. Resolve
                // the physical line only on failure, without buffering valid files.
                input.Position = 0;
                using var source = new StreamReader(input, encoding, detectEncodingFromByteOrderMarks: false, leaveOpen: true);
                for (int row = 1; source.ReadLine() is { } text; row++)
                {
                    token.ThrowIfCancellationRequested();
                    if (row < error.Row || string.IsNullOrWhiteSpace(text)) continue;
                    if (row != error.Row) throw error.AtRow(row);
                    break;
                }
                throw;
            }
        }

        try
        {
            return Decode(new UTF8Encoding(encoderShouldEmitUTF8Identifier: true, throwOnInvalidBytes: true));
        }
        catch (DecoderFallbackException)
        {
            input.Position = 0;
            try
            {
                return Decode(CodePagesEncodingProvider.Instance.GetEncoding(949,
                    EncoderFallback.ExceptionFallback, DecoderFallback.ExceptionFallback)!);
            }
            catch (DecoderFallbackException error)
            {
                throw new SurveyInputException("invalid_encoding", "UTF-8 또는 CP949 CSV가 필요합니다.", inner: error);
            }
        }
    }

    private void Require(params string[] names)
    {
        foreach (var name in names)
            if (!_headers.ContainsKey(name))
                throw new SurveyInputException("missing_header", $"필수 열 {name}이 없습니다.", "CSV", 1);
    }

    private void RequirePair(string first, string second)
    {
        if (_headers.ContainsKey(first) || _headers.ContainsKey(second)) Require(first, second);
    }

    private bool Next(CancellationToken token)
    {
        token.ThrowIfCancellationRequested();
        _row = (int)_parser.LineNumber;
        if (_parser.ReadFields() is not { } fields) return false;
        if (fields.Length > _headers.Count)
            throw new SurveyInputException("extra_cells", "열 제목보다 값이 많습니다.", "CSV", _row, _headers.Count + 1);
        _fields = fields;
        return true;
    }

    private Cell this[string key] => _headers.TryGetValue(key, out int index)
        ? new Cell("CSV", _row, index + 1, index < _fields.Length ? _fields[index] : null)
        : new Cell("CSV", _row, 0, null);
}
