using Studio.Gis;
using Studio.Raster;
using Studio.Science;

namespace Studio.Backend;

public sealed partial class Studies
{
    private sealed record AlignedTrack(double[] East, double[] Up, double[] Values);
    private sealed record ReadRegion(RasterWindow Target, RasterWindow Input);

    private readonly record struct Stencil(int Row, int Column, double Fr, double Fc)
    {
        public bool Inside => Row >= 0;
        public int Bottom => Row + (Fr == 0 ? 0 : 1);
        public int Right => Column + (Fc == 0 ? 0 : 1);

        public double Sample(double[] layer, int first, int stride)
        {
            double a = layer[first];
            if (Fc != 0) a += Fc * (layer[first + 1] - a);
            if (Fr == 0) return a;
            double b = layer[first + stride];
            if (Fc != 0) b += Fc * (layer[first + stride + 1] - b);
            return a + Fr * (b - a);
        }
    }

    private static AlignedTrack AlignTrack(Dataset source, RasterGrid target, RasterWindow area, TimeBracket[] axis,
        ViewingGeometry view, int margin, CancellationToken token)
    {
        if (view.Fixed is { } look)
        {
            if (view.Incidence is not null || view.Azimuth is not null || view.HeadingDegrees.HasValue || view.Side.HasValue ||
                look.IncidenceDegrees is < 0 or > 90 || look.AzimuthDegrees is < -360 or > 360)
                throw new ArgumentException("Select one valid constant look or measured angle layers.");
        }
        else if (view.Incidence is null || (view.Azimuth is null
                     ? !view.Side.HasValue || view.HeadingDegrees is not (>= -360 and <= 360)
                     : view.Side.HasValue || view.HeadingDegrees.HasValue))
            throw new ArgumentException("Select incidence and azimuth layers or explicitly specify heading and side.");

        int count = checked(area.Height * area.Width);
        double[] Empty(int length)
        {
            var values = GC.AllocateUninitializedArray<double>(length);
            Array.Fill(values, double.NaN);
            return values;
        }
        var result = new AlignedTrack(Empty(count), Empty(count), Empty(checked(count * axis.Length)));
        var shape = source.Grid;
        var stencils = new Stencil[count];
        using var transform = new SpatialCoordinates(target.Epsg, shape.Epsg);
        bool commonCrs = target.Epsg == shape.Epsg;
        static double Snap(double coordinate, double origin, double step)
        {
            double nearest = Math.Round(coordinate);
            double scale = Math.Max(1, Math.Max(Math.Abs(coordinate), Math.Abs(origin / step)));
            return Math.Abs(coordinate - nearest) <= Math.Min(1e-6, Math.ScaleB(scale, -49)) ? nearest : coordinate;
        }
        static double Position(int index, double origin, double step, double first, double increment) =>
            origin == first && step == increment ? index :
                Snap(((origin - first) + (index + .5) * step) / increment - .5, first, increment);
        for (int r = 0; r < area.Height; r++)
        {
            token.ThrowIfCancellationRequested();
            for (int c = 0; c < area.Width; c++)
            {
                int row = area.Row + r, column = area.Column + c;
                double y = row, x = column;
                if (commonCrs)
                {
                    x = Position(column, target.XFirst, target.XStep, shape.XFirst, shape.XStep);
                    y = Position(row, target.YFirst, target.YStep, shape.YFirst, shape.YStep);
                }
                else
                {
                    var point = transform.Transform(target.XFirst + (column + .5) * target.XStep,
                        target.YFirst + (row + .5) * target.YStep);
                    x = Snap((point.X - shape.XFirst) / shape.XStep - .5, shape.XFirst, shape.XStep);
                    y = Snap((point.Y - shape.YFirst) / shape.YStep - .5, shape.YFirst, shape.YStep);
                }
                int i = r * area.Width + c;
                if (!double.IsFinite(x) || !double.IsFinite(y) || x < margin || y < margin ||
                    x > (long)shape.Width - 1 - margin || y > (long)shape.Height - 1 - margin)
                {
                    stencils[i] = new(-1, -1, 0, 0);
                    continue;
                }
                stencils[i] = new((int)y, (int)x, y - (int)y, x - (int)x);
            }
        }

        var regions = new List<ReadRegion>();
        long maxInput = Math.Min(GeoRaster.MaxWindowPixels,
            RasterLimits.BlockBytes / (32 + (long)source.Dates.Length * sizeof(double)));
        if (maxInput < 4) throw new DomainException("fusion_capacity", "Too many acquisitions in one input pixel.");

        void Divide(RasterWindow tile)
        {
            int top = int.MaxValue, left = int.MaxValue, bottom = -1, right = -1;
            for (int row = tile.Row; row < tile.Row + tile.Height; row++)
                for (int col = tile.Column; col < tile.Column + tile.Width; col++)
                {
                    var point = stencils[row * area.Width + col];
                    if (!point.Inside) continue;
                    top = Math.Min(top, point.Row);
                    left = Math.Min(left, point.Column);
                    bottom = Math.Max(bottom, point.Bottom);
                    right = Math.Max(right, point.Right);
                }
            if (bottom < 0) return;
            var sourceWindow = new RasterWindow(top, left, bottom - top + 1, right - left + 1);
            if ((long)sourceWindow.Height * sourceWindow.Width <= maxInput)
            {
                if (regions.Count >= 65_536)
                    throw new DomainException("fusion_capacity", "Reduce the footprint or resolution ratio.");
                regions.Add(new(tile, sourceWindow));
            }
            else if (tile.Height >= tile.Width && tile.Height > 1)
            {
                int half = tile.Height / 2;
                Divide(tile with { Height = half });
                Divide(tile with { Row = tile.Row + half, Height = tile.Height - half });
            }
            else
            {
                if (tile.Width < 2) throw new DomainException("fusion_capacity", "Cannot divide this footprint.");
                int half = tile.Width / 2;
                Divide(tile with { Width = half });
                Divide(tile with { Column = tile.Column + half, Width = tile.Width - half });
            }
        }
        for (int y = 0; y < area.Height; y += 128)
            for (int x = 0; x < area.Width; x += 128)
            {
                token.ThrowIfCancellationRequested();
                Divide(new(y, x, Math.Min(128, area.Height - y), Math.Min(128, area.Width - x)));
            }
        if (regions.Count == 0) throw new DomainException("no_overlap", "No common interior pixel centres.");

        void Consume(Func<RasterWindow, double[]>? incidence, Func<RasterWindow, double[]>? azimuth)
        {
            var windows = regions.Select(v => v.Input).ToArray();
            Datasets.VisitWindows(source, windows, (index, raw) =>
            {
                var (tile, src) = regions[index];
                int size = checked(src.Width * src.Height);
                var east = incidence?.Invoke(src) ?? new double[size];
                var up = azimuth?.Invoke(src) ?? new double[size];
                double? fallback = view.Fixed?.AzimuthDegrees ??
                    -view.HeadingDegrees + (view.Side == AntennaSide.Right ? 90 : -90);
                for (int i = 0; i < size; i++)
                {
                    double inc = view.Fixed?.IncidenceDegrees ?? east[i];
                    double az = fallback ?? up[i];
                    if (!double.IsFinite(inc) || inc is < 0 or > 90 || !double.IsFinite(az) ||
                        (azimuth is not null && Math.Abs(az) > 360))
                    {
                        east[i] = up[i] = double.NaN;
                        continue;
                    }
                    (east[i], up[i]) = Decomposition.Look(new(inc, Math.IEEERemainder(az, 360)));
                }
                for (int y = tile.Row; y < tile.Row + tile.Height; y++)
                {
                    token.ThrowIfCancellationRequested();
                    for (int x = tile.Column; x < tile.Column + tile.Width; x++)
                    {
                        int i = y * area.Width + x;
                        var point = stencils[i];
                        if (!point.Inside) continue;
                        int offset = (point.Row - src.Row) * src.Width + point.Column - src.Column;
                        result.East[i] = point.Sample(east, offset, src.Width);
                        result.Up[i] = point.Sample(up, offset, src.Width);
                        for (int t = 0; t < axis.Length; t++)
                        {
                            var d = axis[t];
                            double a = point.Sample(raw.ValuesMeters, d.Left * size + offset, src.Width);
                            double b = d.Interpolated ? point.Sample(raw.ValuesMeters, d.Right * size + offset, src.Width) : a;
                            result.Values[t * count + i] = d.Blend(a, b);
                        }
                    }
                }
            }, token);
        }

        if (view.Fixed is not null) Consume(null, null);
        else ScalarBands.VisitAngles(view.Incidence!, source, incidence =>
        {
            if (view.Azimuth is null) Consume(incidence, null);
            else ScalarBands.VisitAngles(view.Azimuth, source, azimuth => Consume(incidence, azimuth), token);
        }, token);
        return result;
    }
}
