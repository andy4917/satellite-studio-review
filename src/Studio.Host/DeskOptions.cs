using System.Globalization;
using Studio.Backend;
using Studio.MintPy;
using Studio.Raster;
using Studio.Science;

namespace Studio.Host;

/// <summary>Only file selection and explicit scientific choices enter a local plan.</summary>
internal sealed record DeskOptions(string Directory, DatasetInput Input, Period Period,
    StudyPoint? Focus, StudyReference? RelativeTo)
{
    public static DeskOptions Parse(string[] args)
    {
        if (args is not ["plan", var source, var directory, var measure, ..] || args.Length % 2 != 0)
            throw new ArgumentException("plan <자료.h5> <새 작업 폴더> <change|velocity|epoch> [설정 값]");
        var kind = measure switch
        {
            "change" => Measure.Change,
            "velocity" => Measure.Velocity,
            "epoch" => Measure.Epoch,
            _ => throw new ArgumentException("기간 변위 change, 연간 속도 velocity, 관측일 변위 epoch 중 하나를 선택하세요.")
        };
        var options = new Choices(args, 4, allowPeriod: true);
        if (kind != Measure.Velocity && (options.Has("--exclude") || options.Has("--minimum")))
            throw new ArgumentException("--minimum과 --exclude는 연간 속도에만 적용됩니다.");
        var period = new Period(kind, options.Day("--start"), options.Day("--end"),
            options.Get("--minimum") is string n ? Whole(n) : new Period(kind).MinimumSamples,
            options.Get("--exclude") is string list ? Array.ConvertAll(list.Split(','), Date) : null);
        var point = options.Point("--reference");
        var day = options.Day("--reference-date");
        var win = options.Numbers("--window", 4);
        var input = new DatasetInput(PathOf(source),
            win is null ? null : new RasterWindow(win[0], win[1], win[2], win[3]),
            options.Mask, options.Coherence, options.Threshold, options.Get("--dataset") ?? "timeseries");
        return new(PathOf(directory), input, period, options.Point("--point"),
            point is null && day is null ? null : new StudyReference(point, day));
    }

    public static VelocityInput Velocity(string[] args)
    {
        if (args is not ["inspect-velocity", var source, ..] || args.Length % 2 != 0)
            throw new ArgumentException("inspect-velocity <속도.h5> [--point 행,열] [품질 설정]");
        var options = new Choices(args, 2, allowPeriod: false);
        var point = options.Point("--point");
        return new(PathOf(source), point?.Row, point?.Column, options.Mask, options.Coherence, options.Threshold);
    }

    private static DateOnly Date(string value) =>
        DateOnly.TryParseExact(value, "yyyy-MM-dd", CultureInfo.InvariantCulture, DateTimeStyles.None, out var date)
            ? date : throw new ArgumentException("실제 관측일을 YYYY-MM-DD 형식으로 입력하세요.");

    private static int Whole(string value) =>
        int.TryParse(value, NumberStyles.None, CultureInfo.InvariantCulture, out var result)
            ? result : throw new ArgumentException("행·열과 개수는 0 이상의 정수로 입력하세요.");

    private sealed class Choices
    {
        private readonly Dictionary<string, string> _values = new(StringComparer.Ordinal);

        public Choices(string[] args, int first, bool allowPeriod)
        {
            for (int i = first; i < args.Length; i += 2)
            {
                bool common = args[i] is "--point" or "--mask" or "--coherence" or "--threshold";
                bool period = args[i] is "--start" or "--end" or "--reference" or "--reference-date" or
                    "--minimum" or "--exclude" or "--window" or "--dataset";
                if (!(common || allowPeriod && period) || string.IsNullOrWhiteSpace(args[i + 1]) ||
                    args[i + 1].StartsWith("--", StringComparison.Ordinal) || !_values.TryAdd(args[i], args[i + 1]))
                    throw new ArgumentException("중복되거나 지원하지 않는 설정입니다. --help에서 사용법을 확인하세요.");
            }
        }

        public string? Get(string key) => _values.GetValueOrDefault(key);
        public bool Has(string key) => _values.ContainsKey(key);
        public string? Mask => Get("--mask") is string mask ? PathOf(mask) : null;
        public string? Coherence => Get("--coherence") is string coherence ? PathOf(coherence) : null;
        public double? Threshold => Get("--threshold") is string threshold
            ? double.Parse(threshold, NumberStyles.Float, CultureInfo.InvariantCulture) : null;
        public DateOnly? Day(string key) => Get(key) is string text ? Date(text) : null;
        public StudyPoint? Point(string key) => Numbers(key, 2) is int[] pair ? new(pair[0], pair[1]) : null;
        public int[]? Numbers(string key, int count)
        {
            if (Get(key) is not string text) return null;
            var parts = text.Split(',');
            if (parts.Length != count) throw new ArgumentException($"{key} 값은 쉼표로 구분한 숫자 {count}개입니다.");
            return Array.ConvertAll(parts, Whole);
        }
    }

    internal static string PathOf(string path)
    {
        ArgumentException.ThrowIfNullOrWhiteSpace(path);
        if (path.StartsWith('-')) throw new ArgumentException("경로가 필요한 자리에 옵션이 입력됐습니다.");
        return LocalPaths.Absolute(Path.GetFullPath(path));
    }
}
