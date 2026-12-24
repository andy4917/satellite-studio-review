namespace Studio.Science;

public readonly record struct TimeBracket(int Left, int Right, int SpanDays, int OffsetDays)
{
    public bool Interpolated => Left != Right;

    public double Blend(double left, double right) =>
        Interpolated ? left + (right - left) * ((double)OffsetDays / SpanDays) : left;

    public static bool CanInterpolate(int beforeDays, int afterDays, int limitDays) =>
        beforeDays > 0 && afterDays > 0 && (long)beforeDays + afterDays <= limitDays;

    public static TimeBracket? Find(DateOnly[] dates, DateOnly date, int limitDays)
    {
        int i = Array.BinarySearch(dates, date);
        if (i >= 0) return new TimeBracket(i, i, 0, 0);
        int right = ~i;
        if (right == 0 || right == dates.Length) return null;
        int before = date.DayNumber - dates[right - 1].DayNumber;
        int after = dates[right].DayNumber - date.DayNumber;
        return CanInterpolate(before, after, limitDays) ? new(right - 1, right, before + after, before) : null;
    }
}
