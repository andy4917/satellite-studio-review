using System.Globalization;
using System.Text.RegularExpressions;

namespace Studio.Survey;

internal readonly partial record struct Cell(string Sheet, int Row, int Column, object? Value, bool Date1904 = false)
{
    public string Text => Convert.ToString(Value, CultureInfo.InvariantCulture)?.Trim() ?? "";
    public bool Empty => Value is null || Value is string text && string.IsNullOrWhiteSpace(text);

    public SurveyInputException Error(string code, string message) =>
        new(code, message, Sheet, Row, Column > 0 ? Column : null);

    public double Number()
    {
        if (!double.TryParse(Text, NumberStyles.Float, CultureInfo.InvariantCulture, out var number) ||
            !double.IsFinite(number))
            throw Error("invalid_number", "유한한 숫자를 입력하세요.");
        return number;
    }

    public int GridIndex()
    {
        if (!int.TryParse(Text, NumberStyles.None, CultureInfo.InvariantCulture, out int index))
            throw Error("invalid_cell", "행과 열은 0부터 시작하는 정수여야 합니다.");
        return index;
    }

    [GeneratedRegex(@"^\d{4}-\d{2}-\d{2}T00:00:00(?:\.0+)?(?:Z|\+00:00)?$", RegexOptions.CultureInvariant)]
    private static partial Regex Midnight();

    public DateOnly Date()
    {
        if (Empty) throw Error("missing_date", "측정일이 비어 있습니다.");
        if (Value is DateTime time && time.TimeOfDay == TimeSpan.Zero)
            return DateOnly.FromDateTime(time);
        if (Value is double or int or long)
        {
            double serial = Number();
            if (serial == Math.Truncate(serial) && (Date1904 || serial != 60))
            {
                // The 1900 Excel calendar includes a fictitious leap day at serial 60.
                var epoch = Date1904 ? new DateOnly(1904, 1, 1)
                    : serial < 60 ? new DateOnly(1899, 12, 31) : new DateOnly(1899, 12, 30);
                var days = epoch.DayNumber + serial;
                if (days >= 0 && days <= DateOnly.MaxValue.DayNumber) return DateOnly.FromDayNumber((int)days);
            }
        }
        else if (Value is string)
        {
            var text = Text;
            if (Midnight().IsMatch(text)) text = text[..10];
            if (DateOnly.TryParseExact(text, ["yyyy-MM-dd", "yyyyMMdd"], CultureInfo.InvariantCulture,
                                       DateTimeStyles.None, out var day)) return day;
        }
        throw Error("invalid_date", "시각이 없는 실제 날짜를 입력하세요. YYYY-MM-DD 또는 YYYYMMDD 형식을 사용하세요.");
    }

    public static (double? Longitude, double? Latitude) Coordinates(Cell longitude, Cell latitude)
    {
        if (longitude.Empty && latitude.Empty) return (null, null);
        if (longitude.Empty || latitude.Empty)
            throw (longitude.Empty ? longitude : latitude).Error("partial_coordinates", "경도와 위도는 함께 입력하세요.");
        var lon = longitude.Number();
        var lat = latitude.Number();
        if (lon is < -180 or > 180) throw longitude.Error("longitude", "EPSG:4326 경도는 -180~180도입니다.");
        if (lat is < -90 or > 90) throw latitude.Error("latitude", "EPSG:4326 위도는 -90~90도입니다.");
        return (lon, lat);
    }
}

internal sealed class SurveyBuilder(Source source)
{
    private readonly Dictionary<string, Station> _stations = new(StringComparer.OrdinalIgnoreCase);
    private string? _positive = source.Positive;
    private int _observations;

    public void DeclareSign(Cell sign)
    {
        if (sign.Text is not ("up" or "down"))
            throw sign.Error("invalid_sign", "입력 부호는 up 또는 down이어야 합니다.");
        if (_positive is not null && _positive != sign.Text)
            throw sign.Error("sign_conflict", "서로 다른 입력 부호가 지정되었습니다.");
        _positive = sign.Text;
    }

