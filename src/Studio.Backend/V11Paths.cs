using System.Runtime.InteropServices;
using Microsoft.Win32.SafeHandles;
using Studio.MintPy;

namespace Studio.Backend;

internal sealed class V11Issue(V11State state) : Exception
{
    internal V11State State { get; } = state;
}

internal static class V11Paths
{
    private static DomainException Blocked() => new("v11_blocked_path", "Choose a local path without links or redirected components.");

    internal static string? Label(string? value) =>
        value is { Length: > 0 and <= 100 } && ValidSegment(value) ? value : null;

    private static bool ValidSegment(string value)
    {
        if (string.IsNullOrWhiteSpace(value) || value.EndsWith('.') || value.EndsWith(' ') ||
            value.Any(c => char.IsControl(c) || "<>:\"/\\|?*".Contains(c))) return false;
        var stem = value.Split('.', 2)[0].TrimEnd().ToUpperInvariant();
        return stem is not ("AUX" or "PRN" or "NUL" or "CON" or "CONIN$" or "CONOUT$") &&
            !(stem.Length == 4 && stem[..3] is "LPT" or "COM" && "0123456789¹²³".Contains(stem[3]));
    }

    internal static string Relative(string root, string path)
    {
        if (path == ".") return root;
        if (Path.IsPathRooted(path) || path.Split('/', '\\').Any(x => !ValidSegment(x))) throw Blocked();
        string full = Path.GetFullPath(path, root);
        if (!LocalPaths.Within(full, root)) throw Blocked();
        return full;
    }

    internal static string Absolute(string path)
    {
        if (string.IsNullOrWhiteSpace(path) || !Path.IsPathFullyQualified(path) || path.StartsWith("//") ||
            path.StartsWith(@"\\") || path.Any(char.IsControl)) throw Blocked();
        string full = Path.TrimEndingDirectorySeparator(Path.GetFullPath(path));
        if (full.StartsWith(@"\\") || full.StartsWith("//")) throw Blocked();
        string root = Path.GetPathRoot(full)!;
        if (new DriveInfo(root).DriveType == DriveType.Network) throw Blocked();
        string current = root;
        var segments = full[root.Length..].Split(Path.DirectorySeparatorChar, StringSplitOptions.RemoveEmptyEntries);
        if (segments.Any(x => !ValidSegment(x))) throw Blocked();
        // Check each ancestor before probing anything below it.
        foreach (var part in segments)
        {
            current = Path.Combine(current, part);
            try
            {
                if ((File.GetAttributes(current) & (FileAttributes.ReparsePoint | FileAttributes.Offline)) != 0)
                    throw Blocked();
            }
            catch (IOException ex) when (ex is DirectoryNotFoundException or FileNotFoundException) { break; }
        }
        return full;
    }

    internal static FileStream Open(string path)
    {
        var file = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.Read);
        try
        {
            if (OperatingSystem.IsWindows())
            {
                // FILE_STANDARD_INFO.NumberOfLinks distinguishes hard-linked aliases from local records.
                var info = new byte[24];
                if (!GetFileInformationByHandleEx(file.SafeFileHandle, 1, info, info.Length) ||
                    BitConverter.ToUInt32(info, 16) != 1)
                    throw Blocked();
            }
            return file;
        }
        catch { file.Dispose(); throw; }
    }

    [DllImport("kernel32.dll")]
    private static extern bool GetFileInformationByHandleEx(SafeFileHandle file, int infoClass,
        [Out] byte[] info, int size);
}

internal sealed class V11Files : IDisposable
{
    private readonly Dictionary<string, FileStream> _leases = new(StringComparer.OrdinalIgnoreCase);

    internal string Hold(string path, bool primary, CancellationToken token, bool optional = false)
    {
        token.ThrowIfCancellationRequested();
        var file = V11Paths.Absolute(path);
        if (Directory.Exists(file)) throw new V11Issue(V11State.UnsupportedFormat);
        if (!_leases.ContainsKey(file))
        {
            try { _leases.Add(file, V11Paths.Open(file)); }
            catch (IOException ex) when (optional && ex is DirectoryNotFoundException or FileNotFoundException)
            {
                return file;
            }
        }
        V11Hdf.Check(file, primary, token);
        return file;
    }

    public void Dispose()
    {
        foreach (var file in _leases.Values) file.Dispose();
    }
}
