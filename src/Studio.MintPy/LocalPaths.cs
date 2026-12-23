using System.Diagnostics;

namespace Studio.MintPy;

public static class LocalPaths
{
    public static bool Within(string path, string root)
    {
        var relative = Path.GetRelativePath(root, path);
        return !Path.IsPathRooted(relative) && relative != ".." &&
               !relative.StartsWith(".." + Path.DirectorySeparatorChar, StringComparison.Ordinal);
    }

    public static string Absolute(string path)
    {
        ArgumentException.ThrowIfNullOrWhiteSpace(path);
        if (!Path.IsPathFullyQualified(path) || path.StartsWith(@"\\") || path.StartsWith("//")
            || path.Any(char.IsControl))
            throw new ArgumentException("Use an absolute local filesystem path.", nameof(path));

        var full = Path.GetFullPath(path);
        if (OperatingSystem.IsWindows() &&
            (full.StartsWith(@"\\") || full.AsSpan(2).Contains(':') ||
             new DriveInfo(Path.GetPathRoot(full)!).DriveType == DriveType.Network))
            throw new ArgumentException("Network and device paths are not supported.", nameof(path));

        for (var current = full; current is not null; current = Path.GetDirectoryName(current))
        {
            if ((File.Exists(current) || Directory.Exists(current)) &&
                File.GetAttributes(current).HasFlag(FileAttributes.ReparsePoint))
                throw new ArgumentException("Choose a local path without redirected directories or files.", nameof(path));
        }
        return Path.TrimEndingDirectorySeparator(full);
    }

    internal static string Python(string pythonExecutable)
    {
        var path = Absolute(pythonExecutable);
        if (!File.Exists(path) || !Path.GetFileName(path).Equals("python.exe", StringComparison.OrdinalIgnoreCase))
            throw new ArgumentException("Choose the trusted Windows MintPy engine's python.exe.", nameof(pythonExecutable));

        var root = Path.GetDirectoryName(path)!;
        var version = FileVersionInfo.GetVersionInfo(path);
        if (version.ProductName != "Python" || version.FileMajorPart != 3 || version.FileMinorPart != 11 ||
            !File.Exists(Path.Combine(root, "python311.dll")) ||
            !File.Exists(Path.Combine(root, "Lib", "site-packages", "mintpy", "__init__.py")))
            throw new ArgumentException("A local Python 3.11 installation containing MintPy is required.", nameof(pythonExecutable));
        return path;
    }
}
