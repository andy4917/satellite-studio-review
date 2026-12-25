// 넓은 지도, 묶음 읽기, 취소, 속도 지도 확인에 쓸 입력을 임시 폴더에 만든다. 제공된 artifacts/test-input 은 가장 큰 격자도 작아서
// 여러 조각으로 나뉘지 않고 취소할 틈이 없다. 앱에는 들어가지 않고, 결과값은 언제나 실제 엔진이 계산한다.
using PureHDF;
using PureHDF.Filters;
using PureHDF.VOL.Native;

string root = args[0];
// 연평균 속도로 저장할 수 있는 칸은 넘고 변위로 저장할 수 있는 칸은 넘지 않는 시계열은 220 MB라 필요한 검사만 만든다.
// 한 덩어리가 엔진의 읽기 한도 512 MB를 넘는 파일도 함께 만든다. 값이 모두 0이라 압축하면 작다.
if (args.Contains("large"))
{
    const int side = 4303;
    var values = new float[3, side, side];
    for (int t = 1; t < 3; t++) for (int r = 0; r < side; r++) for (int c = 0; c < side; c++) values[t, r, c] = -0.002f * t * r / side;
    var attributes = Grid();
    attributes["FILE_TYPE"] = "timeseries"; attributes["UNIT"] = "m"; attributes["REF_Y"] = 0; attributes["REF_X"] = 0; attributes["REF_DATE"] = "20220103";
    new H5File { Attributes = attributes, ["date"] = Dates(3, 12), ["timeseries"] = new H5Dataset(values, [1, 256, 256]) }.Write(Path.Combine(root, "큰 시계열.h5"));
    var packed = new H5DatasetCreation(Filters: [DeflateFilter.Id]); var whole = Grid(); whole["FILE_TYPE"] = "timeseries"; whole["UNIT"] = "m"; whole["REF_Y"] = 0; whole["REF_X"] = 0; whole["REF_DATE"] = "20220103";
    new H5File { Attributes = whole, ["date"] = Dates(2, 12), ["timeseries"] = new H5Dataset(new float[2, 8200, 8200], [2, 8200, 8200], datasetCreation: packed) }.Write(Path.Combine(root, "큰 덩어리 시계열.h5"));
    var speed = Grid(30); speed["FILE_TYPE"] = "velocity"; speed["UNIT"] = "m/year"; speed["START_DATE"] = "20220103"; speed["END_DATE"] = "20231224";
    new H5File { Attributes = speed, ["velocity"] = new H5Dataset(new float[11600, 11600], [11600, 11600], datasetCreation: packed) }.Write(Path.Combine(root, "큰 덩어리 속도.h5"));
}
Dictionary<string, object> Grid(int pixel = 20) => new()
{
    ["EPSG"] = 32652, ["X_FIRST"] = 500000, ["Y_FIRST"] = 4100000, ["X_STEP"] = pixel, ["Y_STEP"] = -pixel
};
string[] Dates(int count, int step) => [.. Enumerable.Range(0, count).Select(i => new DateTime(2022, 1, 3).AddDays(i * step).ToString("yyyyMMdd"))];

