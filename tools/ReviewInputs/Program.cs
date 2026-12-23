using System.Globalization;
using PureHDF;

// Developer inputs for desktop/verify/{parity,p0}. No application code or field data is used.
CultureInfo.CurrentCulture = CultureInfo.InvariantCulture;
if (args.Length > 1) return 2;
var output = Path.GetFullPath(args.Length == 1 ? args[0] : Path.Combine("artifacts", "test-input"));
if (Directory.Exists(output) || File.Exists(output))
{
    Console.Error.WriteLine($"기존 파일과 폴더를 보존합니다. 생성할 새 경로를 지정하세요. {output}");
    return 1;
}
var parent = Directory.CreateDirectory(Path.GetDirectoryName(output)!);
var stage = parent.CreateSubdirectory($".review-inputs-{Guid.NewGuid():N}");
Survey(stage.CreateSubdirectory("실측 대조").FullName);
Quality(stage.CreateSubdirectory("품질").FullName);
stage.MoveTo(output);
Console.WriteLine(output);
return 0;

static void Survey(string folder)
{
    string[] dates = ["20191231", "20201231", "20211231", "20221231"];
    double[] vertical = [0, -2, -4, -12];
    Cube("수직", "up", "ASCENDING", vertical);
    Cube("좌표계누락", "up", "ASCENDING", vertical, noCrs: true);
    Cube("상행", "los", "ASCENDING", [0, -4, -8, -11]);
    Cube("하행", "los", "DESCENDING", [0, -2, -4, -5]);
    Cube("방향중복", "los", "ASCENDING", [0, -2, -4, -5]);
    // Four-year steps give exact 365.25-day years with no leap-year rounding.
    Cube("등간격", "up", "ASCENDING", [0, -8, -16, -48],
        epochs: ["20120101", "20160101", "20200101", "20240101"], years: 4);

    var readings = dates.Select((date, i) => $"P1,{date},{-vertical[i]},2,3,down,1");
    string csv = "gauge_id,date,ground_mm,row,col,input_positive,is_actual\n" + string.Join('\n', readings) + "\n";
    File.WriteAllText(Path.Combine(folder, "침하.csv"), csv);
    File.WriteAllText(Path.Combine(folder, "단위충돌.csv"),
        csv.Replace("ground_mm,", "ground_mm,unit,").Replace(",2,3,down", ",cm,2,3,down"));
    SurveyBook.Write(Path.Combine(folder, "침하.xlsx"), dates, repeat: false);
    SurveyBook.Write(Path.Combine(folder, "중복.xlsx"), dates, repeat: true);

    void Cube(string name, string component, string orbit, double[] observations,
        bool noCrs = false, string[]? epochs = null, int years = 1)
    {
        epochs ??= dates;
        Dictionary<string, object> metadata = new()
        {
            ["X_FIRST"] = 126.0,
            ["Y_FIRST"] = 37.0,
            ["X_STEP"] = 0.01,
            ["Y_STEP"] = -0.01,
            ["X_UNIT"] = "degrees",
            ["Y_UNIT"] = "degrees",
            ["UNIT"] = "mm",
            ["COMPONENT"] = component,
            ["FILE_TYPE"] = "timeseries",
            ["ORBIT_DIRECTION"] = orbit,
            ["REF_DATE"] = epochs[0],
            ["REF_X"] = 1,
            ["REF_Y"] = 1
        };
        if (!noCrs) metadata["EPSG"] = 4326;
        var z = new double[epochs.Length, 4, 5];
        for (int i = 0; i < epochs.Length; i++)
        {
            z[i, 2, 3] = observations[i];
            z[i, 1, 2] = years * 2 * i;
            z[i, 2, 2] = double.NaN;
        }
        new H5File { Attributes = metadata, ["date"] = epochs, ["timeseries"] = new H5Dataset(z, [2, 2, 3]) }
            .Write(Path.Combine(folder, name + ".h5"));
    }
}

static void Quality(string folder)
{
    const int height = 4, width = 15;
    string[] dates = ["20240101", "20240111", "20240121", "20240131", "20240210"];
    var values = new double[dates.Length, height, width];
    var mask = new byte[height, width];
    var coherence = new float[height, width];
    var count = new int[height, width];
    Dictionary<string, object> grid = new()
    {
        ["EPSG"] = 32652,
        ["X_FIRST"] = 419200,
        ["Y_FIRST"] = 4001000,
        ["X_STEP"] = 20,
        ["Y_STEP"] = -20
    };
    for (int r = 0; r < height; r++)
        for (int c = 0; c < width; c++)
        {
            mask[r, c] = (byte)(r == 1 && c == 4 ? 0 : 1);
            coherence[r, c] = r == 1 && c is 4 or 5 ? .3f : .9f;
            count[r, c] = r == 1 && c == 6 ? 0 : r == 1 && c == 7 ? 2 : 4;
            for (int t = 0; t < dates.Length; t++)
                values[t, r, c] = r != 1 ? (c + r + 2) * t : c switch
                {
                    1 => 10 + 2 * t,
                    2 => 0,
                    3 => double.NaN,
                    8 => t < 2 ? t : double.NaN,
                    9 => 100 + 5 * t + (t == 3 ? 1000 : 0),
                    10 => t == 1 ? double.NaN : 10 * t,
                    11 => t >= 2 ? t : double.NaN,
                    12 => t == 4 ? double.NaN : 7 * t,
                    _ => 30 + 4 * t
                };
        }
    new H5File
    {
        Attributes = new(grid) { ["FILE_TYPE"] = "timeseries", ["UNIT"] = "mm" },
        ["date"] = dates,
        ["timeseries"] = new H5Dataset(values, [2, 3, 4])
    }.Write(Path.Combine(folder, "timeseries.h5"));
    new H5File { Attributes = grid, ["mask"] = mask }.Write(Path.Combine(folder, "flags.h5"));
    new H5File { Attributes = grid, ["temporalCoherence"] = coherence }.Write(Path.Combine(folder, "weights.h5"));
    new H5File { Attributes = grid, ["numInvIfgram"] = count }.Write(Path.Combine(folder, "numInvIfgram.h5"));
}
