using System.Runtime.InteropServices;
using MaxRev.Gdal.Core;
using OSGeo.GDAL;
using OSGeo.OSR;

namespace Studio.Gis;

internal static class GdalRuntime
{
    private static readonly Lazy<bool> Initialized = new(Initialize);

    internal static void EnsureReady() => _ = Initialized.Value;

    private static bool Initialize()
    {
        if (!OperatingSystem.IsWindows() || RuntimeInformation.ProcessArchitecture != Architecture.X64)
            throw new PlatformNotSupportedException("Studio.Gis requires Windows x64.");
        GdalBase.ConfigureAll();
        Gdal.UseExceptions();
        Gdal.SetCacheMax(Math.Min(Gdal.GetCacheMax(), 64 * 1024 * 1024));
        Osr.UseExceptions();
        Osr.SetPROJEnableNetwork(false);
        return true;
    }

    internal static SpatialReference Reference(int epsg)
    {
        ArgumentOutOfRangeException.ThrowIfNegativeOrZero(epsg);
        EnsureReady();
        var reference = new SpatialReference(null);
        try
        {
            if (reference.ImportFromEPSG(epsg) != 0 || reference.GetAxesCount() != 2 ||
                (reference.IsGeographic() == 0 && reference.IsProjected() == 0))
                throw new ArgumentException("Select a two-dimensional geographic or projected EPSG CRS.", nameof(epsg));
            reference.SetAxisMappingStrategy(AxisMappingStrategy.OAMS_TRADITIONAL_GIS_ORDER);
            return reference;
        }
        catch (ApplicationException ex)
        {
            reference.Dispose();
            throw new ArgumentException("The EPSG coordinate system could not be loaded.", nameof(epsg), ex);
        }
        catch
        {
            reference.Dispose();
            throw;
        }
    }

    internal static CoordinateTransformation Transform(int source, int target)
    {
        using var from = Reference(source);
        using var to = Reference(target);
        using var options = new CoordinateTransformationOptions();
        if (!options.SetBallparkAllowed(false))
            throw new InvalidDataException("Unable to require an explicit coordinate transformation.");
        return new CoordinateTransformation(from, to, options);
    }
}