    public Station AddStation(Cell id, bool repeated = false)
    {
        if (id.Empty) throw id.Error("missing_id", "실측값 데이터 ID를 입력하세요.");
        if (_stations.TryGetValue(id.Text, out var station))
        {
            if (repeated && station.Id == id.Text) return station;
            throw id.Error("duplicate_id", $"실측값 데이터 ID가 중복됩니다. {id.Text}");
        }
        if (_stations.Count == source.MaxRows) throw id.Error("row_limit", "측정점 개수 제한을 초과했습니다.");
        station = new Station(id.Text);
        _stations.Add(id.Text, station);
        return station;
    }

    public void Observe(Station station, Cell day, Cell value, Cell note, bool? actual = true, bool centimetres = false)
    {
        if (++_observations > source.MaxRows) throw day.Error("row_limit", "측정 행 제한을 초과했습니다.");
        var date = day.Date();
        var mm = value.Number() * (centimetres ? 10 : 1);
        if (!double.IsFinite(mm)) throw value.Error("invalid_number", "mm 단위로 표시할 수 없는 값입니다.");
        if (!station.Records.TryAdd(date, new SurveyObservation(date, mm, actual, note.Text)))
            throw day.Error("duplicate_date", $"{station.Id} 측정일이 중복됩니다. {date:yyyy-MM-dd}");
    }

    public SurveyDocument Finish(string format, string inputUnit = "mm", string fallbackSign = "down")
    {
        source.Token.ThrowIfCancellationRequested();
        if (_stations.Count == 0) throw new SurveyInputException("empty_survey", "측정점이 없습니다.");
        var stations = _stations.Values.Select(station => station.Finish()).ToArray();
        return new(source.Path, format, inputUnit, _positive ?? fallbackSign, _positive is not null,
            Array.AsReadOnly(stations), source.Sha256);
    }
}

internal sealed class Station(string id)
{
    public string Id { get; } = id;
    public SortedDictionary<DateOnly, SurveyObservation> Records { get; } = [];
    private double? _longitude, _latitude;
    private int? _row, _column;
    private string? _name, _site, _note;
    private DateOnly? _installed;

    public void SetMetadata(Cell name, Cell site, Cell longitude, Cell latitude, Cell installed, Cell note)
    {
        var (lon, lat) = Cell.Coordinates(longitude, latitude);
        if (lon is not null)
        {
            if (_longitude is not null && (_longitude != lon || _latitude != lat))
                throw longitude.Error("station_conflict", "한 측정점의 좌표가 서로 다릅니다.");
            (_longitude, _latitude) = (lon, lat);
        }
        if (!installed.Empty)
        {
            var day = installed.Date();
            if (_installed is not null && _installed != day)
                throw installed.Error("station_conflict", "한 측정점의 설치일이 서로 다릅니다.");
            _installed = day;
        }
        _name = Label(_name, name);
        _site = Label(_site, site);
        _note = Label(_note, note);
    }

    private static string? Label(string? current, Cell value)
    {
        if (value.Empty) return current;
        if (current is not null && current != value.Text)
            throw value.Error("station_conflict", "같은 측정점의 정보가 서로 다릅니다.");
        return value.Text;
    }

    public void SetCell(Cell row, Cell column)
    {
        if (row.Empty && column.Empty) return;
        var r = row.GridIndex();
        var c = column.GridIndex();
        if (_row is not null && (_row != r || _column != c))
            throw row.Error("station_conflict", "한 측정점의 격자 위치가 서로 다릅니다.");
        (_row, _column) = (r, c);
    }

    public SurveyStation Finish() => new(Id, _name ?? Id, _site ?? "", _longitude, _latitude,
        _row, _column, _installed, _note ?? "", Array.AsReadOnly(Records.Values.ToArray()));
}
