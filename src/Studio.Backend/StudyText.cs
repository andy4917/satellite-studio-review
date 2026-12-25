using System.Globalization;
using System.Text;
using Studio.Raster;
using Studio.Science;

namespace Studio.Backend;

/// <summary>Portable Korean explanation, deliberately independent of any windowing toolkit.</summary>
public static class StudyText
{
    public static string MeasureName(Measure measure) => measure switch
    {
        Measure.Epoch => "관측일 변위",
        Measure.Change => "기간 변위",
        Measure.Velocity => "연간 속도",
        _ => throw new InvalidDataException("Unsupported measure.")
    };

    public static string Describe(StudyPlan plan)
    {
        var output = new StringBuilder();
        void Line(FormattableString text) => output.AppendLine(text.ToString(CultureInfo.InvariantCulture));
        string measure = MeasureName(plan.Period.Measure);
        Line($"SatSonar  |  {measure} ({plan.Unit})");
        if (ExampleData.Matches(plan.Evidence.SourceSha256))
            output.AppendLine("연습용 합성 자료입니다. 현장 측정값으로 사용하지 마세요.");
        Line($"{Direction(plan.Component)}");
        Line($"{plan.IncludedDates[0]:yyyy-MM-dd} ~ {plan.IncludedDates[^1]:yyyy-MM-dd} · 계산에 선택한 관측일 {plan.IncludedDates.Length}개");
        Line($"좌표계 EPSG {plan.Grid.Epsg} · 유효 {plan.Valid}칸 · 판단할 수 없는 곳 {plan.Invalid}칸");
        Line($"원본 기준  {Place(plan.Origin.SourcePoint)} · {Day(plan.Origin.Date)}");
        if (plan.Evidence.MaskSha256 is not null)
            output.AppendLine("원본과 같은 격자의 사용 여부 마스크를 적용했습니다.");
        if (plan.Evidence.CoherenceThreshold is double threshold)
            Line($"시간적 일관성 기준  {threshold:G} 이상");
        if (plan.Period.Exclude is { Length: > 0 } excluded)
            Line($"제외한 관측일 {excluded.Length}개 · 실행 결과의 study.json에 전체 목록을 기록합니다.");
        if (plan.RelativeTo is { } basis)
        {
            var point = basis.Point is null ? "원본 기준점 유지" : Place(basis.Point);
            var date = basis.Date is null ? "원본 기준일 유지" : Day(basis.Date);
            Line($"변경한 기준  {point} · {date}");
        }
        if (plan.Focus is { } focus)
        {
            var cell = focus.Series;
            Line($"선택 지점  {Place(new(cell.Row, cell.Column))} · 전체 시계열에서 값이 있는 날 {cell.Millimetres.Count(v => v.HasValue)}일");
            Line($"선택한 날짜 중 값이 있는 날 {focus.Samples}일 · 결과 계산에 쓴 날 {Studies.UsedSamples(focus.Samples, focus.Value)}일");
            if (focus.Value is double value)
            {
                Line($"선택 지점의 {measure}  {Number(value)} {plan.Unit}");
                if (focus.FitRmseMm is double error)
                    Line($"직선 추세에 대한 잔차 RMSE  {(error is > 0 and < 0.001 ? "0.001 mm 미만" : Number(error) + " mm")}");
            }
            else output.AppendLine("이 지점에서는 선택한 기간의 변화를 판단할 수 없습니다.");
        }
        if (plan.Summary is { } map)
            Line($"유효한 칸의 범위  {Number(map.Minimum)} ~ {Number(map.Maximum)} {plan.Unit} · 평균 {Number(map.Mean)} {plan.Unit}");
        output.AppendLine("원본 기준은 원본 격자, 선택 지점과 변경한 기준은 등록한 영역에서 0부터 센 행·열입니다.");
        foreach (var note in plan.Notes) output.AppendLine("· " + Explain(note));
        Line($"확인한 조건 번호  {plan.PlanId}");
        return output.ToString();
    }

    public static string Direction(string component) => component switch
    {
        "los" => "위성 시선 방향 (LOS), 위성에 가까워지면 양수",
        "up" => "수직 방향, 위로 움직이면 양수",
        "east" => "동서 방향, 동쪽으로 움직이면 양수",
        _ => throw new InvalidDataException("Unsupported component.")
    };