// 넓은 시계열. 가라앉는 웅덩이 하나, 솟는 곳 하나, 관측이 빠진 띠 하나.
{
    const int days = 40, rows = 1024, columns = 1536;
    var values = new float[days, rows, columns];
    var noise = new Random(7);
    for (int r = 0; r < rows; r++) for (int c = 0; c < columns; c++)
    {
        double sink = Math.Exp(-(Math.Pow(r - 420, 2) + Math.Pow(c - 560, 2)) / 42000), rise = Math.Exp(-(Math.Pow(r - 700, 2) + Math.Pow(c - 1150, 2)) / 26000);
        bool gap = c - r * 0.4 is > 760 and < 830;
        for (int t = 0; t < days; t++)
            values[t, r, c] = gap || t > 1 && r < 120 ? float.NaN : t == 0 ? 0 : (float)((-0.0016 * sink + 0.0008 * rise) * t + (noise.NextDouble() - 0.5) * 0.0016);
    }
    var attributes = Grid();
    attributes["FILE_TYPE"] = "timeseries"; attributes["UNIT"] = "m"; attributes["REF_Y"] = 940; attributes["REF_X"] = 80; attributes["REF_DATE"] = "20220103";
    new H5File { Attributes = attributes, ["date"] = Dates(days, 12), ["timeseries"] = new H5Dataset(values, [1, 256, 256]) }.Write(Path.Combine(root, "넓은 시계열.h5"));
}
// 표의 한 쪽(200칸)에 다 들어가지 않는 작은 시계열. 마지막 칸이 둘째 쪽 끝에 있고, 한 칸은 끝 날의 관측이 없다.
{
    const int days = 6, side = 20;
    var values = new float[days, side, side];
    for (int t = 1; t < days; t++) for (int r = 0; r < side; r++) for (int c = 0; c < side; c++)
        values[t, r, c] = t == days - 1 && r == 3 && c == 4 ? float.NaN : (float)(t * (-0.0012 + 0.00011 * r - 0.00004 * c) + 0.0004 * Math.Sin(t * 2 + r + c));
    var attributes = Grid();
    attributes["FILE_TYPE"] = "timeseries"; attributes["UNIT"] = "m"; attributes["REF_Y"] = 0; attributes["REF_X"] = 0; attributes["REF_DATE"] = "20220103";
    for (int t = 0; t < days; t++) values[t, 0, 0] = 0;
    new H5File { Attributes = attributes, ["date"] = Dates(days, 12), ["timeseries"] = new H5Dataset(values, [1, side, side]) }.Write(Path.Combine(root, "작은 시계열.h5"));
    attributes["EPSG"] = 32633; attributes["X_FIRST"] = 380000; attributes["Y_FIRST"] = 5030000;
    new H5File { Attributes = attributes, ["date"] = Dates(days, 12), ["timeseries"] = new H5Dataset(values, [1, side, side]) }.Write(Path.Combine(root, "나라 밖 시계열.h5"));
}
// 이미 계산된 속도 지도. 시간축이 없다.
{
    var values = new float[30, 40];
    for (int r = 0; r < 30; r++) for (int c = 0; c < 40; c++) values[r, c] = c < 4 ? float.NaN : (float)(-0.02 * Math.Exp(-(Math.Pow(r - 15, 2) + Math.Pow(c - 22, 2)) / 60));
    var attributes = Grid(30);
    attributes["FILE_TYPE"] = "velocity"; attributes["UNIT"] = "m/year"; attributes["START_DATE"] = "20220103"; attributes["END_DATE"] = "20231224";
    new H5File { Attributes = attributes, ["velocity"] = values }.Write(Path.Combine(root, "velocity.h5"));
    new H5File { Attributes = attributes, ["velocity"] = values, ["velocityStd"] = new float[15, 20] }.Write(Path.Combine(root, "어긋난 표준편차.h5"));
}
// 여러 조각으로 나뉘는 속도 지도. 원본 표준편차, 0으로 적힌 구역, 값이 없는 띠, 품질 자료가 함께 있다. test-input에는 속도 파일이 없다.
{
    const int rows = 600, columns = 900;
    var values = new float[rows, columns]; var deviation = new float[rows, columns]; var quality = new float[rows, columns]; var mask = new byte[rows, columns];
    for (int r = 0; r < rows; r++) for (int c = 0; c < columns; c++)
    {
        double sink = Math.Exp(-(Math.Pow(r - 240, 2) + Math.Pow(c - 330, 2)) / 16000), rise = Math.Exp(-(Math.Pow(r - 410, 2) + Math.Pow(c - 640, 2)) / 9000);
        bool none = c + r * 0.3 is > 780 and < 830, still = r > 500 && c < 160;
        values[r, c] = none ? float.NaN : still ? 0 : (float)(-0.045 * sink + 0.018 * rise + 0.0012);
        deviation[r, c] = none ? float.NaN : (float)(0.0008 + 0.0035 * c / columns);
        quality[r, c] = none ? 0 : (float)(0.98 - 0.5 * r / rows);
        mask[r, c] = (byte)(r is > 60 and < 130 && c is > 560 and < 720 ? 0 : 1);
    }
    var attributes = Grid(30); attributes["X_UNIT"] = "meters"; attributes["Y_UNIT"] = "meters";
    Dictionary<string, object> With(string type, string unit) => new(attributes) { ["FILE_TYPE"] = type, ["UNIT"] = unit };
    var velocity = With("velocity", "m/year"); velocity["START_DATE"] = "20220103"; velocity["END_DATE"] = "20231224"; velocity["REF_Y"] = 560; velocity["REF_X"] = 60;
    new H5File { Attributes = velocity, ["velocity"] = values, ["velocityStd"] = deviation }.Write(Path.Combine(root, "넓은 속도.h5"));
    new H5File { Attributes = With("mask", "1"), ["mask"] = mask }.Write(Path.Combine(root, "속도 마스크.h5"));
    new H5File { Attributes = With("temporalCoherence", "1"), ["temporalCoherence"] = quality }.Write(Path.Combine(root, "속도 일관성.h5"));
}
// 위의 지도들이 놓인 곳의 가상 땅. 높이 파일 하나는 단위를 적지 않고, 하나는 다른 곳에 있다.
{
    const int rows = 700, columns = 760, step = 90;
    var heights = new float[rows, columns];
    for (int r = 0; r < rows; r++) for (int c = 0; c < columns; c++)
    {
        double ridge = Math.Exp(-Math.Pow(c - 330 - 40 * Math.Sin(r / 60d), 2) / 5200), hill = Math.Exp(-(Math.Pow(r - 360, 2) + Math.Pow(c - 560, 2)) / 4200), rough = Math.Sin(r / 7d) * Math.Cos(c / 9d) + Math.Sin((r + c) / 17d);
        heights[r, c] = r < 40 ? float.NaN : (float)(60 + 620 * ridge + 380 * hill + 26 * rough);
    }
    Dictionary<string, object> Land(int west) => new() { ["EPSG"] = 32652, ["X_FIRST"] = west, ["Y_FIRST"] = 4125000, ["X_STEP"] = step, ["Y_STEP"] = -step, ["X_UNIT"] = "meters", ["Y_UNIT"] = "meters", ["FILE_TYPE"] = "geometry" };
    var known = Land(480000); known["UNIT"] = "m";
    new H5File { Attributes = known, ["height"] = heights }.Write(Path.Combine(root, "높이.h5"));
    new H5File { Attributes = Land(480000), ["height"] = heights }.Write(Path.Combine(root, "단위 없는 높이.h5"));
    var away = Land(700000); away["UNIT"] = "m";
    new H5File { Attributes = away, ["height"] = heights }.Write(Path.Combine(root, "다른 곳 높이.h5"));
}
// 읽을 수 없는 파일.
File.WriteAllBytes(Path.Combine(root, "깨진 파일.h5"), [0x89, 0x48, 0x44, 0x46, 0x0d, 0x0a, 0x1a, 0x0a, .. new byte[200]]);
File.WriteAllText(Path.Combine(root, "날짜 없는 기록.csv"), "station,value\nA,1\n");
