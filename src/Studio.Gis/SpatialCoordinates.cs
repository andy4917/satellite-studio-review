using OSGeo.OSR;

namespace Studio.Gis;

/// <summary>One offline, traditional x/y axis transformation. Use one instance per reader.</summary>
public sealed class SpatialCoordinates : IDisposable
{
    private readonly CoordinateTransformation? _projection;
    private readonly int _source, _target;
    private readonly double[] _point = new double[3];
    private bool _disposed;

    public SpatialCoordinates(int sourceEpsg, int targetEpsg)
    {
        _source = sourceEpsg;
        _target = targetEpsg;
        if (sourceEpsg == targetEpsg)
        {
            using var crs = GdalRuntime.Reference(sourceEpsg);
            return;
        }
        try { _projection = GdalRuntime.Transform(sourceEpsg, targetEpsg); }
        catch (ApplicationException e)
        {
            throw new InvalidDataException("The requested offline coordinate transformation is unavailable.", e);
        }
    }

    public (double X, double Y) Transform(double x, double y)
    {
        ObjectDisposedException.ThrowIf(_disposed, this);
        RequirePoint(x, y, _source);
        if (_projection is null) return (x, y);
        try { _projection.TransformPoint(_point, x, y, 0); }
        catch (ApplicationException e) { throw Failed(e); }
        RequirePoint(_point[0], _point[1], _target);
        return (_point[0], _point[1]);
    }

    /// <summary>Updates both axes in place. Discard both buffers on failure or cancellation.</summary>
    public void Transform(double[] x, double[] y, CancellationToken token = default)
    {
        ObjectDisposedException.ThrowIf(_disposed, this);
        ArgumentNullException.ThrowIfNull(x);
        ArgumentNullException.ThrowIfNull(y);
        if (x.Length != y.Length || ReferenceEquals(x, y))
            throw new ArgumentException("Supply two separate axis buffers of equal length.");
        token.ThrowIfCancellationRequested();
        if (x.Length == 0) return;
        const int chunk = 8192;
        int size = Math.Min(x.Length, chunk);
        var first = new double[size];
        var second = new double[size];
        var heights = new double[size];
        for (int offset = 0; offset < x.Length;)
        {
            token.ThrowIfCancellationRequested();
            int count = Math.Min(size, x.Length - offset);
            for (int i = 0; i < count; i++)
                RequirePoint(x[offset + i], y[offset + i], _source);
            if (_projection is not null)
            {
                Array.Copy(x, offset, first, 0, count);
                Array.Copy(y, offset, second, 0, count);
                Array.Clear(heights);
                try { _projection.TransformPoints(count, first, second, heights); }
                catch (ApplicationException e) { throw Failed(e); }
                for (int i = 0; i < count; i++) RequirePoint(first[i], second[i], _target);
                Array.Copy(first, 0, x, offset, count);
                Array.Copy(second, 0, y, offset, count);
            }
            offset += count;
        }
        token.ThrowIfCancellationRequested();
    }

    private static InvalidDataException Failed(Exception cause) =>
        new("The point could not be transformed to the requested CRS.", cause);

    private static void RequirePoint(double x, double y, int epsg)
    {
        if (!double.IsFinite(x) || !double.IsFinite(y) || (epsg == 4326 &&
            (x is < -180 or > 180 || y is < -90 or > 90)))
            throw new InvalidDataException($"Invalid horizontal coordinates for EPSG {epsg}.");
    }

    public void Dispose()
    {
        if (_disposed) return;
        _disposed = true;
        _projection?.Dispose();
    }
}
