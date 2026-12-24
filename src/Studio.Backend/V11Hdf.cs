using System.Runtime.InteropServices;

namespace Studio.Backend;

/// <summary>Inspect link metadata before PureHDF enumerates any children of a V11 input.</summary>
internal static class V11Hdf
{
    private const string Library = "hdf5-maxrev";
    private const int HardLink = 0, Dataset = 5, VirtualLayout = 3;
    private static readonly Lock Gate = new();

    internal static void Check(string path, bool primary, CancellationToken token)
    {
        bool dates = false, series = false;
        V11State state = V11State.InvalidSeries;
        int Visit(long group, nint name, nint info, nint context)
        {
            if (token.IsCancellationRequested) return 1;
            if (Marshal.ReadInt32(info) != HardLink)
            {
                state = V11State.LinkedStorage;
                return 1;
            }
            long obj = H5Oopen(group, name, 0);
            if (obj < 0) return 1;
            try
            {
                int type = H5Iget_type(obj);
                if (type != Dataset) return type < 0 ? 1 : 0;
                long properties = H5Dget_create_plist(obj);
                if (properties < 0) return 1;
                try
                {
                    int layout = H5Pget_layout(properties);
                    if (layout < 0) return 1;
                    if (layout == VirtualLayout || H5Pget_external_count(properties) != 0)
                    {
                        state = V11State.LinkedStorage;
                        return 1;
                    }
                    string? label = Marshal.PtrToStringUTF8(name);
                    dates |= label == "date";
                    series |= label == "timeseries";
                    return 0;
                }
                finally { H5Pclose(properties); }
            }
            finally { H5Oclose(obj); }
        }

        lock (Gate)
        {
            token.ThrowIfCancellationRequested();
            // The HDF5 driver's default stderr diagnostics can contain private paths.
            if (H5Eget_auto2(0, out var prior, out var data) < 0 || H5Eset_auto2(0, 0, 0) < 0)
                throw new V11Issue(V11State.Unavailable);
            try
            {
                long file = H5Fopen(path, 0, 0);
                if (file < 0) throw new V11Issue(V11State.InvalidSeries);
                try
                {
                    if (primary && H5Lexists(file, "timeseries", 0) == 0)
                        throw new V11Issue(Path.GetExtension(path).Equals(".he5", StringComparison.OrdinalIgnoreCase)
                            ? V11State.UnsupportedFormat : V11State.NotTimeSeries);
                    int result = H5Lvisit2(file, 0, 2, Visit, 0);
                    token.ThrowIfCancellationRequested();
                    if (result != 0) throw new V11Issue(state);
                    if (primary && !series) throw new V11Issue(V11State.NotTimeSeries);
                    if (primary && !dates) throw new V11Issue(V11State.InvalidSeries);
                }
                finally { H5Fclose(file); }
            }
            finally { H5Eset_auto2(0, prior, data); }
        }
    }

    private delegate int Visitor(long group, nint name, nint info, nint context);

    [DllImport(Library)]
    private static extern long H5Fopen([MarshalAs(UnmanagedType.LPUTF8Str)] string path, uint flags, long access);
    [DllImport(Library)] private static extern int H5Fclose(long file);
    [DllImport(Library)]
    private static extern int H5Lexists(long file, [MarshalAs(UnmanagedType.LPUTF8Str)] string name, long access);
    [DllImport(Library)] private static extern int H5Lvisit2(long file, int index, int order, Visitor visitor, nint data);
    [DllImport(Library)] private static extern long H5Oopen(long group, nint name, long access);
    [DllImport(Library)] private static extern int H5Oclose(long obj);
    [DllImport(Library)] private static extern int H5Iget_type(long obj);
    [DllImport(Library)] private static extern long H5Dget_create_plist(long dataset);
    [DllImport(Library)] private static extern int H5Pget_external_count(long properties);
    [DllImport(Library)] private static extern int H5Pget_layout(long properties);
    [DllImport(Library)] private static extern int H5Pclose(long properties);
    [DllImport(Library)] private static extern int H5Eget_auto2(long stack, out nint handler, out nint data);
    [DllImport(Library)] private static extern int H5Eset_auto2(long stack, nint handler, nint data);
}