    public static string DescribeVelocity(VelocityReport result)
    {
        var text = new StringBuilder();
        void Line(FormattableString line) => text.AppendLine(line.ToString(CultureInfo.InvariantCulture));
        Line($"SatSonar  |  제공된 속도 지도 ({result.SourceUnit} → {result.Unit})");
        text.AppendLine(Direction(result.Component));
        if (result.Start is DateOnly start && result.End is DateOnly end)
            Line($"{start:yyyy-MM-dd} ~ {end:yyyy-MM-dd}");
        Line($"원본 격자  {result.Grid.Height}행 × {result.Grid.Width}열");
        if (result.Grid.Epsg is int code) Line($"좌표계  EPSG {code}");
        else text.AppendLine("좌표계 코드 미기재 · 원본 행과 열만 사용했습니다.");
        Line($"숫자가 있는 칸 {result.NumericCells}개 (0인 칸 {result.ZeroCells}개) · 결측 {result.NoDataCells}개 · 필터 제외 {result.FilteredCells}개");
        if (result.Minimum is double min && result.Maximum is double max && result.Mean is double mean)
            Line($"수치 범위  {Number(min)} ~ {Number(max)} mm/년 · 평균 {Number(mean)} mm/년");
        if (result.Point is { } point)
        {
            Line($"선택 지점  행 {point.Row}, 열 {point.Column}");
            if (point.MillimetresPerYear is double value) Line($"원본 속도  {Number(value)} mm/년");
            else text.AppendLine(point.Status == RateSupport.Filtered ? "선택한 필터에서 제외된 지점입니다." : "선택 지점의 값이 없습니다.");
            if (point.SourceStdMillimetresPerYear is double std) Line($"원본 속도 표준편차  {Number(std)} mm/년");
            if (point.TemporalCoherence is double weight) Line($"시간적 일관성  {Number(weight)}");
        }
        if (result.Component == "los") text.AppendLine(Explain(StudyNote.LineOfSight));
        text.AppendLine("제공된 속도 파일만으로 날짜별 관측 여부를 알 수 없습니다. 0을 지반 안정의 근거로 사용하지 마세요.");
        return text.ToString();
    }

    private static string Number(double value) => value.ToString("G8", CultureInfo.InvariantCulture);

    private static string Place(StudyPoint? point) =>
        point is null ? "기준점 미기재" : FormattableString.Invariant($"행 {point.Row}, 열 {point.Column}");

    private static string Day(DateOnly? date) =>
        date?.ToString("yyyy-MM-dd", CultureInfo.InvariantCulture) ?? "기준일 미기재";

    public static string Explain(StudyNote note) => note switch
    {
        StudyNote.LineOfSight => "시선 방향 변위만으로 수직 침하량을 알 수 없습니다.",
        StudyNote.ReferenceUndeclared => "자료에 기준 정보가 빠져 있습니다. 다른 자료와 비교하기 전에 기준을 확인하세요.",
        StudyNote.RelativeToPoint => "기준점의 움직임을 관측일마다 뺐습니다. 기준점이 움직이면 상대 속도도 달라집니다.",
        StudyNote.ReferenceGaps => "기준점에 관측이 빠진 날짜는 계산에서 제외했습니다. 기준일에 값이 없으면 해당 칸을 계산할 수 없습니다.",
        StudyNote.NoExtraFilter => "추가 마스크나 시간적 일관성 필터를 사용하지 않았습니다.",
        StudyNote.NetworkUnknown => "일부 칸의 관측망 연결 여부를 확인할 수 없습니다.",
        StudyNote.PartialCoverage => "빈 칸은 관측이 부족합니다. 지반이 안정적이라는 뜻은 아닙니다.",
        StudyNote.NoObservations => "사용할 관측이 없습니다. 기간이나 기준점을 바꿔 확인하세요.",
        StudyNote.FocusUnavailable => "선택 지점의 관측 수와 관측망 상태를 확인하세요.",
        StudyNote.FitResidual => "속도는 실제 경과 일수와 연 365.25일로 계산합니다. 잔차 RMSE는 추세선과의 차이이며 측정 정확도를 뜻하지 않습니다.",
        StudyNote.TwoSampleFit => "두 관측만 사용한 칸은 두 점을 잇는 직선입니다. 잔차로 품질을 판단할 수 없습니다.",
        _ => throw new InvalidDataException("Unknown study note.")
    };
}
